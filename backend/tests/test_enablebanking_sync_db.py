"""Test della sincronizzazione completa su DB (SQLite in memoria) con banca finta.

Gli indici unici delle migrazioni 005/012/013 vengono ricreati qui: sono loro a
far emergere i doppioni."""
import asyncio
import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import DateTime, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.types import TypeDecorator

import app.models  # noqa: F401
from app.db.base import Base
from app.models.account import Account
from app.models.bank_connection import BankConnection, BankLinkedAccount
from app.models.transaction import Transaction
from app.models.user import User
from app.services import enablebanking_sync as sync_module


class _AwareDateTime(TypeDecorator):
    """SQLite perde il fuso orario: lo ripristina come farebbe PostgreSQL."""
    impl = DateTime
    cache_ok = True

    def process_result_value(self, value, dialect):
        return value.replace(tzinfo=timezone.utc) if value and not value.tzinfo else value


@pytest.fixture(autouse=True)
def _aware_dates(monkeypatch):
    monkeypatch.setattr(Transaction.__table__.c.date, "type", _AwareDateTime())


class FakeBank:
    def __init__(self, transactions):
        self.transactions = transactions

    async def get_transactions(self, *args, **kwargs):
        return self.transactions, False

    async def get_balances(self, uid):
        return []


def bank_tx(ref, amount="12.50", description="ESSELUNGA MILANO", **extra):
    return {
        "entry_reference": ref,
        "status": "BOOK",
        "credit_debit_indicator": "DBIT",
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "booking_date": date.today().isoformat(),
        "remittance_information": [description],
        **extra,
    }


def run(scenario):
    async def main():
        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            for column in ("external_id", "import_hash"):
                await conn.execute(text(
                    f"CREATE UNIQUE INDEX test_{column} ON transactions(account_id, {column}) "
                    f"WHERE {column} IS NOT NULL"
                ))
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as db:
                await scenario(db)
        finally:
            await engine.dispose()

    asyncio.run(main())


async def make_connection(db, email="a@example.com", accounts=1, last_sync_at=None):
    user = User(id=uuid.uuid4(), email=email, hashed_password="x")
    connection = BankConnection(
        id=uuid.uuid4(), user_id=user.id, name="n", aspsp_name="b",
        aspsp_country="IT", status="active", session_id="s",
    )
    db.add_all([user, connection])
    created = []
    for _ in range(accounts):
        account = Account(id=uuid.uuid4(), user_id=user.id, name="c", currency="EUR", opening_balance=0)
        db.add(account)
        await db.flush()
        db.add(BankLinkedAccount(
            connection_id=connection.id, user_id=user.id, account_id=account.id,
            eb_account_uid=str(uuid.uuid4()), last_sync_at=last_sync_at,
        ))
        created.append(account)
    await db.commit()
    return user, connection, created


async def add_manual(db, user, account, **extra):
    db.add(Transaction(
        user_id=user.id, account_id=account.id, amount=12.50, type="expense",
        note="Esselunga", date=datetime.now(timezone.utc), **extra,
    ))
    await db.commit()


async def rows(db):
    return list((await db.execute(select(Transaction))).scalars())


async def sync(db, connection, transactions):
    return await sync_module.sync_connection(db, connection, FakeBank(transactions))


def test_aligned_manual_entry_is_not_reimported():
    async def scenario(db):
        user, connection, [account] = await make_connection(db)
        await add_manual(db, user, account)
        assert (await sync(db, connection, [bank_tx("R1")])).aligned == 1
        second = await sync(db, connection, [bank_tx("R1")])
        assert (second.imported, second.skipped_existing) == (0, 1)
        assert len(await rows(db)) == 1

    run(scenario)


@pytest.mark.parametrize("refs", [("R1", "R2"), (None, None), ("SAME", "SAME")])
def test_identical_purchases_are_all_imported_once(refs):
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        batch = [bank_tx(ref) for ref in refs]
        first = await sync(db, connection, batch)
        assert (first.imported, first.errors) == (2, [])
        second = await sync(db, connection, batch)
        assert (second.imported, second.skipped_existing) == (0, 2)
        assert len(await rows(db)) == 2

    run(scenario)


