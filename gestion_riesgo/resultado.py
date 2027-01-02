"""
Resultado económico de una operación: cierres parciales en TP1/TP2 y
comisiones. Es la ÚNICA fórmula de PnL del proyecto: la usan los avisos de
cierre, los informes y el backtest, para que todos den las mismas cifras.

Módulo puro: no lee ni escribe archivos.
"""

import config

# Tipos de orden admitidos en la configuración.
TIPOS_ORDEN = ("maker", "taker")


def porcentaje_cierre_tp1() -> float:
    """
    Porcentaje de la posición que se cierra en TP1 (el resto sale en TP2 o en
    breakeven). Lanza ValueError si el reparto de config.py no es coherente.
    """
    tp1 = float(config.PCT_CIERRE_TP1)
    tp2 = float(config.PCT_CIERRE_TP2)
    if tp1 < 0 or tp2 < 0 or abs(tp1 + tp2 - 100) > 1e-9:
        raise ValueError(
            f"PCT_CIERRE_TP1 ({tp1}) + PCT_CIERRE_TP2 ({tp2}) debe sumar 100, sin negativos."
        )
    return tp1


def comisiones_configuradas() -> dict:
    """
    Comisión (%) que se aplica a cada tipo de salida según config.py:
    {"entrada": x, "tp": y, "sl": z}. El SL incluye el cierre en breakeven.
    """
    tarifas = {"maker": config.COMISION_MAKER_PCT, "taker": config.COMISION_TAKER_PCT}
    elegidas = {
        "entrada": config.COMISION_ENTRADA,
        "tp": config.COMISION_TP,
        "sl": config.COMISION_SL,
    }
    for momento, tipo in elegidas.items():
        if tipo not in TIPOS_ORDEN:
            raise ValueError(f"Tipo de orden no válido en {momento}: '{tipo}' (usa maker o taker).")
    return {momento: float(tarifas[tipo]) for momento, tipo in elegidas.items()}


def desglosar_resultado(
    direccion: str,
    entrada: float,
    salida: float,
    tp1: float | None,
    tp1_alcanzado: bool,
    salida_es_tp: bool,
    tamano_usdt: float,
    pct_tp1: float,
    comisiones_pct: dict | None = None,
    cantidad: float | None = None,
) -> dict:
    """
    Desglosa el resultado de una operación cerrada.

    Si se alcanzó TP1, 'pct_tp1' de la posición sale en TP1 y el resto en
    'salida'; si no, sale todo en 'salida'. La comisión se cobra sobre el
    nominal de la entrada y de cada salida.

    Parámetros:
        salida_es_tp:   True si el cierre final fue en TP2 (comisión de TP).
        comisiones_pct: None para calcular sin comisiones.
        cantidad:       unidades del activo; por defecto, tamano_usdt / entrada.

    Devuelve tp1_usdt, resto_usdt, bruto, comisiones y neto, en USDT.
    """
    signo = 1 if direccion == "LONG" else -1
    if cantidad is None:
        cantidad = tamano_usdt / entrada
    fraccion_tp1 = pct_tp1 / 100 if tp1_alcanzado and tp1 is not None else 0.0
    fraccion_resto = 1 - fraccion_tp1

    tp1_usdt = signo * (tp1 - entrada) * cantidad * fraccion_tp1 if fraccion_tp1 else 0.0
    resto_usdt = signo * (salida - entrada) * cantidad * fraccion_resto

    comisiones = 0.0
    if comisiones_pct:
        comisiones = entrada * cantidad * comisiones_pct["entrada"] / 100
        if fraccion_tp1:
            comisiones += tp1 * cantidad * fraccion_tp1 * comisiones_pct["tp"] / 100
        tipo_final = "tp" if salida_es_tp else "sl"
        comisiones += salida * cantidad * fraccion_resto * comisiones_pct[tipo_final] / 100

    bruto = tp1_usdt + resto_usdt
    return {
        "tp1_usdt": tp1_usdt,
        "resto_usdt": resto_usdt,
        "bruto": bruto,
        "comisiones": comisiones,
        "neto": bruto - comisiones,
    }
