"""A 필터 단위/연결 테스트. 실제 LLM 호출 없이 판정 경계를 검증한다."""
import pytest

from app.filter import filter_msg
from app.normalize import normalize
from app.schemas import Judgement, Msg, SanctionState


@pytest.mark.parametrize("text", [
    "시발", "시1발", "시@발", "ㅅ ㅂ", "개 새 끼", "저병1신은",
    "tlqkf", "너 병신이냐", "fuck", "FUCK", "Fuck!", "fuck이네",
    "shit", "bitch", "stfu", "kys", "retard",
    "시발점부터 보자 병신아", "개잘한다 씨발", "시발 ^^",
])
def test_block(text):
    result = filter_msg(normalize(text), [])
    assert result.decision == "BLOCK"
    assert result.score == 1.0
    assert result.matched


@pytest.mark.parametrize("text", [
    "안녕", "미드 갱 좀 와주세요", "1ㄷ1", "3데스", "1000골드",
    "나 신발 팔고 큰지팡이 삼", "gg", "GGWP", "개꿀", "개잘함",
    "시발점", "시발점은 아까 용 한타였음", "한남동", "죽여줘",
    "미친 딜", "ㅋㅋ", "ㅋㅋㅋㅋ", "ㅎㅎ", "??", ";;", "고맙다 ㅋㅋ",
    "나이스 ㅎㅎ ??", "", "   ", "shitake", "class", "fuck123",
])
def test_pass(text):
    result = filter_msg(normalize(text), [])
    assert result.decision == "PASS"
    assert result.matched == []
    assert result.score == 0.0


@pytest.mark.parametrize("text, reason", [
    ("와 개잘한다^^", "비꼼:^^"),
    ("개잘하네", "비꼼:잘하네"),
    ("미쳤다 ^^", "비꼼:^^"),
    ("트롤", "비꼼:트롤"),
    ("정글 잘한다 ㅋㅋ", "비꼼:ㅋㅋ"),
    ("와 대단하다", "비꼼:대단하다"),
    ("손 없냐", "비꼼:손 없냐"),
    ("손   없냐", "비꼼:손 없냐"),
    ("새끼손가락", "비꼼:손가락"),
    ("아가뤼 좀 닫아", "유사:아가리"),
    ("병싄아", "유사:병신"),
    ("개 지이이랄하네", "유사:지랄"),
    ("시이발", "유사:시발"),
])
def test_hold_reason(text, reason):
    result = filter_msg(normalize(text), [])
    assert result.decision == "HOLD"
    assert reason in result.matched
    assert 0 < result.score < 1


def test_whitelist_only_cancels_covered_occurrence():
    result = filter_msg(normalize("시발점 시발"), [])
    assert result.decision == "BLOCK"
    assert result.matched == ["시발"]


def test_longest_exact_reason_not_repeated():
    result = filter_msg(normalize("개새끼 개새끼"), [])
    assert result.matched == ["개새끼"]


def test_multiple_hold_reasons_are_deduplicated():
    result = filter_msg(normalize("병싄아 ^^ ^^ ㅋㅋ"), [], warned=True)
    assert result.decision == "HOLD"
    assert {"유사:병신", "비꼼:^^", "비꼼:ㅋㅋ", "경고유저"} <= set(result.matched)
    assert len(result.matched) == len(set(result.matched))


def test_warned_user_normal_message_is_held():
    assert filter_msg(normalize("gg"), [], warned=True).matched == ["경고유저"]


def test_warned_user_still_blocks_explicit_abuse():
    assert filter_msg(normalize("병신"), [], warned=True).decision == "BLOCK"


def test_history_abuse_not_attributed_to_current_message():
    history = [Msg(user_id="다른사람", team="아군", text="병신", ts=0)]
    assert filter_msg(normalize("gg"), history).decision == "PASS"


def test_b_parses_filter_reasons():
    from app.judge import parse_hold_reasons
    result = filter_msg(normalize("아가뤼 ^^ ㅋㅋ"), [], warned=True)
    reasons = parse_hold_reasons(result)
    assert "아가리" in reasons.similar
    assert "^^" in reasons.sarcasm
    assert "ㅋㅋ" in reasons.sarcasm
    assert reasons.warned


@pytest.fixture
def custom_lists(tmp_path, monkeypatch):
    from app import filter as module
    monkeypatch.setattr(module, "_DATA_DIR", tmp_path)
    for name, body in {
        "badwords.txt": "병신\n",
        "whitelist.txt": "병신년\n",  # 달력의 간지 표현은 해당 구간만 해제
        "sarcasm_signals.txt": "^^\n",
        "sarcasm_signals_weak.txt": "ㅋㅋ\n",
    }.items():
        (tmp_path / name).write_text(body, encoding="utf-8")
    return tmp_path


