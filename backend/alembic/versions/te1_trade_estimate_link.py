"""추정 매매를 확정한 기록의 출처 — 추정 스냅샷 날짜·수량(plans/233)

둘 다 nullable(NULL = 직접 입력한 기록). 새 코드가 매매 기록 조회에 함께 읽으므로 **코드 배포 전에** 적용해야 한다.

Revision ID: te1_trade_estimate_link
Revises: fg1_account_fx_avg_rate
Create Date: 2026-12-21 10:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "te1_trade_estimate_link"
down_revision = "fg1_account_fx_avg_rate"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trade_records", sa.Column("estimated_on", sa.Date(), nullable=True))
    op.add_column("trade_records", sa.Column("estimated_qty", sa.Numeric(18, 4), nullable=True))


def downgrade() -> None:
    op.drop_column("trade_records", "estimated_qty")
    op.drop_column("trade_records", "estimated_on")
