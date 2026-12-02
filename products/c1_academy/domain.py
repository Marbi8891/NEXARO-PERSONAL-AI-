""""Reglas puras del dominio de C1 Academy.

No depende de FastAPI, base de datos, proveedores IA ni otros productos.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from math import ceil


@dataclass(frozen=True)
class ExamScore:
    correct: int
    incorrect: int
    unanswered: int
    raw_score: float
    maximum_score: float


@dataclass(frozen=True)
class ReviewState:
    repetitions: int = 0
    interval_days: int = 0
    ease_factor: float = 2.5
    due_date: date | None = None


def calculate_exam_score(
    answers: Sequence[bool | None],
    *,
    points_per_correct: float = 1.0,
    penalty_per_incorrect: float = 0.0,
    maximum_score: float | None = None,
) -> ExamScore:
    """Calcula una puntuación configurable; None representa una pregunta en blanco.

    La penalización se expresa como cantidad positiva que se resta por error.
    No se presupone la fórmula de ninguna convocatoria concreta.
    """
    if points_per_correct < 0:
        raise ValueError("points_per_correct no puede ser negativo")
    if penalty_per_incorrect < 0:
        raise ValueError("penalty_per_incorrect no puede ser negativo")
    if maximum_score is not None and maximum_score < 0:
        raise ValueError("maximum_score no puede ser negativo")

    correct = sum(answer is True for answer in answers)
    incorrect = sum(answer is False for answer in answers)
    unanswered = sum(answer is None for answer in answers)
    raw_score = correct * points_per_correct - incorrect * penalty_per_incorrect
    if maximum_score is not None:
        raw_score = min(raw_score, maximum_score)

    return ExamScore(
        correct=correct,
        incorrect=incorrect,
        unanswered=unanswered,
        raw_score=raw_score,
        maximum_score=(
            maximum_score
            if maximum_score is not None
            else len(answers) * points_per_correct
        ),
    )


def schedule_review(
    state: ReviewState,
    *,
    quality: int,
    reviewed_on: date,
) -> ReviewState:
    """Actualiza el intervalo mediante una variante determinista de SM-2.

    quality: 0-5. Calidad menor de 3 reinicia la secuencia; 3-5 aumenta el intervalo.
    El primer repaso exitoso se programa a 1 día y el segundo a 6 días.
    """
    if not 0 <= quality <= 5:
        raise ValueError("quality debe estar entre 0 y 5")
    if state.repetitions < 0 or state.interval_days < 0:
        raise ValueError("repetitions e interval_days no pueden ser negativos")
    if state.ease_factor < 1.3:
        raise ValueError("ease_factor no puede ser inferior a 1.3")

    ease = state.ease_factor + (
        0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)
    )
    ease = max(1.3, ease)

    if quality < 3:
        repetitions = 0
        interval = 1
    elif state.repetitions == 0:
        repetitions = 1
        interval = 1
    elif state.repetitions == 1:
        repetitions = 2
        interval = 6
    else:
        repetitions = state.repetitions + 1
        interval = max(1, ceil(state.interval_days * ease))

    return ReviewState(
        repetitions=repetitions,
        interval_days=interval,
        ease_factor=round(ease, 2),
        due_date=reviewed_on + timedelta(days=interval),
    )
