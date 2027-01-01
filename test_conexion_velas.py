"""
Punto de entrada del bot: analiza cada par del listado, gestiona las
posiciones abiertas y envía las alertas de las nuevas señales.

Estrategia: scalping en 5m con BB Filter (disparador) + EWO (momentum) +
EMA de tendencia (filtro). La lógica vive en estrategia/; aquí solo se
orquesta: descarga de velas, estrategia, gestión de riesgo, seguimiento de
posiciones y notificaciones. Cada ejecución (la lanza un cron cada minuto)
es independiente y el estado se persiste en data/.
"""

import json
import logging
import os
import sys

import ccxt
import pandas as pd

# Importamos las variables directamente desde config.py
import config

# Estrategia: cada vela cerrada se evalúa una sola vez
from estrategia import (
    calcular_indicadores_estrategia,
    descartar_vela_en_formacion,
    duracion_timeframe,
    generar_senal,
    nueva_senal_pendiente,
    revisar_senal_pendiente,
)

# Gestión de riesgo (SL/TP/apalancamiento + posiciones abiertas)
from gestion_riesgo import (
    abrir_posicion,
    calcular_gestion_riesgo,
    cargar_posicion,
    cerrar_posicion,
    comprobar_limites_entrada,
    en_cooldown,
    evaluar_posicion,
    guardar_posicion,
)

# Notificaciones (Telegram)
from notificaciones import enviar_actualizacion_posicion, enviar_alerta

# Logger del módulo (el formato lo configura el bloque final de este archivo)
logger = logging.getLogger(__name__)

# Carpeta donde se guardará un JSON por cada par analizado
OUTPUT_DIR = os.path.join("data", "indicadores")


def obtener_tipo_mercado() -> str:
    """
    Traduce config.MARKET_TYPE al tipo de mercado que usa el bot:
    "spot" o "swap" (futuros perpetuos).

    Se admiten también "future", "futures" y "futuros" como alias de "swap".
    Un valor desconocido lanza un error: es preferible no arrancar a operar
    sin querer con los precios de otro mercado.
    """
    valor = str(config.MARKET_TYPE).strip().lower()
    if valor == "spot":
        return "spot"
    if valor in ("swap", "future", "futures", "futuros"):
        return "swap"
    raise ValueError(f"❌ MARKET_TYPE '{config.MARKET_TYPE}' no válido. Usa 'spot' o 'swap'.")


def obtener_simbolo_mercado(par: str) -> str:
    """
    Convierte un par del listado al símbolo unificado de ccxt del mercado
    configurado. Así no hay ambigüedad: "BTCUSDT" existe a la vez en spot y
    en futuros.

        spot: "BTCUSDT" -> "BTC/USDT"
        swap: "BTCUSDT" -> "BTC/USDT:USDT"

    Si el par ya viene con "/", se respeta tal cual.
    """
    if "/" in par:
        return par

    texto = par.upper()
    for cotizada in ("USDT", "USDC"):
        if texto.endswith(cotizada):
            simbolo = f"{texto.removesuffix(cotizada)}/{cotizada}"
            if obtener_tipo_mercado() == "swap":
                simbolo += f":{cotizada}"
            return simbolo

    return par


