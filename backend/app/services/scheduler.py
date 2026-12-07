"""Lock dei job pianificati condivisi tra i worker uvicorn.

Con `--workers 4` APScheduler parte in ogni processo: senza un lock shared lo
stesso job girerebbe 4 volte. `try_acquire_job` inserisce una riga in
`scheduler_jobs` (PK su name): il worker che la inserisce per primo vince, gli
altri ricevono False. I lock "orfani" (crash del worker) scadono dopo il TTL
e vengono riacciappabili.
"""
import socket
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.scheduler_job import SchedulerJob

_WORKER_ID = f"{socket.gethostname()}:{uuid.uuid4().hex[:8]}"


async def try_acquire_job(db: AsyncSession, name: str, ttl_seconds: int) -> bool:
    """Tenta di acquisire il lock del job `name`. False se già in corso."""
    now = datetime.now(timezone.utc)
    # Ripulisci i lock orfani (il worker che li ha presi è morto)
    await db.execute(
        SchedulerJob.__table__.delete().where(
            SchedulerJob.name == name,
            SchedulerJob.locked_at < now - timedelta(seconds=ttl_seconds),
        )
    )
    result = await db.execute(select(SchedulerJob).where(SchedulerJob.name == name))
    if result.scalar_one_or_none() is not None:
        await db.commit()  # release della transazione di sola lettura
        return False

    db.add(SchedulerJob(name=name, locked_at=now, locked_by=_WORKER_ID))
    try:
        await db.commit()
        return True
    except IntegrityError:
        # Un altro worker ha acquisito il lock nello stesso istante
        await db.rollback()
        return False


async def release_job(db: AsyncSession, name: str) -> None:
    """Rilascia il lock del job (solo se lo detiene questo worker)."""
    await db.execute(
        SchedulerJob.__table__.delete().where(
            SchedulerJob.name == name,
            SchedulerJob.locked_by == _WORKER_ID,
        )
    )
    await db.commit()