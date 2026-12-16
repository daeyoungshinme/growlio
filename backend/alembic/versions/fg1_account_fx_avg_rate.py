"""계좌별 달러 평균 환전 환율 — 환차손익 계산 기준(plans/228)

셋 다 nullable(NULL = 평균 환율 모름). 새 코드가 계좌 조회에 함께 읽으므로 **코드 배포 전에** 적용해야 한다.

Revision ID: fg1_account_fx_avg_rate
Revises: rl2_retirement_amount_dates
Create Date: 2026-12-16 18:30:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "fg1_account_fx_avg_rate"
down_revision = "rl2_retirement_amount_dates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("asset_accounts", sa.Column("fx_avg_rate", sa.Numeric(10, 4), nullable=True))
    op.add_column("asset_accounts", sa.Column("fx_avg_rate_source", sa.String(10), nullable=True))
    op.add_column("asset_accounts", sa.Column("fx_avg_rate_updated_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("asset_accounts", "fx_avg_rate_updated_at")
    op.drop_column("asset_accounts", "fx_avg_rate_source")
    op.drop_column("asset_accounts", "fx_avg_rate")
