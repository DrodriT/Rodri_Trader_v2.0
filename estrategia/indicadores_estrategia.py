"""
Cálculo de los indicadores que necesita la estrategia.

Reúne en un solo paso las columnas que luego consultan las condiciones de
entrada y la gestión de riesgo (que necesita 'ATR' y 'high'/'low').
Los parámetros salen de config.py; los indicadores en sí viven en
indicadores/ y no saben nada de la estrategia.
"""

import logging

import pandas as pd

import config
from indicadores import (
    calcular_atr,
    calcular_bollinger_filter,
    calcular_ema,
    calcular_ewo,
)

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)


def calcular_indicadores_estrategia(df: pd.DataFrame) -> pd.DataFrame:
    """
    Devuelve una COPIA del DataFrame de velas con estas columnas añadidas:

        EMA_tendencia                            : EMA de config.EMA_TENDENCIA_PERIODO
        ATR                                      : ATR de config.ATR_PERIODO
        BB_basis, BB_superior, BB_inferior       : bandas del BB Filter
        BB_regimen, BB_senal_long, BB_senal_short: régimen y señales del BB Filter
        EWO, EWO_promedio                        : oscilador y su Momentum Average
        EWO_cruce_alcista, EWO_cruce_bajista     : cruces de la línea cero

    Requiere las columnas 'high', 'low' y 'close'. Trabaja sobre una copia
    para no modificar el DataFrame original del llamador.
    """
    try:
        df = df.copy()

        df["EMA_tendencia"] = calcular_ema(df, periodo=config.EMA_TENDENCIA_PERIODO)
        df["ATR"] = calcular_atr(df, periodo=config.ATR_PERIODO)

        bb = calcular_bollinger_filter(
            df,
            periodo=config.BB_PERIODO,
            desviaciones=config.BB_DESVIACIONES,
        )
        ewo = calcular_ewo(
            df,
            periodo_rapido=config.EWO_PERIODO_RAPIDO,
            periodo_lento=config.EWO_PERIODO_LENTO,
            periodo_promedio=config.EWO_PERIODO_PROMEDIO,
        )

        # Unimos por índice (todos comparten el del DataFrame original).
        return pd.concat([df, bb, ewo], axis=1)

    except Exception as e:
        logger.error("Error calculando los indicadores de la estrategia: %s", e)
        raise