def test_identical_purchase_arriving_later_is_imported():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        await sync(db, connection, [bank_tx("R1")])
        later = await sync(db, connection, [bank_tx("R1"), bank_tx("R2")])
        assert (later.imported, later.skipped_existing) == (1, 1)

    run(scenario)


def test_changing_transaction_id_does_not_duplicate():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        await sync(db, connection, [bank_tx("R1", transaction_id="a")])
        await sync(db, connection, [bank_tx("R1", transaction_id="b")])
        assert len(await rows(db)) == 1

    run(scenario)


def test_long_entry_reference_fits_the_column():
    async def scenario(db):
        _, connection, _ = await make_connection(db)
        await sync(db, connection, [bank_tx("X" * 200)])
        [row] = await rows(db)
        assert len(row.external_id) <= 64

    run(scenario)


def test_csv_row_is_aligned_and_second_identical_purchase_imported():
    async def scenario(db):
        user, connection, [account] = await make_connection(db)
        row_hash = sync_module.compute_import_hash(
            str(account.id), date.today(), sync_module.Decimal("12.50"), "ESSELUNGA MILANO"
        )
        await add_manual(db, user, account, source="csv", import_hash=row_hash)
        summary = await sync(db, connection, [bank_tx("R1"), bank_tx("R2")])
        assert (summary.aligned, summary.imported, summary.errors) == (1, 1, [])

    run(scenario)


def test_commit_conflict_does_not_crash_other_accounts(monkeypatch):
    async def scenario(db):
        _, connection, _ = await make_connection(db, accounts=2)
        real_commit, calls = db.commit, []

        async def failing_once():
            calls.append(1)
            if len(calls) == 1:
                raise sync_module.IntegrityError("x", {}, Exception())
            await real_commit()

        monkeypatch.setattr(db, "commit", failing_once)
        summary = await sync(db, connection, [bank_tx("R1")])
        assert summary.imported == 1  # solo il conto andato a buon fine
        assert len(summary.errors) == 1

    run(scenario)


def test_auto_sync_handles_several_connections(monkeypatch):
    async def scenario(db):
        long_ago = datetime(2020, 1, 1, tzinfo=timezone.utc)
        for email in ("a@example.com", "b@example.com"):
            await make_connection(db, email=email, last_sync_at=long_ago)

        async def fake_client(db, user):
            return None, FakeBank([bank_tx("R1")])

        monkeypatch.setattr(sync_module, "get_user_client", fake_client)
        summaries = await sync_module.sync_all_active(db)
        assert [s.get("imported") for s in summaries.values()] == [1, 1]

    run(scenario)


def test_auto_sync_survives_a_failing_connection(monkeypatch):
    async def scenario(db):
        long_ago = datetime(2020, 1, 1, tzinfo=timezone.utc)
        for email in ("a@example.com", "b@example.com"):
            await make_connection(db, email=email, last_sync_at=long_ago)
        calls = []

        async def fake_client(db, user):
            calls.append(1)
            if len(calls) == 1:
                raise sync_module.EnableBankingError("credenziali", status_code=409)
            return None, FakeBank([bank_tx("R1")])

        monkeypatch.setattr(sync_module, "get_user_client", fake_client)
        summaries = await sync_module.sync_all_active(db)
        assert len(summaries) == 2 and len(await rows(db)) == 1

    run(scenario)


def test_auto_sync_waits_for_the_first_manual_sync(monkeypatch):
    async def scenario(db):
        await make_connection(db)

        async def fake_client(db, user):
            return None, FakeBank([bank_tx("R1")])

        monkeypatch.setattr(sync_module, "get_user_client", fake_client)
        await sync_module.sync_all_active(db)
        assert await rows(db) == []

    run(scenario)
