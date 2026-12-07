"""Sincronizzazione dei conti bancari da Enable Banking con allineamento
anti-duplicazione rispetto a inserimenti manuali, import CSV e ricorrenze.

Regole di allineamento (in ordine) per ogni transazione bancaria scaricata:
1. external_id già presente sul conto → già importata o allineata, saltata;
2. import_hash identico a una riga non ancora allineata (import CSV) → stessa
   transazione;
3. "match forte": stessa somma, stesso tipo, entro 3 giorni, con almeno un
   token significativo in comune tra le descrizioni;
4. "match debole": una delle due descrizioni non ha token significativi
   (inserimento manuale senza nota o descrizione bancaria generica) → accettato
   solo entro 1 giorno;
5. altrimenti la transazione bancaria viene importata con
   source="enable_banking".

Con le regole 2-4 la riga esistente viene marcata `reconciled` e RICEVE
l'external_id bancario: è ciò che rende idempotenti le sync successive.
Un movimento verso un altro conto collegato dello stesso utente (IBAN della
controparte) diventa un trasferimento, con un identificativo per ciascun lato.
Due transazioni bancarie identiche restano distinte (vedi `_external_id`).

I candidati al match sono caricati in un solo batch per conto (niente query N+1)
e rimossi dal pool man mano che vengono consumati, così due transazioni bancarie
distinte non possono puntare alla stessa riga manuale.

In direzione opposta, `find_unclaimed_bank_match` viene usata dal job delle
ricorrenze per non generare una transazione ricorrente già pagata e presente
in banca (match non ancora "consumato" da un allineamento).
"""
import hashlib
import logging
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.account import Account
from app.models.bank_connection import BankConnection, BankLinkedAccount
from app.models.category import Category
from app.models.transaction import Transaction
from app.models.user import User
from app.services.csv_import import compute_import_hash, suggest_category_name
from app.services.enablebanking import (
    SESSION_OVER_CODES,
    EnableBankingClient,
    EnableBankingError,
    get_user_client,
    now_utc,
)

logger = logging.getLogger(__name__)

# Finestra massima (giorni) per il match "forte" (descrizioni compatibili)
_STRONG_WINDOW_DAYS = 3
# Finestra per il match "debole" (una descrizione senza token significativi)
_WEAK_WINDOW_DAYS = 1
# Giorni riletti a ogni sync: le banche contabilizzano anche con data passata
_OVERLAP_DAYS = 7

# Token "di servizio" delle descrizioni bancarie: non aiutano a distinguere
# una transazione dall'altra e vengono ignorati nel confronto
_GENERIC_TOKENS = {
    "DISPOSIZIONE", "PAGAMENTO", "ADDEBITO", "ADEBITO", "ACCREDITO",
    "TRANSAZIONE", "BONIFICO", "BONIFICHO", "PRELIEVO", "POS",
    "BANCOMAT", "ANTICIPATA", "ANTICIPATO", "SEPA", "SCT", "SCTIST", "RID",
    "SDD", "CORE", "B2B", "CBI", "PAGANTE", "BENEFICIARIO", "CAUSALE",
    "PAYMENT", "TRANSFER", "DEBIT", "CREDIT", "REF", "RIF", "TRX",
}

_TOKEN_RE = re.compile(r"[^A-Z0-9]+")


@dataclass
class SyncSummary:
    imported: int = 0
    aligned: int = 0
    skipped_existing: int = 0
    skipped_not_booked: int = 0
    skipped_currency: int = 0
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "imported": self.imported,
            "aligned": self.aligned,
            "skipped_existing": self.skipped_existing,
            "skipped_not_booked": self.skipped_not_booked,
            "skipped_currency": self.skipped_currency,
            "errors": self.errors,
        }


