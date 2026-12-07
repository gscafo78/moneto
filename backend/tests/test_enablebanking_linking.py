"""Rinnovo del consenso (stesso conto, uid nuovo) e scelta del conto Moneto."""
from datetime import datetime, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.endpoints import enablebanking as api
from app.models.account import Account
from app.models.bank_connection import BankConnection, BankLinkedAccount
from app.models.transaction import Transaction
from app.models.user import User
from tests.test_enablebanking_sync_db import (  # noqa: F401 — fixture inclusa
    _aware_dates,
    add_manual,
    bank_tx,
    make_connection,
    rows,
    run,
    sync,
)


def eb_account(uid, identification_hash="HASH-1", iban="IT00X1234"):
    return {
        "uid": uid,
        "identification_hash": identification_hash,
        "account_id": {"iban": iban},
        "currency": "EUR",
        "name": "Conto",
    }


async def authorize(db, monkeypatch, user, accounts, state):
    """Esegue il callback della banca per una nuova autorizzazione."""
    db.add(BankConnection(
        user_id=user.id, name="n", aspsp_name="b", aspsp_country="IT",
        state=state, status="pending",
    ))
    await db.commit()

    class Client:
        async def authorize_session(self, code):
            return {"session_id": f"session-{state}", "accounts": accounts, "access": {}}

        async def delete_session(self, session_id):
            pass

    async def fake_client(db, user):
        return None, Client()

    monkeypatch.setattr(api, "get_user_client", fake_client)
    await api.callback(code="c", state=state, error=None, error_description=None, db=db)


async def make_user(db):
    user = User(email="a@example.com", hashed_password="x")
    db.add(user)
    await db.commit()
    return user


async def all_of(db, model):
    return list((await db.execute(select(model))).scalars())


@pytest.mark.parametrize("second", [
    eb_account("uid-2"),                              # stesso identification_hash
    eb_account("uid-2", identification_hash=None),    # ripiego sull'IBAN
])
def test_renewed_consent_reuses_account(monkeypatch, second):
    async def scenario(db):
        user = await make_user(db)
        await authorize(db, monkeypatch, user, [eb_account("uid-1")], "s1")
        [connection] = await all_of(db, BankConnection)
        await sync(db, connection, [bank_tx("R1")])

        await authorize(db, monkeypatch, user, [second], "s2")

        [account] = await all_of(db, Account)
        [link] = await all_of(db, BankLinkedAccount)
        [renewed] = await all_of(db, BankConnection)  # la vecchia, vuota, sparisce
        assert (link.account_id, link.eb_account_uid) == (account.id, "uid-2")
        assert link.connection_id == renewed.id and link.last_sync_at is not None
        assert (await sync(db, renewed, [bank_tx("R1")])).imported == 0

    run(scenario)


def test_different_account_is_not_merged(monkeypatch):
    async def scenario(db):
        user = await make_user(db)
        await authorize(db, monkeypatch, user, [eb_account("uid-1")], "s1")
        await authorize(db, monkeypatch, user, [eb_account("uid-2", "HASH-2", "IT99Y9999")], "s2")
        assert len(await all_of(db, BankLinkedAccount)) == 2

    run(scenario)


def test_deleted_account_is_replaced_on_reconnect(monkeypatch):
    async def scenario(db):
        user = await make_user(db)
        await authorize(db, monkeypatch, user, [eb_account("uid-1")], "s1")
        [old] = await all_of(db, Account)
        old.is_active = False
        await db.commit()
        await authorize(db, monkeypatch, user, [eb_account("uid-2")], "s2")
        [link] = await all_of(db, BankLinkedAccount)
        assert link.account_id != old.id and link.last_sync_at is None

    run(scenario)


async def choose(db, user, account_id):
    [link] = await all_of(db, BankLinkedAccount)
    await api.set_linked_account(
        link.connection_id, link.id,
        api.LinkedAccountUpdate(account_id=account_id), db=db, user=user,
    )
    return link


def test_choosing_existing_account_aligns_manual_entries(monkeypatch):
    async def scenario(db):
        user = await make_user(db)
        existing = Account(user_id=user.id, name="Mio conto", currency="EUR", opening_balance=0)
        db.add(existing)
        await db.commit()
        await add_manual(db, user, existing)
        await authorize(db, monkeypatch, user, [eb_account("uid-1")], "s1")

        link = await choose(db, user, existing.id)

        assert link.account_id == existing.id
        assert [a.name for a in await all_of(db, Account) if a.is_active] == ["Mio conto"]
        [connection] = await all_of(db, BankConnection)
        assert (await sync(db, connection, [bank_tx("R1")])).aligned == 1
        assert len(await rows(db)) == 1

    run(scenario)


@pytest.mark.parametrize("case", ["other_user", "currency", "already_synced", "already_linked"])
def test_choosing_account_is_refused(monkeypatch, case):
    async def scenario(db):
        user = await make_user(db)
        await authorize(db, monkeypatch, user, [eb_account("uid-1")], "s1")
        [connection] = await all_of(db, BankConnection)
        if case == "other_user":
            _, _, [target] = await make_connection(db, email="b@example.com")
        elif case == "already_linked":
            await authorize(db, monkeypatch, user, [eb_account("uid-9", "HASH-9", "IT9")], "s9")
            target = (await all_of(db, Account))[-1]
        else:
            target = Account(user_id=user.id, name="t", currency="USD" if case == "currency" else "EUR")
            db.add(target)
            await db.commit()
        if case == "already_synced":
            await sync(db, connection, [])
        link = next(x for x in await all_of(db, BankLinkedAccount) if x.eb_account_uid == "uid-1")
        before = link.account_id
        with pytest.raises(HTTPException):
            await api.set_linked_account(
                connection.id, link.id,
                api.LinkedAccountUpdate(account_id=target.id), db=db, user=user,
            )
        assert link.account_id == before

    run(scenario)


def test_choosing_account_moves_transfers_made_by_other_syncs(monkeypatch):
    async def scenario(db):
        user = await make_user(db)
        existing = Account(user_id=user.id, name="Mio", currency="EUR", opening_balance=0)
        source = Account(user_id=user.id, name="Altro", currency="EUR", opening_balance=0)
        db.add_all([existing, source])
        await db.commit()
        await authorize(db, monkeypatch, user, [eb_account("uid-1")], "s1")
        [link] = await all_of(db, BankLinkedAccount)
        db.add(Transaction(
            user_id=user.id, account_id=source.id, to_account_id=link.account_id,
            amount=5, type="transfer", source="enable_banking", date=datetime.now(timezone.utc),
        ))
        await db.commit()
        await choose(db, user, existing.id)
        [row] = await rows(db)
        await db.refresh(row)
        assert row.to_account_id == existing.id

    run(scenario)
