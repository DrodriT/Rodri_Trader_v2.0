"""
Indicador: Elliott Wave Oscillator (EWO) con Momentum Average.

Adaptación del indicador "BullTrading_MTF-EWO_V2.0" de TradingView, con los
mismos ajustes que usa el autor en su gráfico:

    - Source                   : cierre (close)
    - Sma1length               : 9
    - Sma2length               : 39
    - Momentum Average Period  : 144

Oscilador centrado en cero que mide el momentum comparando dos medias
móviles simples del precio:

    EWO              = SMA(precio, 9) - SMA(precio, 39)
    EWO_promedio     = SMA(EWO, 144)      ("Momentum Average")

Lectura:
    - EWO > 0 : la media rápida está por encima de la lenta (momentum alcista).
    - EWO < 0 : la media rápida está por debajo de la lenta (momentum bajista).
    - Cruce de la línea cero: cambio de momentum (el indicador original está
      pensado para alertar esos cruces).
    - EWO_promedio: referencia suavizada del momentum a largo plazo.

IMPORTANTE: el código del script original es de fuente protegida, así que
esta implementación sigue la definición estándar del EWO y asume que el
"Momentum Average" es una media móvil simple del propio EWO. Conviene
contrastar sus valores con los del gráfico de TradingView antes de basar una
estrategia en ellos.

Sobre el multi-timeframe ("Use Different Timeframe?"): esta función no
descarga datos de otro timeframe. Para usar el EWO en un timeframe superior
se llama a la función con el DataFrame de velas de ese timeframe.

Velas mínimas para que EWO_promedio tenga valor: periodo_lento +
periodo_promedio - 1 (con los valores por defecto, 182 velas).

Este módulo es una función pura: solo recibe un DataFrame y devuelve otro.
No conoce el broker, el exchange ni la estrategia que lo use.
"""

import logging

import pandas as pd

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)

# Ajustes del indicador original de BullTrading.
PERIODO_RAPIDO_POR_DEFECTO = 9
PERIODO_LENTO_POR_DEFECTO = 39
PERIODO_PROMEDIO_POR_DEFECTO = 144


def calcular_ewo(
    df: pd.DataFrame,
    periodo_rapido: int = PERIODO_RAPIDO_POR_DEFECTO,
    periodo_lento: int = PERIODO_LENTO_POR_DEFECTO,
    periodo_promedio: int = PERIODO_PROMEDIO_POR_DEFECTO,
    columna: str = "close",
) -> pd.DataFrame:
    """
    Calcula el Elliott Wave Oscillator y su Momentum Average sobre velas.

    Parámetros:
        df:               DataFrame con la columna indicada en 'columna'.
        periodo_rapido:   periodo de la SMA rápida (>= 1).
        periodo_lento:    periodo de la SMA lenta (> periodo_rapido).
        periodo_promedio: periodo de la SMA aplicada al EWO (>= 1).
        columna:          columna de precio de origen (por defecto 'close').

    Devuelve un DataFrame con el mismo índice que 'df' y estas columnas:
        EWO               : valor del oscilador (NaN hasta tener 'periodo_lento' velas).
        EWO_promedio      : Momentum Average, SMA del EWO.
        EWO_cruce_alcista : True solo en la vela donde el EWO cruza de <= 0 a > 0.
        EWO_cruce_bajista : True solo en la vela donde el EWO cruza de >= 0 a < 0.

    Lanza ValueError si los parámetros o las columnas no son válidos.
    """
    # ---------- Validación de entradas ----------
    try:
        if periodo_rapido < 1:
            raise ValueError(
                f"'periodo_rapido' debe ser >= 1 (recibido: {periodo_rapido})."
            )
        if periodo_lento <= periodo_rapido:
            raise ValueError(
                f"'periodo_lento' ({periodo_lento}) debe ser mayor que "
                f"'periodo_rapido' ({periodo_rapido})."
            )
        if periodo_promedio < 1:
            raise ValueError(
                f"'periodo_promedio' debe ser >= 1 (recibido: {periodo_promedio})."
            )
        if columna not in df.columns:
            raise ValueError(f"El DataFrame no contiene la columna '{columna}'.")

        precio = df[columna]

        # ---------- Oscilador ----------
        sma_rapida = precio.rolling(window=periodo_rapido).mean()
        sma_lenta = precio.rolling(window=periodo_lento).mean()
        ewo = sma_rapida - sma_lenta

        # ---------- Momentum Average ----------
        # Media móvil simple del propio oscilador. Hasta que el EWO tiene
        # 'periodo_promedio' valores válidos, el resultado es NaN.
        promedio = ewo.rolling(window=periodo_promedio).mean()

        # ---------- Cruces de la línea cero ----------
        # Mientras el EWO es NaN (primeras velas) las comparaciones dan False,
        # así que no se generan cruces falsos durante el calentamiento.
        anterior = ewo.shift(1)
        cruce_alcista = (ewo > 0) & (anterior <= 0)
        cruce_bajista = (ewo < 0) & (anterior >= 0)

        return pd.DataFrame(
            {
                "EWO": ewo,
                "EWO_promedio": promedio,
                "EWO_cruce_alcista": cruce_alcista,
                "EWO_cruce_bajista": cruce_bajista,
            },
            index=df.index,
        )

    except Exception as e:
        # Se registra y se relanza: el indicador no debe devolver datos
        # falsos en silencio; decide quien lo llama cómo reaccionar.
        logger.error("Error calculando Elliott Wave Oscillator: %s", e)
        raise
