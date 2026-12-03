"""FastAPI 서버 (담당: C)

실행: uvicorn app.main:app --reload  →  http://localhost:8000
"""
import threading
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

load_dotenv()

from app import pipeline, sanction  # noqa: E402
from app.schemas import Msg, ProcessResult, SanctionState, Team  # noqa: E402

STATIC = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="게임 채팅 악성 발언 탐지")
app.mount("/static", StaticFiles(directory=STATIC), name="static")


class SanctionStateWithTeam(SanctionState):
    team: Team


class ChatStats(BaseModel):
    message_count: int
    blocked_count: int
    llm_called_ratio: float
    avg_latency_ms: float


_team_by_user_id: dict[str, Team] = {}
_chat_stats = {"message_count": 0, "blocked_count": 0, "llm_called_count": 0, "latency_ms_sum": 0}
_team_and_stats_lock = threading.Lock()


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
    # 팀은 처리 전에 기록합니다.
    # 처리 뒤에 기록하면 먼저 보낸 요청이 늦게 끝날 때 최신 팀을 덮어씁니다.
    with _team_and_stats_lock:
        _team_by_user_id[msg.user_id] = msg.team
    result = pipeline.process(msg)
    with _team_and_stats_lock:
        if result.stage != "banned":
            _chat_stats["message_count"] += 1
            _chat_stats["blocked_count"] += result.judgement is not None and result.judgement.verdict == "악성"
            _chat_stats["llm_called_count"] += result.llm_called
            _chat_stats["latency_ms_sum"] += result.latency_ms
    return result


@app.get("/api/users", response_model=list[SanctionStateWithTeam])
def users():
    with _team_and_stats_lock:
        team_by_user_id = dict(_team_by_user_id)
    return [
        SanctionStateWithTeam(**sanction.get_state(user_id).model_dump(), team=team)
        for user_id, team in team_by_user_id.items()
    ]


@app.get("/api/chat-stats", response_model=ChatStats)
def get_chat_stats():
    with _team_and_stats_lock:
        totals = dict(_chat_stats)
    message_count = totals["message_count"]
    return ChatStats(
        message_count=message_count,
        blocked_count=totals["blocked_count"],
        llm_called_ratio=totals["llm_called_count"] / message_count if message_count else 0,
        avg_latency_ms=totals["latency_ms_sum"] / message_count if message_count else 0,
    )


@app.post("/api/reset")
def reset():
    pipeline.reset()
    with _team_and_stats_lock:
        _team_by_user_id.clear()
        _chat_stats.update(message_count=0, blocked_count=0, llm_called_count=0, latency_ms_sum=0)
    return {"status": "reset"}