def inicializar_exchange():
    """
    Crea la instancia del exchange.
    - SIEMPRE se conecta a la red principal (mainnet).
    - Carga spot o futuros perpetuos según config.MARKET_TYPE.
    - Solo usa API keys si están definidas y no vacías.
    """
    try:
        exchange_class = getattr(ccxt, config.EXCHANGE_ID)
    except AttributeError:
        raise ValueError(
            f"❌ Exchange '{config.EXCHANGE_ID}' no soportado por CCXT. "
            "Revisa la lista en https://docs.ccxt.com/#/README?id=exchanges"
        )

    tipo_mercado = obtener_tipo_mercado()

    # Solo se cargan los mercados del tipo elegido. Binance llama "linear" a
    # sus contratos con margen en USDT/USDC.
    tipo_carga = tipo_mercado
    if config.EXCHANGE_ID.lower() == "binance" and tipo_mercado == "swap":
        tipo_carga = "linear"

    exchange_config = {
        "enableRateLimit": True,
        "timeout": 30000,
        "options": {
            "defaultType": tipo_mercado,
            "fetchMarkets": {"types": [tipo_carga]},
        },
    }

    if config.API_KEY and config.API_KEY.strip():
        exchange_config["apiKey"] = config.API_KEY
        exchange_config["secret"] = config.API_SECRET
        logger.info("🔑 Usando API keys (privadas) para el exchange.")
    else:
        logger.info("🌐 Sin API keys - solo acceso a datos públicos.")

    exchange = exchange_class(exchange_config)

    # Binance ofrece un dominio oficial separado para datos públicos de mercado.
    # Se cambia únicamente la URL pública; la API privada (si se configurase)
    # permanece en el dominio habitual. Para este bot, que solo descarga velas,
    # no se necesitan credenciales ni endpoints privados.
    if config.EXCHANGE_ID.lower() == "binance" and tipo_mercado == "spot":
        exchange.urls["api"]["public"] = "https://data-api.binance.vision/api/v3"
        logger.info("🌐 API pública de Binance Spot: data-api.binance.vision")

    logger.info(f"🔗 Conectado a {config.EXCHANGE_ID.upper()} (Mainnet) - Tipo: {tipo_mercado}")

    return exchange


def descargar_velas(exchange, simbolo: str, timeframe: str, cantidad: int):
    """
    Descarga las últimas velas OHLCV de un timeframe concreto y devuelve
    un DataFrame limpio (timestamp en UTC sin zona horaria). Devuelve None
    si la descarga falla, tras registrar el motivo.
    """
    logger.info(f"📥 Descargando {cantidad} velas de {simbolo} ({timeframe})...")
    try:
        ohlcv = exchange.fetch_ohlcv(
            symbol=obtener_simbolo_mercado(simbolo),
            timeframe=timeframe,
            limit=cantidad,
        )

    except ccxt.BadSymbol as e:
        logger.error(f"❌ Símbolo '{simbolo}' no válido para {config.EXCHANGE_ID}.")
        logger.error(f"   Detalle: {e}")
        try:
            exchange.load_markets()
            valid_symbols = list(exchange.markets.keys())[:10]
            logger.error(f"   Ejemplos de símbolos válidos: {valid_symbols}")
        except Exception:
            pass
        return None
    except ccxt.NetworkError as e:
        logger.error(f"❌ Error de red al consultar {simbolo} ({timeframe}): {e}")
        return None
    except ccxt.ExchangeError as e:
        logger.error(f"❌ Error del exchange al consultar {simbolo} ({timeframe}): {e}")
        return None
    except Exception as e:
        logger.error(f"❌ Error inesperado consultando {simbolo} ({timeframe}): {type(e).__name__} - {e}")
        return None

    columnas = ["timestamp", "open", "high", "low", "close", "volume"]
    df = pd.DataFrame(ohlcv, columns=columnas)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms")
    return df


def obtener_simbolo_base(par: str) -> str:
    """
    Extrae el nombre 'base' de la moneda a partir del símbolo del par,
    sin importar el formato exacto que use el exchange.

    Ejemplos:
        "BTC/USDT:USDT" -> "BTC"
        "BTC/USDT"      -> "BTC"
        "BTCUSDT"       -> "BTC"   (si termina en USDT y no tiene separadores)
    """
    if "/" in par:
        return par.split("/")[0]

    for quote in ("USDT", "USDC", "BUSD", "USD"):
        if par.upper().endswith(quote):
            return par.upper().removesuffix(quote)

    return par


def _num(valor, decimales: int = 6) -> float | None:
    """Convierte a float de Python redondeado; None si es NaN (JSON válido)."""
    return None if pd.isna(valor) else round(float(valor), decimales)


