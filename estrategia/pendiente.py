"""
Señal pendiente de confirmación: ventana de UNA vela adicional.

Caso que cubre: al cerrar una vela de 5m el BB Filter cambia de régimen, pero
el EWO (o el filtro de la EMA) todavía no confirma. El EWO puede ir con un
pequeño retraso, así que, en lugar de perder la operación, se guarda una
señal PENDIENTE y se sigue vigilando la vela siguiente:

    vela N     : cambio de régimen del BB Filter, sin confirmación  -> pendiente
    vela N + 1 : en cada ejecución (cron de ~1 minuto) se mira la vela en
                 formación con sus valores actuales, y también la vela ya
                 cerrada. Si el régimen se mantiene y EWO + EMA confirman,
                 la señal se dispara.
    después    : si N + 1 cierra sin confirmación, la señal caduca.

Las condiciones de confirmación son EXACTAMENTE las de la entrada normal
(condiciones.py): no hay reglas distintas para la confirmación tardía.

Mientras la vela N + 1 se está formando, sus valores cambian con cada tick,
así que una confirmación en vivo puede deshacerse antes del cierre. Es el
precio de no perder la entrada; el resto de la estrategia sigue evaluándose
solo sobre velas cerradas.

Este módulo es puro: no descarga datos ni conoce el broker.
"""

import logging

import pandas as pd

from .condiciones import cumple_filtro_ema_tendencia, cumple_momentum_ewo

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)

# Si la vela N + 1 ya cerró y esta revisión llega con más retraso que este
# margen (cron saltado, caída del bot...), no se dispara: el precio actual
# ya no tiene relación con el de la confirmación.
RETRASO_MAXIMO_TRAS_CIERRE = pd.Timedelta(minutes=2)

COLUMNAS_REQUERIDAS = (
    "timestamp", "close", "EMA_tendencia", "ATR", "EWO", "BB_regimen",
)


def nueva_senal_pendiente(resultado: dict, duracion_vela: pd.Timedelta) -> dict | None:
    """
    Crea la señal pendiente a partir del resultado de generar_senal() cuando
    el BB Filter disparó pero la señal no llegó a confirmarse.

    Devuelve un diccionario apto para JSON:
        direccion : "LONG" / "SHORT"
        vela_bb   : apertura de la vela con el cambio de régimen (ISO 8601, UTC)
        vence     : cierre de la vela siguiente, fin de la ventana (ISO 8601, UTC)

    Devuelve None si no hay nada que esperar: sin disparo del BB Filter, señal
    ya confirmada, vela ya evaluada o error en la evaluación.
    """
    direccion = resultado.get("bb_senal")
    vela_bb = resultado.get("timestamp_vela")

    if (
        not direccion
        or not vela_bb
        or resultado.get("senal")
        or resultado.get("error")
        or resultado.get("ya_evaluada")
    ):
        return None

    inicio = pd.Timestamp(vela_bb)
    return {
        "direccion": direccion,
        "vela_bb": inicio.isoformat(),
        "vence": (inicio + 2 * duracion_vela).isoformat(),
    }


