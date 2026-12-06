"""Ventana de historial estable: mismo resultado que la deslizante mientras cabe, inicio fijo
entre turnos después, y nunca por encima del presupuesto."""

import random

import pytest

from products.personal_ai.history import stable_window_start


def sliding_start(lengths: list[int], max_messages: int, max_chars: int | None) -> int:
    """Comportamiento anterior: los más recientes hacia atrás hasta llenar el presupuesto."""
    start, used = len(lengths), 0
    for index in range(len(lengths) - 1, max(-1, len(lengths) - 1 - max_messages), -1):
        used += lengths[index]
        if max_chars is not None and used > max_chars and start < len(lengths):
            break
        start = index
    return start if lengths else 0


def random_conversation(rng: random.Random, turns: int) -> list[int]:
    return [rng.choice((5, 40, 200, 900, 3000, 9000)) for _ in range(turns)]


def test_short_conversation_is_sent_whole_like_before() -> None:
    lengths = [100, 300, 80, 500]
    assert stable_window_start(lengths, 12, 8000) == 0 == sliding_start(lengths, 12, 8000)
    assert stable_window_start([], 12, 8000) == 0


@pytest.mark.parametrize("max_chars", [None, 50, 2000, 8000])
def test_identical_to_sliding_window_until_the_first_overflow(max_chars: int | None) -> None:
    rng = random.Random(7)
    for _ in range(300):
        lengths = random_conversation(rng, rng.randint(0, 30))
        for end in range(len(lengths) + 1):
            if sliding_start(lengths[:end], 12, max_chars) != 0:
                break  # a partir de aquí la ventana anterior ya deslizaba
            assert stable_window_start(lengths[:end], 12, max_chars) == 0


@pytest.mark.parametrize("max_chars", [None, 50, 2000, 8000])
def test_window_never_exceeds_the_budget(max_chars: int | None) -> None:
    rng = random.Random(11)
    for _ in range(300):
        lengths = random_conversation(rng, rng.randint(1, 60))
        start = stable_window_start(lengths, 12, max_chars)
        window = lengths[start:]
        assert 1 <= len(window) <= 12
        if max_chars is not None and len(window) > 1:
            assert sum(window) <= max_chars


# Reducción mínima de invalidaciones de caché frente a la ventana deslizante. Con un presupuesto
# pequeño respecto al tamaño de los mensajes, la mitad del presupuesto deja pocos mensajes y los
# saltos son más frecuentes; con el valor por defecto (8000) la reducción medida es de ~6,8x.
@pytest.mark.parametrize(("max_chars", "min_ratio"), [(None, 6), (2000, 2), (8000, 6)])
def test_start_only_moves_forward_and_much_less_often_than_sliding(
    max_chars: int | None, min_ratio: int
) -> None:
    rng = random.Random(23)
    stable_moves = sliding_moves = 0
    for _ in range(100):
        lengths = [rng.choice((60, 150, 400, 900)) for _ in range(80)]
        previous_stable = previous_sliding = 0
        for end in range(1, len(lengths) + 1):
            stable = stable_window_start(lengths[:end], 12, max_chars)
            sliding = sliding_start(lengths[:end], 12, max_chars)
            assert stable >= previous_stable  # nunca vuelve atrás
            stable_moves += stable != previous_stable
            sliding_moves += sliding != previous_sliding
            previous_stable, previous_sliding = stable, sliding
    # Cada movimiento del inicio invalida la caché del historial.
    assert stable_moves * min_ratio < sliding_moves


def test_message_count_limit_alone_keeps_a_stable_start() -> None:
    lengths = [10] * 40
    starts = [stable_window_start(lengths[:end], 12, None) for end in range(1, 41)]
    # 12 mensajes caben; al llegar al 13 se salta a 6 y se mantiene durante 6 turnos más.
    assert starts[:12] == [0] * 12
    assert starts[12:19] == [7] * 7
    assert starts[19] > 7


def test_single_message_larger_than_budget_is_still_sent() -> None:
    assert stable_window_start([100, 50_000], 12, 8000) == 1


def test_rejects_an_empty_message_limit() -> None:
    with pytest.raises(ValueError):
        stable_window_start([1], 0, None)
