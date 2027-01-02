"""
Presentación de los resultados del backtest en texto (consola y Markdown).
"""

import pandas as pd

import config

from .metricas import (
    calcular_resumen,
    dividir_por_fecha,
    formatear_numero as fmt,
    solo_cerradas,
    tabla_mensual,
    tabla_por,
)


def _tabla(df: pd.DataFrame) -> str:
    """DataFrame -> texto alineado, con decimales razonables."""
    if df is None or df.empty:
        return "  (sin datos)"
    return df.to_string(float_format=lambda v: f"{v:,.2f}")


def _bloque_resumen(titulo: str, r: dict) -> list[str]:
    """Líneas de un resumen global."""
    if r.get("n", 0) == 0:
        return [f"### {titulo}", "Sin operaciones cerradas.", ""]

    ic_bajo, ic_alto = r["ganadoras_ic95"]
    return [
        f"### {titulo}",
        f"- Operaciones cerradas: **{r['n']}** (TP2: {r['tp2']} · SL: {r['sl']} · BE: {r['be']}"
        f"{' · abiertas al final: ' + str(r['abiertas_al_final']) if r['abiertas_al_final'] else ''})",
        f"- Llegan a TP1: {fmt(r['llegan_tp1_pct'], 1)} %",
        f"- Operaciones ganadoras (neto > 0): {fmt(r['ganadoras_pct'], 1)} % "
        f"(intervalo 95 %: {fmt(ic_bajo, 0)}–{fmt(ic_alto, 0)} %)",
        f"- **PnL neto: {fmt(r['pnl_neto'])} USDT** (bruto {fmt(r['pnl_bruto'])} − comisiones {fmt(r['comisiones'])})",
        f"- Esperanza por operación: **{fmt(r['esperanza_r_neta'], 3)} R** neta ± {fmt(r['esperanza_r_ic95'], 3)} "
        f"(bruta {fmt(r['esperanza_r_bruta'], 3)} R) = {fmt(r['pnl_medio'])} USDT",
        f"- Profit factor: {fmt(r['profit_factor'])}",
        f"- Caída máxima: {fmt(r['caida_max_usdt'])} USDT ({fmt(r['caida_max_pct_capital'], 1)} % del capital de {fmt(config.CAPITAL_TOTAL_USDT, 0)} USDT)",
        f"- Racha máxima de SL seguidos: {r['racha_max_sl']} · duración media: {fmt(r['duracion_media_min'], 0)} min",
        "",
    ]


