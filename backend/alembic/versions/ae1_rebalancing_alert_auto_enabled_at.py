"""리밸런싱 알림 AUTO 시작 시각 — plans/161 B

rebalancing_alerts.auto_enabled_at: AUTO가 켜진(또는 실행 조건이 바뀐) 시각. 홈 "자동 실행 빠짐" 판정
(`missed_auto_run_days`)이 이 시각부터 날짜를 센다 — `created_at`부터 세면 NOTIFY로 만든 알림을 AUTO로 바꿨을 때
AUTO가 아니던 날까지 "놓침"으로 센다. 기존 행은 NULL로 두고 코드가 `created_at`으로 폴백한다(백필 없음).

배포 순서: 공유 Supabase에 먼저 적용하고 코드를 배포한다(컬럼이 없으면 새 코드의 알림 조회가 실패한다).

Revision ID: ae1_rebalancing_alert_auto_enabled_at
Revises: us1_usage_daily
Create Date: 2026-11-30 12:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "ae1_rebalancing_alert_auto_enabled_at"
down_revision = "us1_usage_daily"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("rebalancing_alerts", sa.Column("auto_enabled_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("rebalancing_alerts", "auto_enabled_at")
