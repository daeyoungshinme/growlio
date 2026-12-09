"""목표 역산 추천 및 복합신호 배너 스키마."""

from pydantic import BaseModel, Field

from app.constants import MAX_GOAL_CANDIDATE_TICKERS
from app.enums import AssetClass, IndexRegion


class GoalCandidateTicker(BaseModel):
    """사용자가 등록한 목표 역산 추천 후보 종목 — `UserSettings.goal_candidate_tickers` JSONB 1건."""

    ticker: str
    name: str
    market: str
    asset_class: AssetClass = AssetClass.EQUITY
    index_region: IndexRegion | None = None


class GoalRecommendationItem(BaseModel):
    ticker: str
    name: str
    market: str
    weight: float  # 0~100
    # 실시간 조회된 종목별 배당수익률(%) — 배당 목표 제약은 포트폴리오 전체 가중평균에만 걸리므로,
    # 저배당 종목도 분산 목적으로 포함될 수 있다는 걸 화면에서 구분할 수 있게 노출한다.
    # 조회 실패/데이터 없음이면 None.
    dividend_yield_pct: float | None = None


class SuggestedGoalCandidate(BaseModel):
    """등록된 후보만으로 배당 목표를 달성할 수 없을 때 제안되는 미등록 고배당 후보 — 아직
    `UserSettings.goal_candidate_tickers`에 저장되지 않았으며, 사용자가 추천 카드의 "후보에
    추가" 버튼으로 승인해야만 `PUT /settings/goal-candidate-tickers`를 통해 저장된다."""

    ticker: str
    name: str
    market: str
    asset_class: str = "EQUITY"
    dividend_yield_pct: float | None = None


class GoalRecommendation(BaseModel):
    """목표 역산 추천 — 로드맵 A 3단계. 자동 반영되지 않으며 사용자가 확인 후 수동 적용한다."""

    generated_at: str  # ISO timestamp
    # 1시간 캐시가 끝나 마지막 정상 결과(최대 1일)를 주고 뒤에서 다시 계산 중 — 화면이 곧 다시 받는다(plans/212 B4)
    is_stale: bool = False
    # 일부 후보 시세를 못 가져와 빼고 계산함 — 캐시 시간을 정할 때만 쓰고 응답에는 싣지 않는다
    data_incomplete: bool = Field(default=False, exclude=True)
    is_configured: bool  # 목표금액/목표연도 미설정 시 False
    required_return_pct: float | None = None  # 목표 달성에 필요한 연평균 수익률(%)
    required_dividend_yield_pct: float | None = None  # 목표 배당 달성에 필요한 배당수익률(%, 현재 자산 기준)
    recommended_items: list[GoalRecommendationItem] = []
    expected_return_pct: float | None = None  # 추천 비중의 가중평균 CAGR(%) — cagr_lookback_years 기간 기준
    expected_dividend_yield_pct: float | None = None  # 추천 비중의 가중평균 배당수익률(%)
    expected_volatility_pct: float | None = None  # 추천 비중의 연율화 변동성(%, 공분산 기반)
    note: str | None = None  # 미설정/이미 달성/달성 불가/리스크 성향 클램프 등 상태 설명
    cagr_lookback_years: int = 10  # 기대수익률(CAGR) 산출 기간(년) — 진단화면 10년 고정 지표와 다를 수 있음
    risk_tolerance: str = "CONSERVATIVE"  # 적용된 리스크 성향 (CONSERVATIVE/BALANCED/AGGRESSIVE)
    max_weight_pct: float = 40.0  # 적용된 종목당 최대 비중(%)
    market_signal_level: str | None = None  # GREEN|YELLOW|RED — 추천 비중 계산에 반영된 시장 위험 신호 등급
    age_bracket: str | None = None  # 연령대별 추천(get_age_based_recommendation) 전용 — 적용된 나이 구간 라벨
    # recommended_items에 현금성 자산(CMA·파킹통장) 합성 항목이 포함돼 있는지(연령대별 추천 전용,
    # HorizonGoalRecommendation.includes_cash_equivalent와 동일 의미). True면 실제 매수 가능한
    # 티커가 아니므로 프론트에서 포트폴리오 "적용" 버튼을 숨겨야 한다.
    includes_cash_equivalent: bool = False
    # 등록된 후보만으로는 배당 목표를 달성할 수 없을 때 제안되는 미등록 고배당 후보 —
    # 사용자가 승인(추천 카드의 "후보에 추가" 버튼)하기 전까지는 비중 계산에 반영되지 않는다.
    suggested_candidates: list[SuggestedGoalCandidate] = []
    # 배당 목표 대비 판정 상태 — "unreachable"(등록후보로 달성 불가) | "improvable"(달성했지만
    # 더 나은 후보 존재) | "optimal"(달성했고 더 나은 후보 없음) | None(배당목표 미설정).
    # suggested_candidates가 비어 있어도 unreachable/optimal을 구분해 문구를 다르게 보여줄 수 있다.
    dividend_goal_status: str | None = None


