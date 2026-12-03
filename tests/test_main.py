import pytest
from fastapi.testclient import TestClient

from app import pipeline, sanction
from app.main import app
from app.schemas import FilterResult, Judgement, ProcessResult


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture(autouse=True)
def empty_server_state(client):
    client.post("/api/reset")
    yield
    client.post("/api/reset")


def make_fake_filter(decision):
    def fake_filter(norm, recent, warned=False):
        return FilterResult(decision=decision, score=0.0)

    return fake_filter


def make_fake_judge(judgement):
    def fake_judge(target, context, filt=None, warned=False):
        return judgement

    return fake_judge


def send(client, user_id, team, text="테스트 메시지"):
    response = client.post("/api/chat", json={"user_id": user_id, "team": team, "text": text, "ts": 0.0})
    assert response.status_code == 200
    return response.json()


def get_chat_stats(client):
    response = client.get("/api/chat-stats")
    assert response.status_code == 200
    return response.json()


def get_users(client):
    response = client.get("/api/users")
    assert response.status_code == 200
    return response.json()


def test_chat_stats_5_messages_returns_5_total_3_blocked_0_4_llm_ratio(client, monkeypatch):
    normal = Judgement(verdict="정상", category="없음", severity=0, reason="테스트")
    toxic = Judgement(verdict="악성", category="조롱", severity=2, reason="테스트")

    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("PASS"))
    send(client, "탑", "아군")
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("BLOCK"))
    send(client, "정글", "아군")
    send(client, "서폿", "아군")
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("HOLD"))
    monkeypatch.setattr(pipeline, "judge", make_fake_judge(normal))
    send(client, "미드", "적군")
    monkeypatch.setattr(pipeline, "judge", make_fake_judge(toxic))
    send(client, "원딜", "적군")

    stats = get_chat_stats(client)

    assert stats["message_count"] == 5
    assert stats["blocked_count"] == 3
    assert stats["llm_called_ratio"] == 0.4


def test_chat_stats_average_latency_skips_banned(client, monkeypatch):
    def make_process_result(latency_ms, stage, tag):
        return ProcessResult(
            message_id="m",
            user_id="서폿",
            team="아군",
            original_message="테스트 메시지",
            display_text="" if stage == "banned" else "테스트 메시지",
            tag=tag,
            stage=stage,
            latency_ms=latency_ms,
            llm_called=False,
        )

    results = iter(
        [
            make_process_result(10, "filter", "통과"),
            make_process_result(31, "filter", "통과"),
            make_process_result(500, "banned", "차단"),
        ]
    )
    monkeypatch.setattr(pipeline, "process", lambda msg: next(results))
    for _ in range(3):
        send(client, "서폿", "아군")

    stats = get_chat_stats(client)

    assert stats["message_count"] == 2
    assert stats["avg_latency_ms"] == 20.5


def test_chat_stats_no_messages_returns_all_0(client):
    stats = get_chat_stats(client)

    assert stats == {"message_count": 0, "blocked_count": 0, "llm_called_ratio": 0, "avg_latency_ms": 0}


def test_chat_stats_banned_message_keeps_all_stats(client, monkeypatch):
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("BLOCK"))
    send(client, "원딜", "아군")
    send(client, "원딜", "아군")
    before = get_chat_stats(client)

    rejected = send(client, "원딜", "아군")

    assert rejected["stage"] == "banned"
    assert get_chat_stats(client) == before


def test_users_after_normal_chat_returns_team_and_0_score_users(client, monkeypatch):
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("PASS"))
    send(client, "서폿", "아군")
    send(client, "정글", "적군")

    users = sorted(get_users(client), key=lambda user: user["user_id"])

    assert users == [
        {"user_id": "서폿", "team": "아군", "score": 0, "status": "정상", "banned_until": None},
        {"user_id": "정글", "team": "적군", "score": 0, "status": "정상", "banned_until": None},
    ]


def test_users_team_changed_returns_last_team(client, monkeypatch):
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("BLOCK"))
    send(client, "탑", "아군")
    send(client, "탑", "적군")
    assert [(user["user_id"], user["team"]) for user in get_users(client)] == [("탑", "적군")]

    rejected = send(client, "탑", "아군")

    assert rejected["stage"] == "banned"
    assert [(user["user_id"], user["team"]) for user in get_users(client)] == [("탑", "아군")]


def test_users_older_request_finishing_late_keeps_last_team(client, monkeypatch):
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("PASS"))
    real_process = pipeline.process

    def process_with_newer_request(msg):
        if msg.team == "아군":
            send(client, "탑", "적군")
        return real_process(msg)

    monkeypatch.setattr(pipeline, "process", process_with_newer_request)
    send(client, "탑", "아군")

    assert [(user["user_id"], user["team"]) for user in get_users(client)] == [("탑", "적군")]


def test_users_after_ban_returns_current_sanction(client, monkeypatch):
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("BLOCK"))
    send(client, "탑", "아군")
    send(client, "탑", "아군")

    users = get_users(client)

    assert users == [
        {
            "user_id": "탑",
            "team": "아군",
            "score": 6,
            "status": "채팅금지",
            "banned_until": sanction.get_state("탑").banned_until,
        }
    ]


def test_reset_after_chat_clears_stats_users_and_sanctions(client, monkeypatch):
    monkeypatch.setattr(pipeline, "filter_msg", make_fake_filter("BLOCK"))
    send(client, "미드", "아군")
    send(client, "미드", "아군")
    assert sanction.is_banned("미드") is True

    response = client.post("/api/reset")

    assert response.status_code == 200
    assert get_chat_stats(client) == {"message_count": 0, "blocked_count": 0, "llm_called_ratio": 0, "avg_latency_ms": 0}
    assert get_users(client) == []
    assert sanction.get_state("미드").score == 0
    assert sanction.is_banned("미드") is False
