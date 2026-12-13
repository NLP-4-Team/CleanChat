from types import SimpleNamespace

import pytest

from app import sanction
from app.schemas import Judgement

USER = "원딜"
OTHER_USER = "서폿"
START = 1000.0


@pytest.fixture(autouse=True)
def empty_sanctions():
    sanction.reset()
    yield
    sanction.reset()


@pytest.fixture
def fake_now(monkeypatch):
    clock = SimpleNamespace(time=START)
    monkeypatch.setattr(sanction, "time", SimpleNamespace(time=lambda: clock.time))
    return clock


def make_toxic_judgement(severity):
    return Judgement(verdict="악성", category="욕설", severity=severity, reason="테스트")


@pytest.mark.parametrize(
    ("severities", "status", "banned"),
    [
        ([2], "정상", False),
        ([3], "경고", False),
        ([5], "경고", False),
        ([3, 3], "채팅금지", True),
        ([5, 4], "채팅금지", True),
        ([5, 5], "신고", True),
        ([5, 5, 1], "신고", True),
    ],
    ids=[
        "score_2_normal",
        "score_3_warning",
        "score_5_warning",
        "score_6_banned",
        "score_9_banned",
        "score_10_report",
        "score_11_report",
    ],
)
def test_apply_sanction_total_score_returns_status_and_ban_state(fake_now, severities, status, banned):
    for severity in severities:
        state = sanction.apply_sanction(USER, make_toxic_judgement(severity))

    assert state.score == sum(severities)
    assert state.status == status
    assert sanction.is_banned(USER) is banned


def test_get_state_new_user_returns_normal_0_score():
    state = sanction.get_state("처음 보는 유저")

    assert state.score == 0
    assert state.status == "정상"
    assert state.banned_until is None
    assert sanction.is_banned("처음 보는 유저") is False


def test_apply_sanction_normal_judgement_keeps_score_and_ban(fake_now):
    sanction.apply_sanction(USER, make_toxic_judgement(3))
    ban_end = sanction.apply_sanction(USER, make_toxic_judgement(3)).banned_until

    fake_now.time = START + 30
    after = sanction.apply_sanction(USER, Judgement(verdict="정상", category="없음", severity=0, reason="테스트"))

    assert after.score == 6
    assert after.banned_until == ban_end
    assert after.status == "채팅금지"
    assert sanction.is_banned(USER) is True


def test_is_banned_at_banned_until_returns_false(fake_now):
    sanction.apply_sanction(USER, make_toxic_judgement(3))
    state = sanction.apply_sanction(USER, make_toxic_judgement(3))
    assert state.banned_until == START + 60

    fake_now.time = START + 59
    assert sanction.is_banned(USER) is True

    fake_now.time = START + 60
    assert sanction.is_banned(USER) is False


@pytest.mark.parametrize(
    ("severities", "status"),
    [
        ([3, 3], "경고"),
        ([5, 5], "신고"),
    ],
    ids=["score_6_warning", "score_10_report"],
)
def test_get_state_after_60_sec_returns_warning_or_report(fake_now, severities, status):
    for severity in severities:
        sanction.apply_sanction(USER, make_toxic_judgement(severity))

    fake_now.time = START + 60
    state = sanction.get_state(USER)

    assert state.score == sum(severities)
    assert state.status == status
    assert sanction.is_banned(USER) is False


def test_apply_sanction_toxic_after_ban_ends_bans_60_sec(fake_now):
    sanction.apply_sanction(USER, make_toxic_judgement(3))
    sanction.apply_sanction(USER, make_toxic_judgement(3))

    fake_now.time = START + 60
    state = sanction.apply_sanction(USER, make_toxic_judgement(1))

    assert state.score == 7
    assert state.status == "채팅금지"
    assert state.banned_until == START + 120
    assert sanction.is_banned(USER) is True


def test_apply_sanction_toxic_during_ban_extends_ban_end(fake_now):
    sanction.apply_sanction(USER, make_toxic_judgement(5))
    sanction.apply_sanction(USER, make_toxic_judgement(5))

    fake_now.time = START + 30
    state = sanction.apply_sanction(USER, make_toxic_judgement(1))

    assert state.score == 11
    assert state.banned_until == START + 90
    assert sanction.is_banned(USER) is True


def test_apply_sanction_two_users_keeps_separate_states(fake_now):
    sanction.apply_sanction(USER, make_toxic_judgement(5))
    sanction.apply_sanction(USER, make_toxic_judgement(5))
    sanction.apply_sanction(OTHER_USER, make_toxic_judgement(3))

    user_state = sanction.get_state(USER)
    other_user_state = sanction.get_state(OTHER_USER)

    assert (user_state.score, user_state.status) == (10, "신고")
    assert (other_user_state.score, other_user_state.status) == (3, "경고")
    assert sanction.is_banned(USER) is True
    assert sanction.is_banned(OTHER_USER) is False


def test_reset_after_sanctions_clears_scores_and_bans(fake_now):
    sanction.apply_sanction(USER, make_toxic_judgement(5))
    sanction.apply_sanction(USER, make_toxic_judgement(5))
    sanction.apply_sanction(OTHER_USER, make_toxic_judgement(3))

    sanction.reset()

    for user_id in (USER, OTHER_USER):
        state = sanction.get_state(user_id)
        assert state.score == 0
        assert state.status == "정상"
        assert sanction.is_banned(user_id) is False
