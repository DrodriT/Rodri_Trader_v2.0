"""
Generación de la señal de entrada.

Orquesta las condiciones sobre la ÚLTIMA vela cerrada del DataFrame:

    1. Disparador : el BB Filter cambia de régimen en esa vela
                    (BB_senal_long -> LONG, BB_senal_short -> SHORT).
    2. Momentum   : el EWO confirma (signo y pendiente a favor).
    3. Tendencia  : el cierre está claramente al lado correcto de la EMA.

Las tres condiciones deben cumplirse en la MISMA vela. La función no
descarga datos ni toca el broker: solo recibe un DataFrame.
"""

import logging

import pandas as pd

from .condiciones import cumple_filtro_ema_tendencia, cumple_momentum_ewo

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)

# Columnas que debe traer el DataFrame (salen de calcular_indicadores_estrategia).
COLUMNAS_REQUERIDAS = (
    "timestamp", "close", "EMA_tendencia", "ATR", "EWO",
    "BB_senal_long", "BB_senal_short",
)


def _redondear(valor) -> float | None:
    """Convierte a float de Python (apto para JSON); None si es NaN."""
    return None if pd.isna(valor) else round(float(valor), 6)


def generar_senal(
    par: str,
    df: pd.DataFrame,
    ultima_vela_evaluada: str | None = None,
) -> dict:
    """
    Evalúa la estrategia sobre la última vela del DataFrame y devuelve un
    diccionario (apto para json.dump) con el resultado:

        par                   : símbolo evaluado
        timestamp_vela        : apertura de la vela evaluada (ISO 8601, UTC)
        ya_evaluada           : True si esa vela ya se evaluó en una ejecución previa
        bb_senal              : "LONG" / "SHORT" / None (disparador del BB Filter)
        cumple_ewo            : bool o None si no se llegó a evaluar
        cumple_ema_tendencia  : bool o None si no se llegó a evaluar
        senal                 : "LONG" / "SHORT" / None  <- resultado final
        motivo                : texto con la razón de que no haya señal
        precio, ema_tendencia, atr, ewo : valores de la vela evaluada
        error                 : solo si hubo una excepción

    Parámetros:
        df: velas CERRADAS con los indicadores ya calculados
            (ver descartar_vela_en_formacion y calcular_indicadores_estrategia).
        ultima_vela_evaluada: 'timestamp_vela' guardado en la ejecución
            anterior para este par. Si coincide con la vela actual, no se
            vuelve a generar señal: así, con un cron de 1 minuto, cada vela
            de 5m se evalúa una sola vez y no se duplican entradas.

    Esta función SIEMPRE devuelve un diccionario, incluso ante un error.
    """
    resultado = {
        "par": par,
        "timestamp_vela": None,
        "ya_evaluada": False,
        "bb_senal": None,
        "cumple_ewo": None,
        "cumple_ema_tendencia": None,
        "senal": None,
        "motivo": None,
        "precio": None,
        "ema_tendencia": None,
        "atr": None,
        "ewo": None,
    }

    try:
        # ---------- Validaciones previas ----------
        faltan = [c for c in COLUMNAS_REQUERIDAS if c not in df.columns]
        if faltan:
            raise ValueError(f"Faltan columnas en el DataFrame: {faltan}")

        # Necesitamos la vela actual y la anterior (pendiente del EWO).
        if len(df) < 2:
            resultado["motivo"] = "Velas insuficientes para evaluar la estrategia."
            return resultado

        ultima = df.iloc[-1]
        anterior = df.iloc[-2]

        resultado["timestamp_vela"] = pd.Timestamp(ultima["timestamp"]).isoformat()
        resultado["precio"] = _redondear(ultima["close"])
        resultado["ema_tendencia"] = _redondear(ultima["EMA_tendencia"])
        resultado["atr"] = _redondear(ultima["ATR"])
        resultado["ewo"] = _redondear(ultima["EWO"])

        # ---------- Antirrepetición: cada vela se evalúa una sola vez ----------
        if ultima_vela_evaluada is not None and ultima_vela_evaluada == resultado["timestamp_vela"]:
            resultado["ya_evaluada"] = True
            resultado["motivo"] = "Vela ya evaluada en una ejecución anterior."
            return resultado

        # ---------- Indicadores aún en calentamiento ----------
        if pd.isna(ultima["EMA_tendencia"]) or pd.isna(ultima["EWO"]):
            resultado["motivo"] = "Indicadores sin datos suficientes (calentamiento)."
            return resultado

        # ---------- 1) Disparador: BB Filter ----------
        # IMPORTANTE: bool() porque las celdas de pandas son numpy.bool_.
        if bool(ultima["BB_senal_long"]):
            direccion = "LONG"
        elif bool(ultima["BB_senal_short"]):
            direccion = "SHORT"
        else:
            resultado["motivo"] = "Sin señal del BB Filter en la última vela."
            return resultado

        resultado["bb_senal"] = direccion

        # ---------- 2) Momentum: EWO ----------
        resultado["cumple_ewo"] = cumple_momentum_ewo(ultima, anterior, direccion)

        # ---------- 3) Tendencia: EMA ----------
        resultado["cumple_ema_tendencia"] = cumple_filtro_ema_tendencia(ultima, direccion)

        # ---------- Resultado final: las tres condiciones a la vez ----------
        if resultado["cumple_ewo"] and resultado["cumple_ema_tendencia"]:
            resultado["senal"] = direccion
            resultado["motivo"] = f"Señal {direccion}: BB Filter + EWO + EMA de tendencia."
        else:
            incumplidas = []
            if not resultado["cumple_ewo"]:
                incumplidas.append("EWO (signo o pendiente)")
            if not resultado["cumple_ema_tendencia"]:
                incumplidas.append("EMA de tendencia")
            resultado["motivo"] = (
                f"BB Filter da {direccion}, pero no cumple: {', '.join(incumplidas)}."
            )

        return resultado

    except Exception as e:
        # Se registra con traza y se devuelve un resultado sin señal: un fallo
        # en un par no debe tumbar el análisis del resto.
        logger.exception("Error evaluando la estrategia para %s: %s", par, e)
        resultado["senal"] = None
        # Sin marca de vela: así la próxima ejecución reintenta esta vela en
        # lugar de darla por evaluada.
        resultado["timestamp_vela"] = None
        resultado["error"] = f"{type(e).__name__}: {e}"
        return resultado
