"""인터페이스 테스트

각 모듈이 '시스템 구조' 문서의 입출력 형식을 지키는지만 확인합니다.
임시 구현이든 실제 구현이든 이 테스트는 항상 통과해야 합니다.
기능 테스트는 test_normalize.py, test_filter.py처럼 각자 파일을 추가합니다.
"""
from fastapi.testclient import TestClient

from app import pipeline
from app.filter import filter_msg
from app.judge import judge
from app.main import app
from app.normalize import normalize
from app.sanction import apply_sanction, is_banned
from app.schemas import FilterResult, Judgement, Msg, NormResult, ProcessResult, SanctionState

MSG = Msg(user_id="서폿", team="아군", text="미드 갱 좀 와주세요", ts=0.0)


def test_normalize_returns_normresult():
    r = normalize("바.보")
    assert isinstance(r, NormResult)
    assert r.original_message == "바.보"


def test_filter_returns_filterresult():
    r = filter_msg(normalize(MSG.text), [])
    assert isinstance(r, FilterResult)
    assert r.decision in ("PASS", "BLOCK", "HOLD")


def test_judge_returns_judgement():
    r = judge(MSG, [])
    assert isinstance(r, Judgement)
    assert r.verdict in ("악성", "정상")


def test_sanction_returns_state():
    j = Judgement(verdict="정상", category="없음", severity=0, reason="")
    assert isinstance(apply_sanction("테스트", j), SanctionState)
    assert isinstance(is_banned("테스트"), bool)


def test_process_returns_processresult():
    pipeline.reset()
    r = pipeline.process(MSG)
    assert isinstance(r, ProcessResult)
    assert r.tag in ("통과", "차단", "LLM")


def test_chat_api():
    client = TestClient(app)
    res = client.post("/api/chat", json=MSG.model_dump())
    assert res.status_code == 200
    assert "display_text" in res.json()
