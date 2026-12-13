"""LLM 맥락 판정 채점 (담당: B)

dev 데이터를 judge로 판정하고 정답 라벨과 비교합니다. 프롬프트 개선은 dev.csv로만 합니다.

실행:
  python -m scripts.try_judge --data data/dev.csv --version v5a [--model gpt-4o] [--fewshot on|off]
  python -m scripts.try_judge --data data/dev.csv --check-leaks   # few-shot 유출 검사만 (API 호출 없음)

결과: eval/results/judge_<version>_<model>[_fs].csv (사례별), 같은 이름의 .md (요약)
- "판정 실패" 결과는 정답/오답에 넣지 않고 실패 건수로 따로 셉니다.
- 정확도는 실패를 뺀 기준과, 실패를 오답으로 포함한 기준 둘 다 보여줍니다.
- 보류 사유(상황 블록)는 실제 normalize → filter_msg를 돌려서 얻습니다.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = ROOT / "eval" / "results"
CONTEXT_SEP = " | "
LINE_RE = re.compile(r"^\s*\[(아군|적군)\]\s*([^:]+?)\s*:\s*(.*)$")

CAUSES = ("맥락 오독", "은어 오인", "심각도 불일치", "대상 오인(자기·타인)", "형식 오류", "기타")
_TARGET_WORDS = re.compile(r"자기|자신|본인|스스로|상대 ?팀|적 ?팀|아군|같은 팀")


# ───────────────────────────── 데이터 읽기 ─────────────────────────────
def parse_context(raw: str) -> list[str]:
    """기본은 " | " 구분, JSON 배열 문자열도 허용."""
    raw = (raw or "").strip()
    if not raw:
        return []
    if raw.startswith("[") and raw.endswith("]"):
        try:
            data = json.loads(raw)
            if isinstance(data, list) and all(isinstance(x, str) for x in data):
                return [x.strip() for x in data if x.strip()]
        except json.JSONDecodeError:
            pass  # "[아군] ..." 로 시작하는 일반 문자열
    return [part.strip() for part in raw.split(CONTEXT_SEP) if part.strip()]


def line_to_msg(line: str, ts: float):
    from app.schemas import Msg

    m = LINE_RE.match(line)
    if not m:
        print(f"  [경고] 맥락 줄 형식이 '[아군|적군] 화자: 내용'이 아님 → 아군/알수없음으로 처리: {line!r}")
        return Msg(user_id="알수없음", team="아군", text=line, ts=ts)
    team, user, text = m.groups()
    return Msg(user_id=user, team=team, text=text, ts=ts)


def load_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.DictReader(f) if (r.get("text") or "").strip()]


def line_content(line: str) -> str:
    """'[아군] 화자: 내용'에서 내용만 꺼냅니다. 형식이 다르면 첫 ':' 뒤(없으면 전체)를 씁니다."""
    m = LINE_RE.match(line or "")
    return (m.group(3) if m else (line or "").split(":", 1)[-1]).strip()


def find_fewshot_leaks(fewshots: list[dict], rows: list[dict]) -> list[str]:
    """few-shot의 판정 대상·맥락 줄 내용이 평가 데이터의 판정 대상(text)·맥락(context) 줄과 같으면 경고 문구를 돌려줍니다."""
    seen: dict[str, list[str]] = {}
    for i, row in enumerate(rows, 1):
        rid = row.get("id") or str(i)
        text = (row.get("text") or "").strip()
        if text:
            seen.setdefault(text, []).append(f"{rid} 판정 대상")
        for ln in parse_context(row.get("context", "")):
            c = line_content(ln)
            if c:
                seen.setdefault(c, []).append(f"{rid} 맥락")
    leaks = []
    for ex in fewshots:
        parts = [("판정 대상", ex.get("target", ""))] + [("맥락", c) for c in ex.get("context", [])]
        for where, line in parts:
            c = line_content(line)
            if c and c in seen:
                leaks.append(f'{ex.get("id", "?")} {where} "{c}" = {", ".join(dict.fromkeys(seen[c]))}')
    return leaks


def gold_severity(row: dict) -> int | None:
    try:
        return int(str(row.get("severity", "")).strip())
    except ValueError:
        return None


# ───────────────────────────── 오류 원인 분류 ─────────────────────────────
def classify_error(row: dict, rec: dict) -> tuple[str, str]:
    """틀린 사례의 원인을 1차 자동 분류합니다 (사람이 cause_manual 열에서 검토·수정)."""
    gold, pred, typ = rec["gold_label"], rec["pred_verdict"], (row.get("type") or "").strip()
    head = f"정답 {gold}/{rec['gold_category'] or '-'}/{rec['gold_severity']} vs 예측 {pred}/{rec['pred_category']}/{rec['pred_severity']}"
    if gold == pred:
        return "심각도 불일치", f"{head} · 판정은 맞고 유형·심각도가 다름"
    reason = rec["pred_reason"]
    if typ == "게임은어":
        return "은어 오인", f"{head} · 게임은어 유형을 {pred}으로 판정"
    if _TARGET_WORDS.search(reason) and typ != "맥락의존":
        return "대상 오인(자기·타인)", f"{head} · 근거가 발언 대상을 언급: {reason}"
    if typ == "맥락의존" or rec["context_lines"]:
        return "맥락 오독", f"{head} · 근거: {reason}"
    return "기타", f"{head} · 근거: {reason}"


# ───────────────────────────── 지표 ─────────────────────────────
def ratio(a: int, b: int) -> float | None:
    return a / b if b else None


def fmt(x: float | None, pct: bool = True) -> str:
    if x is None:
        return "-"
    return f"{x * 100:.1f}%" if pct else f"{x:.3f}"


def compute_metrics(recs: list[dict]) -> dict:
    n = len(recs)
    failed = [r for r in recs if r["failed"]]
    ok = [r for r in recs if not r["failed"]]
    correct = sum(r["correct"] for r in ok)
    tp = sum(r["gold_label"] == "악성" and r["pred_verdict"] == "악성" for r in ok)
    fp = sum(r["gold_label"] == "정상" and r["pred_verdict"] == "악성" for r in ok)
    fn = sum(r["gold_label"] == "악성" and r["pred_verdict"] == "정상" for r in ok)
    tn = sum(r["gold_label"] == "정상" and r["pred_verdict"] == "정상" for r in ok)
    precision, recall = ratio(tp, tp + fp), ratio(tp, tp + fn)
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else (0.0 if precision is not None and recall is not None else None)
    both_bad = [r for r in ok if r["gold_label"] == "악성" and r["pred_verdict"] == "악성" and r["gold_category"]]
    sev = [abs(r["pred_severity"] - r["gold_severity"]) for r in ok if r["gold_severity"] is not None]

    def group(key):
        g = defaultdict(lambda: [0, 0, 0])  # 정답, 채점 대상, 실패
        for r in recs:
            k = r[key] or "(없음)"
            if r["failed"]:
                g[k][2] += 1
            else:
                g[k][1] += 1
                g[k][0] += r["correct"]
        return dict(sorted(g.items()))

    return {
        "n": n, "failures": len(failed), "scored": len(ok), "correct": correct,
        "accuracy_excl_fail": ratio(correct, len(ok)), "accuracy_incl_fail": ratio(correct, n),
        "precision": precision, "recall": recall, "f1": f1,
        "false_positive_rate": ratio(fp, fp + tn),
        "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        "category_match": ratio(sum(r["gold_category"] == r["pred_category"] for r in both_bad), len(both_bad)),
        "category_match_n": len(both_bad),
        "severity_mae": sum(sev) / len(sev) if sev else None,
        "by_type": group("type"), "by_situation": group("situations"),
    }


# ───────────────────────────── 보고서 ─────────────────────────────
def write_summary(path: Path, args, m: dict, stats: dict, recs: list[dict], fewshot_n: int, data_path: Path) -> None:
    L = [
        f"# judge 채점 결과: {args.version} / {args.model} / few-shot {'on' if args.fewshot else 'off'}",
        "",
        f"- 실행: {datetime.now():%Y-%m-%d %H:%M} · 데이터: `{data_path.as_posix()}` · few-shot 예시 {fewshot_n}개",
        f"- 전체 {m['n']}건 = 채점 {m['scored']}건 + 판정 실패 {m['failures']}건",
        "",
        "## 지표",
        "",
        "| 지표 | 값 |",
        "| --- | --- |",
        f"| 정확도 (실패 제외) | {fmt(m['accuracy_excl_fail'])} ({m['correct']}/{m['scored']}) |",
        f"| 정확도 (실패 = 오답 포함) | {fmt(m['accuracy_incl_fail'])} ({m['correct']}/{m['n']}) |",
        f"| 악성 Precision | {fmt(m['precision'])} |",
        f"| 악성 Recall | {fmt(m['recall'])} |",
        f"| 악성 F1 | {fmt(m['f1'], pct=False)} |",
        f"| 정상 오탐률 (정상→악성) | {fmt(m['false_positive_rate'])} |",
        f"| category 일치율 (정답·예측 모두 악성, {m['category_match_n']}건) | {fmt(m['category_match'])} |",
        f"| severity 평균 절대 오차 | {fmt(m['severity_mae'], pct=False)} |",
        f"| 판정 실패 | {m['failures']}건 {json.dumps(stats['failure_reasons'], ensure_ascii=False) if stats['failure_reasons'] else ''} |",
        f"| 평균 API 지연 | {stats['avg_latency_ms']} ms |",
        f"| API 호출 / 캐시 적중 / 재시도 | {stats['api_calls']} / {stats['cache_hits']} / {stats['retries']} |",
        f"| 입력 토큰 (캐시된 입력) / 출력 토큰 | {stats['input_tokens']} ({stats['cached_input_tokens']}) / {stats['output_tokens']} |",
        f"| 추정 비용 | ${stats['est_cost_usd']:.6f} |",
        "",
        f"혼동행렬 (실패 제외): TP {m['confusion']['tp']} · FP {m['confusion']['fp']} · FN {m['confusion']['fn']} · TN {m['confusion']['tn']}",
        "",
    ]
    for title, key in (("유형(type)별 정확도", "by_type"), ("상황 블록별 정확도", "by_situation")):
        L += [f"## {title}", "", "| 구분 | 정확도 (실패 제외) | 정답/채점 | 실패 |", "| --- | --- | --- | --- |"]
        for k, (c, s, f) in m[key].items():
            L.append(f"| {k} | {fmt(ratio(c, s))} | {c}/{s} | {f} |")
        L.append("")

    wrong = [r for r in recs if not r["failed"] and (not r["correct"] or r["cause_auto"] == "심각도 불일치")]
    L += ["## 틀린 사례", "", "원인은 자동 1차 분류입니다. CSV의 `cause_manual` 열에서 사람이 검토해 확정합니다.", "",
          "| id | type | 상황 | 판정 대상 | 원인 | 근거 |", "| --- | --- | --- | --- | --- | --- |"]
    for r in wrong:
        L.append(f"| {r['id']} | {r['type']} | {r['situations']} | {r['text']} | {r['cause_auto']} | {r['evidence']} |".replace("\n", " "))
    if not wrong:
        L.append("| - | - | - | - | - | 없음 |")
    counts = defaultdict(int)
    for r in wrong:
        counts[r["cause_auto"]] += 1
    L += ["", "원인별 건수: " + (", ".join(f"{c} {counts[c]}" for c in CAUSES if counts[c]) or "없음"), ""]

    fails = [r for r in recs if r["failed"]]
    L += ["## 판정 실패 (채점 제외)", "", "| id | 판정 대상 | 원인 |", "| --- | --- | --- |"]
    L += [f"| {r['id']} | {r['text']} | {r['pred_reason']} |" for r in fails] or ["| - | - | 없음 |"]
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


# ───────────────────────────── 실행 ─────────────────────────────
def main(argv: list[str] | None = None) -> int:
    load_dotenv(ROOT / ".env")
    from app.judge import DEFAULT_FEWSHOT, DEFAULT_MODEL, DEFAULT_VERSION

    p = argparse.ArgumentParser(description="dev 데이터로 LLM 판정 채점")
    p.add_argument("--data", default="data/dev.csv")
    p.add_argument("--version", default=os.getenv("PROMPT_VERSION") or DEFAULT_VERSION)
    p.add_argument("--model", default=os.getenv("OPENAI_MODEL") or DEFAULT_MODEL)
    p.add_argument("--fewshot", choices=["on", "off"], default=None, help=f"기본값: 환경변수 FEWSHOT (없으면 {'on' if DEFAULT_FEWSHOT else 'off'})")
    p.add_argument("--limit", type=int, default=0, help="앞에서 N건만 (0 = 전체)")
    p.add_argument("--out-dir", default=str(RESULTS_DIR))
    p.add_argument("--allow-test", action="store_true", help="data/test.csv 사용 허용 (12/9 최종 실험 전용)")
    p.add_argument("--check-leaks", action="store_true",
                   help="few-shot과 평가 데이터의 문장 겹침만 검사하고 끝냄 (API 호출 없음, 겹침이 있으면 종료 코드 1)")
    args = p.parse_args(argv)
    raw_fewshot = (os.getenv("FEWSHOT") or "").strip().lower()
    fewshot_env = raw_fewshot in ("on", "1", "true", "yes") if raw_fewshot else DEFAULT_FEWSHOT
    args.fewshot = fewshot_env if args.fewshot is None else args.fewshot == "on"

    data_path = Path(args.data)
    if not data_path.is_absolute():
        data_path = ROOT / data_path
    if data_path.name == "test.csv" and not args.allow_test:
        print("data/test.csv는 12/9 최종 실험 전용입니다. 프롬프트 개선은 dev.csv로만 하세요. (최종 실험: --allow-test)")
        return 2
    if not data_path.exists():
        print(f"데이터 파일이 없습니다: {data_path}")
        return 1

    from app import judge as J
    from app.filter import filter_msg
    from app.normalize import normalize
    from app.schemas import Msg

    rows = load_rows(data_path)
    if args.limit:
        rows = rows[: args.limit]
    if not rows:
        print(f"{data_path.name}에 채점할 데이터가 없습니다 (헤더만 있음). D가 데이터를 올린 뒤 다시 실행하세요.")
        return 0
    if not (os.getenv("OPENAI_API_KEY") or "").strip():
        print("[경고] OPENAI_API_KEY가 없어 모든 판정이 '판정 실패: API 키 없음'이 됩니다. .env에 키를 넣으세요.")

    # 유출 검사는 파일의 예시 전부, 채점은 버전에 정해진 예시만 (app.judge와 같은 규칙)
    fewshots = J.load_fewshot() if (args.fewshot or args.check_leaks) else []
    if not args.check_leaks:
        fewshots = J.fewshots_for_version(args.version, fewshots)
    leaks = find_fewshot_leaks(fewshots, rows)
    if leaks:
        print("[경고] few-shot 예시(판정 대상·맥락 줄)와 같은 문장이 평가 데이터에 있습니다 (정보 유출):")
        for leak in leaks:
            print(f"  - {leak}")
    if args.check_leaks:
        print(f"유출 검사만 실행: few-shot {len(fewshots)}개 × 평가 데이터 {len(rows)}건, 겹침 {len(leaks)}건 (API 호출 없음)")
        return 1 if leaks else 0

    J.clear_cache()
    J.reset_stats()
    recs: list[dict] = []
    print(f"{len(rows)}건 판정: version={args.version} model={args.model} few-shot={'on' if args.fewshot else 'off'}({len(fewshots)}개)")
    for i, row in enumerate(rows, 1):
        lines = parse_context(row.get("context", ""))
        context = [line_to_msg(ln, float(t)) for t, ln in enumerate(lines)]
        team = (row.get("team") or "아군").strip()
        target = Msg(user_id=(row.get("user_id") or "알수없음").strip(), team=team if team in ("아군", "적군") else "아군",
                     text=row["text"], ts=float(len(lines)))
        filt = filter_msg(normalize(target.text), context)
        out = J.judge_detailed(target, context, filt, warned=False,
                               model=args.model, version=args.version, fewshot=args.fewshot)
        j = out.judgement
        rec = {
            "id": row.get("id", str(i)), "type": (row.get("type") or "").strip(), "author": row.get("author", ""),
            "text": row["text"], "context": row.get("context", ""), "context_lines": len(lines),
            "filter_decision": filt.decision, "filter_matched": "|".join(filt.matched),
            "situations": out.situation_key,
            "gold_label": (row.get("label") or "").strip(), "gold_category": (row.get("category") or "").strip(),
            "gold_severity": gold_severity(row),
            "pred_verdict": j.verdict, "pred_category": j.category, "pred_severity": j.severity, "pred_reason": j.reason,
            "failed": out.failed, "cached": out.cached, "retries": out.retries,
            "corrections": "; ".join(out.corrections), "response_mode": out.response_mode,
            "latency_ms": round(out.latency_ms), "input_tokens": out.input_tokens,
            "cached_input_tokens": out.cached_input_tokens, "output_tokens": out.output_tokens,
        }
        rec["correct"] = (not out.failed) and rec["gold_label"] == j.verdict
        if out.failed:
            rec["cause_auto"], rec["evidence"] = "형식 오류" if "형식" in (out.error or "") else "판정 실패", out.error or ""
        elif not rec["correct"] or (rec["gold_severity"] is not None and rec["gold_severity"] != j.severity) \
                or (rec["gold_category"] and rec["gold_category"] != j.category):
            rec["cause_auto"], rec["evidence"] = classify_error(row, rec)
        else:
            rec["cause_auto"], rec["evidence"] = "", ""
        rec["cause_manual"] = ""
        recs.append(rec)
        mark = "실패" if out.failed else ("O" if rec["correct"] else "X")
        print(f"  [{i}/{len(rows)}] {mark} {rec['id']} {rec['situations']} → {j.verdict}/{j.category}/{j.severity}")

    stats = J.get_stats()
    m = compute_metrics(recs)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"judge_{args.version}_{args.model}" + ("_fs" if args.fewshot else "")
    csv_path, md_path = out_dir / f"{stem}.csv", out_dir / f"{stem}.md"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(recs[0].keys()))
        w.writeheader()
        w.writerows(recs)
    write_summary(md_path, args, m, stats, recs, len(fewshots), data_path)

    print()
    print(f"정확도 (실패 제외) {fmt(m['accuracy_excl_fail'])} · (실패 포함) {fmt(m['accuracy_incl_fail'])} · "
          f"F1 {fmt(m['f1'], pct=False)} · 오탐률 {fmt(m['false_positive_rate'])} · 실패 {m['failures']}건")
    print(f"평균 지연 {stats['avg_latency_ms']}ms · 토큰 {stats['input_tokens']}/{stats['output_tokens']} · 비용 ${stats['est_cost_usd']:.6f}")
    print(f"저장: {csv_path.relative_to(ROOT) if csv_path.is_relative_to(ROOT) else csv_path}, {md_path.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
