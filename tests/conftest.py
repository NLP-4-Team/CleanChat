"""모든 테스트 공통 설정

로컬 .env에 OPENAI_API_KEY가 있어도 테스트가 실제 API를 호출하지 않도록 키를 지웁니다.
판정 설정(모델·타임아웃·프롬프트 버전·few-shot)도 코드 기본값으로 고정해서, 로컬 .env 값과 관계없이 같은 결과가 나오게 합니다.
(app/main.py가 import 시 load_dotenv()를 실행하므로 테스트마다 다시 설정합니다.)
"""
import pytest


@pytest.fixture(autouse=True)
def _no_openai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


@pytest.fixture(autouse=True)
def _fixed_judge_env(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_SEC", "3")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("PROMPT_VERSION", "v1")
    monkeypatch.setenv("FEWSHOT", "off")
