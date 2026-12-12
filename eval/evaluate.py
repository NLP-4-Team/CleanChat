"""비교 실험 (담당: B)

같은 데이터셋으로 아래 5가지 방식을 비교합니다.
1. dict       욕설 사전 단독 (정규화 없이 원문 → filter_msg)
2. norm_dict  정규화 + 사전 (normalize → filter_msg)
3. tfidf      TF-IDF 분류기 (app/tfidf_filter.py가 있을 때만)
4. llm        LLM 단독 (필터 없이 모든 메시지 → judge)
5. hybrid     정규화 → 필터 → HOLD만 judge (pipeline과 같은 규칙)

dict·norm_dict는 filter_msg의 기준선 모드(dict_only·norm_dict)로 실행되어 PASS/BLOCK만 나옵니다.
(HOLD가 나오더라도 최종 판정이 아니므로 "정상"으로 집계하고 HOLD 건수를 따로 기록합니다.)
각 행은 독립적으로 평가합니다. pipeline.process()는 제재 상태와 대화 기록이 누적되므로 쓰지 않고,
같은 흐름을 이 파일에서 직접 재현합니다(warned는 항상 False).

지표: 정확도, 악성 Precision·Recall·F1, 정상 오탐률, 유형별 감지율,
      평균 처리 시간, LLM 호출 비율, API 호출·캐시·실패·토큰·추정 비용(judge.get_stats())

실행:
    python -m eval.evaluate                                  # dev.csv, 5가지 전부
    python -m eval.evaluate --modes dict,norm_dict           # API 키 없이 가능
    python -m eval.evaluate --modes hybrid --limit 20        # LLM 비용 절약
    python -m eval.evaluate --data data/test.csv --final     # 최종 실험 (1회)
주의: 프롬프트·사전 수정은 dev.csv로만 확인하고, test.csv·test2.csv는 최종 실험에서 한 번만 씁니다.
"""
from __future__ import annotations

import argparse
import csv
import importlib
import importlib.util
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app import judge as judge_mod
from app.filter import describe_filter_options, filter_msg, filter_options_from_env
from app.normalize import _decompose_to_jamo, normalize
from app.schemas import FilterResult, Msg, NormResult

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DATA = ROOT / "data" / "dev.csv"
TEST_DATA = ROOT / "data" / "test.csv"
TEST2_DATA = ROOT / "data" / "test2.csv"  # 2차 검증용 평가셋 (필터 개선 전에 동결)
PROTECTED_DATA = (TEST_DATA, TEST2_DATA)
DEFAULT_OUT = ROOT / "eval" / "results"

MODES = ("dict", "norm_dict", "tfidf", "llm", "hybrid")
LLM_MODES = ("llm", "hybrid")
POS, NEG = "악성", "정상"

_CONTEXT_LINE = re.compile(r"^\[(아군|적군)\]\s*([^:]+?)\s*:\s?(.*)$")


# ───────────────────────────── 데이터 ─────────────────────────────
@dataclass
class Row:
    id: str
    user_id: str
    team: str
    text: str
    context: list[Msg]
    label: str
    type: str


def parse_context(raw: str) -> list[Msg]:
    """"[아군] 서폿: 내용 | [아군] 정글: 내용" → Msg 리스트 (오래된 줄부터).

    ts는 순서만 보존하도록 0, 1, 2…를 붙입니다. 형식이 틀린 줄은 ValueError.
    """
    msgs: list[Msg] = []
    for part in (raw or "").split(" | "):
        part = part.strip()
        if not part:
            continue
        m = _CONTEXT_LINE.match(part)
        if not m:
            raise ValueError(f"context 형식 오류: {part!r} (기대 형식: '[아군] 서폿: 내용')")
        team, user, text = m.groups()
        msgs.append(Msg(user_id=user.strip(), team=team, text=text.strip(), ts=float(len(msgs))))
    return msgs


