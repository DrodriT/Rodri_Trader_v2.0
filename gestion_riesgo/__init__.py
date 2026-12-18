"""
Paquete de gestión de riesgo: calcula Stop Loss, Take Profits (TP1/TP2) y el
apalancamiento/tamaño de posición sugeridos para una señal de entrada,
gestiona el ciclo de vida de las posiciones abiertas (monitorización de
SL/TP, movimiento a breakeven tras TP1, cierre en TP2 y bloqueo de nuevas
señales mientras una posición sigue abierta para el mismo par), y aplica un
cooldown tras cada cierre para evitar reentradas inmediatas.
"""

from .cooldown import en_cooldown, registrar_cierre
from .limites import comprobar_limites_entrada
from .plan_riesgo import calcular_gestion_riesgo
from .posiciones import (
    abrir_posicion,
    cargar_posicion,
    cerrar_posicion,
    evaluar_posicion,
    guardar_posicion,
)

__all__ = [
    "calcular_gestion_riesgo",
    "cargar_posicion",
    "guardar_posicion",
    "abrir_posicion",
    "cerrar_posicion",
    "evaluar_posicion",
    "en_cooldown",
    "registrar_cierre",
    "comprobar_limites_entrada",
]
