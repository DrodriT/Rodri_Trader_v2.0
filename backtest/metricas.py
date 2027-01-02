"""
Estadísticas del backtest a partir de la lista de operaciones.

Todas las cifras de resultado son NETAS de comisiones y deslizamiento salvo
las marcadas como 'brutas'. Una operación es 'ganadora' si su PnL neto es
positivo: con cierre parcial, una que llega a TP1 y sale en breakeven gana.
"""

import math

import numpy as np
import pandas as pd

import config


def a_dataframe(operaciones: list[dict]) -> pd.DataFrame:
    """Lista de operaciones -> DataFrame ordenado por la entrada."""
    if not operaciones:
        return pd.DataFrame()
    return pd.DataFrame(operaciones).sort_values("ts_entrada").reset_index(drop=True)


def solo_cerradas(df: pd.DataFrame) -> pd.DataFrame:
    """Operaciones ya resueltas (se excluyen las que siguen abiertas al acabar los datos)."""
    if df.empty:
        return df
    return df[df["motivo"] != "ABIERTA"].copy()


def intervalo_wilson(exitos: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de confianza (95 %) de una proporción: avisa de cuánto se puede fiar uno del % de acierto."""
    if n == 0:
        return (math.nan, math.nan)
    p = exitos / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    margen = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (centro - margen, centro + margen)


def _racha_maxima(condicion: pd.Series) -> int:
    """Longitud de la racha más larga de valores True seguidos."""
    mejor = actual = 0
    for valor in condicion:
        actual = actual + 1 if valor else 0
        mejor = max(mejor, actual)
    return mejor


def calcular_resumen(df: pd.DataFrame) -> dict:
    """Resumen global de las operaciones CERRADAS del DataFrame (vacío si no hay ninguna)."""
    c = solo_cerradas(df)
    n = len(c)
    if n == 0:
        return {"n": 0}

    ganadoras = int((c["pnl_neto"] > 0).sum())
    perdidas_usdt = -c.loc[c["pnl_neto"] < 0, "pnl_neto"].sum()
    ganancias_usdt = c.loc[c["pnl_neto"] > 0, "pnl_neto"].sum()

    # Curva de capital por orden de cierre y máxima caída desde un máximo.
    curva = c.sort_values("ts_salida")["pnl_neto"].cumsum()
    caida = (curva.cummax().clip(lower=0) - curva)
    r = c["r_neto"]
    ic_bajo, ic_alto = intervalo_wilson(ganadoras, n)

    return {
        "n": n,
        "abiertas_al_final": int((df["motivo"] == "ABIERTA").sum()),
        "tp2": int((c["motivo"] == "TP2").sum()),
        "sl": int((c["motivo"] == "SL").sum()),
        "be": int((c["motivo"] == "BE").sum()),
        "llegan_tp1_pct": float(c["tp1_alcanzado"].mean() * 100),
        "ganadoras_pct": ganadoras / n * 100,
        "ganadoras_ic95": (ic_bajo * 100, ic_alto * 100),
        "pnl_bruto": float(c["pnl_bruto"].sum()),
        "comisiones": float(c["comisiones"].sum()),
        "pnl_neto": float(c["pnl_neto"].sum()),
        "pnl_medio": float(c["pnl_neto"].mean()),
        "esperanza_r_bruta": float(c["r_bruto"].mean()),
        "esperanza_r_neta": float(r.mean()),
        "esperanza_r_ic95": float(1.96 * r.std(ddof=1) / math.sqrt(n)) if n > 1 else math.nan,
        "profit_factor": float(ganancias_usdt / perdidas_usdt) if perdidas_usdt > 0 else math.inf,
        "caida_max_usdt": float(caida.max()),
        "caida_max_pct_capital": float(caida.max() / config.CAPITAL_TOTAL_USDT * 100),
        "racha_max_sl": _racha_maxima(c.sort_values("ts_salida")["motivo"] == "SL"),
        "duracion_media_min": float(c["duracion_min"].mean()),
    }


def tabla_por(df: pd.DataFrame, columna: str) -> pd.DataFrame:
    """Operaciones, % ganadoras, esperanza en R y PnL neto agrupados por una columna (par, dirección...)."""
    c = solo_cerradas(df)
    if c.empty:
        return pd.DataFrame()
    g = c.groupby(columna)
    return pd.DataFrame({
        "ops": g.size(),
        "ganadoras_%": g["pnl_neto"].apply(lambda s: (s > 0).mean() * 100),
        "esperanza_R": g["r_neto"].mean(),
        "pnl_neto": g["pnl_neto"].sum(),
        "comisiones": g["comisiones"].sum(),
    }).sort_values("pnl_neto", ascending=False)


def tabla_mensual(df: pd.DataFrame) -> pd.DataFrame:
    """PnL neto y nº de operaciones por mes de cierre."""
    c = solo_cerradas(df)
    if c.empty:
        return pd.DataFrame()
    mes = c["ts_salida"].dt.to_period("M").astype(str)
    g = c.groupby(mes)
    return pd.DataFrame({"ops": g.size(), "pnl_neto": g["pnl_neto"].sum(), "esperanza_R": g["r_neto"].mean()})


def dividir_por_fecha(df: pd.DataFrame, corte: pd.Timestamp) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Separa las operaciones entradas antes y después de 'corte' (muestra de ajuste / de validación)."""
    if df.empty:
        return df, df
    return df[df["ts_entrada"] < corte], df[df["ts_entrada"] >= corte]


def formatear_numero(valor, decimales: int = 2) -> str:
    """Número legible; '-' si no existe."""
    if valor is None or (isinstance(valor, float) and (np.isnan(valor))):
        return "-"
    if isinstance(valor, float) and np.isinf(valor):
        return "∞"
    return f"{valor:,.{decimales}f}"