def load_rows(path: Path, limit: int | None = None) -> list[Row]:
    rows: list[Row] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for i, r in enumerate(csv.DictReader(f), start=2):  # 1행은 헤더
            if limit is not None and len(rows) >= limit:
                break
            label = (r.get("label") or "").strip()
            if label not in (POS, NEG):
                raise ValueError(f"{path.name} {i}행({r.get('id')}): label 값 오류 {label!r}")
            try:
                context = parse_context(r.get("context") or "")
            except ValueError as e:
                raise ValueError(f"{path.name} {i}행({r.get('id')}): {e}") from None
            rows.append(Row(
                id=(r.get("id") or "").strip(),
                user_id=(r.get("user_id") or "").strip(),
                team=(r.get("team") or "").strip(),
                text=r.get("text") or "",
                context=context,
                label=label,
                type=(r.get("type") or "").strip() or "(없음)",
            ))
    return rows


def check_data_allowed(path: Path, final: bool) -> None:
    """평가용 데이터(test.csv, test2.csv)는 --final일 때만 허용합니다."""
    resolved = path.resolve()
    for protected in PROTECTED_DATA:
        if resolved == protected.resolve() and not final:
            raise SystemExit(
                f"data/{protected.name}는 최종 실험에서 한 번만 쓰는 평가용 데이터입니다. "
                "정말 최종 실험이라면 --final을 함께 주세요."
            )


# ───────────────────────────── 방식별 판정 ─────────────────────────────
@dataclass
class Prediction:
    pred: str
    decision: str  # 필터 결과(PASS/HOLD/BLOCK) 또는 "-"
    llm_called: bool
    ms: float = 0.0


def _target(row: Row) -> Msg:
    return Msg(user_id=row.user_id, team=row.team, text=row.text, ts=float(len(row.context)))


def _decision_to_pred(filt: FilterResult) -> str:
    # HOLD는 최종 판정이 아니므로 사전 단독 방식에서는 정상으로 본다.
    return POS if filt.decision == "BLOCK" else NEG


def predict_dict(row: Row) -> Prediction:
    # 정규화 유무만 비교하도록 jamo도 정규화 없이 원문을 그대로 자모 분해한다.
    norm = NormResult(original_message=row.text, normalized_message=row.text,
                      jamo=_decompose_to_jamo(row.text))
    filt = filter_msg(norm, row.context, mode="dict_only", warned=False)
    return Prediction(_decision_to_pred(filt), filt.decision, False)


def predict_norm_dict(row: Row) -> Prediction:
    filt = filter_msg(normalize(row.text), row.context, mode="norm_dict", warned=False)
    return Prediction(_decision_to_pred(filt), filt.decision, False)


def predict_llm(row: Row) -> Prediction:
    j = judge_mod.judge(_target(row), row.context, filt=None, warned=False)
    return Prediction(j.verdict, "-", True)


def predict_hybrid(row: Row) -> Prediction:
    # FILTER_MODE=recall이면 재현율 우선 필터(#37). 기본(full)은 1차 실험과 같은 호출.
    filt = filter_msg(normalize(row.text), row.context, warned=False, **filter_options_from_env())
    if filt.decision == "PASS":
        return Prediction(NEG, "PASS", False)
    if filt.decision == "BLOCK":
        return Prediction(POS, "BLOCK", False)
    j = judge_mod.judge(_target(row), row.context, filt=filt, warned=False)
    return Prediction(j.verdict, "HOLD", True)


def _load_tfidf():
    """app/tfidf_filter.py의 predict(text)를 찾습니다. 없으면 None.

    predict는 "악성"/"정상" 문자열 또는 FilterResult(BLOCK=악성, 그 외 정상)를 반환한다고 가정합니다.
    """
    if importlib.util.find_spec("app.tfidf_filter") is None:
        return None
    mod = importlib.import_module("app.tfidf_filter")
    return getattr(mod, "predict", None)


