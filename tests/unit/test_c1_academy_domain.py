from datetime import date

import pytest

from products.c1_academy.domain import (
    ReviewState,
    calculate_exam_score,
    schedule_review,
)


def test_exam_score_supports_correct_incorrect_and_blank_answers() -> None:
    result = calculate_exam_score(
        [True, False, None, True],
        points_per_correct=1.0,
        penalty_per_incorrect=0.25,
    )

    assert result.correct == 2
    assert result.incorrect == 1
    assert result.unanswered == 1
    assert result.raw_score == 1.75
    assert result.maximum_score == 4.0


def test_exam_score_does_not_assume_penalty() -> None:
    result = calculate_exam_score([True, False, None])

    assert result.raw_score == 1.0
    assert result.maximum_score == 3.0


def test_exam_score_caps_at_configured_maximum() -> None:
    result = calculate_exam_score([True, True], maximum_score=1.5)

    assert result.raw_score == 1.5
    assert result.maximum_score == 1.5


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"points_per_correct": -1}, "points_per_correct"),
        ({"penalty_per_incorrect": -0.1}, "penalty_per_incorrect"),
        ({"maximum_score": -1}, "maximum_score"),
    ],
)
def test_exam_score_rejects_negative_configuration(
    kwargs: dict[str, float], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        calculate_exam_score([True], **kwargs)


def test_first_successful_review_is_due_tomorrow() -> None:
    result = schedule_review(ReviewState(), quality=4, reviewed_on=date(2026, 12, 2))

    assert result.repetitions == 1
    assert result.interval_days == 1
    assert result.due_date == date(2026, 12, 3)


def test_second_successful_review_uses_six_day_interval() -> None:
    state = ReviewState(repetitions=1, interval_days=1)
    result = schedule_review(state, quality=4, reviewed_on=date(2026, 12, 2))

    assert result.repetitions == 2
    assert result.interval_days == 6
    assert result.due_date == date(2026, 12, 8)


def test_failed_review_resets_repetition_sequence() -> None:
    state = ReviewState(repetitions=5, interval_days=30, ease_factor=2.2)
    result = schedule_review(state, quality=2, reviewed_on=date(2026, 12, 2))

    assert result.repetitions == 0
    assert result.interval_days == 1
    assert result.due_date == date(2026, 12, 3)


@pytest.mark.parametrize("quality", [-1, 6])
def test_review_rejects_invalid_quality(quality: int) -> None:
    with pytest.raises(ValueError, match="quality"):
        schedule_review(ReviewState(), quality=quality, reviewed_on=date.today())


def test_review_rejects_invalid_state() -> None:
    with pytest.raises(ValueError, match="ease_factor"):
        schedule_review(
            ReviewState(ease_factor=1.0), quality=4, reviewed_on=date.today()
        )
