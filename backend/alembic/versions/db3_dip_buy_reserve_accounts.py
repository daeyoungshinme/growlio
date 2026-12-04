"""낙폭 추매 여윳돈을 계좌 잔액에서 — plans/176

dip_buy_settings에 여윳돈 출처(`reserve_source`: MANUAL|ACCOUNTS)·고른 계좌 id 목록·남겨둘 금액을 더한다.
기존 행은 MANUAL이라 동작이 바뀌지 않는다.

배포 순서: 공유 Supabase에 먼저 적용하고 코드를 배포한다(새 코드는 이 컬럼을 읽는다).

Revision ID: db3_dip_buy_reserve_accounts
Revises: mr1_add_meritz_securities_support
Create Date: 2026-12-04 18:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "db3_dip_buy_reserve_accounts"
down_revision = "mr1_add_meritz_securities_support"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dip_buy_settings",
        sa.Column("reserve_source", sa.String(8), nullable=False, server_default="MANUAL"),
    )
    op.add_column(
        "dip_buy_settings",
        sa.Column("reserve_account_ids", postgresql.JSONB(), nullable=False, server_default="[]"),
    )
    op.add_column(
        "dip_buy_settings",
        sa.Column("reserve_keep_krw", sa.Numeric(18, 2), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("dip_buy_settings", "reserve_keep_krw")
    op.drop_column("dip_buy_settings", "reserve_account_ids")
    op.drop_column("dip_buy_settings", "reserve_source")
