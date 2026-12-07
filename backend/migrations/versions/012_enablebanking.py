"""add Enable Banking integration (bank_connections, bank_linked_accounts, transaction source/reconciled)

Revision ID: 012
Revises: 011
Create Date: 2026-12-07 00:00:00.000000
"""
from typing import Sequence, Union
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op

revision: str = "012"
down_revision: Union[str, None] = "011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("source", sa.String(20), nullable=False, server_default="manual"))
    op.add_column("transactions", sa.Column("external_id", sa.String(64), nullable=True))
    op.add_column("transactions", sa.Column("reconciled", sa.Boolean(), nullable=False, server_default="false"))
    op.create_index(
        "ix_tx_account_external_id",
        "transactions",
        ["account_id", "external_id"],
        unique=True,
        postgresql_where=sa.text("external_id IS NOT NULL"),
    )

    op.create_table(
        "bank_connections",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("aspsp_name", sa.String(), nullable=False),
        sa.Column("aspsp_country", sa.String(2), nullable=False),
        sa.Column("state", sa.String(64), nullable=True),
        sa.Column("session_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("access_valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_bank_connections_user_id", "bank_connections", ["user_id"])
    op.create_index("ix_bank_connections_state", "bank_connections", ["state"], unique=True, postgresql_where=sa.text("state IS NOT NULL"))

    op.create_table(
        "bank_linked_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("connection_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bank_connections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("eb_account_uid", sa.String(64), nullable=False),
        sa.Column("iban", sa.String(34), nullable=True),
        sa.Column("account_name", sa.String(), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True, server_default="EUR"),
        sa.Column("last_balance", sa.Numeric(12, 2), nullable=True),
        sa.Column("last_balance_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )
    op.create_index("ix_bank_linked_accounts_connection_id", "bank_linked_accounts", ["connection_id"])
    op.create_index("ix_bank_linked_accounts_eb_uid", "bank_linked_accounts", ["eb_account_uid"], unique=True)


def downgrade() -> None:
    op.drop_table("bank_linked_accounts")
    op.drop_table("bank_connections")
    op.drop_index("ix_tx_account_external_id", table_name="transactions")
    op.drop_column("transactions", "reconciled")
    op.drop_column("transactions", "external_id")
    op.drop_column("transactions", "source")