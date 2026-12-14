"""은퇴 생활비·연금 입력일 — 입력 뒤 오른 물가를 자동 반영하는 기준일(plans/226)

둘 다 nullable(NULL = 보정 안 함). 이미 입력한 값은 적용일을 입력일로 본다(rl1 적용과 같은 시기라 차이가 거의 없다).
새 코드가 설정을 읽을 때 이 컬럼을 함께 조회하므로 **코드 배포 전에** 적용해야 한다.

Revision ID: rl2_retirement_amount_dates
Revises: rl1_retirement_living_plan
Create Date: 2026-12-14 15:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "rl2_retirement_amount_dates"
down_revision = "rl1_retirement_living_plan"
branch_labels = None
depends_on = None

# (금액 컬럼, 입력일 컬럼)
_PAIRS = (
    ("retirement_monthly_expense_krw", "retirement_expense_set_on"),
    ("retirement_pension_monthly_krw", "retirement_pension_set_on"),
)


def upgrade() -> None:
    for amount, set_on in _PAIRS:
        op.add_column("user_settings", sa.Column(set_on, sa.Date(), nullable=True))
        op.execute(
            f"UPDATE user_settings SET {set_on} = (now() AT TIME ZONE 'Asia/Seoul')::date WHERE {amount} IS NOT NULL"
        )


def downgrade() -> None:
    for _, set_on in reversed(_PAIRS):
        op.drop_column("user_settings", set_on)
