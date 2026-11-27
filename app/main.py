"""FastAPI 서버 (담당: C)

실행: uvicorn app.main:app --reload  →  http://localhost:8000
API 상세는 노션 'API 명세'를 기준으로 합니다.
"""
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv()

from app import pipeline, sanction  # noqa: E402
from app.schemas import Msg, ProcessResult, SanctionState  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="게임 채팅 악성 발언 탐지")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/admin")
def admin():
    return FileResponse(STATIC / "admin.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/chat", response_model=ProcessResult)
def chat(msg: Msg):
    return pipeline.process(msg)


@app.get("/api/users", response_model=list[SanctionState])
def users():
    return sanction.all_states()


@app.post("/api/reset")
def reset():
    pipeline.reset()
    return {"status": "reset"}
