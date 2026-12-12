"""eval/evaluate.py 테스트. judge는 가짜 함수로 바꿔 실제 API를 호출하지 않습니다."""
import csv

import pytest

from app import judge as judge_mod
from app.schemas import Judgement
from eval import evaluate as ev


def _row(text, label, type_="일반채팅", context="", id_="X1"):
    return ev.Row(id=id_, user_id="미드", team="아군", text=text,
                  context=ev.parse_context(context), label=label, type=type_)


@pytest.fixture
def fake_judge(monkeypatch):
    """'잘한다'가 들어 있으면 악성으로 판정하는 가짜 judge. 호출 기록을 남깁니다."""
    calls = []

    def fake(target, context, filt=None, warned=False):
        calls.append((target, context, filt, warned))
        verdict = "악성" if "잘한다" in target.text else "정상"
        return Judgement(verdict=verdict, category="조롱" if verdict == "악성" else "없음",
                         severity=2 if verdict == "악성" else 0, reason="테스트")

    monkeypatch.setattr(judge_mod, "judge", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    return calls


# ───────────── 지표 ─────────────
def test_metrics_hand_computed():
    # TP=2, FN=1, FP=1, TN=2
    labels = ["악성", "악성", "악성", "정상", "정상", "정상"]
    preds = ["악성", "악성", "정상", "악성", "정상", "정상"]
    types = ["A", "A", "B", "B", "A", "B"]
    m = ev.compute_metrics(labels, preds, types)
    assert (m["tp"], m["fp"], m["fn"], m["tn"]) == (2, 1, 1, 2)
    assert m["accuracy"] == pytest.approx(4 / 6)
    assert m["precision"] == pytest.approx(2 / 3)
    assert m["recall"] == pytest.approx(2 / 3)
    assert m["f1"] == pytest.approx(2 / 3)
    assert m["false_positive_rate"] == pytest.approx(1 / 3)
    assert m["by_type"] == {"A": pytest.approx(1.0), "B": pytest.approx(1 / 3)}


def test_metrics_asymmetric_f1():
    # TP=1, FP=0, FN=3 → P=1, R=0.25, F1=0.4, 오탐률 0
    labels = ["악성"] * 4 + ["정상"] * 2
    preds = ["악성", "정상", "정상", "정상", "정상", "정상"]
    m = ev.compute_metrics(labels, preds, ["T"] * 6)
    assert m["precision"] == pytest.approx(1.0)
    assert m["recall"] == pytest.approx(0.25)
    assert m["f1"] == pytest.approx(0.4)
    assert m["false_positive_rate"] == 0.0


def test_metrics_zero_division_is_zero():
    m = ev.compute_metrics(["정상", "정상"], ["정상", "정상"], ["T", "T"])
    assert m["precision"] == 0.0 and m["recall"] == 0.0 and m["f1"] == 0.0
    assert m["accuracy"] == 1.0


# ───────────── context 파싱 ─────────────
def test_parse_context_order_and_fields():
    msgs = ev.parse_context("[아군] 서폿: 탑 또 죽었네 | [적군] 정글: 벌써: 세 번째야")
    assert [(m.team, m.user_id, m.text) for m in msgs] == [
        ("아군", "서폿", "탑 또 죽었네"), ("적군", "정글", "벌써: 세 번째야")]
    assert msgs[0].ts < msgs[1].ts


@pytest.mark.parametrize("raw", ["", "   ", None])
def test_parse_context_empty(raw):
    assert ev.parse_context(raw) == []


def test_parse_context_malformed():
    with pytest.raises(ValueError):
        ev.parse_context("서폿 탑 또 죽었네")


def test_load_rows_and_limit(tmp_path):
    path = tmp_path / "d.csv"
    path.write_text(
        "id,user_id,team,text,context,label,category,severity,type,author\n"
        "A1,미드,아군,와 진짜 잘한다^^,[아군] 서폿: 탑 또 죽었네 | [아군] 정글: 벌써 세 번째야,악성,조롱,2,맥락의존,A\n"
        "A2,탑,아군,용 가자,,정상,없음,0,일반채팅,A\n",
        encoding="utf-8-sig")
    rows = ev.load_rows(path)
    assert [r.id for r in rows] == ["A1", "A2"]
    assert len(rows[0].context) == 2 and rows[1].context == []
    assert len(ev.load_rows(path, limit=1)) == 1


# ───────────── test.csv 보호 ─────────────
def test_test_csv_requires_final():
    with pytest.raises(SystemExit):
        ev.check_data_allowed(ev.TEST_DATA, final=False)
    ev.check_data_allowed(ev.TEST_DATA, final=True)
    ev.check_data_allowed(ev.DEFAULT_DATA, final=False)


def test_test2_csv_requires_final():
    with pytest.raises(SystemExit) as e:
        ev.check_data_allowed(ev.TEST2_DATA, final=False)
    assert "test2.csv" in str(e.value) and "--final" in str(e.value)
    ev.check_data_allowed(ev.TEST2_DATA, final=True)


def test_protected_data_matched_by_resolved_path():
    # 상대 경로나 ..가 섞인 경로로 지정해도 같은 파일이면 막는다.
    roundabout = ev.ROOT / "data" / ".." / "data" / "test2.csv"
    with pytest.raises(SystemExit):
        ev.check_data_allowed(roundabout, final=False)


def test_main_blocks_test2_csv_without_final(tmp_path):
    with pytest.raises(SystemExit) as e:
        ev.main(["--data", str(ev.TEST2_DATA), "--modes", "dict", "--out", str(tmp_path)])
    assert "--final" in str(e.value)
    assert not list(tmp_path.iterdir())


def test_main_blocks_test_csv_without_final(tmp_path):
    with pytest.raises(SystemExit) as e:
        ev.main(["--data", str(ev.TEST_DATA), "--modes", "dict", "--out", str(tmp_path)])
    assert "--final" in str(e.value)
    assert not list(tmp_path.iterdir())


# ───────────── API 키 없을 때 건너뛰기 ─────────────
def test_llm_modes_skipped_without_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    called = []
    monkeypatch.setattr(judge_mod, "judge", lambda *a, **k: called.append(a))
    warnings = []
    rows = [_row("씨발 뭐함", "악성"), _row("용 가자", "정상")]
    results = ev.run_all(rows, ["dict", "norm_dict", "llm", "hybrid"], warn=warnings.append)
    assert [r.mode for r in results] == ["dict", "norm_dict"]
    assert any("llm 건너뜀" in w for w in warnings)
    assert any("hybrid 건너뜀" in w for w in warnings)
    assert called == []


def test_tfidf_skipped_when_missing(monkeypatch):
    monkeypatch.setattr(ev, "_load_tfidf", lambda: None)
    warnings = []
    results = ev.run_all([_row("용 가자", "정상")], ["tfidf", "dict"], warn=warnings.append)
    assert [r.mode for r in results] == ["dict"]
    assert any("tfidf 건너뜀" in w for w in warnings)


# ───────────── 방식별 동작 ─────────────
def test_dict_and_norm_dict_never_hold():
    # 기준선 모드는 보류 처리가 없으므로 full에서 HOLD인 비꼼 표현도 PASS(정상)가 된다.
    rows = [_row("와 진짜 잘한다^^", "악성", "맥락의존", "[아군] 서폿: 탑 또 죽었네")]
    for mode in ("dict", "norm_dict"):
        r = ev.run_mode(mode, rows, ev.PREDICTORS[mode])
        assert r.preds[0].decision == "PASS"
        assert r.preds[0].pred == "정상"
        assert r.hold_count == 0
        assert r.llm_call_rate == 0.0


def test_hold_counts_as_normal(monkeypatch):
    # 필터가 HOLD를 내더라도 사전 방식에서는 정상으로 집계한다.
    monkeypatch.setattr(ev, "filter_msg", lambda norm, recent, mode="full", warned=False:
                        ev.FilterResult(decision="HOLD", score=0.5))
    r = ev.run_mode("dict", [_row("아무 말", "악성")], ev.predict_dict)
    assert r.preds[0].pred == "정상"
    assert r.hold_count == 1


def test_baselines_pass_filter_mode(monkeypatch):
    modes = []
    monkeypatch.setattr(ev, "filter_msg", lambda norm, recent, mode="full", warned=False: (
        modes.append(mode) or ev.FilterResult(decision="PASS", score=0.0)))
    ev.predict_dict(_row("시발점", "정상"))
    ev.predict_norm_dict(_row("시발점", "정상"))
    assert modes == ["dict_only", "norm_dict"]


def test_dict_skips_normalization():
    # 숫자를 끼운 우회 표현은 정규화가 있어야 사전에 걸린다.
    row = _row("씨1발", "악성", "우회표현")
    assert ev.predict_dict(row).decision != "BLOCK"
    assert ev.predict_norm_dict(row).decision == "BLOCK"


def test_dict_norm_result_is_raw_decomposition(monkeypatch):
    # dict는 정규화만 빠지고 jamo는 원문을 그대로 자모 분해한 값이어야 한다.
    seen = []
    monkeypatch.setattr(ev, "filter_msg", lambda norm, recent, mode="full", warned=False: (
        seen.append(norm) or ev.FilterResult(decision="PASS", score=0.0)))
    ev.predict_dict(_row("씨1발 ㅋㅋ", "악성"))
    assert seen[0].normalized_message == "씨1발 ㅋㅋ"
    assert seen[0].jamo == "ㅆㅣ1ㅂㅏㄹ ㅋㅋ"


def test_hybrid_follows_pipeline_rule(fake_judge):
    ctx = "[아군] 서폿: 탑 또 죽었네 | [아군] 정글: 벌써 세 번째야"
    rows = [
        _row("용 가자", "정상", id_="P"),                       # PASS → 정상, judge 안 부름
        _row("씨발 뭐함", "악성", id_="B"),                     # BLOCK → 악성, judge 안 부름
        _row("와 진짜 잘한다^^", "악성", "맥락의존", ctx, "H"),  # HOLD → judge
    ]
    r = ev.run_all(rows, ["hybrid"])[0]
    assert [(p.decision, p.pred) for p in r.preds] == [("PASS", "정상"), ("BLOCK", "악성"), ("HOLD", "악성")]
    assert len(fake_judge) == 1
    target, context, filt, warned = fake_judge[0]
    assert target.text == "와 진짜 잘한다^^"
    assert [m.text for m in context] == ["탑 또 죽었네", "벌써 세 번째야"]
    assert filt.decision == "HOLD" and warned is False
    assert r.llm_call_rate == pytest.approx(1 / 3)
    assert r.metrics["accuracy"] == 1.0


def test_llm_mode_judges_every_row_without_filter(fake_judge):
    rows = [_row("용 가자", "정상"), _row("와 진짜 잘한다", "악성")]
    r = ev.run_all(rows, ["llm"])[0]
    assert len(fake_judge) == 2
    assert all(c[2] is None and c[3] is False for c in fake_judge)
    assert r.llm_call_rate == 1.0
    assert [p.pred for p in r.preds] == ["정상", "악성"]


def test_stats_reset_per_mode(monkeypatch, fake_judge):
    calls = []
    monkeypatch.setattr(judge_mod, "reset_stats", lambda: calls.append("reset"))
    monkeypatch.setattr(judge_mod, "clear_cache", lambda: calls.append("clear"))
    ev.run_all([_row("용 가자", "정상")], ["dict", "llm"])
    assert calls == ["reset", "clear", "reset", "clear"]


# ───────────── 출력 파일 ─────────────
def test_write_outputs(tmp_path, fake_judge):
    rows = [_row("용 가자", "정상", "일반채팅", id_="A"), _row("씨발", "악성", "우회표현", id_="B")]
    results = ev.run_all(rows, ["dict", "hybrid"])
    summary, preds = ev.write_outputs(results, rows, tmp_path, stamp="T")
    assert summary.name == "T_summary.csv" and preds.name == "T_predictions.csv"
    with open(summary, encoding="utf-8-sig") as f:
        s = list(csv.DictReader(f))
    assert [r["mode"] for r in s] == ["dict", "hybrid"]
    assert {"accuracy", "f1", "false_positive_rate", "est_cost_usd",
            "type_acc_일반채팅", "type_acc_우회표현"} <= set(s[0])
    with open(preds, encoding="utf-8-sig") as f:
        p = list(csv.DictReader(f))
    assert [r["id"] for r in p] == ["A", "B"]
    assert p[1]["dict_decision"] == "BLOCK" and p[1]["hybrid_pred"] == "악성"
    assert "hybrid_ms" in p[0]


# ───────────── 캐시 유지·API 오류 중단 (#37) ─────────────
def test_keep_cache_skips_clear(monkeypatch, fake_judge):
    calls = []
    monkeypatch.setattr(judge_mod, "reset_stats", lambda: calls.append("reset"))
    monkeypatch.setattr(judge_mod, "clear_cache", lambda: calls.append("clear"))
    ev.run_all([_row("용 가자", "정상")], ["llm", "hybrid"], keep_cache=True)
    assert calls == ["reset", "reset"]


def _failing_judge(monkeypatch, cause):
    def fake(target, context, filt=None, warned=False):
        judge_mod._stats["failures"] += 1
        judge_mod._stats["failure_reasons"][cause] = judge_mod._stats["failure_reasons"].get(cause, 0) + 1
        return judge_mod.fallback(cause)
    monkeypatch.setattr(judge_mod, "judge", fake)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")


def test_stop_on_api_error_aborts(monkeypatch):
    _failing_judge(monkeypatch, "API 오류(AuthenticationError)")
    with pytest.raises(ev.ApiErrorAbort, match="AuthenticationError"):
        ev.run_all([_row("용 가자", "정상", id_="R1"), _row("가자", "정상", id_="R2")], ["llm"],
                   stop_on_api_error=True)


def test_stop_on_api_error_keeps_timeouts(monkeypatch):
    _failing_judge(monkeypatch, "타임아웃(10s)")
    r = ev.run_all([_row("용 가자", "정상")], ["llm"], stop_on_api_error=True)[0]
    assert r.stats["failures"] == 1 and r.preds[0].pred == "정상"


def test_api_error_without_flag_is_recorded(monkeypatch):
    _failing_judge(monkeypatch, "API 오류(RateLimitError)")
    r = ev.run_all([_row("용 가자", "정상")], ["llm"])[0]
    assert r.stats["failures"] == 1


def test_main_abort_writes_no_files(monkeypatch, tmp_path):
    _failing_judge(monkeypatch, "API 오류(RateLimitError)")
    data = tmp_path / "d.csv"
    data.write_text("id,user_id,team,text,context,label,category,severity,type,author\n"
                    "X1,미드,아군,용 가자,,정상,없음,0,일반채팅,B\n", encoding="utf-8")
    out = tmp_path / "out"
    assert ev.main(["--data", str(data), "--modes", "llm", "--out", str(out), "--stop-on-api-error"]) == 2
    assert not out.exists()
