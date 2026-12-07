"""Endpoint per l'integrazione con Enable Banking (enablebanking.com), PER UTENTE.

Ogni utente abilita il servizio e inserisce le proprie credenziali
(app ID + chiave privata dell'app registrata su enablebanking.com) tramite
GET/PUT /settings: la chiave viene cifrata a riposo nel DB e non viene mai
restituita via API. Gli endpoint dati (connessioni, sync…) richiedono
servizio abilitato e credenziali valide: 404 se non abilitato, 409 se
credenziali mancanti.
"""
import uuid
from datetime import timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.crypto import encrypt_secret
from app.core.ratelimit import client_ip
from app.core.security import get_current_user
from app.db.session import get_db
from app.models.account import Account
from app.models.bank_connection import BankConnection, BankLinkedAccount, EnableBankingUserSettings
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.models.user import User
from app.services.enablebanking import (
    EnableBankingError,
    get_redirect_url,
    get_user_client,
    get_user_eb_settings,
    now_utc,
    parse_access_valid_until,
    psu_headers_from,
    validate_private_key,
)
from app.services.enablebanking_sync import sync_connection

router = APIRouter()


def _redirect_target(status: str) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/settings?banking={status}"


def _http_error(exc: EnableBankingError) -> HTTPException:
    return HTTPException(status_code=exc.status_code if exc.status_code in (404, 409) else 502, detail=exc.message)


async def _get_owned_connection(db: AsyncSession, connection_id: str, user: User) -> BankConnection:
    result = await db.execute(
        select(BankConnection).where(BankConnection.id == connection_id, BankConnection.user_id == user.id)
    )
    connection = result.scalar_one_or_none()
    if not connection:
        raise HTTPException(status_code=404, detail="Connessione non trovata")
    return connection


# ── Schemas ────────────────────────────────────────────────────────────────────

class EbSettingsOut(BaseModel):
    enabled: bool
    app_id: Optional[str]
    private_key_set: bool
    country: str
    redirect_url: str


class EbSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    app_id: Optional[str] = None
    private_key: Optional[str] = None


class AspspOut(BaseModel):
    name: str
    country: str


class ConnectRequest(BaseModel):
    aspsp_name: str
    aspsp_country: Optional[str] = None
    name: Optional[str] = None


class ConnectResponse(BaseModel):
    connection_id: str
    auth_url: str


class LinkedAccountOut(BaseModel):
    id: str
    account_id: str
    account_name: str
    iban: Optional[str]
    currency: str
    eb_account_uid: str
    last_balance: Optional[float]
    last_balance_at: Optional[str]
    can_change_account: bool


class LinkedAccountUpdate(BaseModel):
    account_id: uuid.UUID


class ConnectionOut(BaseModel):
    id: str
    name: str
    aspsp_name: str
    aspsp_country: str
    status: str
    access_valid_until: Optional[str]
    last_sync_at: Optional[str]
    last_error: Optional[str]
    created_at: Optional[str]
    linked_accounts: List[LinkedAccountOut]


class SyncResponse(BaseModel):
    imported: int
    aligned: int
    skipped_existing: int
    skipped_not_booked: int
    skipped_currency: int
    errors: List[str]


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _settings_out(user_settings: Optional[EnableBankingUserSettings]) -> EbSettingsOut:
    return EbSettingsOut(
        enabled=bool(user_settings.enabled) if user_settings else False,
        app_id=user_settings.app_id if user_settings else None,
        private_key_set=bool(user_settings.private_key_encrypted) if user_settings else False,
        country=settings.ENABLE_BANKING_COUNTRY,
        redirect_url=get_redirect_url(),
    )


async def _connection_out(db: AsyncSession, connection: BankConnection) -> ConnectionOut:
    links_result = await db.execute(
        select(BankLinkedAccount).where(BankLinkedAccount.connection_id == connection.id)
    )
    links = links_result.scalars().all()

    account_names: dict[str, str] = {}
    if links:
        accounts_result = await db.execute(
            select(Account).where(Account.id.in_([link.account_id for link in links]))
        )
        account_names = {str(a.id): a.name for a in accounts_result.scalars()}

    return ConnectionOut(
        id=str(connection.id),
        name=connection.name,
        aspsp_name=connection.aspsp_name,
        aspsp_country=connection.aspsp_country,
        status=connection.status,
        access_valid_until=_iso(connection.access_valid_until),
        last_sync_at=_iso(connection.last_sync_at),
        last_error=connection.last_error,
        created_at=_iso(connection.created_at),
        linked_accounts=[
            LinkedAccountOut(
                id=str(link.id),
                account_id=str(link.account_id),
                account_name=account_names.get(str(link.account_id), "—"),
                iban=link.iban,
                currency=link.currency or "EUR",
                eb_account_uid=link.eb_account_uid,
                last_balance=float(link.last_balance) if link.last_balance is not None else None,
                last_balance_at=_iso(link.last_balance_at),
                can_change_account=link.last_sync_at is None,
            )
            for link in links
        ],
    )


