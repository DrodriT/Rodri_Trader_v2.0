import matplotlib
matplotlib.use("Agg")  # backend sin interfaz gráfica, necesario en GitHub Actions/Docker

import os
import tempfile

import matplotlib.pyplot as plt
import pandas as pd

import config

# Colores del informe semanal.
COLOR_ENTRADA = "#2962FF"
COLOR_SL = "#E53935"
COLOR_TP = "#2E7D32"

# Colores de la alerta de entrada (tema oscuro).
FONDO = "#0b0e11"
VERDE = "#1fd1a5"
ROJO = "#f6506a"
AZUL = "#6fb1ff"
GRIS = "#8a919e"
FONDO_LONG = "#0f2f29"
FONDO_SHORT = "#3a1620"

# Nº de velas del timeframe de entrada que se dibujan en el gráfico de cada señal.
VELAS_EN_GRAFICO = 120


def _formatear_par_compacto(par: str) -> str:
    """Convierte 'BTC/USDT:USDT' -> 'BTCUSDT' (misma lógica que telegram_bot.py)."""
    return par.replace("/", "").split(":")[0]


def formatear_precio(valor: float) -> str:
    """
    Formatea un precio con más decimales cuanto menor es, para que SL y TP no
    se vean iguales en monedas baratas. Lo usan el gráfico y el mensaje.
    """
    magnitud = abs(valor)
    if magnitud >= 1000:
        decimales = 2
    elif magnitud >= 100:
        decimales = 3
    elif magnitud >= 1:
        decimales = 4
    elif magnitud >= 0.01:
        decimales = 5
    else:
        decimales = 7
    return f"{valor:.{decimales}f}"


def _separar_etiquetas(valores: list[float], separacion: float) -> list[float]:
    """
    Devuelve la altura de cada etiqueta de nivel, desplazando las que quedarían
    solapadas. Las líneas siguen en su precio real: solo se mueve el rótulo.
    """
    orden = sorted(range(len(valores)), key=lambda i: valores[i])
    alturas = list(valores)
    for anterior, actual in zip(orden, orden[1:]):
        alturas[actual] = max(alturas[actual], alturas[anterior] + separacion)
    return alturas


