"""
CONFIGURACIÓN GENERAL DEL BOT DE TRADING
========================================
Modifica los valores de este archivo para ajustar el comportamiento
del bot, el exchange, los indicadores, la estrategia y la gestión de riesgo.

Las credenciales de Telegram NO se guardan aquí: se leen de las variables de
entorno TELEGRAM_TOKEN y TELEGRAM_CHAT_ID (ver notificaciones/telegram_bot.py).
"""

# ==============================================================================
# 1. CONFIGURACIÓN DEL EXCHANGE
# ==============================================================================
# Nombre del exchange soportado por ccxt (ej: 'binance', 'bybit', 'kraken', 'kucoin')
EXCHANGE_ID = "bitget"

# Tipo de mercado:
#   "spot" -> mercado al contado
#   "swap" -> futuros perpetuos (USDT-M)
MARKET_TYPE = "swap"

# Claves API (déjalas vacías mientras solo leas velas y datos públicos)
API_KEY = ""
API_SECRET = ""

# ==============================================================================
# 2. MERCADO, MONEDAS Y TEMPORALIDAD
# ==============================================================================
# Listado de pares a monitorizar
# Puedes añadir o quitar criptomonedas según tus preferencias
LISTADO_MONEDAS = [
    "BTCUSDT",
    "ETHUSDT",
    "SOLUSDT",
    "XRPUSDT",
    "NEARUSDT",
    "DOGEUSDT",
    "UNIUSDT",
    "SUIUSDT",
    "LTCUSDT",
    "ADAUSDT",
    "LINKUSDT",
    "AAVEUSDT",
    "ZECUSDT",
    "TAOUSDT",
    "BCHUSDT",
    "ARBUSDT",
    "XLMUSDT",
    "AVAXUSDT",
    "INJUSDT",
]

# Timeframe único de la estrategia: en él se calculan los indicadores y se
# evalúa la señal de entrada (sobre la última vela CERRADA).
TIMEFRAME_ENTRADA = "5m"

# Velas a descargar por par. La EMA de tendencia (200) arrastra el error de su
# valor inicial durante muchas velas: con pocas, sale distinta a la de
# TradingView. Con unas 1000 la diferencia es prácticamente nula. Según ccxt,
# Bitget permite hasta 1000 velas por petición en el endpoint reciente.
CANTIDAD_VELAS_ENTRADA = 1000

# ==============================================================================
# 3. PARÁMETROS DE LOS INDICADORES
# ==============================================================================

# --- BB Filter (Bollinger Bands Filter de TradeChartist) ---
BB_PERIODO = 50           # Longitud de la SMA central y de la desviación típica
BB_DESVIACIONES = 0.8     # Multiplicador de la desviación típica

# --- EWO (BullTrading Elliott Wave Oscillator) ---
EWO_PERIODO_RAPIDO = 9    # SMA rápida del cierre
EWO_PERIODO_LENTO = 39    # SMA lenta del cierre
EWO_PERIODO_PROMEDIO = 144  # Momentum Average: SMA del propio EWO

# --- EMA de tendencia ---
EMA_TENDENCIA_PERIODO = 200

# --- ATR (volatilidad) ---
# Se usa en la distancia mínima a la EMA de tendencia y en el buffer del SL.
ATR_PERIODO = 14

# ==============================================================================
# 4. ESTRATEGIA (entradas)
# ==============================================================================
# Entrada LONG (SHORT es el espejo), todo evaluado en la última vela cerrada:
#   1. El BB Filter cambia a régimen LONG en esa vela (BB_senal_long).
#   2. EWO > 0 y subiendo respecto a la vela anterior (signo + momentum).
#   3. Cierre por encima de la EMA de tendencia MÁS un margen:
#         cierre > EMA + EMA_TENDENCIA_DISTANCIA_ATR_MULT * ATR
#
# Margen mínimo entre el cierre y la EMA de tendencia, en múltiplos de ATR.
# Con 0.0 basta con cerrar al lado correcto de la EMA; cuanto más alto, más
# se exige que el precio esté "claramente" alejado de ella (menos entradas en
# rango). VALOR INICIAL PARA AFINAR: no sale del vídeo de la estrategia.
EMA_TENDENCIA_DISTANCIA_ATR_MULT = 0.5

# ==============================================================================
# 5. GESTIÓN DE RIESGO (SL / TP / Apalancamiento)
# ==============================================================================

# --- Capital y riesgo por operación ---
CAPITAL_TOTAL_USDT = 1000.0          # Capital total de la cuenta (ajusta a tu caso real)
CAPITAL_POR_OPERACION_USDT = 100.0   # Margen fijo que usas en CADA operación, en USDT
PCT_PERDIDA_MAXIMA_SL = 10.0         # % del capital DE ESA OPERACIÓN que se pierde si salta el SL