def _effective_tokens(text_value: Optional[str]) -> set[str]:
    """Token significativi di una descrizione: maiuscoli, >=3 caratteri,
    senza cifre e senza token generici bancari."""
    if not text_value:
        return set()
    tokens = _TOKEN_RE.split(text_value.upper())
    return {
        t for t in tokens
        if len(t) >= 3 and not t.isdigit() and t not in _GENERIC_TOKENS
    }


def _descriptions_compatible(note_a: Optional[str], note_b: Optional[str]) -> bool:
    """True se le due descrizioni possono riferirsi alla stessa transazione.

    - una delle due senza token significativi → compatibili (match debole);
    - altrimenti serve almeno un token in comune (match forte).
    """
    tokens_a = _effective_tokens(note_a)
    tokens_b = _effective_tokens(note_b)
    if not tokens_a or not tokens_b:
        return True
    return bool(tokens_a & tokens_b)


def _is_strong_match(note_a: Optional[str], note_b: Optional[str]) -> bool:
    """True se il confronto poggia su token significativi in entrambe le
    descrizioni (match forte) e non su una di esse vuota/generica (debole)."""
    return bool(_effective_tokens(note_a) and _effective_tokens(note_b))


def _eb_description(tx: dict) -> str:
    """Descrizione leggibile di una transazione Enable Banking."""
    remittance = [p.strip() for p in (tx.get("remittance_information") or []) if p and p.strip()]
    if remittance:
        # deduplica preservando l'ordine
        return " / ".join(dict.fromkeys(remittance))
    btc = tx.get("bank_transaction_code") or {}
    if btc.get("description"):
        return str(btc["description"])
    indicator = tx.get("credit_debit_indicator")
    party = tx.get("creditor") if indicator == "DBIT" else tx.get("debtor")
    if party and party.get("name"):
        return str(party["name"])
    if tx.get("reference_number"):
        return str(tx["reference_number"])
    if tx.get("entry_reference"):
        return str(tx["entry_reference"])
    return "Transazione Enable Banking"


def _parse_booking_date(tx: dict) -> Optional[date]:
    for key in ("booking_date", "value_date", "transaction_date"):
        raw = tx.get(key)
        if raw:
            try:
                return date.fromisoformat(str(raw))
            except ValueError:
                continue
    return None


def _external_id(
    entry_reference: str,
    day: date,
    amount: Decimal,
    tx_type: str,
    description: str,
    occurrences: Counter,
) -> str:
    """Identificativo stabile (64 caratteri) di una transazione bancaria.

    Si basa su `entry_reference`; `transaction_id` NON è usabile perché può
    cambiare a ogni lettura. Data, importo e tipo entrano nella chiave perché
    alcune banche ripetono il riferimento; senza riferimento si usa anche la
    descrizione. Il progressivo distingue le transazioni identiche: le letture
    partono da un giorno intero, quindi è lo stesso a ogni sync.
    """
    key = f"{day.isoformat()}|{amount:.2f}|{tx_type}|"
    key += f"ref|{entry_reference}" if entry_reference else f"desc|{description.strip().upper()}"
    occurrences[key] += 1
    return hashlib.sha256(f"{key}|{occurrences[key]}".encode("utf-8")).hexdigest()


def _window_seconds(strong: bool) -> int:
    return (_STRONG_WINDOW_DAYS if strong else _WEAK_WINDOW_DAYS) * 86400


async def _existing_external_ids(db: AsyncSession, account_id, external_ids: list[str]) -> set[str]:
    if not external_ids:
        return set()
    found: set[str] = set()
    for id_column, account_column in (
        (Transaction.external_id, Transaction.account_id),
        (Transaction.external_id_to, Transaction.to_account_id),
    ):
        result = await db.execute(
            select(id_column).where(account_column == account_id, id_column.in_(external_ids))
        )
        found.update(h for h in result.scalars() if h is not None)
    return found


