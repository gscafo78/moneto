"""Test delle funzioni pure di allineamento Enable Banking (nessun DB richiesto)."""
from datetime import date

from app.services.enablebanking_sync import (
    _descriptions_compatible,
    _eb_description,
    _effective_tokens,
    _is_strong_match,
    _parse_booking_date,
    _window_seconds,
)


class TestEffectiveTokens:
    def test_extracts_significant_tokens(self):
        assert _effective_tokens("Affitto dicembre 2026") == {"AFFITTO", "DICEMBRE"}

    def test_drops_numbers_and_short_tokens(self):
        assert _effective_tokens("Coop 23,50") == {"COOP"}
        assert _effective_tokens("POS 123") == set()

    def test_drops_generic_banking_tokens(self):
        assert _effective_tokens("PAGAMENTO POS 123456") == set()
        assert _effective_tokens("DISPOSIZIONE SEPA") == set()

    def test_generic_token_does_not_hide_meaningful_one(self):
        assert _effective_tokens("BONIFICO AFFITTO") == {"AFFITTO"}

    def test_none_and_empty(self):
        assert _effective_tokens(None) == set()
        assert _effective_tokens("") == set()


class TestDescriptionsCompatible:
    def test_shared_token_is_compatible(self):
        assert _descriptions_compatible("Affitto", "AFFITTO MARIO ROSSI") is True

    def test_empty_note_is_compatible_weak(self):
        assert _descriptions_compatible(None, "ENEL") is True
        assert _descriptions_compatible("", "ENEL") is True

    def test_generic_description_is_compatible_weak(self):
        # "PAGAMENTO POS" non ha token significativi → match debole
        assert _descriptions_compatible("Affitto", "PAGAMENTO POS 123") is True

    def test_disjoint_tokens_incompatible(self):
        assert _descriptions_compatible("Palestra", "ENEL BOLLICINE") is False


class TestStrongMatch:
    def test_strong_when_both_have_tokens(self):
        assert _is_strong_match("Affitto", "AFFITTO ROSSI") is True

    def test_weak_when_one_side_empty(self):
        assert _is_strong_match(None, "ENEL") is False

    def test_weak_when_generic_only(self):
        assert _is_strong_match("Affitto", "PAGAMENTO POS") is False

    def test_windows(self):
        assert _window_seconds(True) == 3 * 86400
        assert _window_seconds(False) == 1 * 86400


class TestEbDescription:
    def test_remittance_information_deduped(self):
        tx = {
            "remittance_information": ["CAUSALE X", "CAUSALE X", "AFFITTO"],
            "credit_debit_indicator": "DBIT",
        }
        assert _eb_description(tx) == "CAUSALE X / AFFITTO"

    def test_falls_back_to_bank_transaction_code(self):
        tx = {"bank_transaction_code": {"description": "ADDEBITO CANONE"}, "credit_debit_indicator": "DBIT"}
        assert _eb_description(tx) == "ADDEBITO CANONE"

    def test_expense_uses_creditor_name(self):
        tx = {"creditor": {"name": "ENEL"}, "credit_debit_indicator": "DBIT"}
        assert _eb_description(tx) == "ENEL"

    def test_income_uses_debtor_name(self):
        tx = {"debtor": {"name": "ACME SRL"}, "credit_debit_indicator": "CRDT"}
        assert _eb_description(tx) == "ACME SRL"

    def test_reference_and_entry_fallbacks(self):
        assert _eb_description({"reference_number": "REF123", "credit_debit_indicator": "DBIT"}) == "REF123"
        assert _eb_description({"entry_reference": "ENT9", "credit_debit_indicator": "DBIT"}) == "ENT9"

    def test_final_fallback(self):
        assert _eb_description({"credit_debit_indicator": "DBIT"}) == "Transazione Enable Banking"


class TestParseBookingDate:
    def test_booking_date_preferred(self):
        tx = {"booking_date": "2026-12-01", "value_date": "2026-12-02"}
        assert _parse_booking_date(tx) == date(2026, 12, 1)

    def test_falls_back_to_value_then_transaction_date(self):
        assert _parse_booking_date({"value_date": "2026-12-02"}) == date(2026, 12, 2)
        assert _parse_booking_date({"transaction_date": "2026-12-03"}) == date(2026, 12, 3)

    def test_invalid_dates_are_skipped(self):
        assert _parse_booking_date({"booking_date": "not-a-date", "value_date": "2026-12-02"}) == date(2026, 12, 2)

    def test_missing_returns_none(self):
        assert _parse_booking_date({}) is None