def make_tfidf_predictor(predict):
    def run(row: Row) -> Prediction:
        out = predict(row.text)
        if isinstance(out, FilterResult):
            return Prediction(_decision_to_pred(out), out.decision, False)
        return Prediction(POS if out == POS else NEG, "-", False)
    return run


PREDICTORS = {
    "dict": predict_dict,
    "norm_dict": predict_norm_dict,
    "llm": predict_llm,
    "hybrid": predict_hybrid,
}


# ───────────────────────────── 지표 ─────────────────────────────
def _ratio(a: float, b: float) -> float:
    return a / b if b else 0.0


def compute_metrics(labels: list[str], preds: list[str], types: list[str]) -> dict:
    """악성을 양성 클래스로 보는 지표. 분모가 0이면 0.0."""
    tp = sum(l == POS and p == POS for l, p in zip(labels, preds))
    fp = sum(l == NEG and p == POS for l, p in zip(labels, preds))
    fn = sum(l == POS and p == NEG for l, p in zip(labels, preds))
    tn = sum(l == NEG and p == NEG for l, p in zip(labels, preds))
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    by_type: dict[str, float] = {}
    for t in sorted(set(types)):
        idx = [i for i, x in enumerate(types) if x == t]
        by_type[t] = _ratio(sum(labels[i] == preds[i] for i in idx), len(idx))
    return {
        "n": len(labels), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "accuracy": _ratio(tp + tn, len(labels)),
        "precision": precision,
        "recall": recall,
        "f1": _ratio(2 * precision * recall, precision + recall),
        "false_positive_rate": _ratio(fp, fp + tn),
        "by_type": by_type,
    }


# ───────────────────────────── 실행 ─────────────────────────────
@dataclass
class ModeResult:
    mode: str
    preds: list[Prediction]
    metrics: dict
    stats: dict
    hold_count: int
    avg_ms: float
    llm_call_rate: float


def has_api_key() -> bool:
    return bool(judge_mod.load_config().api_key)


class ApiErrorAbort(RuntimeError):
    """--stop-on-api-error: 타임아웃이 아닌 판정 실패(API 오류·키 없음 등)가 나면 즉시 중단."""


def _check_api_errors(mode: str, row: Row) -> None:
    reasons = judge_mod.get_stats().get("failure_reasons", {})
    bad = {k: v for k, v in reasons.items() if not k.startswith("타임아웃")}
    if bad:
        raise ApiErrorAbort(f"{mode} {row.id}: 타임아웃이 아닌 판정 실패 {bad}")


def run_mode(mode: str, rows: list[Row], predictor, *, keep_cache: bool = False,
             stop_on_api_error: bool = False) -> ModeResult:
    """keep_cache=True면 앞 모드의 판정 캐시를 지우지 않습니다(같은 입력은 API를 다시 부르지 않음).

    캐시 적중 행의 처리 시간은 API 지연이 빠진 값이므로 지연 비교에 그대로 쓰면 안 됩니다.
    """
    judge_mod.reset_stats()
    if not keep_cache:
        judge_mod.clear_cache()
    preds: list[Prediction] = []
    for row in rows:
        started = time.perf_counter()
        p = predictor(row)
        p.ms = (time.perf_counter() - started) * 1000
        preds.append(p)
        if stop_on_api_error:
            _check_api_errors(mode, row)
    metrics = compute_metrics([r.label for r in rows], [p.pred for p in preds], [r.type for r in rows])
    n = len(rows)
    return ModeResult(
        mode=mode,
        preds=preds,
        metrics=metrics,
        stats=judge_mod.get_stats(),
        hold_count=sum(p.decision == "HOLD" for p in preds),
        avg_ms=_ratio(sum(p.ms for p in preds), n),
        llm_call_rate=_ratio(sum(p.llm_called for p in preds), n),
    )