async def _existing_import_hashes(db: AsyncSession, account_id, hashes: list[str]) -> set[str]:
    if not hashes:
        return set()
    result = await db.execute(
        select(Transaction.import_hash).where(
            Transaction.account_id == account_id,
            Transaction.import_hash.in_(hashes),
        )
    )
    return {h for h in result.scalars() if h is not None}


async def _category_ids_by_name(db: AsyncSession, user_id) -> dict:
    result = await db.execute(
        select(Category).where(Category.user_id == user_id, Category.is_active == True)
    )
    return {c.name.lower(): c.id for c in result.scalars()}


async def _load_alignment_pool(
    db: AsyncSession,
    account_id,
    min_date: date,
    max_date: date,
) -> list[Transaction]:
    """Transazioni esistenti (manuale/CSV/ricorrenza, non ancora allineate e
    non importate da banca) nel range di date rilevante: un solo batch, poi il
    matching avviene in memoria."""
    window = timedelta(days=_STRONG_WINDOW_DAYS)
    start = datetime.combine(min_date - window, time.min, tzinfo=timezone.utc)
    end = datetime.combine(max_date + window + timedelta(days=1), time.min, tzinfo=timezone.utc)
    result = await db.execute(
        select(Transaction).where(
            or_(
                and_(
                    Transaction.account_id == account_id,
                    Transaction.external_id.is_(None),
                    or_(Transaction.reconciled == False, Transaction.type == "transfer"),  # noqa: E712
                ),
                # Trasferimenti in entrata: il lato di destinazione è separato
                and_(
                    Transaction.to_account_id == account_id,
                    Transaction.type == "transfer",
                    Transaction.external_id_to.is_(None),
                ),
            ),
            Transaction.date >= start,
            Transaction.date < end,
        )
    )
    return list(result.scalars())


def _side_type(tx: Transaction, account_id) -> str:
    """Come appare la riga vista dal conto: un trasferimento è un'uscita per la
    sorgente e un'entrata per la destinazione."""
    if tx.type != "transfer":
        return tx.type
    return "income" if tx.to_account_id == account_id else "expense"


def _claim(tx: Transaction, account_id, external_id: str) -> None:
    """Marca la riga esistente come confermata dalla banca."""
    tx.reconciled = True
    if tx.type == "transfer" and tx.to_account_id == account_id:
        tx.external_id_to = external_id
    else:
        tx.external_id = external_id


def _match_from_pool(
    pool: list[Transaction],
    amount: Decimal,
    tx_type: str,
    reference_dt: datetime,
    description: str,
    account_id=None,
    own_account_id=None,
    counterparty: Optional[str] = None,
) -> Optional[Transaction]:
    """Candidato migliore (più vicino nel tempo) che rappresenta la stessa
    transazione bancaria. Il candidato va rimosso dal pool una volta consumato."""
    best: Optional[Transaction] = None
    best_delta: Optional[float] = None
    for cand in pool:
        if cand.amount != amount or _side_type(cand, account_id) != tx_type:
            continue
        # Trasferimenti identificati senza confrontare le descrizioni: l'IBAN
        # indica l'altro conto, oppure è stata la sync a crearlo e questa banca
        # non comunica l'IBAN della controparte
        same_transfer = cand.type == "transfer" and (
            (own_account_id is not None and own_account_id in (cand.account_id, cand.to_account_id))
            or (counterparty is None and cand.source == "enable_banking")
        )
        if not same_transfer and not _descriptions_compatible(cand.note, description):
            continue
        strong = same_transfer or _is_strong_match(cand.note, description)
        delta = abs((cand.date - reference_dt).total_seconds())
        if delta > _window_seconds(strong):
            continue
        if best_delta is None or delta < best_delta:
            best, best_delta = cand, delta
    if best is not None:
        pool.remove(best)
    return best


def _counterparty_iban(tx: dict) -> Optional[str]:
    key = "creditor_account" if tx.get("credit_debit_indicator") == "DBIT" else "debtor_account"
    return _normalize_iban((tx.get(key) or {}).get("iban"))


