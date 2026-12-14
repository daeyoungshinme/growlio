"""은퇴 생활비 계획 — user_settings에 생활비·물가·연금 가정 컬럼 추가(plans/224)

전부 nullable, 기존 행은 NULL(화면 기본값 사용). 새 코드가 설정을 읽을 때 이 컬럼을 함께 조회하므로
**코드 배포 전에** 적용해야 한다.

Revision ID: rl1_retirement_living_plan
Revises: bx1_broker_transaction_import
Create Date: 2026-12-14 12:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "rl1_retirement_living_plan"
down_revision = "bx1_broker_transaction_import"
branch_labels = None
depends_on = None

_COLUMNS: tuple[tuple[str, sa.types.TypeEngine], ...] = (
    ("retirement_monthly_expense_krw", sa.Numeric(18, 2)),
    ("retirement_inflation_pct", sa.Numeric(5, 2)),
    ("retirement_post_return_pct", sa.Numeric(5, 2)),
    ("retirement_end_age", sa.Integer()),
    ("retirement_pension_monthly_krw", sa.Numeric(18, 2)),
    ("retirement_pension_start_age", sa.Integer()),
)


def upgrade() -> None:
    for name, type_ in _COLUMNS:
        op.add_column("user_settings", sa.Column(name, type_, nullable=True))


def downgrade() -> None:
    for name, _ in reversed(_COLUMNS):
        op.drop_column("user_settings", name)
