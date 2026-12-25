"""매매 기록 달러 단가 원본 — 달러로 적은 해외 매매를 수정할 때도 달러로 연다(plans/266)

`trade_records.price_usd`(nullable). 매매 기록 조회가 새 컬럼을 읽으므로 **코드 배포 전에** 적용해야 한다.
계산(수익률·실현손익·양도세)은 계속 `price_krw`만 쓴다. 옛 기록은 채우지 않는다 — 그때 쓴 환율이 남아 있지 않다
(수정 창이 거래일 환율로 달러를 다시 계산해 보인다).

Revision ID: pu1_trade_price_usd
Revises: tu1_transaction_amount_usd
Create Date: 2026-12-25 15:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "pu1_trade_price_usd"
down_revision = "tu1_transaction_amount_usd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trade_records", sa.Column("price_usd", sa.Numeric(18, 4), nullable=True))


def downgrade() -> None:
    op.drop_column("trade_records", "price_usd")