# ── Collegamento conti bancari ↔ conti Moneto ─────────────────────────────────

def _find_link(links: list[BankLinkedAccount], uid: str, identification_hash: Optional[str],
               iban: Optional[str], currency: str) -> Optional[BankLinkedAccount]:
    """Collegamento già esistente per lo stesso conto bancario. Dopo un nuovo
    consenso `uid` cambia: si confronta l'identification_hash, con l'IBAN (più
    valuta) come ripiego."""
    if identification_hash:
        for link in links:
            if link.identification_hash == identification_hash:
                return link
    for link in links:
        if link.eb_account_uid == uid:
            return link
    if iban:
        for link in links:
            if link.iban == iban and link.currency == currency:
                return link
    return None


async def _link_accounts(db: AsyncSession, client, connection: BankConnection, eb_accounts: list) -> None:
    """Associa i conti della nuova sessione: riusa il conto Moneto già collegato
    (rinnovo del consenso), altrimenti ne crea uno."""
    links_result = await db.execute(
        select(BankLinkedAccount).where(BankLinkedAccount.user_id == connection.user_id)
    )
    links = list(links_result.scalars())
    replaced_connections = set()

    for eb_account in eb_accounts:
        uid = str(eb_account.get("uid") or "")
        if not uid:
            continue
        identification_hash = eb_account.get("identification_hash")
        iban = (eb_account.get("account_id") or {}).get("iban")
        account_name = eb_account.get("name") or "Conto"
        currency = (eb_account.get("currency") or "EUR").upper()[:3]

        link = _find_link(links, uid, identification_hash, iban, currency)
        account = await db.get(Account, link.account_id) if link else None
        if account is None or not account.is_active:
            # Conto nuovo, oppure quello collegato è stato eliminato dall'utente
            account = Account(
                user_id=connection.user_id,
                name=f"{account_name} ••••{iban[-4:]}" if iban else account_name,
                icon="🏦",
                currency=currency,
                opening_balance=0,
            )
            db.add(account)
            await db.flush()
            if link is not None:
                link.account_id = account.id
                link.auto_created = True
                link.last_sync_at = None

        if link is None:
            link = BankLinkedAccount(
                user_id=connection.user_id,
                account_id=account.id,
                auto_created=True,
            )
            db.add(link)
            links.append(link)
        elif link.connection_id != connection.id:
            replaced_connections.add(link.connection_id)

        link.connection_id = connection.id
        link.eb_account_uid = uid
        link.identification_hash = identification_hash or link.identification_hash
        link.iban = iban or link.iban
        link.account_name = account_name
        link.currency = currency

    await db.flush()

    # Le connessioni rimaste senza conti sono superate dalla nuova
    for old_id in replaced_connections - {None}:
        remaining = await db.execute(
            select(BankLinkedAccount.id).where(BankLinkedAccount.connection_id == old_id).limit(1)
        )
        old = await db.get(BankConnection, old_id)
        if old is None or remaining.first() is not None:
            continue
        if old.session_id and old.session_id != connection.session_id:
            await client.delete_session(old.session_id)  # best-effort
        await db.delete(old)


# ── Impostazioni per utente (abilitazione + credenziali) ──────────────────────

