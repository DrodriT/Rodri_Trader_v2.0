"""
Condiciones de confirmación de la entrada.

Cada función evalúa UNA condición sobre velas ya con indicadores calculados y
devuelve un bool de Python (no numpy.bool_, que json.dump no sabe guardar).
Son funciones puras: no descargan datos ni conocen el broker.
"""

import pandas as pd

import config


def cumple_filtro_ema_tendencia(ultima: pd.Series, direccion: str) -> bool:
    """
    Filtro de tendencia: el cierre debe estar CLARAMENTE al lado correcto de
    la EMA de tendencia, con un margen en múltiplos de ATR.

        LONG : cierre > EMA + EMA_TENDENCIA_DISTANCIA_ATR_MULT * ATR
        SHORT: cierre < EMA - EMA_TENDENCIA_DISTANCIA_ATR_MULT * ATR

    Si el precio anda pegado a la EMA se considera rango y no se opera.
    Requiere las columnas 'close', 'EMA_tendencia' y 'ATR' en 'ultima'.
    """
    cierre = ultima["close"]
    ema = ultima["EMA_tendencia"]
    atr = ultima["ATR"]

    # Sin datos suficientes (calentamiento de los indicadores): no se opera.
    if pd.isna(cierre) or pd.isna(ema) or pd.isna(atr):
        return False

    margen = config.EMA_TENDENCIA_DISTANCIA_ATR_MULT * atr

    if direccion == "LONG":
        return bool(cierre > ema + margen)
    if direccion == "SHORT":
        return bool(cierre < ema - margen)
    return False


def cumple_momentum_ewo(ultima: pd.Series, anterior: pd.Series, direccion: str) -> bool:
    """
    Confirmación de momentum con el EWO: signo Y pendiente a favor.

        LONG : EWO > 0 y EWO mayor que en la vela anterior (histograma verde y subiendo)
        SHORT: EWO < 0 y EWO menor que en la vela anterior (histograma rojo y bajando)

    Exigir también la pendiente hace la condición más restrictiva que mirar
    solo el signo. Requiere la columna 'EWO' en ambas velas.
    """
    ewo = ultima["EWO"]
    ewo_anterior = anterior["EWO"]

    if pd.isna(ewo) or pd.isna(ewo_anterior):
        return False

    if direccion == "LONG":
        return bool(ewo > 0 and ewo > ewo_anterior)
    if direccion == "SHORT":
        return bool(ewo < 0 and ewo < ewo_anterior)
    return False
