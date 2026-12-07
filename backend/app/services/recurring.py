from datetime import date, datetime, timezone

from dateutil.relativedelta import relativedelta
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.bank_connection import EnableBankingUserSettings
from app.models.recurring_transaction import RecurringTransaction
from app.models.transaction import Transaction
from app.services.enablebanking_sync import find_unclaimed_bank_match
from app.services.holidays import next_business_day

INTERVALS = {
    "weekly": relativedelta(weeks=1),
    "monthly": relativedelta(months=1),
    "bimonthly": relativedelta(months=2),
    "quarterly": relativedelta(months=3),
}

# Limite di occorrenze generate per singola ricorrenza in un run: una ricorrenza
# molto arretrata (start_date anni fa) non deve generare migliaia di transazioni
# in un'unica transazione DB
MAX_OCCURRENCES_PER_RUN = 400

# Chiave arbitraria per il lock Postgres che serializza process_due_recurring tra i
# worker uvicorn: senza, due worker che eseguono il job nello stesso istante (es. al
# cron delle 00:10) leggono lo stesso last_run_date e generano transazioni duplicate.
_RECURRING_JOB_LOCK_KEY = 727_001


def next_raw_date(rt: RecurringTransaction) -> date | None:
    """Prossima data di addebito 'grezza' (prima dello shift festivi), o None se la
    ricorrenza è terminata."""
    if rt.last_run_date is None:
        nxt = rt.start_date
    else:
        nxt = rt.last_run_date + INTERVALS[rt.frequency]
    if rt.end_date is not None and nxt > rt.end_date:
        return None
    return nxt


async def process_due_recurring(db: AsyncSession) -> None:
    """Genera le transazioni per tutte le occorrenze di ricorrenze attive la cui data
    (eventualmente spostata al primo giorno lavorativo) è oggi o nel passato."""
    # pg_advisory_xact_lock (a livello di transazione, non di sessione): si rilascia da
    # solo al commit/rollback, quindi non può restare "appeso" su una connessione che
    # torna nel pool senza essere chiusa (a differenza di pg_advisory_lock/unlock, che
    # in quel caso blocca per sempre tutte le esecuzioni successive del job).
    await db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _RECURRING_JOB_LOCK_KEY})
    today = date.today()
    result = await db.execute(
        select(RecurringTransaction).where(RecurringTransaction.is_active == True)
    )
    recurrences = result.scalars().all()

    # Utenti con Enable Banking abilitato e credenziali presenti: solo per le
    # loro ricorrenze ha senso cercare transazioni bancarie corrispondenti
    eb_result = await db.execute(
        select(EnableBankingUserSettings.user_id).where(
            EnableBankingUserSettings.enabled == True,  # noqa: E712
            EnableBankingUserSettings.app_id.isnot(None),
            EnableBankingUserSettings.private_key_encrypted.isnot(None),
        )
    )
    eb_user_ids = {row for row in eb_result.scalars() if row}

    for rt in recurrences:
        occurrences = 0
        while True:
            raw = next_raw_date(rt)
            if raw is None:
                break
            shifted = next_business_day(raw)
            if shifted > today:
                break
            occurrences += 1
            if occurrences > MAX_OCCURRENCES_PER_RUN:
                # Ricorrenza molto arretrata: il recupero viene completato nei
                # run successivi (last_run_date è già stato aggiornato)
                break

            # Allineamento Enable Banking: se la somma è già stata pagata in
            # banca e la transazione bancaria è stata importata (e non è ancora
            # stata consumata da un altro allineamento), non generare il
            # doppione: marca la transazione bancaria come allineata e porta
            # avanti la ricorrenza.
            if rt.user_id in eb_user_ids:
                bank_match = await find_unclaimed_bank_match(
                    db, rt.account_id, rt.amount, rt.type, shifted, rt.description
                )
                if bank_match is not None:
                    bank_match.reconciled = True
                    rt.last_run_date = raw
                    continue

            tx = Transaction(
                user_id=rt.user_id,
                account_id=rt.account_id,
                category_id=rt.category_id,
                amount=rt.amount,
                type=rt.type,
                note=rt.description,
                date=datetime(shifted.year, shifted.month, shifted.day, tzinfo=timezone.utc),
            )
            db.add(tx)

            rt.last_run_date = raw

    await db.commit()


def projected_occurrences_in_range(rt: RecurringTransaction, start: date, end: date, today: date) -> list[date]:
    """Date (già spostate sul primo giorno lavorativo) delle occorrenze di `rt` che
    cadono nell'intervallo [start, end] e non sono ancora state generate (data > oggi)."""
    occurrences: list[date] = []
    raw = next_raw_date(rt)
    while raw is not None:
        shifted = next_business_day(raw)
        if shifted > end:
            break
        if shifted >= start and shifted > today:
            occurrences.append(shifted)
        if rt.end_date is not None and raw + INTERVALS[rt.frequency] > rt.end_date:
            raw = None
        else:
            raw = raw + INTERVALS[rt.frequency]
    return occurrences