@router.get("/settings", response_model=EbSettingsOut)
async def get_settings(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Stato dell'integrazione per l'utente corrente: abilitazione, app ID
    (la chiave privata non viene mai restituita, solo se è presente)."""
    user_settings = await get_user_eb_settings(db, user.id)
    return _settings_out(user_settings)


@router.put("/settings", response_model=EbSettingsOut)
async def update_settings(
    data: EbSettingsUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Abilita/disabilita il servizio e salva le credenziali Enable Banking
    dell'utente (app ID + chiave privata PEM, cifrata a riposo)."""
    result = await db.execute(
        select(EnableBankingUserSettings).where(EnableBankingUserSettings.user_id == user.id)
    )
    user_settings = result.scalar_one_or_none()
    if user_settings is None:
        user_settings = EnableBankingUserSettings(user_id=user.id)
        db.add(user_settings)

    if data.enabled is not None:
        user_settings.enabled = data.enabled

    if data.app_id is not None:
        user_settings.app_id = data.app_id.strip() or None

    if data.private_key is not None and data.private_key.strip():
        try:
            validate_private_key(data.private_key)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        user_settings.private_key_encrypted = encrypt_secret(data.private_key.strip())

    await db.commit()
    await db.refresh(user_settings)
    return _settings_out(user_settings)


# ── Banche e connessioni ───────────────────────────────────────────────────────

@router.get("/aspsps", response_model=List[AspspOut])
async def list_aspsps(
    country: Optional[str] = Query(default=None, description="ISO 3166-1 alpha-2, default dal .env"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    try:
        _, client = await get_user_client(db, user)
    except EnableBankingError as exc:
        raise _http_error(exc)
    try:
        aspsps = await client.get_aspsps((country or settings.ENABLE_BANKING_COUNTRY).upper())
    except EnableBankingError as exc:
        raise HTTPException(status_code=502, detail=exc.message)
    return [
        AspspOut(name=str(a.get("name", "")), country=str(a.get("country", "")))
        for a in aspsps
        if a.get("name")
    ]


@router.post("/connect", response_model=ConnectResponse)
async def connect(
    data: ConnectRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Avvia l'autorizzazione AIS verso la banca scelta: restituisce l'URL
    a cui il frontend deve redirectare l'utente."""
    try:
        _, client = await get_user_client(db, user)
    except EnableBankingError as exc:
        raise _http_error(exc)

    state = str(uuid.uuid4())
    connection = BankConnection(
        user_id=user.id,
        name=data.name or data.aspsp_name,
        aspsp_name=data.aspsp_name,
        aspsp_country=(data.aspsp_country or settings.ENABLE_BANKING_COUNTRY).upper(),
        state=state,
        status="pending",
    )
    db.add(connection)
    await db.commit()
    await db.refresh(connection)

    valid_until = now_utc() + timedelta(days=settings.ENABLE_BANKING_CONSENT_DAYS)
    # La banca può consentire meno giorni di quelli configurati
    aspsp = await client.find_aspsp(connection.aspsp_country, connection.aspsp_name)
    max_validity = (aspsp or {}).get("maximum_consent_validity")
    if max_validity:
        valid_until = min(valid_until, now_utc() + timedelta(seconds=int(max_validity) - 60))
    try:
        auth_url = await client.start_authorization(
            connection.aspsp_name,
            connection.aspsp_country,
            state,
            get_redirect_url(),
            valid_until,
        )
    except EnableBankingError as exc:
        await db.delete(connection)
        await db.commit()
        raise HTTPException(status_code=502, detail=exc.message)

    return ConnectResponse(connection_id=str(connection.id), auth_url=auth_url)


@router.get("/callback")
async def callback(
    code: Optional[str] = Query(default=None),
    state: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    error_description: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Redirect della banca al termine dell'autorizzazione (chiamato dal
    browser dell'utente, senza sessione Moneto: la sicurezza poggia sullo
    `state` monouso generato dal backend)."""
    if not state:
        return RedirectResponse(_redirect_target("error"))
    result = await db.execute(select(BankConnection).where(BankConnection.state == state))
    connection = result.scalar_one_or_none()
    if connection is None:
        return RedirectResponse(_redirect_target("error"))

    # Monouso: lo state non deve poter essere riutilizzato
    connection.state = None

    if error or not code:
        connection.status = "error"
        connection.last_error = error_description or error or "Autorizzazione annullata dall'utente"
        await db.commit()
        return RedirectResponse(_redirect_target("error"))

    user = await db.get(User, connection.user_id)
    if user is None:
        await db.commit()
        return RedirectResponse(_redirect_target("error"))

    try:
        _, client = await get_user_client(db, user)
        session = await client.authorize_session(code)
    except EnableBankingError as exc:
        connection.status = "error"
        connection.last_error = exc.message
        await db.commit()
        return RedirectResponse(_redirect_target("error"))

    connection.session_id = session.get("session_id")
    connection.status = "active"
    connection.access_valid_until = parse_access_valid_until((session.get("access") or {}).get("valid_until"))
    connection.last_error = None

    await _link_accounts(db, client, connection, session.get("accounts", []))

    await db.commit()
    return RedirectResponse(_redirect_target("connected"))


@router.get("/connections", response_model=List[ConnectionOut])
async def list_connections(
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(BankConnection).where(BankConnection.user_id == user.id).order_by(BankConnection.created_at)
    )
    connections = result.scalars().all()
    return [await _connection_out(db, c) for c in connections]


@router.post("/connections/{connection_id}/sync", response_model=SyncResponse)
async def sync(
    connection_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Sincronizza ora i conti di una connessione, allineando le transazioni
    bancarie con inserimenti manuali, import CSV e ricorrenze."""
    connection = await _get_owned_connection(db, connection_id, user)
    try:
        _, client = await get_user_client(db, user)
    except EnableBankingError as exc:
        raise _http_error(exc)
    available = psu_headers_from(client_ip(request), request.headers)
    if available:
        await client.use_psu_headers(connection.aspsp_country, connection.aspsp_name, available)
    try:
        summary = await sync_connection(db, connection, client)
    except EnableBankingError as exc:
        raise _http_error(exc)
    return SyncResponse(**summary.as_dict())


@router.patch("/connections/{connection_id}/accounts/{link_id}", response_model=ConnectionOut)
async def set_linked_account(
    connection_id: uuid.UUID,
    link_id: uuid.UUID,
    data: LinkedAccountUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Sceglie in quale conto Moneto importare un conto bancario. Possibile solo
    prima della prima sincronizzazione: dopo, i movimenti sono già nel conto."""
    connection = await _get_owned_connection(db, connection_id, user)
    link = (await db.execute(
        select(BankLinkedAccount).where(
            BankLinkedAccount.id == link_id,
            BankLinkedAccount.connection_id == connection.id,
        )
    )).scalar_one_or_none()
    if link is None:
        raise HTTPException(status_code=404, detail="Conto collegato non trovato")
    if data.account_id == link.account_id:
        return await _connection_out(db, connection)
    if link.last_sync_at is not None:
        raise HTTPException(status_code=409, detail="Conto già sincronizzato: non si può più cambiare")

    target = await db.get(Account, data.account_id)
    if target is None or target.user_id != user.id or not target.is_active:
        raise HTTPException(status_code=404, detail="Conto non trovato")
    if target.currency != link.currency:
        raise HTTPException(status_code=409, detail="La valuta del conto non corrisponde a quella bancaria")
    taken = await db.execute(
        select(BankLinkedAccount.id).where(BankLinkedAccount.account_id == target.id).limit(1)
    )
    if taken.first() is not None:
        raise HTTPException(status_code=409, detail="Conto già collegato a un altro conto bancario")

    previous = await db.get(Account, link.account_id)
    # Trasferimenti creati dalla sync degli altri conti: seguono il conto scelto
    for column in (Transaction.account_id, Transaction.to_account_id):
        await db.execute(
            update(Transaction)
            .where(column == link.account_id, Transaction.type == "transfer",
                   Transaction.source == "enable_banking")
            .values({column.key: target.id})
        )
    if link.auto_created and previous is not None and await _is_unused(db, previous.id):
        previous.is_active = False  # il conto vuoto creato dal collegamento
    link.account_id = target.id
    link.auto_created = False
    await db.commit()
    return await _connection_out(db, connection)


async def _is_unused(db: AsyncSession, account_id) -> bool:
    for query in (
        select(Transaction.id).where(
            or_(Transaction.account_id == account_id, Transaction.to_account_id == account_id)
        ),
        select(RecurringTransaction.id).where(RecurringTransaction.account_id == account_id),
    ):
        if (await db.execute(query.limit(1))).first() is not None:
            return False
    return True


@router.delete("/connections/{connection_id}", status_code=204)
async def disconnect(
    connection_id: str,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Disconnette la banca (chiude il consenso lato Enable Banking quando
    possibile). I conti Moneto e le transazioni già importate restano."""
    connection = await _get_owned_connection(db, connection_id, user)
    if connection.session_id:
        try:
            _, client = await get_user_client(db, user)
            await client.delete_session(connection.session_id)
        except EnableBankingError:
            pass  # chiusura consenso best-effort: il disconnect non deve fallire
    await db.delete(connection)
    await db.commit()