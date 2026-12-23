"""같은 드리프트 알림 반복 억제 판정(순수) — plans/248.

매일 확인하는 알림(BOTH 또는 매일 일정)은 이탈이 풀리지 않으면 같은 내용이 매일 온다.
마지막으로 보낸 이탈 내용과 비교해 **바뀌었을 때만** 다시 보내고, 그대로면 일주일에 한 번만 다시 알린다.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

# 같은 이탈이 계속되면 이 일수가 지나야 다시 알린다
REMIND_AFTER_DAYS = 7
# 이미 알린 종목의 이탈 폭이 이만큼(%p) 더 커지면 바로 다시 알린다
GROWTH_RESEND_PP = 2.0


def drift_signature(drifting: list[Any]) -> dict[str, float]:
    """이탈 항목 → {항목 키: 목표 대비 비중 차이(%p, 부호 포함)}. 그룹 행은 그룹 키로 묶는다."""
    return {_item_key(item): round(float(item.weight_diff_pct), 2) for item in drifting}


def _item_key(item: Any) -> str:
    group_key = getattr(item, "group_key", None)
    if group_key:
        return f"group:{group_key}"
    return f"{getattr(item, 'market', '') or ''}:{getattr(item, 'ticker', '') or ''}"


def encode_sent(signature: dict[str, float], sent_on: date) -> str:
    return json.dumps({"on": sent_on.isoformat(), "d": signature}, ensure_ascii=False, sort_keys=True)


def decode_sent(raw: str | None) -> tuple[date, dict[str, float]] | None:
    """저장값이 없거나 깨졌으면 None — 처음 보내는 것으로 본다."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return date.fromisoformat(data["on"]), {str(k): float(v) for k, v in data["d"].items()}
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def should_resend_drift(previous: tuple[date, dict[str, float]] | None, current: dict[str, float], today: date) -> bool:
    """지난번에 보낸 이탈과 비교해 다시 보낼지.

    - 처음이거나 7일이 지났으면 보낸다
    - 새로 벗어난 종목이 있거나, 이미 알린 종목이 반대 방향으로 바뀌었거나 이탈 폭이 2%p 이상 커지면 보낸다
    - 벗어난 종목이 줄기만 했거나 폭이 비슷하면 보내지 않는다(상황이 나빠지지 않았다)
    """
    if previous is None:
        return True
    sent_on, sent = previous
    if (today - sent_on).days >= REMIND_AFTER_DAYS:
        return True
    for key, diff in current.items():
        before = sent.get(key)
        if before is None:
            return True
        if (diff > 0) != (before > 0):
            return True
        if abs(diff) - abs(before) >= GROWTH_RESEND_PP:
            return True
    return False