def leer_estrategia_previa(par: str) -> dict | None:
    """
    Lee el bloque 'estrategia' guardado en la ÚLTIMA EJECUCIÓN real para este
    par, desde su archivo data/indicadores/<BASE>.json, si existe. De él se
    toma 'timestamp_vela': la última vela de 5m ya evaluada.
    """
    nombre_base = obtener_simbolo_base(par)
    ruta_json = os.path.join(OUTPUT_DIR, f"{nombre_base}.json")

    try:
        with open(ruta_json, "r", encoding="utf-8") as f:
            datos_previos = json.load(f)
        return datos_previos.get("estrategia")
    except (FileNotFoundError, json.JSONDecodeError, AttributeError):
        return None


def guardar_resultado_par(par: str, datos: dict) -> None:
    """
    Guarda el resultado de un par en 'data/indicadores/<BASE>.json'.
    Sobrescribe el archivo con el último snapshot calculado para ese par.
    """
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    nombre_base = obtener_simbolo_base(par)
    ruta_json = os.path.join(OUTPUT_DIR, f"{nombre_base}.json")

    try:
        with open(ruta_json, "w", encoding="utf-8") as f:
            json.dump(datos, f, indent=4, ensure_ascii=False)
        logger.info(f"  ✅ Datos guardados en {os.path.abspath(ruta_json)}")
    except Exception as e:
        logger.error(f"  ❌ Error al guardar JSON en {ruta_json}: {e}")


def _referencia_seguimiento(posicion: dict) -> pd.Timestamp:
    """
    Devuelve la hora de apertura (UTC, sin zona) de la última vela de 1m ya
    revisada para esta posición. Solo se procesarán velas POSTERIORES a ella.

    Las posiciones abiertas antes de existir el seguimiento en 1m no tienen
    ese campo: en ese caso se parte del minuto de su apertura, con lo que
    en el primer ciclo se "ponen al día" con todo lo ocurrido desde entonces.
    """
    ref = posicion.get("ultima_vela_1m")
    if ref:
        return pd.Timestamp(ref)

    apertura = pd.Timestamp(posicion["timestamp_apertura"])
    if apertura.tzinfo is not None:
        apertura = apertura.tz_convert("UTC").tz_localize(None)
    return apertura.floor("min")


def descargar_velas_seguimiento(exchange, par: str, posicion: dict) -> pd.DataFrame | None:
    """
    Descarga las velas de 1m (config.TIMEFRAME_SEGUIMIENTO) ya CERRADAS y
    posteriores a la última revisada para una posición abierta.

    Solo se devuelven velas cerradas: sus máximos/mínimos son definitivos.
    Con una vela en formación, el orden en que se tocan SL y TP dentro de
    ella es incierto y se reevaluaría cada ciclo. El coste es como mucho
    ~1 minuto de retraso en detectar un evento.

    Pide exactamente las velas pendientes (más un pequeño margen), así que
    si algún cron se salta, el siguiente ciclo recupera lo que faltaba (hasta
    config.VELAS_SEGUIMIENTO_MAX minutos).

    Devuelve None si falla la descarga (la posición no se evalúa este ciclo
    y se retoma en el siguiente sin perder nada).
    """
    ref = _referencia_seguimiento(posicion)
    ahora = pd.Timestamp.now(tz="UTC").tz_localize(None)

    minutos_pendientes = int((ahora - ref) / pd.Timedelta(minutes=1))
    if minutos_pendientes + 2 > config.VELAS_SEGUIMIENTO_MAX:
        logger.warning(
            f"  ⚠️ {par}: hay {minutos_pendientes} min sin revisar; solo se recuperan "
            f"los últimos {config.VELAS_SEGUIMIENTO_MAX}."
        )
    limite = max(3, min(minutos_pendientes + 2, config.VELAS_SEGUIMIENTO_MAX))

    df = descargar_velas(exchange, par, config.TIMEFRAME_SEGUIMIENTO, limite)
    if df is None:
        return None

    una_vela = pd.Timedelta(minutes=1)
    cerradas = df[(df["timestamp"] > ref) & (df["timestamp"] + una_vela <= ahora)]
    return cerradas.sort_values("timestamp").reset_index(drop=True)