def _normalize_iban(iban: Optional[str]) -> Optional[str]:
    return iban.replace(" ", "").upper() if iban else None


async def _own_accounts_by_iban(db: AsyncSession, user_id) -> dict[tuple[str, str], object]:
    """(IBAN, valuta) → conto Moneto, per i conti bancari collegati dell'utente."""
    result = await db.execute(
        select(BankLinkedAccount.iban, BankLinkedAccount.currency, BankLinkedAccount.account_id)
        .join(Account, Account.id == BankLinkedAccount.account_id)
        .where(BankLinkedAccount.user_id == user_id, Account.is_active == True)  # noqa: E712
    )
    return {(_normalize_iban(iban), currency): account_id for iban, currency, account_id in result if iban}


async def _new_transfer(db: AsyncSession, user_id, account_id, other_id, p: dict, reference_dt: datetime) -> Transaction:
    """Trasferimento tra due conti dell'utente. Se l'altro lato era già stato
    importato come entrata/uscita (banca senza IBAN controparte), lo assorbe."""
    incoming = p["type"] == "income"
    transfer = Transaction(
        user_id=user_id,
        account_id=other_id if incoming else account_id,
        to_account_id=account_id if incoming else other_id,
        amount=p["amount"],
        type="transfer",
        note=p["description"],
        date=reference_dt,
        is_reconciliation=False,
        source="enable_banking",
        reconciled=False,
    )
    window = timedelta(days=_STRONG_WINDOW_DAYS)
    other_side = (await db.execute(
        select(Transaction).where(
            Transaction.account_id == other_id,
            Transaction.source == "enable_banking",
            Transaction.reconciled == False,  # noqa: E712
            Transaction.type == ("expense" if incoming else "income"),
            Transaction.amount == p["amount"],
            Transaction.date >= reference_dt - window,
            Transaction.date <= reference_dt + window,
        ).limit(1)
    )).scalar_one_or_none()
    if other_side is not None:
        if incoming:
            transfer.external_id = other_side.external_id
        else:
            transfer.external_id_to = other_side.external_id
        transfer.reconciled = True
        await db.delete(other_side)
        await db.flush()
    setattr(transfer, "external_id_to" if incoming else "external_id", p["external_id"])
    db.add(transfer)
    return transfer


