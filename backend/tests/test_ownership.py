"""Un utente non può scrivere su conti o categorie di un altro utente."""
import uuid
from datetime import date

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.v1.endpoints import csv_import, recurring, transactions
from app.models.account import Account
from app.models.category import Category
from app.models.recurring_transaction import RecurringTransaction
from app.models.user import User
from tests.test_enablebanking_sync_db import _aware_dates, rows, run  # noqa: F401


async def world(db):
    """Due utenti, ciascuno con due conti e una categoria."""
    people = []
    for email in ("me@example.com", "other@example.com"):
        user = User(id=uuid.uuid4(), email=email, hashed_password="x")
        accounts = [Account(id=uuid.uuid4(), user_id=user.id, name=n, currency="EUR") for n in "ab"]
        category = Category(id=uuid.uuid4(), user_id=user.id, name="c", type="expense")
        db.add_all([user, *accounts, category])
        people.append((user, accounts, category))
    await db.commit()
    return people


FOREIGN = ["account_id", "to_account_id", "category_id"]


def foreign_value(field, other):
    _, accounts, category = other
    return str(category.id if field == "category_id" else accounts[0].id)


def tx_data(me, **overrides):
    _, accounts, category = me
    data = dict(account_id=str(accounts[0].id), category_id=str(category.id), amount=5, type="expense")
    if overrides.get("to_account_id"):
        data["type"] = "transfer"
    return data | overrides


@pytest.mark.parametrize("field", FOREIGN)
def test_create_transaction_refuses_foreign_ids(field):
    async def scenario(db):
        me, other = await world(db)
        data = transactions.TransactionCreate(**tx_data(me, **{field: foreign_value(field, other)}))
        with pytest.raises(HTTPException) as error:
            await transactions.create_transaction(data, db=db, user=me[0])
        assert error.value.status_code == 404
        assert await rows(db) == []

    run(scenario)


@pytest.mark.parametrize("field", FOREIGN)
def test_update_transaction_refuses_foreign_ids(field):
    async def scenario(db):
        me, other = await world(db)
        await transactions.create_transaction(
            transactions.TransactionCreate(**tx_data(me)), db=db, user=me[0]
        )
        [row] = await rows(db)
        before = (row.account_id, row.to_account_id, row.category_id)
        data = transactions.TransactionUpdate(**{field: foreign_value(field, other)})
        with pytest.raises(HTTPException):
            await transactions.update_transaction(row.id, data, db=db, user=me[0])
        await db.refresh(row)
        assert (row.account_id, row.to_account_id, row.category_id) == before

    run(scenario)


def test_own_ids_still_work():
    async def scenario(db):
        me, _ = await world(db)
        user, (first, second), _ = me
        data = transactions.TransactionCreate(**tx_data(me, to_account_id=str(second.id)))
        await transactions.create_transaction(data, db=db, user=user)
        [row] = await rows(db)
        update = transactions.TransactionUpdate(
            account_id=str(second.id), to_account_id=str(first.id), category_id=None
        )
        out = await transactions.update_transaction(row.id, update, db=db, user=user)
        assert (out.account_id, out.to_account_id, out.category_id) == (str(second.id), str(first.id), None)

    run(scenario)


def test_malformed_id_is_not_found():
    async def scenario(db):
        me, _ = await world(db)
        data = transactions.TransactionCreate(**tx_data(me, account_id="abc"))
        with pytest.raises(HTTPException) as error:
            await transactions.create_transaction(data, db=db, user=me[0])
        assert error.value.status_code == 404

    run(scenario)


@pytest.mark.parametrize("field", ["account_id", "category_id"])
def test_recurring_refuses_foreign_ids(field):
    async def scenario(db):
        me, other = await world(db)
        user, accounts, category = me
        base = dict(account_id=str(accounts[0].id), category_id=str(category.id), amount=5,
                    type="expense", frequency="monthly", start_date=date(2100, 1, 1))
        bad = {field: foreign_value(field, other)}
        with pytest.raises(HTTPException):
            await recurring.create_recurring(recurring.RecurringCreate(**(base | bad)), db=db, user=user)
        created = await recurring.create_recurring(recurring.RecurringCreate(**base), db=db, user=user)
        with pytest.raises(HTTPException):
            await recurring.update_recurring(
                uuid.UUID(created.id), recurring.RecurringUpdate(**bad), db=db, user=user
            )
        [row] = list((await db.execute(select(RecurringTransaction))).scalars())
        await db.refresh(row)
        assert (row.account_id, row.category_id) == (accounts[0].id, category.id)

    run(scenario)


def test_csv_import_refuses_foreign_category():
    async def scenario(db):
        me, other = await world(db)
        user, accounts, _ = me
        data = csv_import.ImportConfirmRequest(account_id=str(accounts[0].id), rows=[
            csv_import.ImportRowConfirm(date=date(2026, 1, 1), description="x", amount=1,
                                        type="expense", category_id=str(other[2].id), hash="h"),
        ])
        # _get_account riceve una stringa: in SQLite serve l'UUID
        data.account_id = accounts[0].id
        with pytest.raises(HTTPException):
            await csv_import.confirm_mediobanca(data, db=db, user=user)
        assert await rows(db) == []

    run(scenario)