def revisar_senal_pendiente(
    par: str,
    df: pd.DataFrame,
    pendiente: dict,
    duracion_vela: pd.Timedelta,
    ahora: pd.Timestamp | None = None,
) -> dict:
    """
    Revisa una señal pendiente contra la vela siguiente a la del BB Filter.

    Parámetros:
        df:        velas con indicadores INCLUYENDO la vela en formación
                   (ver calcular_indicadores_estrategia).
        pendiente: diccionario creado por nueva_senal_pendiente().
        ahora:     instante de referencia en UTC sin zona; por defecto, el
                   momento actual. Existe para poder probar la función.

    Devuelve un diccionario con:
        estado    : "EN_ESPERA"  -> seguir vigilando en la próxima ejecución
                    "DISPARADA"  -> confirmada: hay que abrir la operación
                    "CADUCADA"   -> la ventana terminó sin confirmación
                    "INVALIDADA" -> el régimen del BB Filter ya no es el de la señal
        direccion, motivo, precio (cierre de la vela evaluada),
        cumple_ewo, cumple_ema_tendencia (None si no se llegaron a evaluar)
    """
    direccion = pendiente["direccion"]
    resultado = {
        "par": par,
        "estado": "EN_ESPERA",
        "direccion": direccion,
        "motivo": None,
        "precio": None,
        "cumple_ewo": None,
        "cumple_ema_tendencia": None,
    }

    try:
        faltan = [c for c in COLUMNAS_REQUERIDAS if c not in df.columns]
        if faltan:
            raise ValueError(f"Faltan columnas en el DataFrame: {faltan}")

        if ahora is None:
            # Hora actual en UTC y SIN zona horaria, igual que 'timestamp'.
            ahora = pd.Timestamp.now(tz="UTC").tz_localize(None)

        vela_bb = pd.Timestamp(pendiente["vela_bb"])
        vela_siguiente = vela_bb + duracion_vela
        vence = pd.Timestamp(pendiente["vence"])

        # ---------- Localizamos la vela siguiente a la del BB Filter ----------
        posiciones = df.index[df["timestamp"] == vela_siguiente]
        if len(posiciones) == 0:
            # Aún no está en los datos: se espera, salvo que la ventana ya haya terminado.
            if ahora >= vence:
                resultado["estado"] = "CADUCADA"
                resultado["motivo"] = "Ventana terminada sin confirmación."
            else:
                resultado["motivo"] = "Vela siguiente aún no disponible."
            return resultado

        pos = df.index.get_loc(posiciones[0])
        if pos < 1:
            raise ValueError("No hay vela anterior para calcular la pendiente del EWO.")

        ultima = df.iloc[pos]
        anterior = df.iloc[pos - 1]
        resultado["precio"] = float(ultima["close"])

        # La vela siguiente está cerrada cuando su apertura + duración ya pasó.
        cerrada = vela_siguiente + duracion_vela <= ahora

        # ---------- Demasiado tarde para entrar ----------
        if cerrada and ahora - vence > RETRASO_MAXIMO_TRAS_CIERRE:
            resultado["estado"] = "CADUCADA"
            resultado["motivo"] = "Ventana terminada y revisión demasiado tardía para entrar."
            return resultado

        # ---------- El BB Filter debe mantener el mismo régimen ----------
        if ultima["BB_regimen"] != direccion:
            resultado["estado"] = "INVALIDADA"
            resultado["motivo"] = f"El BB Filter ya no está en régimen {direccion}."
            return resultado

        # ---------- Mismas condiciones que la entrada normal ----------
        resultado["cumple_ewo"] = cumple_momentum_ewo(ultima, anterior, direccion)
        resultado["cumple_ema_tendencia"] = cumple_filtro_ema_tendencia(ultima, direccion)

        if resultado["cumple_ewo"] and resultado["cumple_ema_tendencia"]:
            resultado["estado"] = "DISPARADA"
            resultado["motivo"] = (
                f"Señal {direccion} por confirmación tardía en la vela siguiente "
                f"({'cerrada' if cerrada else 'en formación'}): BB Filter + EWO + EMA de tendencia."
            )
        elif cerrada:
            resultado["estado"] = "CADUCADA"
            resultado["motivo"] = "Vela siguiente cerrada sin confirmación."
        else:
            faltan_cond = []
            if not resultado["cumple_ewo"]:
                faltan_cond.append("EWO")
            if not resultado["cumple_ema_tendencia"]:
                faltan_cond.append("EMA de tendencia")
            resultado["motivo"] = f"En espera de: {', '.join(faltan_cond)}."

        return resultado

    except Exception as e:
        # Se registra y se devuelve EN_ESPERA con el error: un fallo puntual no
        # debe descartar la señal; se reintenta en la próxima ejecución.
        logger.exception("Error revisando la señal pendiente de %s: %s", par, e)
        resultado["estado"] = "EN_ESPERA"
        resultado["motivo"] = f"Error: {type(e).__name__}: {e}"
        return resultado