def gestionar_posicion_abierta(par: str, par_base: str, posicion: dict, velas_1m: pd.DataFrame | None) -> dict:
    """
    Monitoriza una posición ya abierta recorriendo, EN ORDEN, las velas de 1m
    cerradas desde la última revisión: detecta si tocó SL, TP1, TP2 o
    Breakeven, actualiza/persiste su estado y envía las notificaciones.

    Reglas:
      - SL/BE tienen prioridad sobre los TP dentro de una misma vela
        (criterio conservador: no se puede saber cuál se tocó antes).
      - Tras TP1 el SL pasa a breakeven y aplica desde la vela SIGUIENTE.
      - TP2 cierra la posición.
      - El precio de salida es el NIVEL tocado (SL, entrada en BE, o TP2),
        no el cierre de la vela. No se modela el deslizamiento (slippage).
      - Si velas_1m es None (falló la descarga), no se evalúa nada y se
        conserva el estado; el siguiente ciclo recupera las velas pendientes.

    Devuelve el diccionario 'posicion' actualizado. Si se cerró, su 'estado'
    pasa a 'cerrada'.
    """
    if velas_1m is None:
        logger.warning(f"  ⚠️ {par}: sin velas de seguimiento este ciclo; se reintenta en el siguiente.")
        return posicion

    for _, vela in velas_1m.iterrows():
        eventos = evaluar_posicion(posicion, vela)
        # Hora de cierre de la vela de 1m (apertura + 1 minuto), en UTC
        cierre_vela = vela["timestamp"].tz_localize("UTC") + pd.Timedelta(minutes=1)
        cerrada = False

        for evento in eventos:
            if evento in ("SL_TOCADO", "BE_TOCADO"):
                motivo = "SL" if evento == "SL_TOCADO" else "BE"
                nivel = float(posicion["stop_loss_actual"])  # en BE coincide con la entrada
                cerrar_posicion(par_base, posicion, motivo=motivo, precio_salida=nivel,
                                par=par, timestamp_cierre=cierre_vela.to_pydatetime())
                enviar_actualizacion_posicion(par, evento, posicion)
                cerrada = True
                break  # posición cerrada: no seguimos evaluando más eventos

            elif evento == "TP1_TOCADO":
                posicion["tp1_alcanzado"] = True
                posicion["stop_loss_actual"] = posicion["precio_entrada"]  # mover SL a breakeven
                posicion["sl_movido_be"] = True
                enviar_actualizacion_posicion(par, evento, posicion)

            elif evento == "TP2_TOCADO":
                posicion["tp2_alcanzado"] = True
                nivel = float(posicion["tp2"])
                cerrar_posicion(par_base, posicion, motivo="TP2", precio_salida=nivel,
                                par=par, timestamp_cierre=cierre_vela.to_pydatetime())
                enviar_actualizacion_posicion(par, evento, posicion)
                cerrada = True
                break  # posición cerrada

        if cerrada:
            break  # las velas restantes son posteriores al cierre

        # Vela revisada por completo: la siguiente revisión partirá de aquí
        posicion["ultima_vela_1m"] = vela["timestamp"].isoformat()

    # Si la posición sigue abierta, persistimos el estado actualizado (ej.
    # tp1_alcanzado, SL en BE, última vela revisada).
    if posicion.get("estado") == "abierta":
        guardar_posicion(par_base, posicion)

    return posicion


# Claves del resultado de la estrategia que describen el estado del par en UNA
# ejecución concreta (bloqueos, confirmación tardía...). Al reutilizar el
# último resultado guardado se descartan, para no arrastrar datos caducados.
CLAVES_TRANSITORIAS = (
    "posicion_abierta", "en_cooldown", "nota",
    "senal_bloqueada", "motivo_bloqueo", "confirmacion_tardia",
)