async def sync_connection(
    db: AsyncSession,
    connection: BankConnection,
    client: EnableBankingClient,
    include_new: bool = True,
) -> SyncSummary:
    """Sincronizza i conti bancari collegati a una connessione Enable Banking.

    Il client è costruito dalle credenziali dell'utente proprietario della
    connessione (vedi `get_user_client`). Solleva EnableBankingError se il
    consenso è scaduto o la chiamata API fallisce. Con `include_new=False`
    (job automatico) i conti mai sincronizzati vengono lasciati stare, così
    l'utente può prima scegliere in quale conto Moneto importarli.
    """
    if connection.status != "active" or not connection.session_id:
        raise EnableBankingError("Connessione non attiva: completare prima l'autorizzazione", status_code=409)

    valid_until = connection.access_valid_until
    if valid_until is not None:
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=timezone.utc)
        if now_utc() > valid_until:
            connection.status = "expired"
            connection.last_error = "Consenso Enable Banking scaduto: ricollega la banca"
            await db.commit()
            raise EnableBankingError(connection.last_error, status_code=409)

    # Solo valori semplici fuori dal ciclo: un rollback fa scadere gli oggetti ORM
    user_id = connection.user_id
    links_result = await db.execute(
        select(BankLinkedAccount.id, BankLinkedAccount.last_sync_at)
        .where(BankLinkedAccount.connection_id == connection.id)
    )
    links = links_result.all()
    if not links:
        raise EnableBankingError("Nessun conto collegato a questa connessione", status_code=409)

    summary = SyncSummary()
    link_ids = [row.id for row in links if include_new or row.last_sync_at is not None]
    if not link_ids:
        return summary
    categories = await _category_ids_by_name(db, user_id)
    own_accounts = await _own_accounts_by_iban(db, user_id)
    now = now_utc()
    succeeded = 0

    for link_id in link_ids:
        link = await db.get(BankLinkedAccount, link_id)
        if link is None:
            continue
        account_result = await db.execute(
            select(Account).where(Account.id == link.account_id, Account.user_id == user_id)
        )
        account = account_result.scalar_one_or_none()
        if account is None:
            summary.errors.append(f"Conto Moneto collegato non più esistente (uid {link.eb_account_uid})")
            continue

        # Finestra per conto: prima sync → SYNC_DAYS giorni; poi → da
        # last_sync_at (con 1 giorno di overlap). Un link la cui fetch fallisce
        # non avanza: alla sync successiva recupera tutto lo storico.
        first_sync = link.last_sync_at is None
        if first_sync:
            link_date_from = (now - timedelta(days=settings.ENABLE_BANKING_SYNC_DAYS)).date() - timedelta(days=1)
        else:
            link_last = link.last_sync_at
            if link_last.tzinfo is None:
                link_last = link_last.replace(tzinfo=timezone.utc)
            link_date_from = link_last.date() - timedelta(days=_OVERLAP_DAYS)

        try:
            eb_transactions, truncated = await client.get_transactions(
                link.eb_account_uid,
                date_from=link_date_from.isoformat(),
                # Alla prima lettura evita WRONG_TRANSACTIONS_PERIOD
                strategy="longest" if first_sync else None,
            )
        except EnableBankingError as exc:
            if exc.code in SESSION_OVER_CODES:
                connection.status = "expired"
                connection.last_error = exc.message
                await db.commit()
                raise EnableBankingError(exc.message, status_code=409, code=exc.code) from exc
            summary.errors.append(f"{account.name}: {exc.message}")
            continue
        if truncated:
            summary.errors.append(
                f"{account.name}: storico troncato dal limite di pagine dell'API; "
                "alcune transazioni potrebbero mancare, verranno richieste di nuovo"
            )

        account_name = account.name
        imported = aligned = 0
        parsed: list[dict] = []
        occurrences: Counter = Counter()
        for tx in eb_transactions:
            try:
                status = str(tx.get("status") or "")
                if status and status != "BOOK":
                    summary.skipped_not_booked += 1
                    continue
                indicator = tx.get("credit_debit_indicator")
                if indicator not in ("CRDT", "DBIT"):
                    summary.skipped_not_booked += 1
                    continue
                amount_raw = (tx.get("transaction_amount") or {}).get("amount")
                if amount_raw is None:
                    summary.skipped_not_booked += 1
                    continue
                amount = Decimal(str(amount_raw))
                currency = (tx.get("transaction_amount") or {}).get("currency")
                if currency and account.currency and currency != account.currency:
                    summary.skipped_currency += 1
                    continue
                booking = _parse_booking_date(tx)
                if booking is None:
                    summary.skipped_not_booked += 1
                    continue
                tx_type = "income" if indicator == "CRDT" else "expense"
                description = _eb_description(tx)
                parsed.append({
                    "external_id": _external_id(
                        str(tx.get("entry_reference") or ""),
                        booking, amount, tx_type, description, occurrences,
                    ),
                    "amount": amount,
                    "type": tx_type,
                    "date": booking,
                    "description": description,
                    "counterparty": _counterparty_iban(tx),
                })
            except (InvalidOperation, ValueError, TypeError) as exc:
                summary.errors.append(f"Transazione non interpretabile ({exc}), ignorata")

        seen_external = await _existing_external_ids(
            db, account.id, [p["external_id"] for p in parsed]
        )
        hashes = [
            compute_import_hash(str(account.id), p["date"], p["amount"], p["description"])
            for p in parsed
        ]
        seen_hashes = await _existing_import_hashes(db, account.id, hashes)

        if parsed:
            pool = await _load_alignment_pool(
                db, account.id,
                min(p["date"] for p in parsed),
                max(p["date"] for p in parsed),
            )
        else:
            pool = []

        # Prima le corrispondenze esatte (stesso import_hash di una riga CSV),
        # poi quelle approssimate: così queste non "rubano" la riga esatta
        new_rows: list[tuple[dict, str]] = []
        for p, row_hash in zip(parsed, hashes):
            if p["external_id"] in seen_external:
                summary.skipped_existing += 1
                continue
            exact = next((c for c in pool if c.import_hash == row_hash), None)
            if exact is None:
                new_rows.append((p, row_hash))
                continue
            pool.remove(exact)
            _claim(exact, account.id, p["external_id"])
            aligned += 1

        for p, row_hash in new_rows:
            reference_dt = datetime.combine(p["date"], time(12, 0), tzinfo=timezone.utc)
            other_id = own_accounts.get((p["counterparty"], account.currency))
            if other_id == account.id:
                other_id = None
            candidate = _match_from_pool(
                pool, p["amount"], p["type"], reference_dt, p["description"],
                account_id=account.id, own_account_id=other_id,
                counterparty=p["counterparty"],
            )
            if candidate is not None:
                _claim(candidate, account.id, p["external_id"])
                aligned += 1
                continue

            if other_id is not None:
                await _new_transfer(db, user_id, account.id, other_id, p, reference_dt)
                imported += 1
                continue

            suggested_name = suggest_category_name(p["description"], p["type"])

            # import_hash è unico per conto: lo prende solo la prima di più
            # transazioni identiche (serve a riconoscerle nell'import CSV)
            import_hash = None if row_hash in seen_hashes else row_hash
            seen_hashes.add(row_hash)

            db.add(Transaction(
                user_id=user_id,
                account_id=account.id,
                category_id=categories.get(suggested_name.lower()) if suggested_name else None,
                amount=p["amount"],
                type=p["type"],
                note=p["description"],
                date=reference_dt,
                import_hash=import_hash,
                is_reconciliation=False,
                source="enable_banking",
                external_id=p["external_id"],
                reconciled=False,
            ))
            imported += 1

        try:
            balances = await client.get_balances(link.eb_account_uid)
            chosen = next((b for b in balances if b.get("balance_type") == "CLAV"), None)
            if chosen is None and balances:
                chosen = balances[0]
            if chosen:
                amount_raw = (chosen.get("balance_amount") or {}).get("amount")
                if amount_raw is not None:
                    link.last_balance = Decimal(str(amount_raw))
                    link.last_balance_at = now
        except EnableBankingError as exc:
            summary.errors.append(f"Saldo non disponibile per {account_name}: {exc.message}")

        if truncated:
            # Non avanzare: la prossima sync riparte dallo stesso giorno
            link.last_sync_at = datetime.combine(
                link_date_from + timedelta(days=_OVERLAP_DAYS), time.min, tzinfo=timezone.utc
            )
        else:
            link.last_sync_at = now
        try:
            await db.commit()
        except IntegrityError:
            # Sync concorrente (manuale + job): l'indice unico su
            # (account_id, external_id) ha bloccato un doppione. Il commit
            # dell'intero link viene annullato; alla prossima sync i già
            # presenti verranno saltati dall'idempotenza su external_id.
            await db.rollback()
            await db.refresh(connection)
            summary.errors.append(
                f"{account_name}: sync concorrente rilevata, riprovare tra poco"
            )
            continue
        summary.imported += imported
        summary.aligned += aligned
        succeeded += 1

    if succeeded:
        connection.last_sync_at = now
    connection.last_error = "; ".join(summary.errors)[:500] or None
    await db.commit()
    return summary


