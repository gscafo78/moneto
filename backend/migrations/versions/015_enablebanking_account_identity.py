"""Enable Banking: identità stabile del conto (identification_hash) e conti creati dal collegamento

Revision ID: 015
Revises: 014
Create Date: 2026-12-07 00:00:00.000000
"""
from typing import Sequence, Union
import sqlalchemy as sa
from alembic import op

revision: str = "015"
down_revision: Union[str, None] = "014"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("bank_linked_accounts", sa.Column("identification_hash", sa.Text(), nullable=True))
    op.add_column(
        "bank_linked_accounts",
        sa.Column("auto_created", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("bank_linked_accounts", "auto_created")
    op.drop_column("bank_linked_accounts", "identification_hash")
