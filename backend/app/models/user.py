import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import JSON, Boolean, Date, DateTime, ForeignKey, Integer, Numeric, String, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.asset import AssetAccount


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(100))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    needs_password_reset: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    settings: Mapped["UserSettings"] = relationship(back_populates="user", uselist=False, passive_deletes=True)
    asset_accounts: Mapped[list["AssetAccount"]] = relationship(back_populates="user", passive_deletes=True)


class UserSettings(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    # 투자 목표
    goal_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    goal_annual_return_pct: Mapped[float | None] = mapped_column(Numeric(5, 2))
    goal_start_date: Mapped[date | None] = mapped_column(Date)
    goal_initial_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    annual_deposit_goal: Mapped[float | None] = mapped_column(Numeric(18, 2))
    monthly_deposit_amount: Mapped[float | None] = mapped_column(Numeric(18, 2))
    retirement_target_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    annual_dividend_goal: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    # 연령대별 목표 역산 추천 전용 — 사용자가 직접 선택한 연령대(20대/30대/40대/50대/60대 이상)
    age_group: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # 출생연도 — 온보딩에서 실제 나이를 입력받아 age_group을 자동 파생하는 데 사용
    # (goal_age_recommendation_service.age_group_from_birth_year)
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 목표 역산 추천 엔진에 병합할 사용자 등록 후보 ETF (RECOMMENDATION_UNIVERSE 외 추가분, 최대 10개)
    goal_candidate_tickers: Mapped[list[dict] | None] = mapped_column(JSON, nullable=True)
    # 목표 역산 추천 엔진 파라미터 (사용자 조정 가능, NULL이면 기존 하드코딩 기본값 사용 — 하위호환)
    goal_risk_tolerance: Mapped[str | None] = mapped_column(String(20), nullable=True)
    goal_max_weight_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    goal_cagr_lookback_years: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 단기(SHORT_TERM) 추천의 주식 최소 비중(%) — NULL이면 기본값 80% 사용
    goal_short_term_equity_floor_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    # 전체 자산 기준 목표 역산 추천(get_goal_recommendation) 전용 자산군 상한(%) — NULL이면 상한
    # 없음(기존 동작과 동일). goal_portfolio_optimizer.py의 class_bounds={"BOND": (0, .../100)}
    # 형태로 변환되어 전달된다(goal_recommendation_service._compute_overall_class_bounds).
    goal_bond_ceiling_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    goal_cash_ceiling_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    # 은퇴 생활비 계획(plans/224) — 금액은 현재 가치 월액. NULL이면 프론트 기본값(`constants/retirementPlan.ts`)
    retirement_monthly_expense_krw: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    retirement_inflation_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    retirement_post_return_pct: Mapped[float | None] = mapped_column(Numeric(5, 2), nullable=True)
    retirement_end_age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    retirement_pension_monthly_krw: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    retirement_pension_start_age: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 위 두 금액을 입력한 날(KST) — 그 뒤 오른 물가를 화면이 반영하는 기준. 서버만 쓴다(plans/226)
    retirement_expense_set_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    retirement_pension_set_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    # DART OpenAPI 자격증명 (AES-256 암호화)
    dart_api_key: Mapped[str | None] = mapped_column(String(512))
    # 알림 설정
    notification_email: Mapped[str | None] = mapped_column(String(255))
    monthly_report_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # drift가 없어도 리스크 집중/시장 위험 신호가 있으면 추가로 발송 — 신호 자체가 유저 단위이므로 계정 단일 설정
    composite_signal_alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # 등급 전환과 무관하게 매일 08:30 KST에 현재 시장 신호를 요약 발송 — 옵트인(기본 OFF)
    market_signal_daily_digest_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 11~12월 매주 월요일 09:00 KST에 손실수확·공제한도 요약 발송 — 옵트인(기본 OFF)
    year_end_tax_reminder_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 자산/입금/배당 목표 달성 시 알림(GOAL_ASSET/GOAL_DEPOSIT/GOAL_DIVIDEND) — 기존 항상 켜짐 동작 유지 위해 기본 True
    goal_achievement_alerts_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # 매주 월요일 09:15 KST — 목표 역산 추천 비중이 타겟 포트폴리오의 현재 목표 비중과 유의미하게
    # 달라지면 이메일/푸시 발송 — 옵트인(기본 OFF)
    recommendation_drift_alert_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # 적립 챌린지 독려·결산 알림(CHALLENGE_REMINDER/CHALLENGE_WRAPUP) 전역 수신 — 옵트인(기본 OFF).
    # job이 이 플래그로 1차 필터, 챌린지별 InvestmentChallenge.reminder_enabled로 2차 필터
    challenge_reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    # AUTO 리밸런싱(대기 플랜 생성) 유저 단위 하루 합산 거래대금 상한(KRW) — NULL이면 상한 없음(기존
    # 동작과 동일, 기본값). 주문 1건당 상한(auto_rebalancing_max_order_value_krw, env 설정)과 별개로,
    # PER_ACCOUNT 스코프에서 여러 알림이 같은 날 각각 개별 상한까지 트리거될 때 합산 노출을 제한한다.
    auto_rebalancing_daily_value_cap_krw: Mapped[float | None] = mapped_column(Numeric(18, 2), nullable=True)
    # 절세 액션 플랜의 연금 세액공제율 분기(IncomeBracket: UNDER_55M/OVER_55M) — NULL이면 13.2% 하한값으로 추정
    income_bracket: Mapped[str | None] = mapped_column(String(20), nullable=True)
    fcm_token: Mapped[str | None] = mapped_column(String(512))
    # 알림 수신함을 마지막으로 연 시각 — 이보다 늦은 발송 이력이 "새 알림"(plans/261 D). 행마다 읽음을 두지 않는다
    alerts_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship(back_populates="settings")
