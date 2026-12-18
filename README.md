
<div align="center">


# 🤖 RODRI TRADER v2.0 — Bot de Trading Algorítmico

**Scalping en 5m sobre Futuros Perpetuos de criptomonedas: BB Filter + EWO + EMA 200**

![Python](https://img.shields.io/badge/Python-3.11-blue?logo=python&logoColor=white)
![CCXT](https://img.shields.io/badge/CCXT-Exchange%20Connector-black?logo=bitcoin)
![Pandas](https://img.shields.io/badge/Pandas-DataFrames-150458?logo=pandas&logoColor=white)
![NumPy](https://img.shields.io/badge/NumPy-Cálculo%20Numérico-013243?logo=numpy&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-CI%2FCD-2088FF?logo=githubactions&logoColor=white)
![Status](https://img.shields.io/badge/Estado-En%20Desarrollo-yellow)
![License](https://img.shields.io/badge/Licencia-MIT-lightgrey)

<img src="./assets/rodri_trader_logo.png" alt="Rodri Trader Logo" width="260"/>

</div>

---

## 📖 Descripción General

**Rodri Trader** es un bot de trading algorítmico desarrollado en **Python**, con una arquitectura **modular y escalable** que sigue los principios **SOLID** y el estándar **PEP 8**.

En cada ejecución (la lanza un cron externo que dispara un workflow de GitHub Actions) el bot:

- 📡 Descarga las velas de cada par desde **Bitget** (vía [CCXT](https://github.com/ccxt/ccxt)), Futuros Perpetuos USDT-M.
- 🧠 Evalúa la estrategia sobre la **última vela de 5m cerrada**; cada vela se evalúa una sola vez. Si el BB Filter dispara pero el EWO aún no confirma, vigila también la vela siguiente.
- 🛡️ Si hay señal, calcula Stop Loss, Take Profits, apalancamiento y tamaño de posición.
- 🔔 Envía la alerta por **Telegram** (con gráfico) y vigila la posición con velas de 1m: avisa de TP1, TP2, SL y breakeven.
- 📊 Registra las operaciones y genera informes diarios y semanales.

El bot **no ejecuta órdenes**: genera señales y las simula para validar la estrategia. La gestión manual (por ejemplo, el trailing stop) corre por cuenta del trader.

> ⚠️ **Aviso de riesgo:** este proyecto tiene fines educativos y de investigación. Operar con criptomonedas conlleva un riesgo elevado de pérdida de capital. Úsalo bajo tu propia responsabilidad.

---

## 🎯 Estrategia

Las reglas están inspiradas en un sistema de scalping en 5m. Su rentabilidad no está demostrada: se valida con las operaciones simuladas que registra el propio bot.

**Entrada LONG** (SHORT es el espejo), todo en la misma vela cerrada de 5m:

1. **Disparador — BB Filter:** el régimen cambia a LONG (el cierre rompe la banda superior).
2. **Momentum — EWO:** valor mayor que 0 **y** mayor que en la vela anterior.
3. **Tendencia — EMA 200:** el cierre está por encima de la EMA más un margen de `EMA_TENDENCIA_DISTANCIA_ATR_MULT` × ATR. Si el precio anda pegado a la EMA se considera rango y no se opera.

**Confirmación tardía:** si el BB Filter dispara al cerrar la vela pero el EWO (o el filtro de la EMA) aún no confirma, la señal queda *pendiente* y se vigila la vela siguiente, también mientras se forma. Si el régimen se mantiene y las condiciones se cumplen, se dispara; si esa vela cierra sin confirmar, caduca. Las condiciones son las mismas que en la entrada normal.

**Gestión de la operación:**

| Elemento | Regla |
|---|---|
| Stop Loss | Más allá del swing de las últimas `SWING_PERIODO` velas, con un buffer de ATR |
| TP1 | `RR_TP1` × riesgo; al alcanzarlo el SL pasa a **breakeven** |
| TP2 | `RR_TP2` × riesgo; **cierra** la posición |
| Trailing stop | Manual (lo decide el trader) |
| Apalancamiento | Calculado para que un SL pierda `PCT_PERDIDA_MAXIMA_SL` % del margen, con tope `APALANCAMIENTO_MAXIMO` |

**Filtros de cartera:** máximo de posiciones simultáneas, ventana sin señales en fin de semana y *cooldown* por par tras cada cierre (más largo tras SL consecutivos).

---

## 🏗️ Estructura del Proyecto

```
RODRI_TRADER_V2.0/
│
├── .github/workflows/
│   ├── ejecutar_bot.yml         # Ejecuta el bot dentro de la imagen Docker (lo lanza el cron)
│   ├── backtest.yml             # Backtest sobre histórico de Bitget (se lanza a mano)
│   ├── build_imagen.yml         # Construye y publica la imagen en GHCR al cambiar el código
│   ├── informes.yml             # Informe diario / semanal por Telegram
│   └── reiniciar_bot.yml        # Borra el estado del bot (con copia opcional del histórico)
│
├── indicadores/                 # Indicadores técnicos: funciones puras (DataFrame in, DataFrame/Serie out)
│   ├── atr.py                   # Average True Range (volatilidad)
│   ├── bollinger_filter.py      # Bollinger Bands Filter: bandas, régimen y señales
│   ├── ema.py                   # Media Móvil Exponencial
│   └── ewo.py                   # Elliott Wave Oscillator + Momentum Average
│
├── estrategia/                  # Reglas de entrada
│   ├── velas.py                 # Descarta la vela en formación
│   ├── indicadores_estrategia.py# Calcula en un paso todo lo que necesita la estrategia
│   ├── condiciones.py           # Filtro EMA y confirmación EWO
│   ├── pendiente.py             # Señal pendiente: ventana de confirmación de 1 vela
│   └── senal.py                 # generar_senal(): orquesta las condiciones
│
├── gestion_riesgo/              # SL/TP, tamaño de posición y ciclo de vida de las posiciones
│   ├── niveles_estructura.py    # Swing high / swing low
│   ├── stop_loss.py · take_profit.py · position_sizing.py · plan_riesgo.py
│   ├── posiciones.py            # Posición abierta: persistencia y evaluación de SL/TP
│   ├── cooldown.py · limites.py # Cooldown por par y límites de cartera/horario
│   └── estadistica.py           # Registro de operaciones cerradas
│
├── backtest/                    # Backtest: descarga de velas, motor de simulación y métricas
├── notificaciones/              # Telegram (alertas y gráficos)
├── informes/                    # Informes diario y semanal
├── docker/Dockerfile
├── config.py                    # Configuración centralizada
├── test_conexion_velas.py       # Punto de entrada del bot
├── informe.py                   # Punto de entrada de los informes
├── reset_bot.py                 # Reinicio del estado (data/)
└── data/                        # Estado persistido (lo escribe el bot)
```

Cada módulo recibe datos (DataFrames) y devuelve resultados: `indicadores/` y `estrategia/` nunca llaman al exchange, lo que permite probarlos de forma aislada y sustituir cualquier pieza (un indicador, la estrategia o el exchange) sin tocar el resto.

---

## 📊 Indicadores

| Indicador | Archivo | Parámetros (en `config.py`) |
|---|---|---|
| **BB Filter** (TradeChartist) | `bollinger_filter.py` | `BB_PERIODO = 50`, `BB_DESVIACIONES = 0.8` |
| **EWO** (BullTrading) | `ewo.py` | `EWO_PERIODO_RAPIDO = 9`, `EWO_PERIODO_LENTO = 39`, `EWO_PERIODO_PROMEDIO = 144` |
| **EMA de tendencia** | `ema.py` | `EMA_TENDENCIA_PERIODO = 200` |
| **ATR** | `atr.py` | `ATR_PERIODO = 14` |

> El EWO y su Momentum Average son una implementación estándar: el script original de TradingView es de código cerrado y conviene contrastar sus valores con los del gráfico.

---

## ⚙️ Configuración

Todos los parámetros están en [`config.py`](./config.py): exchange y pares, timeframe y nº de velas, indicadores, margen de la EMA, gestión de riesgo (capital, SL, TP1/TP2, apalancamiento), cooldown, límites de cartera y horario, y seguimiento de posiciones.

Las credenciales de Telegram **no** están en el código: se leen de las variables de entorno `TELEGRAM_TOKEN` y `TELEGRAM_CHAT_ID` (en GitHub, como *secrets* del repositorio).

> 🔐 Las API keys del exchange se dejan vacías: el bot solo usa datos públicos.

---

## 🚀 Instalación y Uso

Requisitos: Python 3.11+.

```bash
git clone https://github.com/<tu-usuario>/RODRI_TRADER_V2.0.git
cd RODRI_TRADER_V2.0
pip install -r requirements.txt
python test_conexion_velas.py        # una pasada de análisis sobre todos los pares
python informe.py diario             # informe diario (necesita las variables de Telegram)
```

### Ejecución automática (GitHub Actions)

1. Al cambiar cualquier `.py`, `build_imagen.yml` construye la imagen Docker y la publica en GHCR.
2. Un cron externo lanza `ejecutar_bot.yml` periódicamente: el bot corre dentro de la imagen y commitea los cambios de `data/`.
3. `informes.yml` envía los informes; `reiniciar_bot.yml` reinicia el estado (hay que escribir `RESET` para confirmar).

---

## 🧪 Backtest

Simula la estrategia sobre velas históricas con **las mismas funciones que usa el bot** (señales, confirmación tardía, plan de riesgo, seguimiento de SL/TP/BE, cooldown, máximo de posiciones y filtro de fin de semana), así que cualquier cambio en la estrategia o en `config.py` se refleja solo.

**Desde GitHub** (recomendado: el runner sí llega a Bitget): pestaña *Actions → Backtest → Run workflow*. El informe aparece en el resumen de la ejecución y el detalle de las operaciones, como archivo adjunto.

**En local:**

```bash
python -m backtest --dias 90 --pares BTC ETH SOL        # descarga y simula
python -m backtest --dias 90 --rejilla                  # además, prueba combinaciones de parámetros
python -m backtest --sin-descarga --pares BTC           # usa solo las velas ya guardadas en data/backtest/
```

Opciones útiles: `--comision` (% por lado, 0.06 por defecto), `--deslizamiento`, `--seguimiento-1m` (SL/TP con velas de 1m, más fiel), `--sin-confirmacion-tardia`, `--split` (fracción del periodo para ajuste; el resto es validación).

El informe da el PnL neto de comisiones, la esperanza por operación en R con su margen de error, el máximo drawdown y el detalle por par, dirección, origen de la señal y mes. Es una aproximación: no modela la financiación (funding) y evalúa la confirmación tardía al cierre de la vela siguiente. Con pocas operaciones, o tras ajustar parámetros sobre el mismo periodo, sus conclusiones no son fiables: confirma siempre en datos que no hayas usado para elegirlos.

---

## 🗺️ Roadmap

- [x] Indicadores modulares (BB Filter, EWO, EMA, ATR)
- [x] Estrategia con señal sobre vela cerrada y sin repetición
- [x] Gestión de riesgo, seguimiento en 1m, cooldown y límites de cartera
- [x] Notificaciones por Telegram con gráfico e informes
- [x] Motor de backtest (`python -m backtest`)
- [ ] Validar la estrategia con el backtest sobre histórico real y afinar parámetros
- [ ] Módulo `broker/` — interfaz abstracta + ejecución real de órdenes
- [ ] Logging centralizado (`utils/logger.py`) en todos los módulos

---

## 🤝 Contribución

Este es un proyecto de desarrollo personal e incremental. Los cambios se realizan paso a paso, documentando cada fase mediante commits descriptivos.

---

## 📜 Licencia

Este proyecto se distribuye bajo la licencia **MIT**. Consulta el archivo `LICENSE` para más detalles.

---

<div align="center">
<sub>Desarrollado con 🧠 y ☕ por <b>Rodri Trader</b></sub>
</div>
