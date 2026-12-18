"""
Indicador: Bollinger Bands Filter (adaptación del script Pine v4 de TradeChartist).

Es una versión de las Bandas de Bollinger pensada como FILTRO DE RÉGIMEN, no
como indicador de sobrecompra/sobreventa:

    - basis    = SMA(precio, periodo)
    - desv     = desviaciones * desviación típica(precio, periodo)
    - superior = basis + desv
    - inferior = basis - desv

    - Condición LONG : el precio cierra POR ENCIMA de la banda superior.
    - Condición SHORT: el precio cierra POR DEBAJO de la banda inferior.

El régimen es el de la última condición que se haya dado: si la última vez que
el precio rompió una banda fue la superior, el régimen es LONG (y se mantiene
aunque el precio vuelva dentro del canal) hasta que rompa la inferior.
La SEÑAL se genera solo en la vela en la que el régimen CAMBIA.

Valores por defecto: SMA de 50 periodos y 0,8 desviaciones típicas, que son
los ajustes con los que se usa el indicador en el gráfico de TradingView. El
script original venía con 55 y 1, y los clásicos de Bollinger serían 20 y 2.

Este módulo es una función pura: solo recibe un DataFrame y devuelve otro.
No conoce el broker, el exchange ni la estrategia que lo use.
"""

import logging

import numpy as np
import pandas as pd

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)

# Ajustes con los que se usa el indicador en TradingView (el script original
# de TradeChartist traía 55 y 1.0 por defecto).
PERIODO_POR_DEFECTO = 50
DESVIACIONES_POR_DEFECTO = 0.8


def _barras_desde(condicion: pd.Series) -> pd.Series:
    """
    Equivalente a ta.barssince() de Pine: nº de velas transcurridas desde la
    última vez que 'condicion' fue True (0 si lo es en la vela actual).

    Devuelve NaN mientras la condición no se haya cumplido nunca. Este NaN es
    importante: en Pine, cualquier comparación con 'na' da False, y pandas se
    comporta igual con NaN, así que la lógica de régimen resulta idéntica.
    """
    # Posición numérica de cada vela (0, 1, 2, ...).
    posiciones = pd.Series(
        np.arange(len(condicion)), index=condicion.index, dtype="float64"
    )
    # Nos quedamos con la posición solo donde se cumple la condición y
    # arrastramos hacia delante el último valor conocido (ffill).
    ultima_posicion = posiciones.where(condicion).ffill()
    return posiciones - ultima_posicion


def calcular_bollinger_filter(
    df: pd.DataFrame,
    periodo: int = PERIODO_POR_DEFECTO,
    desviaciones: float = DESVIACIONES_POR_DEFECTO,
    columna: str = "close",
) -> pd.DataFrame:
    """
    Calcula el Bollinger Bands Filter sobre un DataFrame de velas.

    Parámetros:
        df:           DataFrame con, al menos, la columna indicada en 'columna'.
        periodo:      longitud de la SMA y de la desviación típica (>= 1).
        desviaciones: multiplicador de la desviación típica (> 0).
        columna:      columna de precio sobre la que se calcula (por defecto 'close').

    Devuelve un DataFrame con el mismo índice que 'df' y estas columnas:
        BB_basis       : SMA del precio (línea central).
        BB_superior    : banda superior.
        BB_inferior    : banda inferior.
        BB_regimen     : "LONG", "SHORT" o "NEUTRAL" (aún sin régimen definido).
        BB_senal_long  : True solo en la vela donde el régimen pasa a LONG.
        BB_senal_short : True solo en la vela donde el régimen pasa a SHORT.

    Nota sobre el comienzo de la serie (igual que en el script original):
    el régimen solo existe cuando el precio ya ha roto AMBAS bandas al menos
    una vez; hasta entonces es "NEUTRAL" y no hay señales.

    Lanza ValueError si los parámetros o las columnas no son válidos.
    """
    # ---------- Validación de entradas ----------
    try:
        if periodo < 1:
            raise ValueError(f"'periodo' debe ser >= 1 (recibido: {periodo}).")
        if desviaciones <= 0:
            raise ValueError(
                f"'desviaciones' debe ser > 0 (recibido: {desviaciones})."
            )
        if columna not in df.columns:
            raise ValueError(
                f"El DataFrame no contiene la columna '{columna}'."
            )

        precio = df[columna]

        # ---------- Bandas ----------
        # IMPORTANTE: stdev() de Pine es la desviación típica POBLACIONAL
        # (divide entre N), mientras que pandas usa por defecto la muestral
        # (N-1). Con ddof=0 el resultado coincide con TradingView.
        basis = precio.rolling(window=periodo).mean()
        desviacion = desviaciones * precio.rolling(window=periodo).std(ddof=0)
        superior = basis + desviacion
        inferior = basis - desviacion

        # ---------- Condiciones de ruptura ----------
        # Mientras las bandas son NaN (primeras velas) la comparación da False.
        rompe_arriba = precio > superior
        rompe_abajo = precio < inferior

        # ---------- Régimen: ¿cuál de las dos rupturas fue la más reciente? ----------
        barras_long = _barras_desde(rompe_arriba)
        barras_short = _barras_desde(rompe_abajo)

        # Menos barras transcurridas = ruptura más reciente. Si alguna de las
        # dos no ha ocurrido nunca (NaN), ambas comparaciones dan False.
        regimen_long = barras_long < barras_short
        regimen_short = barras_short < barras_long

        # ---------- Señal: solo en la vela donde el régimen CAMBIA ----------
        senal_long = regimen_long & ~regimen_long.shift(1, fill_value=False)
        senal_short = regimen_short & ~regimen_short.shift(1, fill_value=False)

        regimen = np.select(
            [regimen_long, regimen_short], ["LONG", "SHORT"], default="NEUTRAL"
        )

        return pd.DataFrame(
            {
                "BB_basis": basis,
                "BB_superior": superior,
                "BB_inferior": inferior,
                "BB_regimen": regimen,
                "BB_senal_long": senal_long,
                "BB_senal_short": senal_short,
            },
            index=df.index,
        )

    except Exception as e:
        # Se registra y se relanza: el indicador no debe devolver datos
        # falsos en silencio; decide quien lo llama cómo reaccionar.
        logger.error("Error calculando Bollinger Bands Filter: %s", e)
        raise
