"""공통 자료형 (담당: B)

모든 모듈은 이 파일의 형식으로만 데이터를 주고받습니다.
형식을 바꿔야 하면 B와 먼저 이야기하고, 노션 '시스템 구조' 문서와 함께 수정합니다.
"""
from typing import Literal

from pydantic import BaseModel, Field

Team = Literal["아군", "적군"]
Decision = Literal["PASS", "BLOCK", "HOLD"]
Verdict = Literal["악성", "정상"]
Status = Literal["정상", "경고", "채팅금지", "신고"]
Tag = Literal["통과", "차단", "LLM"]
Stage = Literal["filter", "llm", "banned"]


class Msg(BaseModel):
    user_id: str
    team: Team
    text: str
    ts: float


class NormResult(BaseModel):
    original_message: str  # 원본 (화면 표시용)
    normalized_message: str  # 탐지용
    jamo: str  # 자모 분리본


class FilterResult(BaseModel):
    decision: Decision
    score: float = Field(ge=0.0, le=1.0)  # 0~1, 클수록 악성에 가까움
    matched: list[str] = []  # 걸린 사전 단어·신호


class Judgement(BaseModel):
    verdict: Verdict
    category: str  # 욕설 / 패드립 / 성별·지역 비하 / 조롱 / 없음
    severity: int = Field(ge=0, le=5)  # 정상이면 0, 악성이면 1~5
    reason: str


class SanctionState(BaseModel):
    user_id: str
    score: int
    status: Status
    banned_until: float | None = None


class ProcessResult(BaseModel):
    """process()의 반환 형식. C가 화면에서 그대로 사용합니다."""

    message_id: str
    user_id: str
    team: Team
    original_message: str
    display_text: str
    tag: Tag
    stage: Stage
    judgement: Judgement | None = None
    sanction: SanctionState | None = None
    latency_ms: int
    llm_called: bool
