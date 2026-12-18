import logging

import pandas as pd

from .position_sizing import calcular_posicion
from .stop_loss import calcular_stop_loss
from .take_profit import calcular_take_profits

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)


def calcular_gestion_riesgo(df: pd.DataFrame, precio_entrada: float, direccion: str) -> dict | None:
    """
    Calcula el plan de riesgo completo (SL, TP1/TP2, apalancamiento y
    tamaño de posición) para una señal de entrada ya confirmada.

    Parámetros:
        df:             velas del timeframe de entrada con 'high', 'low' y 'ATR'.
        precio_entrada: precio de referencia de la entrada.
        direccion:      "LONG" o "SHORT".

    Devuelve None si no se puede construir un plan válido: dirección
    desconocida, velas insuficientes para el swing, o un SL que quedaría del
    lado equivocado de la entrada.
    """
    if direccion not in ("LONG", "SHORT"):
        return None

    sl = calcular_stop_loss(df, direccion)
    if sl is None:
        return None

    # Comprobación de coherencia: en LONG el SL debe quedar POR DEBAJO de la
    # entrada y en SHORT POR ENCIMA. Si el precio ya está más allá del swing,
    # el plan no tiene sentido y no se abre la operación.
    sl_incoherente = (direccion == "LONG" and sl >= precio_entrada) or (
        direccion == "SHORT" and sl <= precio_entrada
    )
    if sl_incoherente:
        logger.warning(
            "SL incoherente (%s): entrada %s, SL %s. No se crea el plan de riesgo.",
            direccion, precio_entrada, sl,
        )
        return None

    tps = calcular_take_profits(df, precio_entrada, sl, direccion)
    posicion = calcular_posicion(precio_entrada, sl)

    return {
        "direccion": direccion,
        "precio_entrada": round(float(precio_entrada), 6),
        "stop_loss": round(float(sl), 6),
        **tps,
        **posicion,
    }