class HorizonGoalRecommendation(BaseModel):
    """투자기간(단기/중기/장기) × 세제유형 조합 기반 추천 — 목표 역산이 아닌 기간별 리스크 성향 +
    세제유형별 투자 가능 시장(국내/해외)을 반영한 재배분.

    태그된 계좌가 없는 (기간, 세제유형) 조합은 응답 목록에서 아예 생략된다(카드 자체에서 숨김 처리).
    """

    # 일부 후보 시세를 못 가져와 빼고 계산함 — 캐시 시간을 정할 때만 쓰고 응답에는 싣지 않는다
    data_incomplete: bool = Field(default=False, exclude=True)
    investment_horizon: str  # SHORT_TERM | MID_TERM | LONG_TERM
    tax_type: str  # GENERAL | ISA | PENSION_SAVINGS | IRP | OVERSEAS_DEDICATED
    base_krw: float  # 해당 (기간, 세제유형) 조합에 태그된 계좌들의 자산총액
    account_count: int
    recommended_items: list[GoalRecommendationItem] = []
    # 배당 목표 달성에 필요한 배당수익률(%) — 전체 자산 기준과 동일한 %를 모든 조합에 적용
    required_dividend_yield_pct: float | None = None
    expected_return_pct: float | None = None
    expected_dividend_yield_pct: float | None = None  # 추천 비중의 가중평균 배당수익률(%)
    expected_volatility_pct: float | None = None  # 추천 비중의 연율화 변동성(%, 공분산 기반)
    risk_tolerance: str  # 기간별로 고정 적용됨 (단기=CONSERVATIVE/중기=BALANCED/장기=AGGRESSIVE)
    max_weight_pct: float
    # recommended_items에 현금성 자산(CMA·파킹통장) 합성 항목이 포함돼 있는지(SHORT_TERM 전용).
    # True면 실제 매수 가능한 티커가 아니므로 프론트에서 포트폴리오 "적용" 버튼을 숨겨야 한다.
    includes_cash_equivalent: bool = False
    market_signal_level: str | None = None  # GREEN|YELLOW|RED — 추천 비중 계산에 반영된 시장 위험 신호 등급
    note: str | None = None
    # 등록된 후보만으로는 배당 목표를 달성할 수 없을 때 제안되는 미등록 고배당 후보 —
    # 사용자가 승인(추천 카드의 "후보에 추가" 버튼)하기 전까지는 비중 계산에 반영되지 않는다.
    suggested_candidates: list[SuggestedGoalCandidate] = []
    dividend_goal_status: str | None = None  # GoalRecommendation.dividend_goal_status와 동일 의미


