"""비교 실험의 모드 분리 검증. 평가용 데이터/LLM은 사용하지 않는다."""
import pytest
from app.filter import filter_msg
from app.normalize import normalize
from app.schemas import Msg, NormResult

@pytest.mark.parametrize("text, decisions", [
    ("시발", ("BLOCK", "BLOCK", "BLOCK")),
    ("시1발", ("PASS", "BLOCK", "BLOCK")),
    ("씨 발", ("PASS", "BLOCK", "BLOCK")),
    ("tlqkf", ("PASS", "BLOCK", "BLOCK")),
    ("ㅅ ㅂ", ("PASS", "BLOCK", "BLOCK")),
    ("아가뤼", ("PASS", "PASS", "HOLD")),
    ("와 개잘한다^^", ("PASS", "PASS", "HOLD")),
    ("시발점", ("BLOCK", "BLOCK", "PASS")),
    ("시발점 ^^", ("BLOCK", "BLOCK", "HOLD")),
    ("고맙다 ㅋㅋ", ("PASS", "PASS", "PASS")),
    ("FUCK!", ("BLOCK", "BLOCK", "BLOCK")),
    ("shitake", ("PASS", "PASS", "PASS")),
    ("개 새로 산 스킨", ("PASS", "PASS", "PASS")),
    ("1 시 바로 갈게", ("PASS", "PASS", "PASS")),
    ("병 신발 샀음", ("PASS", "PASS", "PASS")),
    ("애 비 와서", ("PASS", "PASS", "PASS")),
    ("", ("PASS", "PASS", "PASS")),
])
def test_mode_matrix(text, decisions):
    norm = normalize(text)
    for mode, expected in zip(("dict_only", "norm_dict", "full"), decisions):
        result = filter_msg(norm, [], mode)
        assert result.decision == expected, (text, mode, result)
        if mode != "full":
            assert result.score == (1.0 if expected == "BLOCK" else 0.0)
            assert all(not x.startswith(("비꼼:", "유사:", "경고유저"))
                       for x in result.matched)

@pytest.mark.parametrize("mode", ["dict_only", "norm_dict"])
def test_baselines_ignore_context_and_warning(mode):
    history = [Msg(user_id="상대", team="적군", text="병신", ts=0)]
    assert filter_msg(normalize("gg ^^"), history, mode, warned=True).decision == "PASS"

@pytest.mark.parametrize("text", ["gg", "시발", "와 잘한다^^", "아가뤼", "시발점"])
@pytest.mark.parametrize("warned", [False, True])
def test_default_equals_explicit_full(text, warned):
    norm = normalize(text)
    assert filter_msg(norm, [], warned=warned) == filter_msg(norm, [], "full", warned=warned)

def test_modes_read_the_selected_field_only():
    norm = NormResult(original_message="안녕", normalized_message="시발", jamo="무관")
    assert filter_msg(norm, [], "dict_only").decision == "PASS"
    assert filter_msg(norm, [], "norm_dict").decision == "BLOCK"
    assert norm.original_message == "안녕"

@pytest.mark.parametrize("mode", ["dict", "hybrid", "", "FULL", None])
def test_invalid_mode_fails_explicitly(mode):
    with pytest.raises(ValueError, match="모드"):
        filter_msg(normalize("gg"), [], mode)

@pytest.mark.parametrize("mode", ["dict_only", "norm_dict"])
def test_baseline_needs_only_badword_file(tmp_path, monkeypatch, mode):
    from app import filter as module
    (tmp_path / "badwords.txt").write_text("시발\n", encoding="utf-8")
    monkeypatch.setattr(module, "_DATA_DIR", tmp_path)
    def unexpected(*args, **kwargs):
        pytest.fail("사전 모드에서 full 전용 검사가 실행됨")
    for name in ("_allowed_spans", "_similar_matches", "_signals"):
        monkeypatch.setattr(module, name, unexpected)
    assert filter_msg(normalize("시발"), [], mode).decision == "BLOCK"
    assert filter_msg(normalize("gg"), [], mode, warned=True).decision == "PASS"
    with pytest.raises(FileNotFoundError):
        filter_msg(normalize("gg"), [], "full")

def test_loader_cache_separates_full_and_baseline(tmp_path, monkeypatch):
    from app import filter as module
    for name, value in {
        "badwords.txt": "시발\n", "whitelist.txt": "시발점\n",
        "sarcasm_signals.txt": "^^\n", "sarcasm_signals_weak.txt": "ㅋㅋ\n",
    }.items():
        (tmp_path / name).write_text(value, encoding="utf-8")
    monkeypatch.setattr(module, "_DATA_DIR", tmp_path)
    norm = normalize("시발점")
    for _ in range(2):
        assert filter_msg(norm, [], "full").decision == "PASS"
        assert filter_msg(norm, [], "dict_only").decision == "BLOCK"
        assert filter_msg(norm, [], "norm_dict").decision == "BLOCK"

@pytest.mark.parametrize("mode", ["dict_only", "norm_dict"])
def test_baseline_rejects_empty_dictionary(tmp_path, monkeypatch, mode):
    from app import filter as module
    (tmp_path / "badwords.txt").write_text("# empty\n", encoding="utf-8")
    monkeypatch.setattr(module, "_DATA_DIR", tmp_path)
    with pytest.raises(ValueError, match="사전"):
        filter_msg(normalize("gg"), [], mode)