def analizar_par(exchange, par: str) -> dict | None:
    """
    Descarga las velas de 5m del par, calcula los indicadores y evalúa la
    estrategia. Cada ejecución hace, por este orden:

        1. Seguimiento de la posición abierta del par (si la hay).
        2. Cooldown tras el último cierre.
        3. Señal PENDIENTE de una ejecución anterior (si la hay): se revisa
           contra la vela siguiente a la del BB Filter, incluida la que se
           está formando (ver estrategia/pendiente.py).
        4. Estrategia sobre la última vela CERRADA (cada vela se evalúa una
           sola vez). Si el BB Filter dispara pero EWO/EMA aún no confirman,
           la señal queda pendiente para la vela siguiente.
        5. Si hay señal (normal o por confirmación tardía): se anula si el par
           está bloqueado (posición abierta o cooldown) o si los límites de
           cartera/horario no lo permiten.
        6. Si la señal sigue en pie: plan de riesgo y apertura de posición.

    Una señal anulada no se recupera después: no hay entradas tardías.

    Devuelve un diccionario listo para imprimir y guardar, o None si falla
    la descarga o no hay velas suficientes. Si no hay nada nuevo (vela ya
    evaluada y sin cambios en la señal pendiente) devuelve
    {'ya_evaluada': True, 'espera': <revisión o None>}.
    """
    # ---------- Velas de 5m ----------
    df_crudo = descargar_velas(
        exchange, par, config.TIMEFRAME_ENTRADA, config.CANTIDAD_VELAS_ENTRADA
    )
    if df_crudo is None:
        return None

    duracion = duracion_timeframe(config.TIMEFRAME_ENTRADA)

    # Los indicadores se calculan sobre TODAS las velas, incluida la que se
    # está formando. Son causales (cada valor solo depende de velas
    # anteriores), así que en las velas cerradas dan exactamente lo mismo que
    # sin ella. 'df_completo' sirve para vigilar la vela en formación y 'df'
    # (solo cerradas) para evaluar la estrategia.
    df_completo = calcular_indicadores_estrategia(df_crudo)
    df = descartar_vela_en_formacion(df_completo, duracion)

    # La EMA de tendencia necesita, como mínimo, su propio periodo en velas.
    if len(df) < config.EMA_TENDENCIA_PERIODO:
        logger.warning(
            f"  ⚠️ {par}: solo {len(df)} velas cerradas (mínimo {config.EMA_TENDENCIA_PERIODO}); se omite."
        )
        return None

    ultima_vela = df.iloc[-1]
    par_base = obtener_simbolo_base(par)

    # 'bloqueo' es None si el par puede abrir una señal nueva, o un dict con
    # el motivo (y una nota legible) si no puede.
    bloqueo = None

    # ---------- 1) ¿Hay ya una posición abierta para este par? ----------
    posicion_abierta = cargar_posicion(par_base)

    if posicion_abierta is not None:
        velas_seguimiento = descargar_velas_seguimiento(exchange, par, posicion_abierta)
        posicion_actualizada = gestionar_posicion_abierta(par, par_base, posicion_abierta, velas_seguimiento)

        if posicion_actualizada.get("estado") == "abierta":
            bloqueo = {
                "posicion_abierta": True,
                "nota": f"Posición {posicion_actualizada['direccion']} ya abierta desde "
                        f"{posicion_actualizada['timestamp_apertura']}. Esperando SL/TP2.",
            }
        # Si se cerró en este mismo ciclo (SL/BE/TP2), el cooldown que se
        # acaba de registrar se detecta justo debajo.

    # ---------- 2) ¿Está el par en cooldown tras su último cierre? ----------
    if bloqueo is None:
        cooldown_activo = en_cooldown(par_base)
        if cooldown_activo is not None:
            bloqueo = {
                "en_cooldown": True,
                "nota": (
                    f"En cooldown ({cooldown_activo['cooldown_horas']}h) tras último cierre "
                    f"por {cooldown_activo['motivo_cierre']}. Termina: {cooldown_activo['cooldown_hasta']}."
                ),
            }

    # ---------- Estado de la ejecución anterior ----------
    estrategia_previa = leer_estrategia_previa(par)
    ultima_evaluada = estrategia_previa.get("timestamp_vela") if estrategia_previa else None
    pendiente_previa = estrategia_previa.get("pendiente") if estrategia_previa else None

    # ---------- 3) Señal pendiente de una ejecución anterior ----------
    revision = None
    if pendiente_previa:
        revision = revisar_senal_pendiente(par, df_completo, pendiente_previa, duracion)
        if revision["estado"] in ("CADUCADA", "INVALIDADA"):
            logger.info(f"  ⌛ {par}: señal {pendiente_previa['direccion']} pendiente "
                        f"{revision['estado'].lower()}: {revision['motivo']}")

    # ---------- 4) Estrategia sobre la última vela cerrada ----------
    resultado_estrategia = generar_senal(par, df, ultima_vela_evaluada=ultima_evaluada)
    resultado_estrategia.pop("par", None)
    vela_ya_evaluada = bool(resultado_estrategia.get("ya_evaluada"))

    if vela_ya_evaluada:
        # Nada nuevo en la vela cerrada: se parte del último resultado guardado
        # (sin los datos propios de aquella ejecución) por si hay que reescribirlo.
        resultado_estrategia = dict(estrategia_previa or {})
        for clave in CLAVES_TRANSITORIAS:
            resultado_estrategia.pop(clave, None)
        resultado_estrategia["senal"] = None

    # Señal candidata: la normal, confirmada al cierre de la vela, o la
    # pendiente que acaba de confirmarse en la vela siguiente.
    candidata = None
    precio_entrada = float(ultima_vela["close"])  # cierre de la vela de la señal
    df_riesgo = df

    if not vela_ya_evaluada and resultado_estrategia.get("senal"):
        candidata = resultado_estrategia["senal"]
    elif revision is not None and revision["estado"] == "DISPARADA":
        candidata = revision["direccion"]
        precio_entrada = revision["precio"]  # precio de la vela de confirmación
        df_riesgo = df_completo
        resultado_estrategia.update({
            "senal": candidata,
            "bb_senal": candidata,
            "cumple_ewo": True,
            "cumple_ema_tendencia": True,
            "confirmacion_tardia": True,
            "motivo": revision["motivo"],
        })

    # ---------- Señal pendiente que se guarda para la próxima ejecución ----------
    pendiente_nueva = pendiente_previa
    if revision is not None and revision["estado"] != "EN_ESPERA":
        pendiente_nueva = None  # disparada, caducada o invalidada: ya no se espera
    if candidata is not None:
        pendiente_nueva = None  # señal consumida (se abra o se anule)
    elif not vela_ya_evaluada and bloqueo is None:
        # BB Filter disparó en la vela cerrada pero EWO/EMA no confirmaron.
        nueva = nueva_senal_pendiente(resultado_estrategia, duracion)
        if nueva is not None:
            pendiente_nueva = nueva
            logger.info(f"  ⏳ {par}: BB Filter {nueva['direccion']} sin confirmación; "
                        f"se vigila la vela siguiente (hasta {nueva['vence']} UTC).")

    # Sin nada nuevo que calcular, mostrar ni guardar (el cron corre más a
    # menudo que las velas de 5m): se devuelve solo el estado de la espera.
    if vela_ya_evaluada and candidata is None and pendiente_nueva == pendiente_previa:
        espera = revision if revision is not None and revision["estado"] == "EN_ESPERA" else None
        return {"ya_evaluada": True, "espera": espera}

    # ---------- 5) Anulación de la señal según el estado del par ----------
    if bloqueo is not None:
        if resultado_estrategia.get("senal"):
            resultado_estrategia["senal_bloqueada"] = resultado_estrategia["senal"]
            resultado_estrategia["motivo_bloqueo"] = bloqueo["nota"]
            resultado_estrategia["senal"] = None
        resultado_estrategia.update(bloqueo)

    elif resultado_estrategia.get("senal"):
        # Límites de cartera y horario (máx. posiciones simultáneas, fin de semana)
        permitido, motivo = comprobar_limites_entrada()
        if not permitido:
            resultado_estrategia["senal_bloqueada"] = resultado_estrategia["senal"]
            resultado_estrategia["motivo_bloqueo"] = motivo
            resultado_estrategia["senal"] = None

    # ---------- 6) Gestión de riesgo + apertura de posición si hay señal ----------
    plan_riesgo = None
    if resultado_estrategia.get("senal"):
        plan_riesgo = calcular_gestion_riesgo(df_riesgo, precio_entrada, resultado_estrategia["senal"])
        if plan_riesgo:
            abrir_posicion(par_base, resultado_estrategia["senal"], plan_riesgo, par=par)

    # La señal pendiente (o su ausencia) se guarda junto al resultado.
    resultado_estrategia["pendiente"] = pendiente_nueva

    return {
        "ultima_vela": ultima_vela,
        "precio_actual": precio_entrada,
        "estrategia": resultado_estrategia,
        "riesgo": plan_riesgo,
        # Solo se incluye cuando hay plan de riesgo: es lo único que necesita
        # notificaciones/telegram_bot.py para dibujar el gráfico.
        "df_velas": df_riesgo if plan_riesgo else None,
    }


