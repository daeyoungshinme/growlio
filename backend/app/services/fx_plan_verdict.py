"""환전 판정 단계·근거 문구 — 순수 계산(plans/253). 거시 참고값은 근거 줄일 뿐 단계에 쓰지 않는다."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.services.fx_plan_position import MOMENTUM_Z, ZONE_LEVEL, FxPosition, FxVerdictLevel, FxZone, fx_zone


@dataclass(frozen=True)
class FxMacro:
    """거시 참고값 — 판정 점수에 쓰지 않고 근거 목록에 "참고"로만 보인다(환율 방향 예측력이 약하다)."""

    dollar_index_deviation_pct: float | None = None  # 달러인덱스(DTWEXBGS) 20일선 대비(%)
    us_kr_rate_gap_pp: float | None = None  # 미국 − 한국 3개월 금리(%p)


FxReasonTone = Literal["GOOD", "NEUTRAL", "BAD"]  # GOOD = 지금 환전에 유리한 근거


@dataclass(frozen=True)
class FxVerdictReason:
    kind: Literal["POSITION", "MOMENTUM", "URGENT", "MACRO"]
    text: str
    tone: FxReasonTone


@dataclass(frozen=True)
class FxVerdict:
    level: FxVerdictLevel
    reasons: list[FxVerdictReason]
    urgent_usd: float = 0.0  # 위치와 상관없이 지금 환전할 달러(대기 매수·임박 적립 부족분)
    urgent_reason: str | None = None


_ZONE_WORD: dict[FxZone, str] = {"CHEAP": "낮은 편", "NEUTRAL": "중간", "EXPENSIVE": "높은 편"}
_ZONE_TONE: dict[FxZone, FxReasonTone] = {"CHEAP": "GOOD", "NEUTRAL": "NEUTRAL", "EXPENSIVE": "BAD"}


def _percentile_label(pct: float) -> str:
    """높은 쪽을 "하위 83%"로 쓰면 낮다는 뜻으로 읽힌다 — 절반을 넘으면 "상위"로 센다(프론트 `percentileLabel`)."""
    rounded = round(pct)
    return f"상위 {max(1, 100 - rounded)}%" if rounded > 50 else f"하위 {rounded}%"


def _position_reasons(position: FxPosition) -> list[FxVerdictReason]:
    reasons = []
    windows = (("1년", position.percentile_1y), ("3년", position.percentile_3y), ("5년", position.percentile_5y))
    for label, pct in windows:
        if pct is None:
            continue
        zone = fx_zone(pct)
        reasons.append(
            FxVerdictReason("POSITION", f"{label} 중 {_ZONE_WORD[zone]} ({_percentile_label(pct)})", _ZONE_TONE[zone])
        )
    return reasons


def _momentum_reason(position: FxPosition) -> FxVerdictReason | None:
    dev = position.deviation_ma20_pct
    if position.momentum_z >= MOMENTUM_Z:
        return FxVerdictReason(
            "MOMENTUM", f"최근 빠르게 올랐어요 (20일 평균보다 {dev:+.1f}%) — 한 단계 신중하게 봤어요", "BAD"
        )
    if position.momentum_z <= -MOMENTUM_Z:
        return FxVerdictReason(
            "MOMENTUM", f"최근 빠르게 내렸어요 (20일 평균보다 {dev:+.1f}%) — 한 단계 적극적으로 봤어요", "GOOD"
        )
    return None


def _macro_reasons(macro: FxMacro | None) -> list[FxVerdictReason]:
    if macro is None:
        return []
    reasons = []
    dev = macro.dollar_index_deviation_pct
    if dev is not None:
        trend = "강세" if dev > 1 else "약세" if dev < -1 else "평소 수준"
        reasons.append(
            FxVerdictReason("MACRO", f"참고: 달러인덱스가 20일 평균보다 {dev:+.1f}% — 달러 {trend}", "NEUTRAL")
        )
    gap = macro.us_kr_rate_gap_pp
    if gap is not None:
        side = "높아요" if gap > 0 else "낮아요"
        text = (
            "참고: 한미 단기 금리가 비슷해요"
            if abs(gap) < 0.05
            else f"참고: 미국 단기 금리가 한국보다 {abs(gap):.1f}%p {side}"
        )
        reasons.append(FxVerdictReason("MACRO", text, "NEUTRAL"))
    return reasons


def compute_fx_verdict(
    position: FxPosition,
    urgent_usd: float = 0.0,
    urgent_reason: str | None = None,
    macro: FxMacro | None = None,
) -> FxVerdict:
    """판정 한 줄의 단계와 근거 목록. 단계는 `position.level`(위치 + 급등락) 그대로 — 급함은 단계를 바꾸지 않고
    "필요한 만큼은 지금"으로 따로 보인다. 거시 참고는 단계에 쓰지 않는다."""
    reasons = _position_reasons(position)
    momentum = _momentum_reason(position)
    if momentum:
        reasons.append(momentum)
    urgent = round(max(urgent_usd, 0.0), 2)
    if urgent > 0 and urgent_reason:
        reasons.insert(0, FxVerdictReason("URGENT", urgent_reason, "NEUTRAL"))
    reasons.extend(_macro_reasons(macro))
    return FxVerdict(
        level=position.level or ZONE_LEVEL[position.zone],
        reasons=reasons,
        urgent_usd=urgent,
        urgent_reason=urgent_reason if urgent > 0 else None,
    )


def build_urgent_reason(waiting_usd: float, dca_short_usd: float, dca_days: int | None) -> str | None:
    parts = []
    if waiting_usd > 0:
        parts.append(f"환전을 기다리는 적립 매수에 ${waiting_usd:,.0f}")
    if dca_short_usd > 0 and dca_days is not None:
        when = "오늘" if dca_days == 0 else f"{dca_days}일 뒤"
        parts.append(f"{when} 적립에 ${dca_short_usd:,.0f} 부족")
    return " · ".join(parts) or None
