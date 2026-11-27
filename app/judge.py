"""LLM 맥락 판정 (담당: B)

HOLD 메시지만 앞뒤 대화 5~10줄과 함께 LLM에 보내 판정합니다.
- 입력: "[아군] 서폿: ..." 형태, 판정 대상 줄은 ">>> 판정 대상 <<<" 표시
- 출력: {verdict, category, severity, reason} JSON, temperature=0
- 타임아웃 3초, 파싱 실패 1회 재시도, 실패 시 정상 처리 + "판정 실패" 기록, 같은 입력 캐싱

TODO(B): OpenAI 호출, few-shot(data/fewshot.json), 캐시 구현
"""
from app.schemas import Judgement, Msg


def judge(target: Msg, context: list[Msg]) -> Judgement:
    # 임시 구현: 항상 정상
    return Judgement(verdict="정상", category="없음", severity=0, reason="임시 구현")