def mostrar_resumen(par: str, analisis: dict) -> None:
    """Escribe en el log el resumen del análisis de un par."""
    ultima_vela = analisis["ultima_vela"]
    resultado = analisis["estrategia"]
    riesgo = analisis.get("riesgo")

    logger.info(f"--- Resumen {par} ---")
    logger.info(f"  Vela cerrada ({config.TIMEFRAME_ENTRADA}): {ultima_vela['timestamp']} UTC")
    logger.info(f"  Cierre:            ${ultima_vela['close']:,.4f}")
    logger.info(f"  EMA({config.EMA_TENDENCIA_PERIODO}):         ${ultima_vela['EMA_tendencia']:,.4f}")
    logger.info(f"  ATR({config.ATR_PERIODO}):          {ultima_vela['ATR']:,.4f}")
    logger.info(f"  EWO:               {ultima_vela['EWO']:,.4f}")
    logger.info(f"  BB Filter:         régimen {ultima_vela['BB_regimen']}")

    if resultado.get("posicion_abierta"):
        logger.info(f"  🔒 {resultado['nota']}")
        if resultado.get("senal_bloqueada"):
            logger.info(f"  ⛔ Señal {resultado['senal_bloqueada']} ignorada: hay una posición abierta.")

    elif resultado.get("en_cooldown"):
        logger.info(f"  ⏳ {resultado['nota']}")
        if resultado.get("senal_bloqueada"):
            logger.info(f"  ⛔ Señal {resultado['senal_bloqueada']} ignorada: par en cooldown.")

    elif resultado.get("error"):
        logger.warning(f"  ⚠️ Estrategia: {resultado['error']}")

    else:
        logger.info(f"  --- Estrategia ({config.TIMEFRAME_ENTRADA}) ---")
        logger.info(f"  Disparador BB Filter:  {resultado.get('bb_senal') or 'ninguno'}")
        if resultado.get("cumple_ewo") is not None:
            logger.info(f"  EWO (signo+momentum):  {'✅ Cumple' if resultado['cumple_ewo'] else '❌ No cumple'}")
            logger.info(f"  EMA de tendencia:      {'✅ Cumple' if resultado['cumple_ema_tendencia'] else '❌ No cumple'}")

        if resultado.get("senal"):
            origen = " (confirmación tardía en la vela siguiente)" if resultado.get("confirmacion_tardia") else ""
            logger.info(f"  🚀 SEÑAL DE ENTRADA:   {resultado['senal']}{origen}")
            logger.info(f"  Precio de entrada:     ${analisis['precio_actual']:,.4f}")

            if riesgo:
                logger.info("  --- Plan de riesgo ---")
                logger.info(f"  SL:  ${riesgo['stop_loss']:,.4f}  ({riesgo['distancia_sl_pct']}% de distancia)")
                logger.info(f"  TP1: ${riesgo['tp1']:,.4f}  (validado por estructura: {riesgo['tp1_validado_por_estructura']})")
                logger.info(f"  TP2: ${riesgo['tp2']:,.4f}  (validado por estructura: {riesgo['tp2_validado_por_estructura']})")
                aviso = " ⚠️ LIMITADO (SL muy ajustado)" if riesgo["apalancamiento_limitado"] else ""
                logger.info(f"  Apalancamiento sugerido: {riesgo['apalancamiento_sugerido']}x{aviso}")
                logger.info(f"  Pérdida estimada si salta SL: {riesgo['perdida_estimada_pct_margen']}% del margen (${riesgo['perdida_estimada_usdt']})")
                logger.info(f"  Margen: ${riesgo['capital_entrada_usdt']:,.2f} "
                            f"| Tamaño posición: ${riesgo['tamano_posicion_usdt']:,.2f} "
                            f"({riesgo['cantidad_activo']} unidades)")
            else:
                logger.warning("  ⚠️ No se pudo calcular el plan de riesgo (datos insuficientes o SL incoherente).")

        elif resultado.get("senal_bloqueada"):
            logger.info(f"  ⛔ Señal {resultado['senal_bloqueada']} bloqueada: {resultado['motivo_bloqueo']}")

        else:
            logger.info(f"  Señal de entrada:      Ninguna ({resultado.get('motivo')})")

        pendiente = resultado.get("pendiente")
        if pendiente:
            logger.info(f"  ⏳ Pendiente: BB Filter {pendiente['direccion']} a la espera de confirmación "
                        f"en la vela siguiente (hasta {pendiente['vence']} UTC).")

    logger.info("")