def run_all(rows: list[Row], modes: list[str], warn=print, *, keep_cache: bool = False,
            stop_on_api_error: bool = False) -> list[ModeResult]:
    """선택한 방식을 순서대로 실행합니다. 실행할 수 없는 방식은 경고만 하고 건너뜁니다."""
    results: list[ModeResult] = []
    key_ok = has_api_key() if any(m in LLM_MODES for m in modes) else True
    for mode in modes:
        if mode == "tfidf":
            predict = _load_tfidf()
            if predict is None:
                warn("[경고] tfidf 건너뜀: app/tfidf_filter.py(predict 함수)가 없습니다.")
                continue
            predictor = make_tfidf_predictor(predict)
        elif mode in LLM_MODES and not key_ok:
            warn(f"[경고] {mode} 건너뜀: OPENAI_API_KEY가 설정되지 않았습니다.")
            continue
        else:
            predictor = PREDICTORS[mode]
        results.append(run_mode(mode, rows, predictor, keep_cache=keep_cache,
                                stop_on_api_error=stop_on_api_error))
    return results


# ───────────────────────────── 출력 ─────────────────────────────
SUMMARY_FIELDS = [
    "mode", "n", "accuracy", "precision", "recall", "f1", "false_positive_rate",
    "tp", "fp", "fn", "tn", "hold_count", "avg_ms", "llm_call_rate",
    "api_calls", "cache_hits", "failures", "input_tokens", "cached_input_tokens",
    "output_tokens", "est_cost_usd",
]


def summary_rows(results: list[ModeResult], types: list[str]) -> list[dict]:
    out = []
    for r in results:
        m, s = r.metrics, r.stats
        d = {
            "mode": r.mode, "n": m["n"],
            "accuracy": round(m["accuracy"], 4), "precision": round(m["precision"], 4),
            "recall": round(m["recall"], 4), "f1": round(m["f1"], 4),
            "false_positive_rate": round(m["false_positive_rate"], 4),
            "tp": m["tp"], "fp": m["fp"], "fn": m["fn"], "tn": m["tn"],
            "hold_count": r.hold_count, "avg_ms": round(r.avg_ms, 2),
            "llm_call_rate": round(r.llm_call_rate, 4),
            "api_calls": s.get("api_calls", 0), "cache_hits": s.get("cache_hits", 0),
            "failures": s.get("failures", 0), "input_tokens": s.get("input_tokens", 0),
            "cached_input_tokens": s.get("cached_input_tokens", 0),
            "output_tokens": s.get("output_tokens", 0), "est_cost_usd": s.get("est_cost_usd", 0.0),
        }
        for t in types:
            d[f"type_acc_{t}"] = round(m["by_type"].get(t, 0.0), 4)
        out.append(d)
    return out


