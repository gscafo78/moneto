from contextlib import asynccontextmanager

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import router as api_router
from app.core.config import settings, APP_VERSION
from app.db.session import AsyncSessionLocal
from app.services.enablebanking_sync import sync_all_active
from app.services.recurring import process_due_recurring
from app.services.scheduler import release_job, try_acquire_job

RECURRING_JOB = "process_due_recurring"
BANK_SYNC_JOB = "enablebanking_sync"
RECURRING_JOB_TTL_SECONDS = 10 * 60
BANK_SYNC_JOB_TTL_SECONDS = 30 * 60


async def _run_recurring_job() -> None:
    async with AsyncSessionLocal() as db:
        # Con più worker uvicorn il job parte in tutti: il lock shared su DB
        # ne fa eseguire uno solo (i lock orfani scadono dopo il TTL)
        if not await try_acquire_job(db, RECURRING_JOB, RECURRING_JOB_TTL_SECONDS):
            return
        try:
            await process_due_recurring(db)
        finally:
            await release_job(db, RECURRING_JOB)


async def _run_bank_sync_job() -> None:
    if not settings.ENABLE_BANKING_AUTO_SYNC:
        return
    async with AsyncSessionLocal() as db:
        if not await try_acquire_job(db, BANK_SYNC_JOB, BANK_SYNC_JOB_TTL_SECONDS):
            return
        try:
            await sync_all_active(db)
        finally:
            await release_job(db, BANK_SYNC_JOB)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _run_recurring_job()
    scheduler = AsyncIOScheduler()
    scheduler.add_job(_run_recurring_job, "cron", hour=0, minute=10, id="process_due_recurring")
    if settings.ENABLE_BANKING_AUTO_SYNC:
        # Poco prima delle ricorrenze (00:10), così queste possono già vedere
        # le transazioni bancarie del giorno e non generare doppioni
        scheduler.add_job(_run_bank_sync_job, "cron", hour=0, minute=5, id="enablebanking_sync")
    scheduler.start()
    yield
    scheduler.shutdown()


# Docs esposti solo in development
_docs  = None if settings.APP_ENV == "production" else "/api/docs"
_redoc = None if settings.APP_ENV == "production" else "/api/redoc"

app = FastAPI(
    title="Moneto",
    version=APP_VERSION,
    docs_url=_docs,
    redoc_url=_redoc,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok", "version": APP_VERSION, "environment": settings.APP_ENV}