def generar_grafico_operacion(
    df_velas: pd.DataFrame,
    par: str,
    direccion: str,
    riesgo: dict,
    n_velas: int = VELAS_EN_GRAFICO,
    timeframe: str = config.TIMEFRAME_ENTRADA,
) -> str | None:
    """
    Genera la imagen de la alerta de entrada: cabecera con par y dirección,
    velas con las zonas de riesgo y beneficio, niveles de Entrada, SL, TP1 y
    TP2, y volumen debajo. La guarda como PNG temporal.

    Requiere que `df_velas` tenga las columnas 'timestamp' (UTC), 'open',
    'high', 'low' y 'close'. Si falta 'volume', se omite solo el volumen.

    Devuelve la ruta del PNG, o None si no hay datos o algo falla: nunca lanza
    una excepción, para que telegram_bot.py pueda enviar la alerta en texto.
    """
    if df_velas is None or df_velas.empty or riesgo is None:
        return None

    try:
        df = df_velas.tail(n_velas).reset_index(drop=True)
        total = len(df)

        entrada = riesgo["precio_entrada"]
        stop = riesgo["stop_loss"]
        tp1 = riesgo["tp1"]
        tp2 = riesgo["tp2"]
        niveles = [
            ("SL ", stop, ROJO),
            ("ENT", entrada, AZUL),
            ("TP1", tp1, VERDE),
            ("TP2", tp2, VERDE),
        ]

        fig = plt.figure(figsize=(6, 5.2), dpi=160, facecolor=FONDO)
        eje = fig.add_axes([0.03, 0.24, 0.74, 0.62])
        eje_volumen = fig.add_axes([0.03, 0.07, 0.74, 0.14], sharex=eje)
        for e in (eje, eje_volumen):
            e.set_facecolor(FONDO)
            e.set_yticks([])
            e.tick_params(colors=GRIS, labelsize=7, length=0)
            for borde in e.spines.values():
                borde.set_visible(False)

        # ---------- Velas ----------
        minimo = min(df["low"].min(), *[n[1] for n in niveles])
        maximo = max(df["high"].max(), *[n[1] for n in niveles])
        rango = (maximo - minimo) or abs(entrada) * 0.01
        cuerpo_minimo = rango * 0.002  # para que las velas doji se vean

        colores = [VERDE if cierre >= apertura else ROJO
                   for apertura, cierre in zip(df["open"], df["close"])]
        x = range(total)
        eje.vlines(x, df["low"], df["high"], colors=colores, linewidth=0.7)
        eje.bar(
            x,
            (df["close"] - df["open"]).abs().clip(lower=cuerpo_minimo),
            bottom=df[["open", "close"]].min(axis=1),
            color=colores,
            width=0.7,
        )

        if "volume" in df.columns:
            eje_volumen.bar(x, df["volume"], color=colores, alpha=0.55, width=0.7)
            fig.text(0.96, 0.17, "VOLUMEN", color=GRIS, ha="right", fontsize=7)

        # ---------- Zonas de riesgo y beneficio, a la derecha de las velas ----------
        inicio_zona = total + 1
        ancho_zona = total * 0.15
        for desde, hasta, color in ((entrada, stop, ROJO), (entrada, tp2, VERDE)):
            eje.add_patch(plt.Rectangle(
                (inicio_zona, min(desde, hasta)), ancho_zona, abs(hasta - desde),
                color=color, alpha=0.16,
            ))

        # ---------- Niveles y etiquetas ----------
        eje.set_xlim(-1, inicio_zona + ancho_zona)
        eje.set_ylim(minimo - rango * 0.05, maximo + rango * 0.05)
        alturas = _separar_etiquetas([n[1] for n in niveles], rango * 0.068)
        for (etiqueta, valor, color), altura in zip(niveles, alturas):
            eje.axhline(valor, color=color, linewidth=0.7, linestyle="--", alpha=0.7)
            eje.text(
                inicio_zona + ancho_zona + 1, altura,
                f"{etiqueta}  {formatear_precio(valor)}",
                va="center", fontsize=7.5, family="monospace", weight="bold",
                color=FONDO, clip_on=False,
                bbox=dict(facecolor=color, edgecolor=color, boxstyle="round,pad=0.4"),
            )

        # ---------- Eje de horas (UTC) ----------
        eje.tick_params(labelbottom=False)
        marcas = list(range(total // 10, total, max(1, total // 5)))
        eje_volumen.set_xticks(marcas, [f"{df['timestamp'].iloc[i]:%H:%M}" for i in marcas])

        # ---------- Cabecera ----------
        par_compacto = _formatear_par_compacto(par)
        mercado = "Spot" if str(config.MARKET_TYPE).lower() == "spot" else "Futures"
        color_direccion = VERDE if direccion == "LONG" else ROJO
        fondo_direccion = FONDO_LONG if direccion == "LONG" else FONDO_SHORT
        ahora = pd.Timestamp.now(tz="UTC")

        fig.text(0.04, 0.945, par_compacto, color="white", fontsize=15, weight="bold")
        fig.text(
            0.04, 0.9,
            f"{config.EXCHANGE_ID.capitalize()} {mercado}  /  {timeframe.replace('m', ' min')}",
            color=GRIS, fontsize=8,
        )
        fig.text(
            0.94, 0.95, direccion, color=color_direccion, ha="right",
            fontsize=10, weight="bold",
            bbox=dict(facecolor=fondo_direccion, edgecolor=fondo_direccion,
                      boxstyle="round,pad=0.6"),
        )
        fig.text(0.96, 0.9, f"{ahora:%d/%m/%Y  %H:%M} UTC", color=GRIS, ha="right", fontsize=7)

        ruta_temp = os.path.join(tempfile.gettempdir(), f"grafico_{par_compacto}.png")
        fig.savefig(ruta_temp, facecolor=FONDO)
        plt.close(fig)  # liberamos memoria: puede haber varias señales por ciclo

        return ruta_temp

    except Exception as e:
        print(f"  ❌ Error generando el gráfico de {par}: {type(e).__name__} - {e}")
        plt.close("all")  # por si la figura quedó a medio crear
        return None


def generar_grafico_semanal(
    capitales: list[float],
    indice_inicio_semana: int,
    etiquetas_dias: list[str],
    pnl_dias: list[float],
    capital_inicial: float,
) -> str | None:
    """
    Genera la imagen del informe semanal con dos paneles:
      - Arriba: curva de capital operación a operación desde el inicio del
        test, con una línea vertical donde empieza la semana.
      - Abajo: PnL de cada día de la semana (verde si gana, rojo si pierde).

    Devuelve la ruta del PNG temporal, o None si algo falla (nunca lanza
    excepción: el informe de texto se envía igualmente).
    """
    try:
        fig, (eje_capital, eje_dias) = plt.subplots(
            2, 1, figsize=(9, 7), gridspec_kw={"height_ratios": [3, 2]}
        )

        x = list(range(len(capitales)))
        eje_capital.plot(x, capitales, color=COLOR_ENTRADA, linewidth=1.6)
        eje_capital.axhline(capital_inicial, color="#9E9E9E", linestyle="--", linewidth=1)
        eje_capital.fill_between(
            x, capital_inicial, capitales,
            where=[c >= capital_inicial for c in capitales],
            color=COLOR_TP, alpha=0.15, interpolate=True,
        )
        eje_capital.fill_between(
            x, capital_inicial, capitales,
            where=[c < capital_inicial for c in capitales],
            color=COLOR_SL, alpha=0.15, interpolate=True,
        )
        if 0 < indice_inicio_semana < len(capitales):
            eje_capital.axvline(indice_inicio_semana, color="#FB8C00", linestyle=":", linewidth=1.3)
            eje_capital.annotate(
                "inicio de semana", xy=(indice_inicio_semana, capitales[indice_inicio_semana]),
                xytext=(5, 10), textcoords="offset points", color="#FB8C00", fontsize=8,
            )
        eje_capital.set_title("Evolución del capital (USDT)")
        eje_capital.set_xlabel("Operaciones cerradas")
        eje_capital.grid(alpha=0.3)

        colores = [COLOR_TP if v >= 0 else COLOR_SL for v in pnl_dias]
        eje_dias.bar(etiquetas_dias, pnl_dias, color=colores)
        eje_dias.axhline(0, color="#9E9E9E", linewidth=1)
        eje_dias.set_title("PnL por día (USDT)")
        eje_dias.grid(axis="y", alpha=0.3)

        fig.tight_layout()
        ruta_temp = os.path.join(tempfile.gettempdir(), "grafico_semanal.png")
        fig.savefig(ruta_temp, dpi=130, bbox_inches="tight")
        plt.close(fig)
        return ruta_temp

    except Exception as e:
        print(f"  ❌ Error generando el gráfico semanal: {type(e).__name__} - {e}")
        plt.close("all")
        return None