"""화면 사용 횟수 일 집계 테이블 — plans/158 C

usage_daily: (user_id, day, screen) 복합 PK, count. 사용 횟수만 저장하고 외부로 보내지 않는다.

배포 순서: 공유 Supabase에 먼저 적용하고 코드를 배포한다. 테이블이 없으면 새 코드의 `POST /usage`가 실패하지만
프론트는 기록 실패를 삼키므로(화면 영향 없음) 순서가 바뀌어도 사용자 기능은 깨지지 않는다.

Revision ID: us1_usage_daily
Revises: db2_dip_buy_user_level
Create Date: 2026-11-29 12:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "us1_usage_daily"
down_revision = "db2_dip_buy_user_level"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "usage_daily",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("screen", sa.String(60), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("usage_daily")