class HorizonRecommendationResponse(BaseModel):
    generated_at: str  # ISO timestamp
    # 1시간 캐시가 끝나 마지막 정상 결과(최대 1일)를 주고 뒤에서 다시 계산 중 — 화면이 곧 다시 받는다(plans/212 B4)
    is_stale: bool = False
    recommendations: list[HorizonGoalRecommendation] = []


class PortfolioExpectedMetrics(BaseModel):
    """포트폴리오의 현재 목표 비중(`Portfolio.items`)에 대한 기대수익률/배당수익률/변동성 —
    "적용 전 비교 미리보기"에서 추천 비중의 같은 지표와 나란히 보여주기 위한 값. 시세 데이터가
    없는 종목은 계산에서 제외되므로, 전 종목이 미확인이면 전부 None."""

    expected_return_pct: float | None = None
    expected_dividend_yield_pct: float | None = None
    expected_volatility_pct: float | None = None


class EtfProfileOut(BaseModel):
    """ETF 기본 정보 — 국내는 Naver etfAnalysis, 해외는 yfinance. 값은 모두 참고용(조회 실패 시 None)."""

    ticker: str
    market: str
    ter_pct: float | None = None  # 연 총보수(%)
    base_index: str | None = None  # 기초지수명(국내 ETF만)
    issuer: str | None = None  # 운용사
    tracking_error_pct: float | None = None  # 추적오차(%, 국내 ETF만)


class OverlapMember(BaseModel):
    ticker: str
    name: str
    market: str
    held: bool  # 실제 보유 중
    candidate: bool  # 후보 ETF로 등록됨(요청에 포함된 후보 목록 기준)
    ter_pct: float | None = None
    base_index: str | None = None


class OverlapGroup(BaseModel):
    """같은 지수를 추종하거나(SAME_INDEX) 사실상 같이 움직이는(HIGH_CORR) 종목 묶음."""

    reasons: list[str]  # "SAME_INDEX" | "HIGH_CORR"
    max_correlation: float | None = None  # HIGH_CORR일 때 그룹 내 최대 주간 수익률 상관계수
    members: list[OverlapMember]
    cheapest_ticker: str | None = None  # 보수 확인된 멤버가 2개 이상이고 차이가 있을 때만
    cheapest_market: str | None = None
    ter_gap_pct: float | None = None  # 그룹 내 최고-최저 보수 차이(%p)


class OverlapCandidateIn(GoalCandidateTicker):
    """후보 관리 모달의 저장 전 편집 목록 1건 — 저장 형식과 같고 입력 길이만 제한한다
    (저장된 기존 값 응답에도 쓰이는 `GoalCandidateTicker`에 제약을 걸면 레거시 행 조회가 깨질 수 있다)."""

    ticker: str = Field(min_length=1, max_length=20)
    name: str = Field(max_length=100)
    market: str = Field(min_length=1, max_length=20)


class CandidateOverlapRequest(BaseModel):
    """`candidates`를 생략하면 저장된 후보 목록을 쓴다. 후보 관리 모달은 저장 전 편집 중 목록을 보낸다."""

    candidates: list[OverlapCandidateIn] | None = Field(default=None, max_length=MAX_GOAL_CANDIDATE_TICKERS)


class CandidateOverlapResponse(BaseModel):
    groups: list[OverlapGroup] = []
    profiles: list[EtfProfileOut] = []  # 후보·관련 보유 ETF의 보수 등(ETF가 아니거나 조회 실패면 목록에서 빠짐)
    price_data_available: bool = True  # False면 시세 조회 실패로 HIGH_CORR 판정을 못 함(SAME_INDEX만)


class CompositeSignalStatus(BaseModel):
    """진단탭 상단 복합신호(시장/리스크) 배너 — 유저 단위 단일 신호."""

    enabled: bool  # UserSettings.composite_signal_alerts_enabled
    triggered: bool  # enabled=True이고 조건(시장 RED 또는 리스크 이상) 충족 시 True
    reason: str | None = None
