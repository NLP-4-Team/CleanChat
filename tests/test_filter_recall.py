"""recall 모드(재현율 우선 필터, #37) 테스트.

예문은 개발·평가 데이터 문장이 아니라 테스트용으로 새로 만든 문장이다.
"""
import pytest

from app import judge as J
from app.filter import (RECALL_MAX_LEVEL, REVIEW_PREFIX, describe_filter_options,
                        filter_msg, filter_options_from_env)
from app.normalize import normalize
from app.schemas import FilterResult, Msg


def _ctx(*texts):
    return [Msg(user_id="정글", team="아군", text=t, ts=float(i)) for i, t in enumerate(texts)]


def _recall(text, level=RECALL_MAX_LEVEL, recent=None, warned=False):
    return filter_msg(normalize(text), recent or [], "recall", level=level, warned=warned)


def _reasons(result):
    return [m[len(REVIEW_PREFIX):] for m in result.matched if m.startswith(REVIEW_PREFIX)]


# ───────────── full과의 관계 ─────────────
@pytest.mark.parametrize("text", ["시발", "씨1발 뭐함", "와 잘한다^^", "아가뤼", "용 먼저 가자", "님 엄마 뭐함"])
@pytest.mark.parametrize("level", range(RECALL_MAX_LEVEL + 1))
def test_full_block_and_hold_are_kept_as_is(text, level):
    full = filter_msg(normalize(text), [])
    recall = _recall(text, level)
    if full.decision != "PASS":
        assert recall == full  # BLOCK·기존 HOLD는 사유까지 그대로 (LLM 입력도 그대로)


@pytest.mark.parametrize("text", ["님 엄마 뭐함", "너 왜 그럼", "실버 손으로 랭겜"])
def test_level0_equals_full(text):
    assert _recall(text, 0) == filter_msg(normalize(text), [])


@pytest.mark.parametrize("text", ["용 먼저 가자", "바론 치자 다들 모여", "귀환하고 와드 사올게", "gg"])
def test_safe_messages_still_pass(text):
    result = _recall(text, RECALL_MAX_LEVEL)
    assert result.decision == "PASS" and result.matched == []


def test_full_mode_never_emits_review_reasons():
    for text in ["님 엄마 뭐함", "너 진짜 왜 그래", "실버 손으로 랭겜", "느ㄱ마 뭐함", "역시 잘하네 ㅋㅋ"]:
        result = filter_msg(normalize(text), _ctx("또 죽었네"), warned=True)
        assert not any(m.startswith(REVIEW_PREFIX) for m in result.matched)


# ───────────── 규칙별 ─────────────
@pytest.mark.parametrize("text", ["그쪽 엄마는 알고 있냐", "여자는 원래 그럼?", "그 챔프 하는 말충들 또 왔네"])
def test_l1_group_terms(text):
    result = _recall(text, 1)
    assert result.decision == "HOLD" and "집단지칭" in _reasons(result)


def test_l1_group_terms_found_after_removing_spaces():
    assert "집단지칭" in _reasons(_recall("너 엄 마 는 뭐함", 1))


@pytest.mark.parametrize("text", ["멍ㅊ청이 같은 플레이", "개 새 야", "쓰 레 기 같은 플레이"])
def test_l1_obfuscation(text):
    assert "우회흔적" in _reasons(_recall(text, 1))


def test_l1_squash_respects_whitelist():
    # 허용 표현(한남동)은 공백을 지운 뒤에도 사전 일치(우회흔적)로 보지 않는다.
    # (집단지칭 어휘 검사는 허용 목록을 쓰지 않으므로 HOLD 자체는 될 수 있다.)
    assert "우회흔적" not in _reasons(_recall("한 남 동 맛집 감", 1))


@pytest.mark.parametrize("text", ["너 진짜 왜 그래", "니가 먼저 갔잖아", "서폿님은 와드 좀", "님 뭐함"])
def test_l2_address(text):
    assert _recall(text, 1).decision == "PASS" or "상대지칭" not in _reasons(_recall(text, 1))
    assert "상대지칭" in _reasons(_recall(text, 2))


@pytest.mark.parametrize("text", ["너무 좋다", "아니 그게 아니라", "니코 픽함", "언니 오늘 잘하네"])
def test_l2_address_ignores_word_parts(text):
    assert "상대지칭" not in _reasons(_recall(text, 2))


