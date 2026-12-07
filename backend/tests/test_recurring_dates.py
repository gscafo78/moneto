"""Test delle date di ricorrenza (funzioni pure, nessun DB)."""
from datetime import date

from app.models.recurring_transaction import RecurringTransaction
from app.services.recurring import (
    MAX_OCCURRENCES_PER_RUN,
    next_raw_date,
    projected_occurrences_in_range,
)


def _rt(frequency: str, start: date, last_run: date | None = None, end: date | None = None) -> RecurringTransaction:
    return RecurringTransaction(
        frequency=frequency,
        start_date=start,
        last_run_date=last_run,
        end_date=end,
        amount=100,
        type="expense",
    )


class TestNextRawDate:
    def test_first_occurrence_is_start_date(self):
        assert next_raw_date(_rt("monthly", date(2026, 1, 15))) == date(2026, 1, 15)

    def test_monthly_advances_one_month(self):
        rt = _rt("monthly", date(2026, 1, 15), last_run=date(2026, 1, 15))
        assert next_raw_date(rt) == date(2026, 2, 15)

    def test_weekly_advances_seven_days(self):
        rt = _rt("weekly", date(2026, 1, 5), last_run=date(2026, 1, 5))
        assert next_raw_date(rt) == date(2026, 1, 12)

    def test_bimonthly_and_quarterly(self):
        rt = _rt("bimonthly", date(2026, 1, 1), last_run=date(2026, 1, 1))
        assert next_raw_date(rt) == date(2026, 3, 1)
        rt = _rt("quarterly", date(2026, 1, 1), last_run=date(2026, 1, 1))
        assert next_raw_date(rt) == date(2026, 4, 1)

    def test_end_date_stops_recurrence(self):
        rt = _rt("monthly", date(2026, 1, 15), last_run=date(2026, 3, 15), end=date(2026, 3, 15))
        assert next_raw_date(rt) is None

    def test_last_occurrence_on_end_date_is_included(self):
        rt = _rt("monthly", date(2026, 1, 15), last_run=date(2026, 2, 15), end=date(2026, 3, 15))
        assert next_raw_date(rt) == date(2026, 3, 15)


class TestProjectedOccurrences:
    def test_only_future_occurrences_within_range(self):
        rt = _rt("monthly", date(2026, 1, 15))
        occurrences = projected_occurrences_in_range(rt, date(2026, 6, 1), date(2026, 8, 31), today=date(2026, 6, 20))
        # il 15 giugno è già passato rispetto a "today"; il 15 agosto 2026 è
        # sabato + Ferragosto → spostato a lunedì 17
        assert occurrences == [date(2026, 7, 15), date(2026, 8, 17)]

    def test_weekend_shifted_to_monday(self):
        # 2026-06-06 è sabato → primo giorno lavorativo lunedì 8 giugno
        rt = _rt("monthly", date(2026, 6, 6))
        occurrences = projected_occurrences_in_range(rt, date(2026, 6, 1), date(2026, 6, 30), today=date(2026, 6, 1))
        assert occurrences == [date(2026, 6, 8)]

    def test_occurrence_beyond_end_excluded(self):
        rt = _rt("monthly", date(2026, 1, 15), end=date(2026, 6, 15))
        occurrences = projected_occurrences_in_range(rt, date(2026, 6, 1), date(2026, 12, 31), today=date(2026, 6, 1))
        assert occurrences == [date(2026, 6, 15)]


class TestRunCap:
    def test_cap_is_positive_and_bounded(self):
        assert 0 < MAX_OCCURRENCES_PER_RUN <= 1000