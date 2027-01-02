"""
Motor del backtest: genera las señales sobre velas históricas y simula cada
operación con las reglas del bot.

Fidelidad con el bot en directo:
  - Las señales salen de generar_senal() y de revisar_senal_pendiente(), las
    mismas funciones que usa el bot; el plan de riesgo, de
    calcular_gestion_riesgo(); y el seguimiento de SL/TP/BE, de
    evaluar_posicion(), con la misma prioridad del SL dentro de una vela y
    el breakeven aplicado desde la vela siguiente a TP1.
  - Un par solo puede tener una posición abierta, con cooldown tras cada
    cierre (4 h; 12 h tras 2 SL seguidos), máximo de posiciones simultáneas
    entre todos los pares y filtro de fin de semana, con los valores de config.py.

Limitaciones respecto al directo (el backtest es siempre una aproximación):
  - La confirmación tardía se evalúa al CIERRE de la vela siguiente; el bot en
    directo la mira también mientras se forma y puede entrar antes.
  - Con seguimiento en 5m, si SL y TP caen en la misma vela se asume el SL
    (conservador). El seguimiento en 1m reduce esa ambigüedad.
  - Se entra al precio de cierre de la vela de la señal, sin deslizamiento
    salvo que se indique. No se modelan la financiación (funding) ni los
    fallos de ejecución.
"""

import logging
from collections import Counter
from dataclasses import dataclass

import numpy as np
import pandas as pd

import config
from estrategia import (
    calcular_indicadores_estrategia,
    generar_senal,
    nueva_senal_pendiente,
    revisar_senal_pendiente,
)
from gestion_riesgo import calcular_gestion_riesgo, evaluar_posicion
from gestion_riesgo.limites import esta_en_ventana_fin_de_semana
from gestion_riesgo.resultado import (
    comisiones_configuradas,
    desglosar_resultado,
    porcentaje_cierre_tp1,
)

# Logger del módulo: el nivel y el formato los configura quien arranca el programa.
logger = logging.getLogger(__name__)


@dataclass
class Opciones:
    """Parámetros propios de la simulación (los de la estrategia salen de config.py)."""

    comision_pct: float | None = None  # % único por lado; None = las comisiones de config.py
    deslizamiento_pct: float = 0.0    # % adverso en la entrada y en las salidas por SL/BE
    confirmacion_tardia: bool = True  # vigilar la vela siguiente si el EWO tarda en confirmar
    calentamiento: int = 1000         # velas iniciales sin operar (convergencia de la EMA)


@dataclass
class ParDatos:
    """Velas de un par con sus indicadores, y las velas con las que se sigue cada operación."""

    par: str
    ind: pd.DataFrame          # velas de entrada (5m) con los indicadores de la estrategia
    seg_ts: np.ndarray         # aperturas de las velas de seguimiento (datetime64[ns])
    seg_high: np.ndarray
    seg_low: np.ndarray
    dur_seg: pd.Timedelta      # duración de una vela de seguimiento
    descartar_primera: bool    # True si el seguimiento es en 1m: se salta el minuto de la entrada


@dataclass
class Candidato:
    """Señal de entrada detectada, pendiente de pasar los filtros de cartera."""

    par: str
    direccion: str
    origen: str                # "cierre" o "confirmacion_tardia"
    ts_senal: pd.Timestamp     # momento de la entrada: cierre de la vela de la señal
    precio: float
    fila: int                  # posición de la vela de la señal en 'ind'


def preparar_par(
    par: str,
    df_entrada: pd.DataFrame,
    dur_seguimiento: pd.Timedelta,
    df_seguimiento: pd.DataFrame | None = None,
) -> ParDatos:
    """
    Calcula los indicadores de la estrategia sobre las velas de entrada y
    prepara las velas de seguimiento (las mismas de entrada si no se dan otras).
    """
    ind = calcular_indicadores_estrategia(df_entrada.reset_index(drop=True))
    usar_1m = df_seguimiento is not None
    seg = df_seguimiento if usar_1m else df_entrada
    return ParDatos(
        par=par,
        ind=ind,
        seg_ts=seg["timestamp"].to_numpy(dtype="datetime64[ns]"),
        seg_high=seg["high"].to_numpy(dtype=float),
        seg_low=seg["low"].to_numpy(dtype=float),
        dur_seg=dur_seguimiento,
        descartar_primera=usar_1m,
    )


