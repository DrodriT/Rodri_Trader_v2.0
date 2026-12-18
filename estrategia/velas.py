"""
Utilidades para trabajar solo con velas CERRADAS.

El exchange devuelve siempre, como última fila, la vela que todavía se está
formando. Evaluar la estrategia sobre ella haría que la señal apareciera y
desapareciera mientras la vela se mueve (repintado). Por eso la estrategia se
evalúa únicamente sobre la última vela ya cerrada.
"""

import logging

import pandas as pd

# Logger del módulo: el nivel y el formato los configura quien arranca el bot.
logger = logging.getLogger(__name__)

# Unidades de timeframe soportadas y su equivalente en pandas.
_UNIDADES = {"m": "minutes", "h": "hours", "d": "days"}


def duracion_timeframe(timeframe: str) -> pd.Timedelta:
    """
    Convierte un timeframe de ccxt ("1m", "5m", "1h", "1d"...) en la duración
    de una vela, como pd.Timedelta.

    Lanza ValueError si el formato no es válido.
    """
    try:
        cantidad = int(timeframe[:-1])
        unidad = _UNIDADES[timeframe[-1]]
        if cantidad < 1:
            raise ValueError
        return pd.Timedelta(**{unidad: cantidad})
    except (ValueError, KeyError, IndexError):
        raise ValueError(
            f"Timeframe '{timeframe}' no válido (ejemplos: '1m', '5m', '1h', '1d')."
        ) from None


def descartar_vela_en_formacion(
    df: pd.DataFrame,
    duracion_vela: pd.Timedelta,
    ahora: pd.Timestamp | None = None,
) -> pd.DataFrame:
    """
    Elimina la última fila del DataFrame si esa vela aún no ha cerrado.

    Una vela está cerrada cuando su hora de apertura + su duración ya ha
    pasado. Si lo está, el DataFrame se devuelve tal cual.

    Parámetros:
        df:            velas con la columna 'timestamp' (UTC, sin zona horaria,
                       que es como las deja descargar_velas()).
        duracion_vela: duración de una vela (ver duracion_timeframe()).
        ahora:         instante de referencia en UTC sin zona; por defecto, el
                       momento actual. Existe para poder probar la función.
    """
    if df.empty:
        return df

    if ahora is None:
        # Hora actual en UTC y SIN zona horaria, igual que 'timestamp'.
        ahora = pd.Timestamp.now(tz="UTC").tz_localize(None)

    cierre_ultima_vela = df["timestamp"].iloc[-1] + duracion_vela

    if cierre_ultima_vela > ahora:
        logger.debug("Se descarta la vela en formación (cierra a las %s).", cierre_ultima_vela)
        return df.iloc[:-1].reset_index(drop=True)

    return df
