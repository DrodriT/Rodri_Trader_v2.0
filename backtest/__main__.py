"""
Línea de comandos del backtest:  python -m backtest [opciones]

Descarga (o reutiliza de la caché) las velas históricas, simula la estrategia
con las reglas del bot y escribe el informe en consola y en una carpeta de
resultados (resumen.md, operaciones.csv y resumen.json).
"""

import argparse
import itertools
import json
import logging
import os
import sys
from contextlib import contextmanager

import ccxt
import pandas as pd

import config

from .datos import cargar_velas, ms_por_vela, simbolo_base
from .informe import texto_informe, texto_rejilla
from .metricas import a_dataframe, calcular_resumen, dividir_por_fecha
from .motor import Opciones, generar_candidatos, preparar_par, simular_cartera

# Logger del módulo (el formato lo configura main()).
logger = logging.getLogger(__name__)

# Valores que recorre la búsqueda de parámetros (--rejilla).
REJILLA_MARGEN_EMA = (0.0, 0.3, 0.5, 1.0)
REJILLA_COLCHON_SL = (0.3, 0.5, 1.0)
REJILLA_TPS = ((1.0, 1.5), (1.5, 3.0), (1.0, 2.0))


def _leer_argumentos(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m backtest", description="Backtest de la estrategia del bot.")
    p.add_argument("--dias", type=int, default=90, help="Días de histórico (por defecto 90).")
    p.add_argument("--pares", nargs="*", default=None,
                   help="Pares a simular, por su base (BTC ETH...). Por defecto, todos los de config.LISTADO_MONEDAS.")
    p.add_argument("--comision", type=float, default=0.06,
                   help="Comisión en %% del nominal por cada lado (por defecto 0.06, comisión taker de Bitget).")
    p.add_argument("--deslizamiento", type=float, default=0.0,
                   help="Deslizamiento adverso en %% en la entrada y en las salidas por SL/BE (por defecto 0).")
    p.add_argument("--sin-confirmacion-tardia", action="store_true",
                   help="Desactiva la ventana de confirmación de la vela siguiente.")
    p.add_argument("--seguimiento-1m", action="store_true",
                   help="Sigue SL/TP con velas de 1m (más fiel, pero descarga 5 veces más datos).")
    p.add_argument("--split", type=float, default=0.7,
                   help="Fracción del periodo para la muestra de ajuste; el resto es de validación (0 = no separar).")
    p.add_argument("--rejilla", action="store_true", help="Prueba combinaciones de margen EMA, colchón SL y TPs.")
    p.add_argument("--min-operaciones", type=int, default=30, help="Mínimo de operaciones para mostrar una combinación.")
    p.add_argument("--calentamiento", type=int, default=config.CANTIDAD_VELAS_ENTRADA,
                   help="Velas iniciales sin operar, para que la EMA converja.")
    p.add_argument("--cache", default=os.path.join("data", "backtest"), help="Carpeta de la caché de velas.")
    p.add_argument("--sin-descarga", action="store_true", help="Usa solo la caché, sin conectar con el exchange.")
    p.add_argument("--salida", default="resultados_backtest", help="Carpeta de resultados.")
    return p.parse_args(argv)


def _resolver_pares(pedidos: list[str] | None) -> list[str]:
    """Convierte las bases pedidas (BTC) en símbolos del listado de config.py."""
    if not pedidos:
        return list(config.LISTADO_MONEDAS)
    por_base = {simbolo_base(p).upper(): p for p in config.LISTADO_MONEDAS}
    pares = []
    for pedido in pedidos:
        base = simbolo_base(pedido).upper()
        pares.append(por_base.get(base, f"{base}/USDT:USDT"))
    return pares


@contextmanager
def _parametros_temporales(**valores):
    """Cambia valores de config.py durante la simulación y los restaura al terminar."""
    originales = {k: getattr(config, k) for k in valores}
    try:
        for k, v in valores.items():
            setattr(config, k, v)
        yield
    finally:
        for k, v in originales.items():
            setattr(config, k, v)


def _ejecutar(datos_por_par, opciones, dur_vela):
    """Genera las señales de todos los pares y simula la cartera. Devuelve (operaciones, rechazos)."""
    candidatos = []
    for datos in datos_por_par.values():
        candidatos += generar_candidatos(datos, opciones, dur_vela)
    return simular_cartera(datos_por_par, candidatos, opciones)


def _rejilla(datos_por_par, opciones, dur_vela, corte, minimo_ops) -> str:
    """Recorre las combinaciones de parámetros y devuelve el texto con las mejores."""
    combinaciones = list(itertools.product(REJILLA_MARGEN_EMA, REJILLA_COLCHON_SL, REJILLA_TPS))
    logger.info("🔎 Probando %d combinaciones de parámetros...", len(combinaciones))
    filas = []
    for k, (ema, sl, (tp1, tp2)) in enumerate(combinaciones, 1):
        with _parametros_temporales(EMA_TENDENCIA_DISTANCIA_ATR_MULT=ema, SL_BUFFER_ATR_MULT=sl,
                                    RR_TP1=tp1, RR_TP2=tp2):
            operaciones, _ = _ejecutar(datos_por_par, opciones, dur_vela)
        df = a_dataframe(operaciones)
        r = calcular_resumen(df)
        if r["n"] == 0:
            continue
        ajuste, validacion = dividir_por_fecha(df, corte) if corte is not None else (df, df)
        ra, rv = calcular_resumen(ajuste), calcular_resumen(validacion)
        filas.append({"ema": ema, "sl": sl, "tp1": tp1, "tp2": tp2, "n": r["n"],
                      "ganadoras": r["ganadoras_pct"], "esperanza_r": r["esperanza_r_neta"],
                      "esperanza_ajuste": ra.get("esperanza_r_neta", float("nan")),
                      "esperanza_validacion": rv.get("esperanza_r_neta", float("nan")),
                      "pnl": r["pnl_neto"], "caida": r["caida_max_usdt"]})
        if k % 6 == 0:
            logger.info("   %d/%d", k, len(combinaciones))
    return texto_rejilla(filas, minimo_ops)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    args = _leer_argumentos(argv)
    pares = _resolver_pares(args.pares)
    dur_vela = pd.Timedelta(milliseconds=ms_por_vela(config.TIMEFRAME_ENTRADA))
    timeframe_seg = "1m" if args.seguimiento_1m else config.TIMEFRAME_ENTRADA
    dur_seg = pd.Timedelta(milliseconds=ms_por_vela(timeframe_seg))

    exchange = None
    if not args.sin_descarga:
        exchange = getattr(ccxt, config.EXCHANGE_ID)({
            "enableRateLimit": True, "timeout": 30000, "options": {"defaultType": config.MARKET_TYPE}})

    opciones = Opciones(
        comision_pct=args.comision, deslizamiento_pct=args.deslizamiento,
        confirmacion_tardia=not args.sin_confirmacion_tardia, calentamiento=args.calentamiento)

    # ---------- Datos ----------
    datos_por_par = {}
    for par in pares:
        try:
            logger.info("📥 %s: cargando velas de %s...", par, config.TIMEFRAME_ENTRADA)
            df = cargar_velas(exchange, par, config.TIMEFRAME_ENTRADA, args.dias, args.cache, not args.sin_descarga)
            if len(df) < args.calentamiento + 200:
                logger.warning("  ⚠️ %s: solo %d velas (mínimo %d). Se omite.", par, len(df), args.calentamiento + 200)
                continue
            df_seg = None
            if args.seguimiento_1m:
                logger.info("📥 %s: cargando velas de 1m...", par)
                df_seg = cargar_velas(exchange, par, "1m", args.dias, args.cache, not args.sin_descarga)
            datos_por_par[par] = preparar_par(par, df, dur_seg, df_seg)
        except Exception as e:
            logger.error("❌ %s: %s: %s", par, type(e).__name__, e)

    if not datos_por_par:
        logger.error("❌ No hay datos de ningún par: no se puede hacer el backtest.")
        return 1

    desde = min(d.ind["timestamp"].iloc[0] for d in datos_por_par.values())
    hasta = max(d.ind["timestamp"].iloc[-1] for d in datos_por_par.values())
    corte = desde + (hasta - desde) * args.split if 0 < args.split < 1 else None

    # ---------- Simulación ----------
    logger.info("⚙️ Simulando %d pares...", len(datos_por_par))
    operaciones, rechazos = _ejecutar(datos_por_par, opciones, dur_vela)
    df_ops = a_dataframe(operaciones)

    cabecera = {
        "desde": f"{desde:%Y-%m-%d %H:%M}", "hasta": f"{hasta:%Y-%m-%d %H:%M}",
        "dias": (hasta - desde) / pd.Timedelta(days=1), "pares": [simbolo_base(p) for p in datos_por_par],
        "seguimiento": timeframe_seg, "comision": args.comision, "deslizamiento": args.deslizamiento,
        "confirmacion_tardia": opciones.confirmacion_tardia,
    }
    texto = texto_informe(df_ops, rechazos, cabecera, corte)
    if args.rejilla:
        texto += "\n" + _rejilla(datos_por_par, opciones, dur_vela, corte, args.min_operaciones)

    # ---------- Salida ----------
    os.makedirs(args.salida, exist_ok=True)
    with open(os.path.join(args.salida, "resumen.md"), "w", encoding="utf-8") as f:
        f.write(texto)
    if not df_ops.empty:
        df_ops.to_csv(os.path.join(args.salida, "operaciones.csv"), index=False)
    with open(os.path.join(args.salida, "resumen.json"), "w", encoding="utf-8") as f:
        json.dump({"cabecera": cabecera, "resumen": calcular_resumen(df_ops), "descartadas": dict(rechazos)},
                  f, indent=2, ensure_ascii=False, default=str)

    print("\n" + texto)
    logger.info("📁 Resultados guardados en %s/", args.salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
