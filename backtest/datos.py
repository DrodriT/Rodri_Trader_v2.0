"""
Descarga y caché de velas históricas para el backtest.

Las velas se piden al exchange por páginas (ccxt) y se guardan en CSV, un
archivo por par y timeframe, para no descargarlas de nuevo en cada ejecución.
Los 'timestamp' son UTC sin zona horaria, igual que en el resto del bot.
"""

import logging
import os
import time

import ccxt
import pandas as pd

# Logger del módulo: el nivel y el formato los configura quien arranca el programa.
logger = logging.getLogger(__name__)

COLUMNAS = ["timestamp", "open", "high", "low", "close", "volume"]
_MS_POR_UNIDAD = {"m": 60_000, "h": 3_600_000, "d": 86_400_000}


def ms_por_vela(timeframe: str) -> int:
    """Duración en milisegundos de una vela ('1m', '5m', '1h'...)."""
    try:
        return int(timeframe[:-1]) * _MS_POR_UNIDAD[timeframe[-1]]
    except (ValueError, KeyError, IndexError):
        raise ValueError(f"Timeframe '{timeframe}' no válido (ejemplos: '1m', '5m', '1h').") from None


def simbolo_base(par: str) -> str:
    """'BTC/USDT:USDT' -> 'BTC'."""
    return par.split("/")[0] if "/" in par else par


def ruta_cache(dir_cache: str, par: str, timeframe: str) -> str:
    """Ruta del CSV de caché de un par y timeframe."""
    return os.path.join(dir_cache, f"{simbolo_base(par)}_{timeframe}.csv")


def _leer_cache(ruta: str) -> pd.DataFrame | None:
    """Lee el CSV de caché; None si no existe o está corrupto."""
    try:
        df = pd.read_csv(ruta, parse_dates=["timestamp"])
        return df[COLUMNAS].sort_values("timestamp").reset_index(drop=True)
    except (FileNotFoundError, KeyError, ValueError, pd.errors.EmptyDataError):
        return None


def _pedir_pagina(exchange, par: str, timeframe: str, desde_ms: int, limite: int, reintentos: int = 4) -> list:
    """
    Pide una página de velas con reintentos y espera creciente ante fallos de
    red o límites de uso del exchange. Los errores no recuperables se propagan.
    """
    for intento in range(reintentos):
        try:
            return exchange.fetch_ohlcv(par, timeframe, since=desde_ms, limit=limite)
        except (ccxt.NetworkError, ccxt.RateLimitExceeded) as e:
            espera = 2 ** intento
            logger.warning("  ⚠️ %s: fallo temporal (%s). Reintento en %ss...", par, type(e).__name__, espera)
            time.sleep(espera)
    raise RuntimeError(f"No se pudo descargar {par} ({timeframe}) tras {reintentos} intentos.")


def descargar_rango(
    exchange,
    par: str,
    timeframe: str,
    desde: pd.Timestamp,
    hasta: pd.Timestamp,
    limite: int = 1000,
) -> pd.DataFrame:
    """
    Descarga las velas cuya apertura está entre 'desde' y 'hasta' (ambas
    incluidas, UTC sin zona), paginando hacia delante.

    Cada página empieza en la vela siguiente a la última recibida. Si el
    exchange no avanza (devuelve lo mismo o nada) se corta para no entrar en
    un bucle infinito.
    """
    paso = ms_por_vela(timeframe)
    desde_ms = int(desde.value // 1_000_000)
    hasta_ms = int(hasta.value // 1_000_000)

    filas: list = []
    siguiente = desde_ms
    while siguiente <= hasta_ms:
        pagina = _pedir_pagina(exchange, par, timeframe, siguiente, limite)
        nuevas = [f for f in pagina if f[0] >= siguiente]
        if not nuevas:
            break

        filas.extend(nuevas)
        ultima = nuevas[-1][0]
        if ultima + paso <= siguiente:  # sin avance: se corta
            break
        siguiente = ultima + paso

    if not filas:
        return pd.DataFrame(columns=COLUMNAS)

    df = pd.DataFrame(filas, columns=COLUMNAS)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    df = df.drop_duplicates("timestamp").sort_values("timestamp")
    return df[df["timestamp"] <= hasta].reset_index(drop=True)


def cargar_velas(
    exchange,
    par: str,
    timeframe: str,
    dias: int,
    dir_cache: str,
    descargar: bool = True,
) -> pd.DataFrame:
    """
    Devuelve las velas CERRADAS de los últimos 'dias' días, usando la caché
    CSV y descargando solo lo que falta.

    Con descargar=False no se toca la red: se usa lo que haya en la caché y
    los 'dias' se cuentan hacia atrás desde su última vela.
    """
    os.makedirs(dir_cache, exist_ok=True)
    ruta = ruta_cache(dir_cache, par, timeframe)
    paso = pd.Timedelta(milliseconds=ms_por_vela(timeframe))
    cache = _leer_cache(ruta)

    if not descargar:
        if cache is None or cache.empty:
            raise FileNotFoundError(f"No hay caché para {par} ({timeframe}) en {ruta}.")
        desde = cache["timestamp"].iloc[-1] - pd.Timedelta(days=dias)
        return cache[cache["timestamp"] >= desde].reset_index(drop=True)

    ahora = pd.Timestamp.now(tz="UTC").tz_localize(None)
    vela_en_formacion = pd.Timestamp((ahora.value // paso.value) * paso.value)
    ultima_cerrada = vela_en_formacion - paso
    desde = ultima_cerrada - pd.Timedelta(days=dias)

    if cache is not None and not cache.empty and cache["timestamp"].iloc[0] <= desde + 3 * paso:
        # La caché cubre el inicio del periodo: solo se pide lo que falta por el final.
        inicio = cache["timestamp"].iloc[-1] + paso
        nuevas = descargar_rango(exchange, par, timeframe, inicio, ultima_cerrada) if inicio <= ultima_cerrada else None
        df = cache if nuevas is None or nuevas.empty else pd.concat([cache, nuevas])
    else:
        df = descargar_rango(exchange, par, timeframe, desde, ultima_cerrada)

    if df.empty:
        raise RuntimeError(f"El exchange no devolvió velas de {par} ({timeframe}).")

    df = df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    df.to_csv(ruta, index=False)

    df = df[df["timestamp"] >= desde].reset_index(drop=True)

    # Avisos de calidad de los datos: periodo cubierto y huecos.
    cubierto = (df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]) / pd.Timedelta(days=1)
    if cubierto < dias * 0.9:
        logger.warning("  ⚠️ %s (%s): solo hay %.0f de los %d días pedidos (límite del exchange).",
                       par, timeframe, cubierto, dias)
    esperadas = int((df["timestamp"].iloc[-1] - df["timestamp"].iloc[0]) / paso) + 1
    if len(df) < esperadas * 0.99:
        logger.warning("  ⚠️ %s (%s): faltan %d velas (%.1f%%) en el periodo.",
                       par, timeframe, esperadas - len(df), (esperadas - len(df)) / esperadas * 100)
    return df