# --- Límite de seguridad del apalancamiento ---
# Si la distancia al SL es muy pequeña, la fórmula podría pedir un apalancamiento
# irreal/peligroso. Este tope lo evita (se recorta y se marca con un aviso).
APALANCAMIENTO_MAXIMO = 50.0

# --- Stop Loss ---
# El SL se coloca en el swing low/high de las últimas SWING_PERIODO velas
# (excluyendo la actual), con un pequeño buffer adicional en múltiplos de ATR
# para no quedar pegado exactamente al nivel (evita saltos por mechas).
SWING_PERIODO = 20
SL_BUFFER_ATR_MULT = 1.0

# --- Take Profit (Riesgo:Beneficio) ---
# Dos objetivos, como múltiplos de la distancia al SL (el riesgo):
#   TP1: al alcanzarse, el SL pasa a breakeven.
#   TP2: cierra la posición.
# Se validan contra el próximo nivel de estructura (swing) para saber si son
# realistas. El trailing stop se gestiona de forma manual.
RR_TP1 = 1.0   # 1:1 -> mismo beneficio que riesgo
RR_TP2 = 1.5   # 1:1.5

# --- Cierres parciales (deben sumar 100) ---
PCT_CIERRE_TP1 = 75   # % de la posición que se cierra en TP1 (el SL pasa a breakeven)
PCT_CIERRE_TP2 = 25   # % restante, que se cierra en TP2

# --- Comisiones de Bitget, futuros USDT-M, nivel VIP 0 (% del valor apalancado) ---
# Revisa tu tarifa real en el historial de órdenes de Bitget.
COMISION_MAKER_PCT = 0.02   # orden limitada que espera en el libro
COMISION_TAKER_PCT = 0.06   # orden a mercado
# Tipo de orden que usas en cada momento: "maker" o "taker".
COMISION_ENTRADA = "taker"
COMISION_TP = "taker"
COMISION_SL = "taker"       # incluye el cierre en breakeven

# ==============================================================================
# 6. COOLDOWN TRAS CIERRE DE POSICIÓN
# ==============================================================================
# Tras cerrar una posición, el par queda "en cooldown": no se evalúan nuevas
# señales de entrada hasta que pase el tiempo indicado. Objetivo: evitar
# reentradas inmediatas en un mercado que acaba de invalidar la operación.

# Cooldown estándar tras un cierre por BE o por el último TP (operación
# resuelta con éxito o sin pérdida real).
COOLDOWN_HORAS_NORMAL = 4

# Si el par encadena SL_CONSECUTIVOS_PARA_COOLDOWN_LARGO stop loss SEGUIDOS
# (sin ningún BE/TP de por medio), el cooldown sube a este valor: la
# estrategia está fallando repetidamente en ese par y conviene dejarlo
# más tiempo fuera.
COOLDOWN_HORAS_SL_CONSECUTIVOS = 12
SL_CONSECUTIVOS_PARA_COOLDOWN_LARGO = 2

# ==============================================================================
# 7. INFORMES
# ==============================================================================
# Zona horaria que define cuándo empieza y acaba el "día" y la "semana" en los
# informes (la semana va de lunes a domingo).
ZONA_HORARIA_INFORMES = "Europe/Madrid"

# ==============================================================================
# 8. LÍMITES DE ENTRADA (cartera y horario)
# ==============================================================================

# Máximo de posiciones abiertas a la vez, sumando TODOS los pares. Con el
# tope alcanzado, las señales nuevas se bloquean hasta que se cierre alguna.
MAX_POSICIONES_SIMULTANEAS = 4

# Filtro de fin de semana: ventana sin señales NUEVAS. Las posiciones ya
# abiertas se siguen monitorizando (SL/TP/BE) con normalidad.
FILTRO_FIN_DE_SEMANA_ACTIVO = True
ZONA_HORARIA_FILTRO = "Europe/Madrid"

# Días según datetime.weekday(): 0=lunes ... 4=viernes, 6=domingo
FIN_SEMANA_INICIO_DIA = 4     # viernes
FIN_SEMANA_INICIO_HORA = 20   # 20:00
FIN_SEMANA_FIN_DIA = 6        # domingo
FIN_SEMANA_FIN_HORA = 7       # 07:00

# ==============================================================================
# 9. SEGUIMIENTO DE POSICIONES ABIERTAS
# ==============================================================================
# Timeframe de las velas con las que se vigilan SL/TP de las posiciones abiertas.
TIMEFRAME_SEGUIMIENTO = "1m"
# Máximo de velas a recuperar de una vez si hay muchos minutos sin revisar
# (ej. varios crons saltados). Si se supera, se avisa por consola.
VELAS_SEGUIMIENTO_MAX = 500
