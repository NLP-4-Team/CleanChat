"""전체 연결 (담당: B)

채팅 금지 확인 → 정규화 → 1차 필터 → (HOLD면) LLM 판정 → (악성이면) 제재 → 결과 반환
각 모듈이 임시 구현이어도 전체 흐름은 처음부터 동작합니다.
"""
import time
from collections import deque
from itertools import count

from app import sanction
from app.filter import filter_msg, filter_options_from_env
from app.judge import judge
from app.normalize import normalize
from app.schemas import Judgement, Msg, ProcessResult

CONTEXT_SIZE = 8  # LLM에 함께 보낼 직전 대화 줄 수
BLOCK_SEVERITY = 3  # 1차 필터 BLOCK 시 고정 심각도 (제안 ④)

_history: deque[Msg] = deque(maxlen=100)
_ids = count(1)


def _mask(text: str) -> str:
    return "■" * max(len(text), 4)


def process(msg: Msg) -> ProcessResult:
    started = time.perf_counter()
    message_id = f"m_{next(_ids):04d}"

    def result(**kw) -> ProcessResult:
        latency = int((time.perf_counter() - started) * 1000)
        return ProcessResult(
            message_id=message_id,
            user_id=msg.user_id,
            team=msg.team,
            original_message=msg.text,
            latency_ms=latency,
            **kw,
        )

    # ① 채팅 금지 확인
    if sanction.is_banned(msg.user_id):
        return result(
            display_text="",
            tag="차단",
            stage="banned",
            sanction=sanction.get_state(msg.user_id),
            llm_called=False,
        )

    recent = list(_history)[-CONTEXT_SIZE:]
    _history.append(msg)

    # ② 정규화 → ③ 1차 필터
    norm = normalize(msg.text)
    warned = sanction.get_state(msg.user_id).status != "정상"
    filt = filter_msg(norm, recent, warned=warned, **filter_options_from_env())

    if filt.decision == "PASS":
        return result(display_text=msg.text, tag="통과", stage="filter", llm_called=False)

    if filt.decision == "BLOCK":
        judgement = Judgement(
            verdict="악성",
            category="욕설",
            severity=BLOCK_SEVERITY,
            reason=f"사전 일치: {', '.join(filt.matched)}" if filt.matched else "사전 일치",
        )
        state = sanction.apply_sanction(msg.user_id, judgement)
        return result(
            display_text=_mask(msg.text),
            tag="차단",
            stage="filter",
            judgement=judgement,
            sanction=state,
            llm_called=False,
        )

    # ④ HOLD → LLM 맥락 판정
    judgement = judge(msg, recent, filt=filt, warned=warned)
    if judgement.verdict == "악성":
        state = sanction.apply_sanction(msg.user_id, judgement)
        display = _mask(msg.text)
    else:
        state = sanction.get_state(msg.user_id)
        display = msg.text

    return result(
        display_text=display,
        tag="LLM",
        stage="llm",
        judgement=judgement,
        sanction=state,
        llm_called=True,
    )


def reset() -> None:
    _history.clear()
    sanction.reset()
