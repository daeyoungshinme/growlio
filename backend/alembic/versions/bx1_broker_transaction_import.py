"""증권사 입출금·배당 내역 자동 가져오기(plans/203)

- asset_accounts: tx_import_enabled / tx_import_since / tx_imported_at
- transactions.source: MANUAL | BROKER (기존 행은 전부 MANUAL)
- broker_transaction_imports: 본 적 있는 증권사 거래 장부 — (account_id, broker_key) unique

Revision ID: bx1_broker_transaction_import
Revises: sp1_stock_alert_currency
Create Date: 2026-12-08 12:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "bx1_broker_transaction_import"
down_revision = "sp1_stock_alert_currency"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "asset_accounts",
        sa.Column("tx_import_enabled", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.add_column("asset_accounts", sa.Column("tx_import_since", sa.Date(), nullable=True))
    op.add_column("asset_accounts", sa.Column("tx_imported_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "transactions",
        sa.Column("source", sa.String(length=20), nullable=False, server_default="MANUAL"),
    )
    op.create_table(
        "broker_transaction_imports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("asset_accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("broker_key", sa.String(length=64), nullable=False),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("account_id", "broker_key", name="uq_broker_tx_import_account_key"),
    )
    op.create_index("idx_broker_tx_import_transaction", "broker_transaction_imports", ["transaction_id"])


def downgrade() -> None:
    op.drop_index("idx_broker_tx_import_transaction", table_name="broker_transaction_imports")
    op.drop_table("broker_transaction_imports")
    op.drop_column("transactions", "source")
    op.drop_column("asset_accounts", "tx_imported_at")
    op.drop_column("asset_accounts", "tx_import_since")
    op.drop_column("asset_accounts", "tx_import_enabled")
