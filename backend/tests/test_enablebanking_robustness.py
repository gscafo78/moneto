"""Errori API, header PSU, finestra di lettura e trasferimenti tra conti propri."""
import asyncio
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select

from app.models.account import Account
from app.models.bank_connection import BankLinkedAccount
from app.models.transaction import Transaction
from app.services import enablebanking as eb
from app.services.balance import compute_balances
from tests.test_enablebanking_sync_db import (  # noqa: F401 — fixture inclusa
    FakeBank,
    _aware_dates,
    bank_tx,
    make_connection,
    rows,
    run,
    sync,
    sync_module,
)


def test_api_error_uses_documented_fields():
    response = httpx.Response(401, json={"message": "boh", "code": 401, "error": "EXPIRED_SESSION"})
    error = eb._api_error(response)
    assert error.code == "EXPIRED_SESSION" and "Ricollega" in error.message
    other = eb._api_error(httpx.Response(422, json={"message": "Wrong period", "error": "X"}))
    assert other.message == "Enable Banking: Wrong period"


def test_non_rsa_key_is_rejected():
    pem = ec.generate_private_key(ec.SECP256R1()).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    ).decode()
    with pytest.raises(ValueError):
        eb.validate_private_key(pem)
    with pytest.raises(eb.EnableBankingError):
        eb.EnableBankingClient("app", pem)._auth_header()


@pytest.mark.parametrize("ip,sent", [("8.8.8.8", True), ("192.168.1.2", False), ("unknown", False)])
def test_psu_headers_only_for_public_ip(ip, sent):
    assert bool(eb.psu_headers_from(ip, {"user-agent": "x"})) is sent


@pytest.mark.parametrize("required,sent", [(["Psu-Ip-Address"], True), (["Psu-Geo-Location"], False)])
def test_psu_headers_all_required_or_none(required, sent):
    client = eb.EnableBankingClient("app", "key")

    async def aspsps(country):
        return [{"name": "b", "required_psu_headers": required}]

    client.get_aspsps = aspsps
    asyncio.run(client.use_psu_headers("IT", "b", {"Psu-Ip-Address": "8.8.8.8"}))
    assert bool(client.psu_headers) is sent


@pytest.mark.parametrize("error,calls", [("ASPSP_RATE_LIMIT_EXCEEDED", 1), ("OTHER", 3)])
def test_bank_rate_limit_is_not_retried(monkeypatch, error, calls):
    seen = []

    async def request(self, *args, **kwargs):
        seen.append(1)
        return httpx.Response(429, json={"message": "m", "error": error})

    async def no_sleep(_):
        pass

    monkeypatch.setattr(httpx.AsyncClient, "request", request)
    monkeypatch.setattr(eb.asyncio, "sleep", no_sleep)
    client = eb.EnableBankingClient("app", "key")
    client._auth_header = lambda: {}
    with pytest.raises(eb.EnableBankingError):
        asyncio.run(client.get_balances("u"))
    assert len(seen) == calls