def generar_candidatos(datos: ParDatos, opciones: Opciones, dur_vela: pd.Timedelta) -> list[Candidato]:
    """
    Recorre las velas donde el BB Filter cambia de régimen y aplica la
    estrategia tal como lo hace el bot: confirmación al cierre y, si falta
    algún filtro, confirmación tardía en la vela siguiente.

    Se depende de config.EMA_TENDENCIA_DISTANCIA_ATR_MULT en cada llamada,
    por lo que debe regenerarse si ese parámetro cambia.
    """
    ind = datos.ind
    hay_disparo = (ind["BB_senal_long"] | ind["BB_senal_short"]).to_numpy()
    candidatos: list[Candidato] = []

    for i in np.flatnonzero(hay_disparo):
        if i < max(opciones.calentamiento, 1):
            continue  # indicadores aún sin converger

        # Se evalúa la vela i como si fuera la última cerrada (como hace el bot).
        res = generar_senal(datos.par, ind.iloc[i - 1: i + 1])
        if res.get("error"):
            continue

        ts_i = ind["timestamp"].iloc[i]
        if res["senal"]:
            candidatos.append(Candidato(
                datos.par, res["senal"], "cierre", ts_i + dur_vela, float(ind["close"].iloc[i]), int(i)))
            continue

        # BB Filter dispara pero EWO/EMA no confirman: ventana de la vela siguiente.
        if opciones.confirmacion_tardia and res["bb_senal"] and i + 1 < len(ind):
            pendiente = nueva_senal_pendiente(res, dur_vela)
            if pendiente is None:
                continue
            ts_sig = ind["timestamp"].iloc[i + 1]
            rev = revisar_senal_pendiente(
                datos.par, ind.iloc[i - 1: i + 2], pendiente, dur_vela, ahora=ts_sig + dur_vela)
            if rev["estado"] == "DISPARADA":
                candidatos.append(Candidato(
                    datos.par, rev["direccion"], "confirmacion_tardia",
                    ts_sig + dur_vela, float(rev["precio"]), int(i + 1)))

    return candidatos


def _simular_salida(datos: ParDatos, direccion: str, plan: dict, ts_entrada: pd.Timestamp):
    """
    Sigue la operación vela a vela desde la entrada con las mismas reglas que
    el bot: SL/BE con prioridad dentro de la vela, TP1 mueve el SL a
    breakeven (desde la vela siguiente) y TP2 cierra.

    Devuelve (motivo, precio_salida, ts_salida, tp1_alcanzado) o None si la
    operación sigue abierta al acabar los datos.
    """
    inicio = ts_entrada + (datos.dur_seg if datos.descartar_primera else pd.Timedelta(0))
    k = int(np.searchsorted(datos.seg_ts, np.datetime64(inicio.to_datetime64())))

    posicion = {
        "direccion": direccion,
        "precio_entrada": plan["precio_entrada"],
        "stop_loss_actual": plan["stop_loss"],
        "tp1": plan["tp1"],
        "tp2": plan["tp2"],
        "tp1_alcanzado": False,
        "tp2_alcanzado": False,
        "sl_movido_be": False,
    }

    for j in range(k, len(datos.seg_ts)):
        cierre_vela = pd.Timestamp(datos.seg_ts[j]) + datos.dur_seg
        for evento in evaluar_posicion(posicion, {"high": datos.seg_high[j], "low": datos.seg_low[j]}):
            if evento in ("SL_TOCADO", "BE_TOCADO"):
                motivo = "SL" if evento == "SL_TOCADO" else "BE"
                return motivo, posicion["stop_loss_actual"], cierre_vela, posicion["tp1_alcanzado"]
            if evento == "TP1_TOCADO":
                posicion["tp1_alcanzado"] = True
                posicion["stop_loss_actual"] = posicion["precio_entrada"]  # breakeven
                posicion["sl_movido_be"] = True
            elif evento == "TP2_TOCADO":
                return "TP2", posicion["tp2"], cierre_vela, True
    return None


def _resultado_economico(
    direccion: str, plan: dict, precio_salida: float, motivo: str,
    tp1_alcanzado: bool, opciones: Opciones,
) -> dict:
    """
    PnL de la operación con parciales, comisiones y deslizamiento, con la
    misma fórmula que los informes del bot (gestion_riesgo/resultado.py).

    El deslizamiento solo perjudica a la entrada y a las salidas a mercado
    (SL/BE); TP1 y TP2 se consideran órdenes límite.
    """
    signo = 1 if direccion == "LONG" else -1
    desliz = opciones.deslizamiento_pct / 100

    entrada = plan["precio_entrada"] * (1 + signo * desliz)
    salida = precio_salida
    if motivo in ("SL", "BE"):
        salida = precio_salida * (1 - signo * desliz)

    if opciones.comision_pct is None:
        tarifas = comisiones_configuradas()
    else:
        tarifas = dict.fromkeys(("entrada", "tp", "sl"), opciones.comision_pct)

    d = desglosar_resultado(
        direccion, entrada, salida, plan["tp1"], tp1_alcanzado, motivo == "TP2",
        plan["tamano_posicion_usdt"], porcentaje_cierre_tp1(), tarifas,
        cantidad=plan["tamano_posicion_usdt"] / plan["precio_entrada"],
    )
    riesgo = plan["perdida_estimada_usdt"]
    return {
        "pnl_bruto": d["bruto"],
        "comisiones": d["comisiones"],
        "pnl_neto": d["neto"],
        "r_bruto": d["bruto"] / riesgo if riesgo else np.nan,
        "r_neto": d["neto"] / riesgo if riesgo else np.nan,
    }


