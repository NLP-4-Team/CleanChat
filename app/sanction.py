"""제재 · 벌점 장부 (담당: C)

악성 판정 시 심각도만큼 벌점을 누적하고 상태를 갱신합니다.
기본안: 0~2 정상 / 3 이상 경고 / 6 이상 채팅 금지(시연 60초) / 10 이상 신고
벌점은 감소하지 않고 reset()으로만 초기화합니다.

TODO(C): 임시 구현을 실제 로직으로 교체하세요.
"""
from app.schemas import Judgement, SanctionState

_ledger: dict[str, SanctionState] = {}


def get_state(user_id: str) -> SanctionState:
    return _ledger.get(user_id, SanctionState(user_id=user_id, score=0, status="정상"))


def apply_sanction(user_id: str, judgement: Judgement) -> SanctionState:
    # 임시 구현: 벌점만 더하고 상태는 그대로
    state = get_state(user_id)
    if judgement.verdict == "악성":
        state = state.model_copy(update={"score": state.score + judgement.severity})
    _ledger[user_id] = state
    return state


def is_banned(user_id: str) -> bool:
    # 임시 구현: 아무도 금지되지 않음
    return False


def all_states() -> list[SanctionState]:
    return list(_ledger.values())


def reset() -> None:
    _ledger.clear()
