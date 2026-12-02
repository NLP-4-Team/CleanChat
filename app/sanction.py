"""제재와 벌점 (담당: C)

채팅금지는 60초가 지나면 저절로 풀립니다.
그래서 상태는 꺼낼 때마다 지금 시각을 보고 다시 정합니다.
"""
import logging
import threading
import time

from app.schemas import Judgement, SanctionState, Status

WARNING_SCORE = 3
BAN_SCORE = 6
REPORT_SCORE = 10
BAN_TIME_SEC = 60

log = logging.getLogger(__name__)

_ledger: dict[str, SanctionState] = {}
_ledger_lock = threading.Lock()


def _calculate_status(state: SanctionState, now: float) -> Status:
    if state.score >= REPORT_SCORE:
        return "신고"
    if (state.banned_until or 0) > now:
        return "채팅금지"
    if state.score >= WARNING_SCORE:
        return "경고"
    return "정상"


def get_state(user_id: str) -> SanctionState:
    with _ledger_lock:
        now = time.time()
        state = _ledger.get(user_id) or SanctionState(user_id=user_id, score=0, status="정상")
        return state.model_copy(update={"status": _calculate_status(state, now)})


def apply_sanction(user_id: str, judgement: Judgement) -> SanctionState:
    with _ledger_lock:
        now = time.time()
        state = _ledger.get(user_id) or SanctionState(user_id=user_id, score=0, status="정상")
        before = _calculate_status(state, now)
        if judgement.verdict == "악성":
            score = state.score + judgement.severity
            banned_until = state.banned_until
            if score >= BAN_SCORE:
                banned_until = max(banned_until or 0, now + BAN_TIME_SEC)
            state = state.model_copy(update={"score": score, "banned_until": banned_until})
            _ledger[user_id] = state
        after = _calculate_status(state, now)
    if after != before:
        log.info("제재 상태 변경 user=%r %s→%s score=%d banned_until=%s", user_id, before, after, state.score, state.banned_until)
    return state.model_copy(update={"status": after})


def is_banned(user_id: str) -> bool:
    with _ledger_lock:
        now = time.time()
        state = _ledger.get(user_id)
        return state is not None and (state.banned_until or 0) > now


def all_states() -> list[SanctionState]:
    with _ledger_lock:
        now = time.time()
        return [state.model_copy(update={"status": _calculate_status(state, now)}) for state in _ledger.values()]


def reset() -> None:
    with _ledger_lock:
        _ledger.clear()
