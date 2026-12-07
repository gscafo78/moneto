"""hardening: token_version, per-link bank sync timestamp, scheduler job locks, query indexes

Revision ID: 013
Revises: 012
Create Date: 2026-12-07 00:00:00.000000
"""
from typing import Sequence, Union
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = "013"
down_revision: Union[str, None] = "012"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Revoca delle sessioni: il claim `tv` nei JWT deve corrispondere a questo valore
    op.add_column("users", sa.Column("token_version", sa.Integer(), nullable=False, server_default="1"))

    # I segreti TOTP ora sono cifrati (token Fernet ~140 caratteri): 64 non bastano
    op.alter_column(
        "users", "totp_secret",
        existing_type=sa.String(64), type_=sa.String(255), existing_nullable=True,
    )

    # Timestamp di sync per singolo conto bancario (prima era solo a connessione:
    # un link fallito non recuperava lo storico alla sync successiva)
    op.add_column("bank_linked_accounts", sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True))

    # Lock dei job scheduler condivisi tra i worker uvicorn
    op.create_table(
        "scheduler_jobs",
        sa.Column("name", sa.String(64), primary_key=True),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_by", sa.String(64), nullable=False),
    )

    # Indici sulle query più usate (liste transazioni per utente/conto e periodo)
    op.create_index("ix_tx_user_date", "transactions", ["user_id", "date"])
    op.create_index("ix_tx_account_date", "transactions", ["account_id", "date"])

    # uid Enable Banking unico per utente (prima era globale: collisione sandbox → 500)
    op.drop_index("ix_bank_linked_accounts_eb_uid", table_name="bank_linked_accounts")
    op.create_index(
        "ix_bank_linked_accounts_user_uid",
        "bank_linked_accounts",
        ["user_id", "eb_account_uid"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_bank_linked_accounts_user_uid", table_name="bank_linked_accounts")
    op.create_index("ix_bank_linked_accounts_eb_uid", "bank_linked_accounts", ["eb_account_uid"], unique=True)
    op.drop_index("ix_tx_account_date", table_name="transactions")
    op.drop_index("ix_tx_user_date", table_name="transactions")
    op.drop_table("scheduler_jobs")
    op.drop_column("bank_linked_accounts", "last_sync_at")
    op.drop_column("users", "token_version")
    op.alter_column(
        "users", "totp_secret",
        existing_type=sa.String(255), type_=sa.String(64), existing_nullable=True,
    )