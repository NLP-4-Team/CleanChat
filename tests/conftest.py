"""모든 테스트 공통 설정

로컬 .env에 OPENAI_API_KEY가 있어도 테스트가 실제 API를 호출하지 않도록 키를 지웁니다.
(app/main.py가 import 시 load_dotenv()를 실행하므로 테스트마다 다시 지웁니다.)
"""
import pytest


@pytest.fixture(autouse=True)
def _no_openai_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
