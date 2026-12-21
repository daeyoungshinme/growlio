"""계좌별 매매 수수료율(%) — 매매 기록 수수료 자동 계산(plans/236)

둘 다 nullable(NULL = 자동 계산 안 함). 계좌를 읽는 모든 조회가 함께 읽으므로 **코드 배포 전에** 적용해야 한다.

Revision ID: tf1_account_trade_fee_pct
Revises: te1_trade_estimate_link
Create Date: 2026-12-21 18:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "tf1_account_trade_fee_pct"
down_revision = "te1_trade_estimate_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("asset_accounts", sa.Column("trade_fee_pct_domestic", sa.Numeric(8, 6), nullable=True))
    op.add_column("asset_accounts", sa.Column("trade_fee_pct_overseas", sa.Numeric(8, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("asset_accounts", "trade_fee_pct_overseas")
    op.drop_column("asset_accounts", "trade_fee_pct_domestic")