def write_outputs(results: list[ModeResult], rows: list[Row], out_dir: Path,
                  stamp: str | None = None) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")
    types = sorted({r.type for r in rows})

    summary_path = out_dir / f"{stamp}_summary.csv"
    fields = SUMMARY_FIELDS + [f"type_acc_{t}" for t in types]
    with open(summary_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(summary_rows(results, types))

    pred_path = out_dir / f"{stamp}_predictions.csv"
    with open(pred_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        header = ["id", "type", "label", "text"]
        for r in results:
            header += [f"{r.mode}_pred", f"{r.mode}_decision", f"{r.mode}_ms"]
        w.writerow(header)
        for i, row in enumerate(rows):
            line = [row.id, row.type, row.label, row.text]
            for r in results:
                p = r.preds[i]
                line += [p.pred, p.decision, round(p.ms, 2)]
            w.writerow(line)
    return summary_path, pred_path


def format_table(results: list[ModeResult], types: list[str]) -> str:
    cols = [("mode", 10), ("acc", 6), ("prec", 6), ("rec", 6), ("f1", 6), ("FPR", 6),
            ("HOLD", 5), ("ms", 8), ("LLM%", 6), ("API", 5), ("cache", 5), ("fail", 5), ("tokens", 8),
            ("cost$", 9)]
    lines = [" ".join(name.rjust(w) if i else name.ljust(w) for i, (name, w) in enumerate(cols))]
    lines.append("-" * len(lines[0]))
    for r in results:
        m, s = r.metrics, r.stats
        tokens = s.get("input_tokens", 0) + s.get("output_tokens", 0)
        vals = [r.mode, f"{m['accuracy']:.3f}", f"{m['precision']:.3f}", f"{m['recall']:.3f}",
                f"{m['f1']:.3f}", f"{m['false_positive_rate']:.3f}", str(r.hold_count),
                f"{r.avg_ms:.2f}", f"{r.llm_call_rate * 100:.0f}%", str(s.get("api_calls", 0)),
                str(s.get("cache_hits", 0)), str(s.get("failures", 0)), str(tokens),
                f"{s.get('est_cost_usd', 0.0):.5f}"]
        lines.append(" ".join(v.rjust(w) if i else v.ljust(w) for i, (v, (_, w)) in enumerate(zip(vals, cols))))
    if results and types:
        lines.append("")
        lines.append("유형별 감지율(정답률)")
        for r in results:
            parts = [f"{t} {r.metrics['by_type'].get(t, 0.0):.3f}" for t in types]
            lines.append(f"  {r.mode.ljust(10)} " + " | ".join(parts))
    return "\n".join(lines)


def parse_modes(raw: str) -> list[str]:
    modes = [m.strip() for m in raw.split(",") if m.strip()]
    unknown = [m for m in modes if m not in MODES]
    if unknown:
        raise argparse.ArgumentTypeError(f"알 수 없는 방식: {', '.join(unknown)} (가능: {', '.join(MODES)})")
    return list(dict.fromkeys(modes))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="5가지 방식 비교 실험")
    parser.add_argument("--data", default=str(DEFAULT_DATA), help="CSV 경로 (기본 data/dev.csv)")
    parser.add_argument("--modes", type=parse_modes, default=list(MODES),
                        help=f"쉼표로 구분 (기본 전부: {','.join(MODES)})")
    parser.add_argument("--limit", type=int, default=None, help="앞에서 N건만 평가")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="결과 폴더 (기본 eval/results/)")
    parser.add_argument("--final", action="store_true", help="평가용 data/test.csv 사용 허가 (최종 실험 1회)")
    parser.add_argument("--keep-cache", action="store_true",
                        help="모드 사이에 LLM 판정 캐시를 유지 (예: --modes llm,hybrid에서 같은 입력 재사용)")
    parser.add_argument("--stop-on-api-error", action="store_true",
                        help="타임아웃이 아닌 판정 실패가 1건이라도 나면 결과 파일을 쓰지 않고 중단")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    data = Path(args.data)
    check_data_allowed(data, args.final)
    if args.limit is not None and args.limit <= 0:
        parser.error("--limit은 1 이상이어야 합니다.")

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")

    rows = load_rows(data, args.limit)
    if not rows:
        print(f"[경고] {data}에 평가할 행이 없습니다.")
        return 1
    print(f"데이터: {data} ({len(rows)}건) | 방식: {', '.join(args.modes)}"
          f" | hybrid 필터: {describe_filter_options(filter_options_from_env())}")

    try:
        results = run_all(rows, args.modes, keep_cache=args.keep_cache,
                          stop_on_api_error=args.stop_on_api_error)
    except ApiErrorAbort as e:
        print(f"[중단] {e} → 결과 파일을 쓰지 않았습니다.")
        return 2
    if not results:
        print("[경고] 실행된 방식이 없습니다.")
        return 1

    types = sorted({r.type for r in rows})
    print()
    print(format_table(results, types))
    summary_path, pred_path = write_outputs(results, rows, Path(args.out))
    print()
    print(f"요약: {summary_path}")
    print(f"예측: {pred_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
