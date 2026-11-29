"""화면 사용 횟수 일 집계 (plans/158 C) — 어떤 화면·도구를 실제로 쓰는지 판단 근거.

(사용자, 날짜, 화면 키)당 한 행, 횟수만 쌓는다. 외부 분석 서비스로 보내지 않는다. 탈퇴 시 CASCADE로 지워진다.
"""

from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import Date, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class UsageDaily(Base):
    __tablename__ = "usage_daily"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    screen: Mapped[str] = mapped_column(String(60), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