def texto_informe(df: pd.DataFrame, rechazos, cabecera: dict, corte: pd.Timestamp | None = None) -> str:
    """
    Informe completo en Markdown.

    cabecera: periodo, pares, y parámetros de la simulación para dejarlos a la vista.
    corte: fecha que separa la muestra de ajuste de la de validación (None = sin separar).
    """
    L: list[str] = ["# Backtest de la estrategia (BB Filter + EWO + EMA)", ""]
    L += [f"- Periodo: {cabecera['desde']} → {cabecera['hasta']} UTC ({cabecera['dias']:.0f} días)",
          f"- Pares ({len(cabecera['pares'])}): {', '.join(cabecera['pares'])}",
          f"- Timeframe de entrada: {config.TIMEFRAME_ENTRADA} · seguimiento de SL/TP: {cabecera['seguimiento']}",
          f"- Comisión: {'según config.py' if cabecera['comision'] is None else f"{cabecera['comision']} % por lado"} · deslizamiento: {cabecera['deslizamiento']} % · "
          f"confirmación tardía: {'sí' if cabecera['confirmacion_tardia'] else 'no'}",
          f"- Parámetros: margen EMA {config.EMA_TENDENCIA_DISTANCIA_ATR_MULT} × ATR · colchón SL {config.SL_BUFFER_ATR_MULT} × ATR · "
          f"TP1 {config.RR_TP1} R ({config.PCT_CIERRE_TP1} %) · TP2 {config.RR_TP2} R ({config.PCT_CIERRE_TP2} %) · margen {config.CAPITAL_POR_OPERACION_USDT:g} USDT/operación",
          ""]

    L += _bloque_resumen("Resultado global", calcular_resumen(df))

    if corte is not None and not df.empty:
        ajuste, validacion = dividir_por_fecha(df, corte)
        L += [f"## Ajuste frente a validación (corte: {corte:%Y-%m-%d})",
              "Si los resultados de la muestra de validación (la más reciente) son claramente peores que los de la "
              "primera, el resultado global probablemente no se sostenga.", ""]
        L += _bloque_resumen("Primera parte (ajuste)", calcular_resumen(ajuste))
        L += _bloque_resumen("Parte final (validación)", calcular_resumen(validacion))

    if not solo_cerradas(df).empty:
        L += ["## Por par", "```", _tabla(tabla_por(df, "par")), "```", "",
              "## Por dirección", "```", _tabla(tabla_por(df, "direccion")), "```", "",
              "## Por origen de la señal", "```", _tabla(tabla_por(df, "origen")), "```", "",
              "## Por mes", "```", _tabla(tabla_mensual(df)), "```", ""]

    if rechazos:
        etiquetas = {"posicion_abierta": "par con posición abierta", "cooldown": "par en cooldown",
                     "fin_de_semana": "filtro de fin de semana", "max_posiciones": "máximo de posiciones simultáneas",
                     "sin_plan_de_riesgo": "sin plan de riesgo válido"}
        L += ["## Señales descartadas por los filtros de cartera", "```"]
        L += [f"  {etiquetas.get(k, k):40s} {v:>6d}" for k, v in rechazos.most_common()]
        L += ["```", ""]

    L += ["## Cómo leer estos resultados",
          "- Es una simulación: usa solo velas (sin libro de órdenes), no modela la financiación (funding) y la "
          "confirmación tardía se evalúa al cierre de la vela siguiente.",
          "- Con pocas operaciones, el intervalo de confianza es muy ancho: no saques conclusiones con menos de 100.",
          "- Ajustar los parámetros hasta que el resultado sea bueno sobre el mismo periodo lleva a sobreajuste: "
          "valida siempre en un periodo que no hayas usado para elegirlos.", ""]
    return "\n".join(L)


def texto_rejilla(filas: list[dict], minimo_ops: int, top: int = 10) -> str:
    """Tabla de la búsqueda de parámetros, ordenada por esperanza neta en R."""
    L = ["## Búsqueda de parámetros", ""]
    validas = [f for f in filas if f["n"] >= minimo_ops]
    if not validas:
        return "\n".join(L + [f"Ninguna combinación llega a {minimo_ops} operaciones."])

    validas.sort(key=lambda f: f["esperanza_r"], reverse=True)
    tabla = pd.DataFrame(validas[:top]).rename(columns={
        "ema": "margen_EMA", "sl": "colchon_SL", "tp1": "TP1_R", "tp2": "TP2_R", "n": "ops",
        "ganadoras": "ganadoras_%", "esperanza_r": "E[R]_total", "esperanza_ajuste": "E[R]_ajuste",
        "esperanza_validacion": "E[R]_validacion", "pnl": "pnl_neto", "caida": "caida_max"})
    L += [f"Mejores {len(tabla)} de {len(validas)} combinaciones con al menos {minimo_ops} operaciones "
          "(ordenadas por esperanza neta en R):", "", "```", _tabla(tabla.set_index("margen_EMA")), "```", "",
          "**Atención:** las mejores combinaciones de una búsqueda suelen ser fruto del azar. Fíate de una combinación "
          "solo si su E[R] de validación también es positivo y parecido al de ajuste, y confírmala en datos nuevos "
          "antes de usarla.", ""]
    return "\n".join(L)
