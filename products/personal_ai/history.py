"""Ventana de historial estable para la caché de prompt del proveedor.

Ollama reutiliza el cálculo de un prompt cuyo comienzo coincide con el de la petición anterior.
Con una ventana deslizante («los N mensajes más recientes»), en cuanto la conversación supera el
presupuesto cambia el mensaje más antiguo enviado en CADA turno: el comienzo del prompt cambia y
el modelo relee todo el historial (medido el 2026-12-06 en un i7-8565U: 40-160 s hasta la
primera palabra frente a 0,4-2 s con la caché).

Aquí el inicio de la ventana solo avanza cuando el historial deja de caber: entonces salta de
golpe para que quede la mitad del presupuesto, y se mantiene fijo durante los turnos
siguientes. Mientras la conversación cabe en el presupuesto, el resultado es idéntico al de la
ventana deslizante (se envía todo).

El inicio se recalcula a partir de las longitudes de los mensajes, sin guardar estado: el mismo
historial da siempre el mismo inicio, y añadir mensajes no lo mueve hasta el siguiente salto.
"""

from collections.abc import Sequence
from itertools import accumulate


def stable_window_start(
    lengths: Sequence[int], max_messages: int, max_chars: int | None = None
) -> int:
    """Índice del primer mensaje que se envía, para mensajes de longitudes `lengths` (del más
    antiguo al más reciente). Límites: `max_messages` mensajes y `max_chars` caracteres. El
    mensaje más reciente se envía siempre, aunque por sí solo supere `max_chars`."""
    if max_messages < 1:
        raise ValueError("max_messages must be at least 1")
    prefix = [0, *accumulate(lengths)]

    def fits(start: int, end: int, messages: int, chars: int | None) -> bool:
        if end - start > messages:
            return False
        return chars is None or prefix[end] - prefix[start] <= chars

    half_messages = max(1, max_messages // 2)
    half_chars = None if max_chars is None else max_chars // 2
    start = 0
    # Se simula la conversación turno a turno: el inicio solo se mueve al desbordarse.
    for end in range(1, len(lengths) + 1):
        if fits(start, end, max_messages, max_chars):
            continue
        start = end - 1  # el más reciente siempre
        while start > 0 and fits(start - 1, end, half_messages, half_chars):
            start -= 1
    return start
