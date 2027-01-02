import os

import requests

import config
from gestion_riesgo.resultado import desglosar_resultado
from .grafico import formatear_precio, generar_grafico_operacion
from informes.calculo import (
    calcular_duracion,
    desglosar_operacion,
    formatear_duracion,
    pnl_del_dia,
)

TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/sendMessage"
TELEGRAM_API_URL_FOTO = "https://api.telegram.org/bot{token}/sendPhoto"

EMOJI_POR_DIRECCION = {
    "LONG": "🟢",
    "SHORT": "🔴",
    "NEUTRAL": "⚪",
}

# Emoji y texto compacto según el tipo de evento de una posición ya abierta.
# El texto es deliberadamente corto (estilo "ticker de resultados"): no se
# añade entrada/precio actual porque esos datos ya no aportan nada útil una
# vez la posición está en marcha o cerrada.
EVENTOS_POSICION = {
    "TP1_TOCADO": ("✅", "TP1 alcanzado. 🔒 SL movido a BE."),
    "TP2_TOCADO": ("🏁", "TP2 alcanzado. Trade cerrado."),
    "SL_TOCADO": ("❌", "SL tocado. Trade cerrado."),
    "BE_TOCADO": ("⚖️", "BE tocado. Trade cerrado en breakeven."),
}

# Eventos que cierran la posición: a estos se les añade el resumen rápido.
EVENTOS_CIERRE = ("SL_TOCADO", "BE_TOCADO", "TP2_TOCADO")

# Telegram limita el pie de foto a 1024 caracteres y los mensajes a 4096.
LIMITE_CAPTION = 1000
LIMITE_MENSAJE = 4000


