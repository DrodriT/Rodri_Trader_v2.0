"""
Niveles de estructura del precio (swing high / swing low).

Los usan el Stop Loss (se coloca tras el swing contrario a la operación) y la
validación de los Take Profits (comprobar si llegan antes del próximo swing).
Es una función pura: solo recibe velas y devuelve niveles.
"""

import pandas as pd

import config


def calcular_niveles_estructura(df: pd.DataFrame, periodo: int | None = None) -> pd.DataFrame:
    """
    Calcula el máximo y el mínimo de las últimas `periodo` velas,
    EXCLUYENDO la vela actual (mediante shift(1)), para que el nivel sea
    el de la estructura previa y no incluya a la propia vela de la señal.

    Parámetros:
        df:      velas con las columnas 'high' y 'low'.
        periodo: nº de velas hacia atrás (por defecto config.SWING_PERIODO).

    Devuelve un DataFrame con el mismo índice y dos columnas:
        swing_max : máximo de las últimas `periodo` velas (resistencia)
        swing_min : mínimo de las últimas `periodo` velas (soporte)
    Las primeras `periodo` filas son NaN (no hay histórico suficiente).
    """
    periodo = periodo or config.SWING_PERIODO

    swing_max = df["high"].rolling(window=periodo).max().shift(1)
    swing_min = df["low"].rolling(window=periodo).min().shift(1)

    return pd.DataFrame({"swing_max": swing_max, "swing_min": swing_min}, index=df.index)