class Recording(FakeBank):
    def __init__(self, transactions=(), truncated=False, error=None):
        super().__init__(list(transactions))
        self.truncated, self.error, self.calls = truncated, error, []

    async def get_transactions(self, uid, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.transactions, self.truncated


def test_first_sync_uses_longest_then_seven_days_overlap():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        bank = Recording()
        await sync_module.sync_connection(db, connection, bank)
        await sync_module.sync_connection(db, connection, bank)
        assert [c["strategy"] for c in bank.calls] == ["longest", None]
        assert date.fromisoformat(bank.calls[1]["date_from"]) <= date.today() - timedelta(days=6)

    run(scenario)


def test_truncated_history_is_requested_again():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        bank = Recording(truncated=True)
        await sync_module.sync_connection(db, connection, bank)
        await sync_module.sync_connection(db, connection, bank)
        assert bank.calls[0]["date_from"] == bank.calls[1]["date_from"]

    run(scenario)


def test_failed_sync_keeps_the_error_visible():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        await sync_module.sync_connection(db, connection, Recording(error=eb.EnableBankingError("guasto")))
        assert "guasto" in connection.last_error and connection.last_sync_at is None

    run(scenario)


def test_revoked_session_marks_connection_expired():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        error = eb.EnableBankingError("revocato", code="REVOKED_SESSION")
        with pytest.raises(eb.EnableBankingError):
            await sync_module.sync_connection(db, connection, Recording(error=error))
        assert connection.status == "expired"

    run(scenario)


IBAN_A, IBAN_B = "IT00A", "IT00B"


async def two_linked_accounts(db):
    user, connection, accounts = await make_connection(db, accounts=2)
    links = {x.account_id: x for x in (await db.execute(select(BankLinkedAccount))).scalars()}
    for account, iban in zip(accounts, (IBAN_A, IBAN_B)):
        links[account.id].iban, links[account.id].currency = iban, "EUR"
    await db.commit()
    return user, connection, accounts, [links[a.id].eb_account_uid for a in accounts]


class PerAccount(FakeBank):
    def __init__(self, by_uid):
        self.by_uid = by_uid

    async def get_transactions(self, uid, **kwargs):
        return self.by_uid.get(uid, []), False


def outgoing(**extra):
    return bank_tx("OUT", "100.00", "GIROCONTO", **extra)


def incoming(**extra):
    return bank_tx("IN", "100.00", "BONIFICO RICEVUTO", credit_debit_indicator="CRDT", **extra)


async def assert_single_transfer(db, accounts):
    [row] = await rows(db)
    assert (row.type, row.account_id, row.to_account_id) == ("transfer", accounts[0].id, accounts[1].id)
    balances = await compute_balances(db, [a.id for a in accounts], datetime(2100, 1, 1, tzinfo=timezone.utc))
    assert [balances[a.id] for a in accounts] == [-100, 100]


@pytest.mark.parametrize("out_iban,in_iban", [(True, True), (True, False), (False, True)])
@pytest.mark.parametrize("reverse", [False, True])
def test_own_account_movement_becomes_one_transfer(out_iban, in_iban, reverse):
    async def scenario(db):
        _, connection, accounts, uids = await two_linked_accounts(db)
        out = outgoing(**({"creditor_account": {"iban": IBAN_B}} if out_iban else {}))
        inc = incoming(**({"debtor_account": {"iban": IBAN_A}} if in_iban else {}))
        # Ordine di sync dei due conti invertibile: un conto per volta
        steps = [{uids[0]: [out]}, {uids[1]: [inc]}]
        for step in (steps[::-1] if reverse else steps):
            await sync_module.sync_connection(db, connection, PerAccount(step))
        both = PerAccount({uids[0]: [out], uids[1]: [inc]})
        again = await sync_module.sync_connection(db, connection, both)
        assert (again.imported, again.errors) == (0, [])
        await assert_single_transfer(db, accounts)

    run(scenario)


def test_manual_transfer_is_aligned_on_both_sides():
    async def scenario(db):
        user, connection, accounts, uids = await two_linked_accounts(db)
        db.add(Transaction(
            user_id=user.id, account_id=accounts[0].id, to_account_id=accounts[1].id,
            amount=100, type="transfer", note="Risparmi", date=datetime.now(timezone.utc),
        ))
        await db.commit()
        bank = PerAccount({
            uids[0]: [outgoing(creditor_account={"iban": IBAN_B})],
            uids[1]: [incoming(debtor_account={"iban": IBAN_A})],
        })
        first = await sync_module.sync_connection(db, connection, bank)
        second = await sync_module.sync_connection(db, connection, bank)
        assert (first.aligned, first.imported, second.imported) == (2, 0, 0)
        await assert_single_transfer(db, accounts)

    run(scenario)
