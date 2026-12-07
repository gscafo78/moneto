"""Verifica che gli id di conti e categorie ricevuti dal client siano dell'utente."""
import uuid

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category

_NOT_FOUND = {Account: "Conto non trovato", Category: "Categoria non trovata"}
_FIELDS = {"account_id": Account, "to_account_id": Account, "category_id": Category}


async def check_owned_ids(db: AsyncSession, user_id, data: dict) -> dict:
    """Restituisce `data` con gli id convertiti in UUID. 404 se un id non è
    dell'utente (stessa risposta per id altrui, inesistenti o malformati).

    I valori None restano tali. Conti e categorie eliminati (soft delete) sono
    ammessi: le righe esistenti devono restare modificabili.
    """
    checked = dict(data)
    for field, model in _FIELDS.items():
        value = checked.get(field)
        if value is None:
            continue
        try:
            value_id = uuid.UUID(str(value))
        except ValueError:
            raise HTTPException(status_code=404, detail=_NOT_FOUND[model])
        found = await db.execute(select(model.id).where(model.id == value_id, model.user_id == user_id))
        if found.first() is None:
            raise HTTPException(status_code=404, detail=_NOT_FOUND[model])
        checked[field] = value_id
    return checked