def construir_json_par(par: str, analisis: dict) -> dict:
    """Construye el snapshot que se guarda en data/indicadores/<BASE>.json."""
    ultima_vela = analisis["ultima_vela"]

    return {
        "simbolo": par,
        "timestamp": ultima_vela["timestamp"].isoformat(),
        "precio_actual": _num(analisis["precio_actual"]),
        f"EMA_{config.EMA_TENDENCIA_PERIODO}": _num(ultima_vela["EMA_tendencia"]),
        "ATR": _num(ultima_vela["ATR"]),
        "EWO": _num(ultima_vela["EWO"]),
        "EWO_promedio": _num(ultima_vela["EWO_promedio"]),
        "BB_basis": _num(ultima_vela["BB_basis"]),
        "BB_superior": _num(ultima_vela["BB_superior"]),
        "BB_inferior": _num(ultima_vela["BB_inferior"]),
        "BB_regimen": ultima_vela["BB_regimen"],
        "timeframe": config.TIMEFRAME_ENTRADA,
        "velas_usadas": config.CANTIDAD_VELAS_ENTRADA,
        "estrategia": {
            "timeframe_entrada": config.TIMEFRAME_ENTRADA,
            **analisis["estrategia"],
        },
        "riesgo": analisis.get("riesgo"),
    }


