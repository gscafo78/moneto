from sqlalchemy import Column, String, DateTime
from app.db.base import Base


class SchedulerJob(Base):
    """Lock dei job pianificati condiviso tra i worker uvicorn: una riga per
    job in esecuzione. Il lock scade dopo un TTL (robustezza ai crash)."""
    __tablename__ = "scheduler_jobs"
    name = Column(String(64), primary_key=True)
    locked_at = Column(DateTime(timezone=True), nullable=False)
    locked_by = Column(String(64), nullable=False)