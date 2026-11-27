"""1차 필터 (담당: A)

탐지용 문자열을 욕설 사전·은어 허용 목록·비꼼 신호와 대조해 세 갈래로 나눕니다.
- BLOCK: 사전 단어와 정확히 일치
- HOLD : 편집거리로 비슷함 / 비꼼 신호 / 최근 경고 유저 → LLM 판정으로
- PASS : 해당 없음

사전 파일: data/badwords.txt, data/whitelist.txt, data/sarcasm_signals.txt (D 작성)

TODO(A): 임시 구현을 실제 로직으로 교체하세요.
"""
from app.schemas import FilterResult, Msg, NormResult


def filter_msg(norm: NormResult, recent: list[Msg]) -> FilterResult:
    # 임시 구현: 모든 메시지를 통과
    return FilterResult(decision="PASS", score=0.0, matched=[])