@pytest.mark.parametrize("text", ["실버 손으로 랭겜 돌리네", "골딱이가 왜 여기", "심해 출신이라 그럼"])
def test_l3_tier(text):
    assert "실력비하" not in _reasons(_recall(text, 2))
    assert "실력비하" in _reasons(_recall(text, 3))


def test_l4_needs_both_conflict_and_evaluation():
    conflict = _ctx("아 또 죽었다", "벌써 3/9임")
    calm = _ctx("용 먼저 가자", "ㅇㅋ")
    assert "갈등맥락" not in _reasons(_recall("오늘 판단 좋네", 3, conflict))
    assert "갈등맥락" in _reasons(_recall("오늘 판단 좋네", 4, conflict))
    assert _recall("오늘 판단 좋네", 4, calm).decision == "PASS"
    assert _recall("다음 웨이브 기다리자", 4, conflict).decision == "PASS"


def test_l4_kda_in_context_counts_as_conflict():
    assert "갈등맥락" in _reasons(_recall("역시 믿음직하다", 4, _ctx("미드 0/5")))


def test_l5_conflict_alone():
    conflict = _ctx("또 혼자 들어갔다 짤림")
    assert _recall("다음 웨이브 기다리자", 4, conflict).decision == "PASS"
    assert _reasons(_recall("다음 웨이브 기다리자", 5, conflict)) == ["갈등신호"]
    # 평가 표현까지 있으면 L5에서도 갈등맥락 하나로만 기록
    assert _reasons(_recall("판단 좋네", 5, conflict)) == ["갈등맥락"]


def test_token_signals_match_only_whole_tokens():
    # '=또' '=안'은 독립 토큰일 때만 갈등 신호다.
    assert _recall("다음 웨이브 기다리자", 5, _ctx("또다시 용 타이밍", "안녕하세요")).decision == "PASS"
    assert _recall("다음 웨이브 기다리자", 5, _ctx("또 용 뺏기겠다")).decision == "HOLD"


def test_levels_are_cumulative():
    text, recent = "너 엄마 실버임? ㅋㅋ", _ctx("또 죽음")
    seen = [set(_reasons(_recall(text, lv, recent))) for lv in range(RECALL_MAX_LEVEL + 1)]
    assert seen[0] == set()
    for lower, higher in zip(seen, seen[1:]):
        assert lower <= higher
    assert seen[RECALL_MAX_LEVEL] == {"집단지칭", "상대지칭", "실력비하", "갈등맥락"}


def test_recall_hold_score_and_prefix():
    result = _recall("너 진짜 왜 그래", 2)
    assert result.decision == "HOLD" and result.score == 0.5
    assert all(m.startswith(REVIEW_PREFIX) for m in result.matched)


# ───────────── 인자·설정 오류 ─────────────
@pytest.mark.parametrize("level", [-1, 6, "3", 1.0, True])
def test_invalid_level(level):
    with pytest.raises(ValueError, match="level"):
        filter_msg(normalize("gg"), [], "recall", level=level)


@pytest.mark.parametrize("mode", ["dict_only", "norm_dict", "full"])
def test_level_only_for_recall(mode):
    with pytest.raises(ValueError, match="recall"):
        filter_msg(normalize("gg"), [], mode, level=1)


def test_missing_section_fails_explicitly(tmp_path, monkeypatch):
    import app.filter as F
    for name in F._FILES:
        (tmp_path / name).write_text((F._DATA_DIR / name).read_text(encoding="utf-8-sig"), encoding="utf-8")
    (tmp_path / F._RECALL_FILE).write_text("[group]\n엄마\n[tier]\n실버\n[conflict]\n죽\n", encoding="utf-8")
    monkeypatch.setattr(F, "_DATA_DIR", tmp_path)
    with pytest.raises(ValueError, match="eval"):
        _recall("용 가자", 1)


