import pandas as pd


def calcular_atr(df: pd.DataFrame, periodo: int = 14) -> pd.Series:
    """Average True Range (ATR): mide la volatilidad media del mercado."""
    high = df["high"]
    low = df["low"]
    close_prev = df["close"].shift(1)

    tr1 = high - low
    tr2 = (high - close_prev).abs()
    tr3 = (low - close_prev).abs()

    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    # Suavizado de Wilder
    atr = tr.ewm(alpha=1 / periodo, min_periods=periodo, adjust=False).mean()
    return atr
