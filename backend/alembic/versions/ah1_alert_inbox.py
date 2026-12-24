"""알림 수신함 — 발송 이력의 링크 재료(push_type·push_data)와 사용자별 마지막 확인 시각(plans/261 D)

모두 nullable. 발송 이력·설정을 읽는 조회가 새 컬럼을 함께 읽으므로 **코드 배포 전에** 적용해야 한다.

Revision ID: ah1_alert_inbox
Revises: tf1_account_trade_fee_pct
Create Date: 2026-12-24 22:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "ah1_alert_inbox"
down_revision = "tf1_account_trade_fee_pct"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("alert_history", sa.Column("push_type", sa.String(40), nullable=True))
    op.add_column("alert_history", sa.Column("push_data", postgresql.JSONB(), nullable=True))
    op.add_column("user_settings", sa.Column("alerts_seen_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("user_settings", "alerts_seen_at")
    op.drop_column("alert_history", "push_data")
    op.drop_column("alert_history", "push_type")