def test_env_options(monkeypatch):
    monkeypatch.delenv("FILTER_MODE", raising=False)
    monkeypatch.delenv("FILTER_RECALL_LEVEL", raising=False)
    assert filter_options_from_env() == {}
    assert describe_filter_options({}) == "full"
    monkeypatch.setenv("FILTER_MODE", "recall")
    assert filter_options_from_env() == {"mode": "recall", "level": RECALL_MAX_LEVEL}
    monkeypatch.setenv("FILTER_RECALL_LEVEL", "3")
    assert filter_options_from_env() == {"mode": "recall", "level": 3}
    assert describe_filter_options(filter_options_from_env()) == "recall L3"
    monkeypatch.setenv("FILTER_RECALL_LEVEL", "9")
    with pytest.raises(ValueError):
        filter_options_from_env()
    monkeypatch.setenv("FILTER_MODE", "strict")
    with pytest.raises(ValueError):
        filter_options_from_env()


# ───────────── judge 입력 ─────────────
def test_review_reasons_do_not_change_judge_situations():
    ctx = _ctx("또 죽었네")
    for base in ([], ["비꼼:^^"], ["유사:시발"], ["비꼼:잘한다", "유사:병신", "경고유저"]):
        plain = FilterResult(decision="HOLD", score=0.6, matched=base)
        mixed = FilterResult(decision="HOLD", score=0.6, matched=base + ["검토:상대지칭", "검토:갈등맥락"])
        for context in ([], ctx):
            assert J.select_situations(context, mixed) == J.select_situations(context, plain)


def test_review_only_hold_gets_same_situations_as_llm_only():
    ctx = _ctx("또 죽었네")
    filt = _recall("판단 좋네", 4, ctx)
    assert filt.decision == "HOLD"
    for context in ([], ctx):
        assert J.select_situations(context, filt) == J.select_situations(context, None)


@pytest.mark.parametrize("text,recent,warned", [
    ("와 잘한다^^", [], False),
    ("아가뤼", [], False),
    ("gg", [], True),
    ("역시 대단하네 ㅋㅋ", _ctx("또 죽었네"), False),
])
def test_full_mode_judge_input_unchanged(text, recent, warned, monkeypatch):
    """full 모드의 HOLD가 judge에 만드는 프롬프트가 recall 도입 전과 같은지 확인한다.

    recall 도입 전에는 검토: 접두어가 없었으므로, full 결과로 만든 메시지와
    검토: 처리를 빼고 만든 메시지(사유 목록을 그대로 쓴 경우)가 같아야 한다.
    """
    filt = filter_msg(normalize(text), recent, warned=warned)
    assert filt.decision == "HOLD"
    assert not any(m.startswith(REVIEW_PREFIX) for m in filt.matched)
    blocks = J.select_situations(recent, filt, warned)
    expected_ids = [J.WITH_CONTEXT if recent else J.NO_CONTEXT]
    reasons = J.parse_hold_reasons(filt, warned)
    if reasons.sarcasm:
        expected_ids.append(J.HOLD_SARCASM)
    if reasons.similar:
        expected_ids.append(J.HOLD_SIMILAR)
    if reasons.warned:
        expected_ids.append(J.HOLD_WARNED)
    assert [b[0] for b in blocks] == expected_ids
    # parse_hold_reasons 결과가 검토: 처리 전 규칙(접두어별 분류)과 같은지
    sarcasm = [m.split(":", 1)[1] for m in filt.matched if m.startswith("비꼼:")]
    similar = [m.split(":", 1)[1] for m in filt.matched if m.startswith("유사:")]
    assert reasons.sarcasm == sarcasm and reasons.similar == similar


def test_pipeline_and_evaluate_use_env(monkeypatch):
    import eval.evaluate as ev
    from eval.evaluate import Row
    seen = []

    def fake(norm, recent, mode="full", *, warned=False, level=None):
        seen.append((mode, level))
        return FilterResult(decision="PASS", score=0.0)
    monkeypatch.setattr(ev, "filter_msg", fake)
    row = Row(id="X1", user_id="미드", team="아군", text="용 가자", context=[], label="정상", type="일반채팅")
    monkeypatch.delenv("FILTER_MODE", raising=False)
    ev.predict_hybrid(row)
    monkeypatch.setenv("FILTER_MODE", "recall")
    monkeypatch.setenv("FILTER_RECALL_LEVEL", "4")
    ev.predict_hybrid(row)
    assert seen == [("full", None), ("recall", 4)]