async def sync_all_active(db: AsyncSession) -> dict[str, dict]:
    """Sincronizza tutte le connessioni attive (job scheduler). Gli errori
    sulla singola connessione non fermano le altre.

    Con più worker uvicorn lo stesso job parte in ogni worker: la guardia sui
    5 minuti da ultima sync e l'indice univoco su (account_id, external_id)
    rendono la sincronizzazione idempotente anche in caso di sovrapposizione.
    """
    result = await db.execute(select(BankConnection.id).where(BankConnection.status == "active"))
    summaries: dict[str, dict] = {}
    for conn_id in result.scalars().all():
        # Ricaricata a ogni giro: il rollback del giro precedente può averla scaduta
        connection = await db.get(BankConnection, conn_id)
        if connection is None:
            continue
        last_sync = connection.last_sync_at
        if last_sync is not None:
            if last_sync.tzinfo is None:
                last_sync = last_sync.replace(tzinfo=timezone.utc)
            if now_utc() - last_sync < timedelta(minutes=5):
                continue  # sincronizzata di recente (probabilmente da altro worker)

        user = await db.get(User, connection.user_id)
        if user is None:
            continue

        error_message: Optional[str] = None
        client: Optional[EnableBankingClient] = None
        try:
            _, client = await get_user_client(db, user)
        except EnableBankingError as exc:
            if exc.status_code == 404:
                continue  # l'utente ha disabilitato il servizio: lascia la connessione com'è
            error_message = exc.message

        if error_message is None:
            try:
                summaries[str(conn_id)] = (
                    await sync_connection(db, connection, client, include_new=False)
                ).as_dict()
            except EnableBankingError as exc:
                logger.warning("Sync Enable Banking fallita per connessione %s: %s", conn_id, exc.message)
                error_message = exc.message
            except Exception as exc:  # noqa: BLE001
                logger.exception("Errore inatteso durante la sync Enable Banking %s", conn_id)
                error_message = str(exc)

        # Stato parziale della sync interrotta: scartato; l'errore viene
        # persistito per la UI (il ramo "expired" è già stato commitato dentro
        # sync_connection)
        await db.rollback()
        if error_message is not None:
            summaries[str(conn_id)] = {"error": error_message}
            fresh = await db.get(BankConnection, conn_id)
            if fresh is not None:
                fresh.last_error = error_message[:500]
                await db.commit()
    return summaries