def test_whitelist_masks_similarity_too(custom_lists):
    (custom_lists / "whitelist.txt").write_text("병싄\n", encoding="utf-8")
    assert filter_msg(normalize("병싄"), []).decision == "PASS"
    assert filter_msg(normalize("병싄 ^^"), []).decision == "HOLD"


def test_list_reload_and_bom_comments(custom_lists):
    path = custom_lists / "badwords.txt"
    path.write_text("\ufeff# 설명\n멍청이\n멍청이\n\n", encoding="utf-8")
    result = filter_msg(normalize("멍청이"), [])
    assert result.decision == "BLOCK"
    assert result.matched == ["멍청이"]
    path.write_text("멍청이\n바보\n", encoding="utf-8")
    assert filter_msg(normalize("바보"), []).decision == "BLOCK"


def test_missing_required_list_is_visible_error(custom_lists):
    (custom_lists / "sarcasm_signals_weak.txt").unlink()
    with pytest.raises(FileNotFoundError):
        filter_msg(normalize("안녕"), [])


def test_empty_badword_list_is_visible_error(custom_lists):
    (custom_lists / "badwords.txt").write_text("# empty\n", encoding="utf-8")
    with pytest.raises(ValueError, match="사전"):
        filter_msg(normalize("안녕"), [])


def test_pipeline_warned_current_user_reaches_judge(monkeypatch):
    from app import pipeline
    pipeline.reset()
    calls = []
    def state(user_id):
        return SanctionState(user_id=user_id, score=3, status="경고")
    def judge(target, context, filt=None, warned=False):
        calls.append((target, context, filt, warned))
        return Judgement(verdict="정상", category="없음", severity=0, reason="테스트")
    monkeypatch.setattr(pipeline.sanction, "get_state", state)
    monkeypatch.setattr(pipeline, "judge", judge)
    result = pipeline.process(Msg(user_id="현식", team="아군", text="gg", ts=0))
    assert result.llm_called
    assert calls[0][3] is True
    assert "경고유저" in calls[0][2].matched
    pipeline.reset()


def test_pipeline_pass_and_block_do_not_call_judge(monkeypatch):
    from app import pipeline
    pipeline.reset()
    def unexpected(*args, **kwargs):
        pytest.fail("PASS/BLOCK에서 LLM을 호출하면 안 됨")
    monkeypatch.setattr(pipeline, "judge", unexpected)
    passed = pipeline.process(Msg(user_id="현식", team="아군", text="gg", ts=0))
    blocked = pipeline.process(Msg(user_id="상대", team="적군", text="시1발", ts=1))
    assert passed.tag == "통과" and not passed.llm_called
    assert blocked.tag == "차단" and not blocked.llm_called
    pipeline.reset()


@pytest.mark.parametrize("text", ["시발점", "gg", "아가뤼", "와 개잘한다^^"])
def test_repeat_calls_are_deterministic(text):
    norm = normalize(text)
    assert filter_msg(norm, []) == filter_msg(norm, [])


def test_all_actual_badwords_block():
    from app.filter import _wordlists
    for word in _wordlists().badwords:
        assert filter_msg(normalize(word), []).decision == "BLOCK", word


def test_all_actual_whitelist_entries_not_blocked():
    from app.filter import _wordlists
    for word in _wordlists().whitelist:
        assert filter_msg(normalize(word), []).decision != "BLOCK", word


def test_all_actual_strong_signals_hold():
    from app.filter import _wordlists
    for word in _wordlists().strong:
        result = filter_msg(normalize(word), [])
        assert result.decision == "HOLD", (word, result)
        assert "비꼼:" + word in result.matched


def test_all_actual_weak_signals_alone_pass():
    from app.filter import _wordlists
    for word in _wordlists().weak:
        assert filter_msg(normalize(word), []).decision == "PASS", word


@pytest.mark.parametrize("text", [
    "개 새로 산 스킨", "1 시 바로 갈게", "병 신발 샀음", "애 비 와서",
    "시 발점부터 보자", "한 남자가 왔다", "개 @ 새로 산 스킨",
])
def test_review_normal_spacing_is_not_turned_into_abuse(text):
    norm = normalize(text)
    assert norm.normalized_message == text
    assert filter_msg(norm, []).decision == "PASS"


@pytest.mark.parametrize("text", ["씨 발", "ㅅ ㅂ", "개 새 끼", "시 1 발", "시@발"])
def test_explicit_obfuscation_still_blocks_after_space_fix(text):
    assert filter_msg(normalize(text), []).decision == "BLOCK"
