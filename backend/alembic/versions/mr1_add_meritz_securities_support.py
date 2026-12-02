"""add_meritz_securities_support

메리츠증권 Open API 조회 연동(plans/166 배치 A) — 계좌 자격증명 컬럼 + 토큰 테이블.

Revision ID: mr1_add_meritz_securities_support
Revises: ae1_rebalancing_alert_auto_enabled_at
Create Date: 2026-12-02

"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "mr1_add_meritz_securities_support"
down_revision: str | None = "ae1_rebalancing_alert_auto_enabled_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 계좌번호는 표시용(API는 앱키에 계좌가 묶여 계좌번호를 받지 않는다), 키·시크릿은 AES-256 암호문
    op.add_column("asset_accounts", sa.Column("meritz_account_no", sa.String(20), nullable=True))
    op.add_column("asset_accounts", sa.Column("meritz_app_key", sa.String(512), nullable=True))
    op.add_column("asset_accounts", sa.Column("meritz_app_secret", sa.String(512), nullable=True))

    op.create_table(
        "meritz_tokens",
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
        sa.Column("access_token", sa.Text, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("uq_meritz_token_account", "meritz_tokens", ["account_id"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_meritz_token_account", table_name="meritz_tokens")
    op.drop_table("meritz_tokens")
    op.drop_column("asset_accounts", "meritz_app_secret")
    op.drop_column("asset_accounts", "meritz_app_key")
    op.drop_column("asset_accounts", "meritz_account_no")
