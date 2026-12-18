"""
Backtest de la estrategia: reproduce sobre velas históricas las mismas
decisiones que toma el bot en directo.

No duplica la lógica del bot: reutiliza sus propias funciones
(generar_senal, revisar_senal_pendiente, calcular_gestion_riesgo,
evaluar_posicion, filtro de fin de semana...). Si se cambia algo en la
estrategia o en la gestión de riesgo, el backtest lo recoge solo.

Uso:  python -m backtest --dias 90 --pares BTC ETH SOL
"""
