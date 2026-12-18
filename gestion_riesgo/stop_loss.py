import pandas as pd

import config
from .niveles_estructura import calcular_niveles_estructura


def calcular_stop_loss(df: pd.DataFrame, direccion: str) -> float | None:
    """
    Calcula el Stop Loss ligeramente más allá del swing contrario de las
    últimas config.SWING_PERIODO velas (excluyendo la vela actual), más un
    pequeño buffer en múltiplos de ATR para no quedar pegado al nivel.

    LONG:  SL = swing_min - (ATR × SL_BUFFER_ATR_MULT)
    SHORT: SL = swing_max + (ATR × SL_BUFFER_ATR_MULT)

    Requiere que df tenga las columnas 'high', 'low' y 'ATR'. Devuelve None
    si no hay suficientes velas para tener un nivel válido (los primeros
    N valores del rolling son NaN) o si la dirección no es LONG/SHORT.
    """
    if df.empty:
        return None

    niveles = calcular_niveles_estructura(df).iloc[-1]
    ultima = df.iloc[-1]

    # Si el ATR no estuviera disponible, el buffer es 0 (SL justo en el nivel).
    atr_actual = float(ultima["ATR"]) if "ATR" in df.columns and pd.notna(ultima["ATR"]) else 0.0
    buffer = atr_actual * config.SL_BUFFER_ATR_MULT

    if direccion == "LONG":
        nivel = niveles["swing_min"]
        return None if pd.isna(nivel) else float(nivel) - buffer

    if direccion == "SHORT":
        nivel = niveles["swing_max"]
        return None if pd.isna(nivel) else float(nivel) + buffer

    return None
