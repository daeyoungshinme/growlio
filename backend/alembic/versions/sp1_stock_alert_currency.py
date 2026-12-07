"""add stock_price_alerts.currency — 미국 종목 목표가를 달러로 저장(plans/189)

지금까지 목표가는 원화로만 저장해 미국 종목은 생성 시점 환율로 환산했다 — 환율이 움직이면 같은 달러 목표가가
다른 주가에서 울렸다. 새 컬럼 currency(KRW/USD)를 두고 미국 종목 새 알림은 USD로 저장해 현지 시세와 비교한다.

기존 행: 전부 KRW. 단 미국 종목인데 목표가가 1,000원 미만인 행은 달러 숫자가 원화 칸에 저장된 옛 알림이라
(plans/119 A3 — 판정에서 빠지고 "다시 입력" 안내 중) 그 숫자 그대로 USD로 바꿔 다시 울리게 한다.

Revision ID: sp1_stock_alert_currency
Revises: dt1_dividend_ticker_name
Create Date: 2026-12-07 15:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "sp1_stock_alert_currency"
down_revision = "dt1_dividend_ticker_name"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stock_price_alerts",
        sa.Column("currency", sa.String(length=3), nullable=False, server_default="KRW"),
    )
    op.execute(
        """
        UPDATE stock_price_alerts
        SET currency = 'USD'
        WHERE market IN ('NYSE', 'NASDAQ', 'AMEX') AND target_price < 1000
        """
    )


def downgrade() -> None:
    # USD 알림은 원화 칸으로 돌아가면 단위가 틀리므로 끈다(다시 켜기 전에 재입력 필요)
    op.execute("UPDATE stock_price_alerts SET is_active = FALSE WHERE currency = 'USD'")
    op.drop_column("stock_price_alerts", "currency")
