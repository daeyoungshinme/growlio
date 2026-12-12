"""현재·목표 비중의 위험-수익 위치 — 효율 분석 카드의 "리스크·수익 변화".

최근 1년 원화 주간 수익률(`krw_series`)에 축소추정을 적용한다.

함정: 두 위치는 **같은 종목 집합에서 한 번 낸 추정치**로 계산한다. 축소추정은 입력 종목 전체의 평균 쪽으로 당기므로
따로 추정하면 같은 종목의 기대수익·위험이 양쪽에서 달라져 비교가 어긋난다.
"""

from __future__ import annotations

import asyncio
import math

from app.services.market_data.krw_series import WeeklyReturns, get_weekly_krw_returns
from app.utils.cache_keys import CacheStoreType

RISK_FREE_RATE_PCT = 3.0
"""현금 몫의 기대수익률이자 샤프 계산 기준(%)."""


def compute_risk_return_positions(
    current: dict[str, float],
    target: dict[str, float],
    returns_map: dict[str, WeeklyReturns],
) -> tuple[dict | None, dict | None]:
    """(현재, 목표) 위치 {"risk": %, "return": %}. 시세를 하나도 못 받은 쪽은 None.

    current/target은 {yf 심볼: 전체 대비 비중(0~1)}이고, 합이 1에 못 미치는 몫은 현금(위험 0, 무위험 수익률)이다.
    시세가 없는 종목은 그 쪽의 나머지 종목 비중으로 나눠 채운다.
    """
    import numpy as np

    from app.services.estimation import (
        MIN_RETURN_WEEKS,
        annualized_weekly_covariance,
        common_week_returns,
        shrink_expected_returns,
    )

    valid = [s for s in {**current, **target} if len(returns_map.get(s) or {}) >= MIN_RETURN_WEEKS]
    mean_pct = cov = None
    if valid:
        rets = common_week_returns(valid, returns_map)
        if rets.shape[1] >= MIN_RETURN_WEEKS:
            # 축소추정의 노이즈 가정(5%p)은 % 단위다 — 소수로 넘기면 전 종목이 평균 하나로 뭉개진다
            # 기대수익률은 종목마다 자기 이력 전체로 낸다 — 공통 주만 쓰면 상장 석 달 된 종목 하나가 나머지 종목의
            # 1년 수익률까지 석 달치 연환산으로 바꾼다(plans/216 D3)
            own_mean = np.array([np.mean(list(returns_map[s].values())) for s in valid])
            mean_pct = shrink_expected_returns(own_mean * 52 * 100)
            cov = annualized_weekly_covariance(rets)

    def _position(weights: dict[str, float]) -> dict | None:
        stock_share = min(sum(weights.values()), 1.0)
        if stock_share <= 0:
            return {"risk": 0.0, "return": RISK_FREE_RATE_PCT}
        w = np.array([weights.get(s, 0.0) for s in valid], dtype=float)
        if mean_pct is None or cov is None or w.sum() <= 0:
            return None
        w = w / w.sum() * stock_share
        ret = float(w @ mean_pct) + (1 - stock_share) * RISK_FREE_RATE_PCT
        vol = float(np.sqrt(w @ cov @ w)) * 100
        if not (math.isfinite(ret) and math.isfinite(vol)):
            return None
        return {"risk": round(vol, 2), "return": round(ret, 2)}

    return _position(current), _position(target)


async def get_risk_return_positions(
    current: dict[str, float], target: dict[str, float], cache: CacheStoreType = None
) -> tuple[dict | None, dict | None]:
    returns_map = await get_weekly_krw_returns(cache, [*current, *target])
    return await asyncio.to_thread(compute_risk_return_positions, current, target, returns_map)
