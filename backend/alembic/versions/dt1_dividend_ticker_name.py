"""add transactions.ticker_name + 배당 종목 값을 종목코드로 정규화

배당 내역 ticker에 거래 모달 경로는 종목명, 내역 탭 폼 경로는 종목코드가 섞여 저장돼 같은 종목 배당이 집계에서
둘로 갈리고 (계좌, 종목, 날짜) 중복 방지 인덱스도 걸리지 않았다(plans/186). ticker는 종목코드로, 표시용 이름은
새 컬럼 ticker_name에 둔다.

데이터 보정(현재 보유 종목으로 확인되는 행만):
- 종목명으로 저장된 행 → 그 계좌 현재 보유 종목의 코드로 바꾸고 이름은 ticker_name으로. 같은 날 코드 행이 이미 있으면
  중복 방지 인덱스에 걸리므로 그 행은 건너뛴다
- 종목코드로 저장된 행 → ticker_name을 보유 종목 이름으로 채운다
판 종목·계좌 미지정 행은 그대로 둔다(화면은 ticker를 그대로 보여 준다).

Revision ID: dt1_dividend_ticker_name
Revises: db3_dip_buy_reserve_accounts
Create Date: 2026-12-07 12:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "dt1_dividend_ticker_name"
down_revision = "db3_dip_buy_reserve_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("ticker_name", sa.String(length=200), nullable=True))
    op.execute(
        """
        UPDATE transactions t
        SET ticker_name = t.ticker, ticker = p.ticker
        FROM (
            SELECT DISTINCT ON (account_id, name) account_id, name, ticker
            FROM positions
            WHERE snapshot_id IS NULL AND name <> ''
            ORDER BY account_id, name, ticker
        ) p
        WHERE t.transaction_type = 'DIVIDEND'
          AND t.account_id = p.account_id
          AND t.ticker = p.name
          AND t.ticker <> p.ticker
          AND NOT EXISTS (
              SELECT 1 FROM transactions d
              WHERE d.transaction_type = 'DIVIDEND'
                AND d.account_id = t.account_id
                AND d.ticker = p.ticker
                AND d.transaction_date = t.transaction_date
          )
        """
    )
    op.execute(
        """
        UPDATE transactions t
        SET ticker_name = p.name
        FROM (
            SELECT DISTINCT ON (account_id, ticker) account_id, ticker, name
            FROM positions
            WHERE snapshot_id IS NULL AND name <> ''
            ORDER BY account_id, ticker, name
        ) p
        WHERE t.transaction_type = 'DIVIDEND'
          AND t.account_id = p.account_id
          AND t.ticker = p.ticker
          AND t.ticker_name IS NULL
        """
    )


def downgrade() -> None:
    # 코드로 바꾼 ticker는 되돌리지 않는다 — 집계는 코드 기준으로도 동작한다
    op.drop_column("transactions", "ticker_name")