def simular_cartera(
    datos_por_par: dict[str, ParDatos],
    candidatos: list[Candidato],
    opciones: Opciones,
) -> tuple[list[dict], Counter]:
    """
    Procesa las señales en orden cronológico aplicando, como el bot, una
    posición por par, cooldown, máximo de posiciones simultáneas y filtro de
    fin de semana. Cada señal aceptada se simula hasta su cierre.

    Devuelve (operaciones, rechazos): una fila por operación (las que siguen
    abiertas al acabar los datos llevan motivo 'ABIERTA') y el recuento de
    señales descartadas por motivo.
    """
    estado = {par: {"abierta_hasta": None, "cooldown_hasta": None, "sl_seguidos": 0} for par in datos_por_par}
    ocupadas: list[tuple[pd.Timestamp, pd.Timestamp]] = []  # (entrada, salida) de cada operación
    operaciones: list[dict] = []
    rechazos: Counter = Counter()
    fin_de_los_tiempos = pd.Timestamp.max

    for cand in sorted(candidatos, key=lambda c: (c.ts_senal, c.par)):
        datos = datos_por_par[cand.par]
        est = estado[cand.par]

        if est["abierta_hasta"] is not None and cand.ts_senal < est["abierta_hasta"]:
            rechazos["posicion_abierta"] += 1
            continue
        if est["cooldown_hasta"] is not None and cand.ts_senal < est["cooldown_hasta"]:
            rechazos["cooldown"] += 1
            continue
        if esta_en_ventana_fin_de_semana(cand.ts_senal.tz_localize("UTC").to_pydatetime()):
            rechazos["fin_de_semana"] += 1
            continue
        if sum(1 for ent, sal in ocupadas if ent <= cand.ts_senal < sal) >= config.MAX_POSICIONES_SIMULTANEAS:
            rechazos["max_posiciones"] += 1
            continue

        # Plan de riesgo con las velas hasta la señal (basta una ventana corta para el swing).
        ventana = max(60, config.SWING_PERIODO + 5)
        plan = calcular_gestion_riesgo(
            datos.ind.iloc[max(0, cand.fila - ventana + 1): cand.fila + 1], cand.precio, cand.direccion)
        if not plan:
            rechazos["sin_plan_de_riesgo"] += 1
            continue

        salida = _simular_salida(datos, cand.direccion, plan, cand.ts_senal)
        fila = {
            "par": cand.par,
            "direccion": cand.direccion,
            "origen": cand.origen,
            "ts_entrada": cand.ts_senal,
            "precio_entrada": plan["precio_entrada"],
            "stop_loss": plan["stop_loss"],
            "tp1": plan["tp1"],
            "tp2": plan["tp2"],
            "apalancamiento": plan["apalancamiento_sugerido"],
            "riesgo_usdt": plan["perdida_estimada_usdt"],
        }

        if salida is None:
            fila.update({"motivo": "ABIERTA", "tp1_alcanzado": False, "ts_salida": pd.NaT, "precio_salida": np.nan,
                         "pnl_bruto": np.nan, "comisiones": np.nan, "pnl_neto": np.nan,
                         "r_bruto": np.nan, "r_neto": np.nan, "duracion_min": np.nan})
            ocupadas.append((cand.ts_senal, fin_de_los_tiempos))
            est["abierta_hasta"] = fin_de_los_tiempos
            operaciones.append(fila)
            continue

        motivo, precio_salida, ts_salida, tp1 = salida
        fila.update({"motivo": motivo, "tp1_alcanzado": tp1, "ts_salida": ts_salida, "precio_salida": precio_salida,
                     "duracion_min": (ts_salida - cand.ts_senal) / pd.Timedelta(minutes=1)})
        fila.update(_resultado_economico(cand.direccion, plan, precio_salida, motivo, tp1, opciones))
        operaciones.append(fila)

        # Estado del par tras el cierre: una posición a la vez y cooldown (mismas reglas que cooldown.py).
        ocupadas.append((cand.ts_senal, ts_salida))
        est["abierta_hasta"] = ts_salida
        est["sl_seguidos"] = est["sl_seguidos"] + 1 if motivo == "SL" else 0
        horas = (config.COOLDOWN_HORAS_SL_CONSECUTIVOS
                 if est["sl_seguidos"] >= config.SL_CONSECUTIVOS_PARA_COOLDOWN_LARGO
                 else config.COOLDOWN_HORAS_NORMAL)
        est["cooldown_hasta"] = ts_salida + pd.Timedelta(hours=horas)

    return operaciones, rechazos
