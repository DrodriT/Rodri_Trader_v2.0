"""
Paquete de estrategia: scalping en 5m con tres herramientas.

    - BB Filter   : DISPARA la entrada (cambio de régimen del precio).
    - EWO         : CONFIRMA el momentum (signo y pendiente a favor).
    - EMA tendencia: FILTRA por tendencia (cierre claramente al lado correcto).

El resto del proyecto solo necesita estas funciones públicas:

    descartar_vela_en_formacion(df, duracion)  -> deja solo velas cerradas
    duracion_timeframe("5m")                   -> pd.Timedelta de una vela
    calcular_indicadores_estrategia(df)        -> añade los indicadores al df
    generar_senal(par, df, ultima_vela_evaluada) -> evalúa la última vela cerrada
    nueva_senal_pendiente(resultado, duracion) -> guarda una señal a la espera de confirmación
    revisar_senal_pendiente(par, df, pendiente, duracion) -> la revisa en la vela siguiente

Flujo de uso esperado:

    df_completo = calcular_indicadores_estrategia(df_crudo)   # con la vela en formación
    df = descartar_vela_en_formacion(df_completo, duracion_timeframe("5m"))
    resultado = generar_senal(par, df, ultima_vela_evaluada=...)
    # Si el BB Filter dispara pero EWO/EMA aún no confirman, la señal queda
    # pendiente y se revisa durante la vela siguiente (ver pendiente.py).
"""

from .indicadores_estrategia import calcular_indicadores_estrategia
from .pendiente import nueva_senal_pendiente, revisar_senal_pendiente
from .senal import generar_senal
from .velas import descartar_vela_en_formacion, duracion_timeframe

__all__ = [
    "calcular_indicadores_estrategia",
    "descartar_vela_en_formacion",
    "duracion_timeframe",
    "generar_senal",
    "nueva_senal_pendiente",
    "revisar_senal_pendiente",
]