async def find_unclaimed_bank_match(
    db: AsyncSession,
    account_id,
    amount: Decimal,
    tx_type: str,
    day: date,
    description: Optional[str] = None,
) -> Optional[Transaction]:
    """Cerca una transazione bancaria importata da Enable Banking, non ancora
    allineata con altro, corrispondente a un'occorrenza ricorrente (stesso
    conto, somma, tipo, data entro la finestra). Usata per non generare
    doppioni di transazioni già pagate in banca."""
    reference_dt = datetime.combine(day, time(12, 0), tzinfo=timezone.utc)
    window = timedelta(days=_STRONG_WINDOW_DAYS)
    start = datetime.combine((reference_dt - window).date(), time.min, tzinfo=timezone.utc)
    end = datetime.combine((reference_dt + window + timedelta(days=1)).date(), time.min, tzinfo=timezone.utc)
    result = await db.execute(
        select(Transaction).where(
            Transaction.account_id == account_id,
            Transaction.source == "enable_banking",
            Transaction.reconciled == False,  # noqa: E712
            Transaction.amount == amount,
            Transaction.type == tx_type,
            Transaction.date >= start,
            Transaction.date < end,
        ).order_by(Transaction.date)
    )
    candidates = list(result.scalars())
    candidates.sort(key=lambda t: abs((t.date - reference_dt).total_seconds()))

    for cand in candidates:
        if not _descriptions_compatible(description, cand.note):
            continue
        strong = _is_strong_match(description, cand.note)
        if abs((cand.date - reference_dt).total_seconds()) <= _window_seconds(strong):
            return cand
    return None