def _obtener_credenciales() -> tuple[str, str] | None:
    """
    Lee el token del bot y el chat_id desde variables de entorno.
    Devuelve None si alguna de las dos falta.
    """
    token = os.environ.get("TELEGRAM_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not token or not chat_id:
        return None
    return token, chat_id


def _enviar_mensaje(mensaje: str, contexto: str) -> None:
    """
    Función interna compartida: envía un mensaje ya formateado a Telegram.
    'contexto' es solo para los logs de error (ej. nombre del par).
    """
    credenciales = _obtener_credenciales()
    if credenciales is None:
        print("  ℹ️ Notificación Telegram omitida (faltan TELEGRAM_TOKEN / TELEGRAM_CHAT_ID).")
        return

    token, chat_id = credenciales
    url = TELEGRAM_API_URL.format(token=token)
    payload = {
        "chat_id": chat_id,
        "text": mensaje,
        "parse_mode": "Markdown",
    }

    try:
        respuesta = requests.post(url, data=payload, timeout=10)
        respuesta.raise_for_status()
        print(f"  📨 Notificación de Telegram enviada ({contexto}).")
    except requests.exceptions.RequestException as e:
        detalle = ""
        if e.response is not None:
            detalle = f" | Detalle: {e.response.text}"
        print(f"  ❌ Error al enviar notificación de Telegram ({contexto}): {e}{detalle}")


def _enviar_foto(ruta_imagen: str, caption: str, contexto: str) -> bool:
    """
    Envía una imagen a Telegram (sendPhoto) con el texto como 'caption'.
    Devuelve True si se envió correctamente, False si falló o si faltan
    credenciales, para que quien la llama pueda hacer fallback a texto plano.
    """
    credenciales = _obtener_credenciales()
    if credenciales is None:
        print("  ℹ️ Notificación Telegram omitida (faltan TELEGRAM_TOKEN / TELEGRAM_CHAT_ID).")
        return False

    token, chat_id = credenciales
    url = TELEGRAM_API_URL_FOTO.format(token=token)

    try:
        with open(ruta_imagen, "rb") as archivo_imagen:
            respuesta = requests.post(
                url,
                data={"chat_id": chat_id, "caption": caption, "parse_mode": "Markdown"},
                files={"photo": archivo_imagen},
                timeout=20,
            )
        respuesta.raise_for_status()
        print(f"  📨🖼️ Gráfico enviado a Telegram ({contexto}).")
        return True
    except (requests.exceptions.RequestException, OSError) as e:
        detalle = ""
        if isinstance(e, requests.exceptions.RequestException) and e.response is not None:
            detalle = f" | Detalle: {e.response.text}"
        print(f"  ❌ Error al enviar gráfico a Telegram ({contexto}): {e}{detalle}")
        return False
    finally:
        # El PNG es temporal (se genera en cada señal): lo borramos una vez
        # enviado (o tras el intento fallido) para no acumular archivos.
        try:
            os.remove(ruta_imagen)
        except OSError:
            pass


def _formatear_par_compacto(par: str) -> str:
    """
    Convierte el símbolo tal y como lo usa ccxt/config (ej. 'BTC/USDT:USDT')
    a la forma compacta que se ve en Telegram (ej. 'BTCUSDT'), quitando la
    barra y el sufijo de liquidación (':USDT').
    """
    return par.replace("/", "").split(":")[0]


def enviar_alerta(
    par: str,
    senal: str,
    precio: float,
    riesgo: dict | None = None,
    df_velas=None,
) -> None:
    """
    Envía una alerta de Telegram cuando la estrategia detecta una NUEVA
    señal de entrada (LONG/SHORT).

    Si hay velas y plan de riesgo, envía la imagen de la operación con este
    texto como pie de foto. Si no las hay, o falla la imagen, envía solo el
    texto.
    """
    emoji = EMOJI_POR_DIRECCION.get(senal, "⚪")
    par_compacto = _formatear_par_compacto(par)

    lineas = [f"{emoji} *{par_compacto} · {senal}*"]

    if riesgo:
        aviso_limite = " ⚠️" if riesgo.get("apalancamiento_limitado") else ""
        lineas += [
            f"Entrada {formatear_precio(riesgo['precio_entrada'])}",
            f"SL {formatear_precio(riesgo['stop_loss'])}",
            f"TP1 {formatear_precio(riesgo['tp1'])}",
            f"TP2 {formatear_precio(riesgo['tp2'])}",
            f"Apalancamiento {riesgo['apalancamiento_sugerido']:.1f}×{aviso_limite}",
            f"Margen {riesgo['capital_entrada_usdt']:.2f} USDT",
            f"Riesgo al SL ≈ {riesgo['perdida_estimada_usdt']:.2f} USDT",
        ]
    else:
        lineas.append(f"Entrada {formatear_precio(precio)}")

    mensaje = "\n".join(lineas)

    if df_velas is not None and riesgo:
        ruta_grafico = generar_grafico_operacion(df_velas, par, senal, riesgo)
        if ruta_grafico and _enviar_foto(ruta_grafico, mensaje, contexto=f"entrada {par}"):
            return

    _enviar_mensaje(mensaje, contexto=f"entrada {par}")


def _resumen_cierre(posicion: dict) -> str:
    """
    Resumen rápido de una operación recién cerrada: resultado en USDT y en %
    del margen, duración y PnL acumulado del día. Si algo falla al calcularlo
    devuelve cadena vacía: nunca debe impedir que salga el aviso de cierre.
    """
    try:
        d = desglosar_operacion(posicion)
        neto = d["neto"] if abs(d["neto"]) >= 0.005 else 0.0  # evita "-0.00"
        pct_margen = neto / config.CAPITAL_POR_OPERACION_USDT * 100

        lineas = []
        pct_tp1 = posicion.get("pct_cierre_tp1")
        if pct_tp1 is not None and posicion.get("tp1_alcanzado"):
            lineas += [
                f"TP1 ({pct_tp1:g}%): {d['tp1_usdt']:+.2f} USDT",
                f"Resto ({100 - pct_tp1:g}%): {d['resto_usdt'] + 0.0:+.2f} USDT",
            ]
        if posicion.get("comisiones_pct"):
            lineas.append(f"Comisiones: -{d['comisiones']:.2f} USDT")
        lineas.append(
            f"💰 Resultado neto: {neto:+.2f} USDT ({d['r']:+.2f}R, {pct_margen:+.1f}% del margen)"
        )

        duracion = calcular_duracion(posicion)
        if duracion is not None:
            lineas.append(f"⏱ Duración: {formatear_duracion(duracion)}")

        pnl_hoy, cerradas_hoy = pnl_del_dia()
        if abs(pnl_hoy) < 0.005:
            pnl_hoy = 0.0
        lineas.append(f"📅 Hoy: {cerradas_hoy} cerradas | {pnl_hoy:+.2f} USDT")
        return "\n".join(lineas)
    except Exception as e:
        print(f"  ⚠️ No se pudo calcular el resumen de cierre: {type(e).__name__} - {e}")
        return ""


def enviar_actualizacion_posicion(
    par: str,
    evento: str,
    posicion: dict,
) -> None:
    """
    Envía una notificación de Telegram sobre una posición YA ABIERTA:
    TP1/TP2 alcanzado, SL tocado, o cierre en breakeven.

    Formato compacto (estilo panel de señales). Si el evento CIERRA la
    posición (SL, BE o TP2) se añade debajo un resumen rápido: resultado,
    duración y PnL del día.

    'evento' debe ser una de las claves de EVENTOS_POSICION (ver arriba).
    """
    emoji, texto = EVENTOS_POSICION.get(evento, ("ℹ️", evento))
    par_compacto = _formatear_par_compacto(par)

    mensaje = f"{emoji} *{par_compacto}* – {texto}"

    # En TP1 se informa de lo cobrado con el cierre parcial (bruto).
    pct_tp1 = posicion.get("pct_cierre_tp1")
    if evento == "TP1_TOCADO" and pct_tp1:
        entrada = posicion["precio_entrada"]
        distancia = abs(entrada - posicion["stop_loss_original"]) / entrada * 100
        tamano = config.CAPITAL_POR_OPERACION_USDT * min(
            config.PCT_PERDIDA_MAXIMA_SL / distancia, config.APALANCAMIENTO_MAXIMO
        )
        parcial = desglosar_resultado(
            posicion["direccion"], entrada, entrada, posicion["tp1"], True,
            False, tamano, pct_tp1,
        )["tp1_usdt"]
        mensaje += f"\n💵 Cierra el {pct_tp1:g}%: {parcial:+.2f} USDT (sin comisiones)"

    if evento in EVENTOS_CIERRE:
        resumen = _resumen_cierre(posicion)
        if resumen:
            mensaje += "\n" + resumen

    _enviar_mensaje(mensaje, contexto=f"{evento} {par}")


def _dividir_mensaje(texto: str, limite: int = LIMITE_MENSAJE) -> list[str]:
    """
    Parte un texto largo en trozos de como máximo 'limite' caracteres,
    cortando siempre entre líneas para no romper el formato Markdown.
    """
    trozos, actual = [], ""
    for linea in texto.split("\n"):
        if actual and len(actual) + len(linea) + 1 > limite:
            trozos.append(actual)
            actual = linea
        else:
            actual = f"{actual}\n{linea}" if actual else linea
    if actual:
        trozos.append(actual)
    return trozos


def enviar_informe(
    mensaje: str,
    ruta_grafico: str | None = None,
    caption: str = "",
    contexto: str = "informe",
) -> None:
    """
    Envía un informe periódico (diario o semanal). Si hay gráfico se manda
    primero como foto con un pie corto, y después el texto completo, dividido
    en varios mensajes si superara el límite de Telegram.
    """
    if ruta_grafico:
        _enviar_foto(ruta_grafico, caption[:LIMITE_CAPTION], contexto=contexto)

    for trozo in _dividir_mensaje(mensaje):
        _enviar_mensaje(trozo, contexto=contexto)