def main():
    exchange = inicializar_exchange()

    logger.info(f"\n=== INICIANDO ANÁLISIS EN {config.EXCHANGE_ID.upper()} (MAINNET) ===")
    logger.info(f"Pares a consultar: {config.LISTADO_MONEDAS}")
    logger.info(f"Entrada: {config.TIMEFRAME_ENTRADA} ({config.CANTIDAD_VELAS_ENTRADA} velas)\n")

    for par in config.LISTADO_MONEDAS:
        try:
            analisis = analizar_par(exchange, par)
            if analisis is None:
                continue

            # Vela ya evaluada antes: no hay nada nuevo que mostrar ni guardar.
            if analisis.get("ya_evaluada"):
                espera = analisis.get("espera")
                detalle = f" Señal {espera['direccion']} en espera: {espera['motivo']}" if espera else ""
                logger.info(f"  ⏭️ {par}: vela de {config.TIMEFRAME_ENTRADA} ya evaluada.{detalle}\n")
                continue

            mostrar_resumen(par, analisis)

            resultado = analisis["estrategia"]
            if resultado.get("senal"):
                enviar_alerta(
                    par=par,
                    senal=resultado["senal"],
                    precio=analisis["precio_actual"],
                    riesgo=analisis.get("riesgo"),
                    df_velas=analisis.get("df_velas"),
                )

            guardar_resultado_par(par, construir_json_par(par, analisis))

        except Exception as e:
            # Un fallo en un par no debe impedir analizar los demás.
            logger.exception(f"❌ Error procesando {par}: {e}")
            logger.info("")


if __name__ == "__main__":
    # Formato mínimo: solo el mensaje (los emojis ya indican la gravedad) y
    # salida estándar, para que el orden en los logs de Actions sea el real.
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stdout)
    main()
