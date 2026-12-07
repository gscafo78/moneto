"""Enable Banking: identificativo bancario del lato di destinazione dei trasferimenti

Revision ID: 016
Revises: 015
Create Date: 2026-12-07 00:00:00.000000
"""
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op

revision: str = "016"
down_revision: Union[str, None] = "015"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("external_id_to", sa.String(64), nullable=True))
    op.create_index(
        "ix_tx_to_account_external_id",
        "transactions",
        ["to_account_id", "external_id_to"],
        unique=True,
        postgresql_where=sa.text("external_id_to IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_tx_to_account_external_id", table_name="transactions")
    op.drop_column("transactions", "external_id_to")
