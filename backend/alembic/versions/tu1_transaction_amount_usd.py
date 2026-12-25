"""거래 원래 달러 금액 — 달러로 들어온 배당·입출금·이자를 달러로 보이게(plans/265)

`transactions.amount_usd`(nullable). 거래 목록 조회가 새 컬럼을 읽으므로 **코드 배포 전에** 적용해야 한다.

이미 가져온 증권사 행(`source=BROKER`)은 메모에 남은 달러 금액으로 채운다:
- 입출금·배당 "증권사 거래내역 12.34 USD"
- 월별 이자 "증권사 이자 12월 합계 3건 (1.23 USD)"
원화/달러 비율이 환율로 볼 수 없는 행(같은 날 두 건이 한 행에 합산돼 메모가 첫 건만 가리키는 행 등)은 건너뛴다 —
그 행은 원화로 보인다.

Revision ID: tu1_transaction_amount_usd
Revises: ah1_alert_inbox
Create Date: 2026-12-25 10:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "tu1_transaction_amount_usd"
down_revision = "ah1_alert_inbox"
branch_labels = None
depends_on = None

_BACKFILL = r"""
WITH parsed AS (
    SELECT id, amount,
           REPLACE(
               COALESCE(
                   SUBSTRING(notes FROM '^증권사 거래내역 ([0-9,]+\.[0-9]{2}) USD$'),
                   SUBSTRING(notes FROM '^증권사 이자 [0-9]+월 합계 [0-9]+건 \(([0-9,]+\.[0-9]{2}) USD\)$')
               ),
               ',', ''
           )::numeric AS usd
    FROM transactions
    WHERE source = 'BROKER' AND amount_usd IS NULL AND notes LIKE '%USD%'
)
UPDATE transactions t
SET amount_usd = p.usd
FROM parsed p
WHERE t.id = p.id
  AND p.usd > 0
  AND p.amount / p.usd BETWEEN 800 AND 2500
"""


def upgrade() -> None:
    op.add_column("transactions", sa.Column("amount_usd", sa.Numeric(18, 2), nullable=True))
    op.execute(_BACKFILL)


def downgrade() -> None:
    op.drop_column("transactions", "amount_usd")
