"""LLM 맥락 판정 (담당: B)

HOLD 메시지만 앞 대화와 함께 LLM에 보내 판정합니다.
- 프롬프트: app/prompts/judge_<버전>.md (공통) + app/prompts/situations/*.md (상황별, 조건부)
- 입력: "[아군] 서폿: ..." 형태, 판정 대상 줄은 ">>> ... <<<" 표시, 오래된 줄이 위
- 출력: {reason, verdict, category, severity} JSON (json_schema strict, 미지원이면 json_object)
- temperature=0, 타임아웃 LLM_TIMEOUT_SEC, 형식 오류 1회 재시도
- 실패 시 예외 없이 정상 + "판정 실패: <원인>" 반환 (README 방식), 같은 입력은 메모리 캐시

환경변수: OPENAI_API_KEY, OPENAI_MODEL(gpt-4o), LLM_TIMEOUT_SEC(3),
          PROMPT_VERSION(v5a), FEWSHOT(on|off, 기본 on)
설계 근거: docs/prompt_design.md · 버전별 개선 기록: docs/prompt_log.md
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from app.schemas import FilterResult, Judgement, Msg

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
PROMPT_DIR = Path(__file__).resolve().parent / "prompts"
SITUATION_DIR = PROMPT_DIR / "situations"
FEWSHOT_PATH = ROOT / "data" / "fewshot.json"
SARCASM_PATH = ROOT / "data" / "sarcasm_signals.txt"

VERDICTS = ("악성", "정상")
CATEGORIES = ("욕설", "패드립", "성별·지역 비하", "조롱", "없음")
FAIL_PREFIX = "판정 실패: "

# 최종 확정 버전 (docs/prompt_log.md: 채택 기준 = 정상 오탐률 10% 이하 중 악성 F1 최고)
DEFAULT_MODEL = "gpt-4o"
DEFAULT_VERSION = "v5a"
DEFAULT_FEWSHOT = True

# 1M 토큰당 USD (입력, 캐시된 입력, 출력). OpenAI 공개 단가 기준 — 실험 전 가격 페이지와 대조할 것.
PRICES_PER_1M: dict[str, tuple[float, float, float]] = {
    "gpt-4o-mini": (0.15, 0.075, 0.60),
    "gpt-4o": (2.50, 1.25, 10.00),
}

# 상황 블록 ID (붙는 순서 고정 → 캐시 키·로그가 결정적)
NO_CONTEXT, WITH_CONTEXT = "no_context", "with_context"
HOLD_SARCASM, HOLD_SIMILAR, HOLD_WARNED = "hold_sarcasm", "hold_similar", "hold_warned"

# filter.matched 접두어 규칙 (A와 합의): "비꼼:<신호>", "유사:<사전 단어>", "경고유저"
PREFIX_SARCASM, PREFIX_SIMILAR, TOKEN_WARNED = "비꼼:", "유사:", "경고유저"
PREFIX_REVIEW = "검토:"  # recall 필터의 검토 사유 (#37). 상황 블록을 붙이지 않음 → LLM 입력은 LLM 단독과 같음

RESPONSE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "judgement",
        "strict": True,
        "schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["reason", "verdict", "category", "severity"],
            "properties": {
                "reason": {"type": "string"},
                "verdict": {"type": "string", "enum": list(VERDICTS)},
                "category": {"type": "string", "enum": list(CATEGORIES)},
                "severity": {"type": "integer", "enum": [0, 1, 2, 3, 4, 5]},
            },
        },
    },
}
RESPONSE_JSON_OBJECT = {"type": "json_object"}

RETRY_NOTICE = (
    "직전 응답이 출력 형식에 맞지 않았다({cause}). "
    '판정 대상에 대해 {{"reason", "verdict", "category", "severity"}} 키를 가진 JSON 객체 하나만 다시 출력하라.'
)

CACHE_MAX = 2048


# ─────────────────────────────── 설정 ───────────────────────────────
@dataclass(frozen=True)
class Config:
    api_key: str
    model: str
    timeout: float
    version: str
    fewshot: bool


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("on", "1", "true", "yes")


def load_config(model: str | None = None, version: str | None = None, fewshot: bool | None = None) -> Config:
    """환경변수는 호출할 때마다 읽습니다 (.env 로드 순서·테스트 monkeypatch와 무관하게 동작)."""
    try:
        timeout = float(os.getenv("LLM_TIMEOUT_SEC") or 3)
    except ValueError:
        timeout = 3.0
    return Config(
        api_key=(os.getenv("OPENAI_API_KEY") or "").strip(),
        model=model or (os.getenv("OPENAI_MODEL") or DEFAULT_MODEL).strip(),
        timeout=timeout,
        version=version or (os.getenv("PROMPT_VERSION") or DEFAULT_VERSION).strip(),
        fewshot=_env_bool("FEWSHOT", DEFAULT_FEWSHOT) if fewshot is None else fewshot,
    )


# ───────────────────────────── 입력 렌더링 ─────────────────────────────
_WS = re.compile(r"\s+")


def clean_text(s: str) -> str:
    """채팅 한 줄을 프롬프트에 넣기 전에 정리합니다.

    줄바꿈으로 가짜 줄을 만들거나 >>> <<< 로 판정 대상 표시를 위조하는 것을 막습니다.
    """
    s = _WS.sub(" ", s or "").strip()
    return s.replace(">>>", "> > >").replace("<<<", "< < <")


def render_line(m: Msg) -> str:
    return f"[{m.team}] {clean_text(m.user_id)}: {clean_text(m.text)}"


def mark_target(line: str) -> str:
    return f">>> {line} <<<"


def render_user_message(target: Msg, context: list[Msg]) -> str:
    lines = [render_line(m) for m in context]
    lines.append(mark_target(render_line(target)))
    return "\n".join(lines)


# ───────────────────────────── 프롬프트 파일 ─────────────────────────────
_file_cache: dict[Path, tuple[float, str]] = {}


def _read_text(path: Path) -> str:
    mtime = path.stat().st_mtime
    hit = _file_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    text = path.read_text(encoding="utf-8").strip()
    _file_cache[path] = (mtime, text)
    return text


def load_system_prompt(version: str) -> str:
    return _read_text(PROMPT_DIR / f"judge_{version}.md")


def _situation_path(block_id: str, version: str) -> Path:
    """버전 전용 블록(situations/<버전>/<id>.md)이 있으면 그것을, 없으면 공통 블록을 씁니다."""
    override = SITUATION_DIR / version / f"{block_id}.md"
    return override if override.exists() else SITUATION_DIR / f"{block_id}.md"


def _load_sarcasm_signals() -> set[str]:
    try:
        raw = _read_text(SARCASM_PATH)
    except OSError:
        return set()
    return {ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.lstrip().startswith("#")}


# ───────────────────────────── 상황 블록 선택 ─────────────────────────────
@dataclass
class HoldReasons:
    sarcasm: list[str] = field(default_factory=list)
    similar: list[str] = field(default_factory=list)
    warned: bool = False


def parse_hold_reasons(filt: FilterResult | None, warned: bool = False) -> HoldReasons:
    """FilterResult.matched에서 보류 사유를 꺼냅니다.

    접두어 규칙: "비꼼:<신호>", "유사:<사전 단어>", "경고유저".
    접두어가 없는 항목은 data/sarcasm_signals.txt에 있으면 비꼼, 아니면 유사 단어로 봅니다.
    """
    r = HoldReasons(warned=warned)
    if filt is None:
        return r
    signals = None
    for raw in filt.matched:
        item = (raw or "").strip()
        if not item:
            continue
        if item.startswith(PREFIX_SARCASM):
            word = item[len(PREFIX_SARCASM):].strip()
            if word:
                r.sarcasm.append(word)
        elif item.startswith(PREFIX_SIMILAR):
            word = item[len(PREFIX_SIMILAR):].strip()
            if word:
                r.similar.append(word)
        elif item.startswith(TOKEN_WARNED):
            r.warned = True
        elif item.startswith(PREFIX_REVIEW):
            continue
        else:
            if signals is None:
                signals = _load_sarcasm_signals()
            (r.sarcasm if item in signals else r.similar).append(item)
    return r


def _quote_words(words: list[str]) -> str:
    # 사전 쪽 단어만 들어오지만, 혹시 몰라 길이·문자를 제한합니다.
    seen = []
    for w in words:
        w = clean_text(w).replace('"', "")[:20]
        if w and w not in seen:
            seen.append(w)
    return ", ".join(f'"{w}"' for w in seen[:5])


def select_situations(
    context: list[Msg], filt: FilterResult | None = None, warned: bool = False
) -> list[tuple[str, dict[str, str]]]:
    """붙일 상황 블록 (ID, 템플릿 값) 목록을 고정 순서로 반환합니다."""
    reasons = parse_hold_reasons(filt, warned)
    blocks: list[tuple[str, dict[str, str]]] = [(WITH_CONTEXT if context else NO_CONTEXT, {})]
    if reasons.sarcasm:
        blocks.append((HOLD_SARCASM, {"signals": _quote_words(reasons.sarcasm)}))
    if reasons.similar:
        blocks.append((HOLD_SIMILAR, {"words": _quote_words(reasons.similar)}))
    if reasons.warned:
        blocks.append((HOLD_WARNED, {}))
    return blocks


def render_situations(blocks: list[tuple[str, dict[str, str]]], version: str) -> str:
    parts = []
    for block_id, values in blocks:
        text = _read_text(_situation_path(block_id, version))
        for k, v in values.items():
            text = text.replace("{" + k + "}", v)
        parts.append(text)
    return "\n\n".join(parts)


# ───────────────────────────── few-shot ─────────────────────────────
FEWSHOT_FORMAT_HINT = (
    '[{"id": "fs01", "context": ["[아군] 정글: ...", ...], "target": "[아군] 미드: ...", '
    '"verdict": "악성|정상", "category": "욕설|패드립|성별·지역 비하|조롱|없음", '
    '"severity": 0~5, "reason": "한국어 한 문장", "situation": "sarcasm|similar|warned (선택)"}]'
)
_fewshot_cache: tuple[float, list[dict]] | None = None


def _validate_fewshot(item, idx: int) -> dict | None:
    def bad(why: str) -> None:
        log.warning("few-shot %d번 항목 건너뜀: %s", idx, why)

    if not isinstance(item, dict):
        return bad("객체가 아님")
    ctx, tgt = item.get("context"), item.get("target")
    verdict, cat, sev, reason = (item.get(k) for k in ("verdict", "category", "severity", "reason"))
    if not isinstance(ctx, list) or not all(isinstance(c, str) for c in ctx):
        return bad("context가 문자열 배열이 아님")
    if not isinstance(tgt, str) or not tgt.strip():
        return bad("target이 비어 있음")
    if verdict not in VERDICTS:
        return bad(f"verdict 값 오류: {verdict!r}")
    if cat not in CATEGORIES:
        return bad(f"category 값 오류: {cat!r}")
    if not isinstance(sev, int) or isinstance(sev, bool) or not 0 <= sev <= 5:
        return bad(f"severity 값 오류: {sev!r}")
    if verdict == "정상" and (cat != "없음" or sev != 0):
        return bad("정상인데 category≠없음 또는 severity≠0")
    if verdict == "악성" and (cat == "없음" or sev == 0):
        return bad("악성인데 category=없음 또는 severity=0")
    if not isinstance(reason, str) or not reason.strip():
        return bad("reason이 비어 있음")
    user = "\n".join([clean_text(c) for c in ctx] + [mark_target(clean_text(tgt))])
    answer = json.dumps(
        {"reason": reason.strip(), "verdict": verdict, "category": cat, "severity": sev}, ensure_ascii=False
    )
    return {"id": item.get("id", f"#{idx}"), "user": user, "assistant": answer,
            "target": tgt, "context": list(ctx), "situation": item.get("situation")}


def load_fewshot(path: Path | None = None) -> list[dict]:
    """data/fewshot.json을 읽어 검증된 예시만 반환합니다. 문제가 있으면 [] + 경고 로그."""
    global _fewshot_cache
    path = path or FEWSHOT_PATH
    try:
        mtime = path.stat().st_mtime
    except OSError:
        log.warning("few-shot 파일 없음(%s) → few-shot 없이 동작. 필요한 형식: %s", path, FEWSHOT_FORMAT_HINT)
        return []
    if path == FEWSHOT_PATH and _fewshot_cache and _fewshot_cache[0] == mtime:
        return _fewshot_cache[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "[]")
    except (OSError, json.JSONDecodeError) as e:
        log.warning("few-shot 파일을 읽을 수 없음(%s) → few-shot 없이 동작. 필요한 형식: %s", e, FEWSHOT_FORMAT_HINT)
        data = []
    if not isinstance(data, list):
        log.warning("few-shot 최상위가 배열이 아님 → few-shot 없이 동작. 필요한 형식: %s", FEWSHOT_FORMAT_HINT)
        data = []
    items = [v for i, it in enumerate(data) if (v := _validate_fewshot(it, i)) is not None]
    if not items:
        log.warning("사용할 수 있는 few-shot 예시가 없음 → few-shot 없이 동작. 필요한 형식: %s", FEWSHOT_FORMAT_HINT)
    if path == FEWSHOT_PATH:
        _fewshot_cache = (mtime, items)
    return items


# 버전별로 측정에 쓴 few-shot 예시 id. 여기 없는 버전은 파일의 예시를 모두 씁니다.
# v5a·v5b는 fs01~fs08(맥락 있는 대비 쌍 8개)로 측정했으므로, 뒤에 추가된 예시는 넣지 않습니다.
_FS_V5 = tuple(f"fs{i:02d}" for i in range(1, 9))
FEWSHOT_IDS_BY_VERSION: dict[str, tuple[str, ...]] = {"v5a": _FS_V5, "v5b": _FS_V5}


def fewshots_for_version(version: str, items: list[dict]) -> list[dict]:
    """버전에 정해진 few-shot id가 있으면 그 예시만 (파일 순서 유지), 없으면 전부."""
    ids = FEWSHOT_IDS_BY_VERSION.get(version)
    return items if ids is None else [ex for ex in items if ex["id"] in ids]


def build_messages(system: str, fewshots: list[dict], situation_text: str, user_msg: str) -> list[dict]:
    """[system 공통] → [few-shot user/assistant 쌍] → [system 상황 블록] → [user 판정 대상].

    공통 부분(앞쪽)이 항상 같아서 프롬프트 캐싱에 유리하고, 상황 지침은 판정 대상 바로 앞에 옵니다.
    """
    messages = [{"role": "system", "content": system}]
    for ex in fewshots:
        messages.append({"role": "user", "content": ex["user"]})
        messages.append({"role": "assistant", "content": ex["assistant"]})
    if situation_text:
        messages.append({"role": "system", "content": situation_text})
    messages.append({"role": "user", "content": user_msg})
    return messages


# ───────────────────────────── 통계 · 캐시 ─────────────────────────────
_lock = threading.Lock()
_cache: OrderedDict[tuple, Judgement] = OrderedDict()
_json_object_models: set[str] = set()


def _new_stats() -> dict:
    return {
        "judge_calls": 0, "cache_hits": 0, "api_calls": 0, "retries": 0,
        "failures": 0, "failure_reasons": {}, "json_object_fallbacks": 0, "corrections": 0,
        "input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0,
        "api_latency_ms_total": 0.0, "est_cost_usd": 0.0,
    }


_stats = _new_stats()


def get_stats() -> dict:
    """호출 수, 캐시 적중, 재시도, 실패 수, 토큰, 평균 지연, 추정 비용."""
    with _lock:
        s = json.loads(json.dumps(_stats))
    s["avg_latency_ms"] = round(s["api_latency_ms_total"] / s["api_calls"], 1) if s["api_calls"] else 0.0
    s["cache_hit_rate"] = round(s["cache_hits"] / s["judge_calls"], 4) if s["judge_calls"] else 0.0
    s["est_cost_usd"] = round(s["est_cost_usd"], 6)
    return s


def reset_stats() -> None:
    global _stats
    with _lock:
        _stats = _new_stats()


def clear_cache() -> None:
    with _lock:
        _cache.clear()
        _json_object_models.clear()


def _bump(key: str, n: float = 1) -> None:
    with _lock:
        _stats[key] += n


def estimate_cost(model: str, input_tokens: int, cached_tokens: int, output_tokens: int) -> float:
    price = PRICES_PER_1M.get(model)
    if price is None:
        for name, p in sorted(PRICES_PER_1M.items(), key=lambda kv: -len(kv[0])):
            if model.startswith(name):
                price = p
                break
    if price is None:
        return 0.0
    p_in, p_cached, p_out = price
    return ((input_tokens - cached_tokens) * p_in + cached_tokens * p_cached + output_tokens * p_out) / 1_000_000


# ───────────────────────────── 응답 파싱 · 검증 ─────────────────────────────
class InvalidOutput(Exception):
    """파싱·검증 실패 (재시도 대상)."""


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$")


def parse_output(content: str | None) -> tuple[Judgement, list[str]]:
    """모델 출력 → Judgement. 고칠 수 있는 불일치는 보정하고 보정 내역을 함께 반환합니다."""
    text = _FENCE.sub("", (content or "").strip())
    if not text:
        raise InvalidOutput("빈 응답")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise InvalidOutput("JSON 파싱 실패") from None
    if not isinstance(data, dict):
        raise InvalidOutput("JSON 객체가 아님")

    verdict, category, severity, reason = (data.get(k) for k in ("verdict", "category", "severity", "reason"))
    if verdict not in VERDICTS:
        raise InvalidOutput(f"verdict 값 오류: {verdict!r}")
    if category not in CATEGORIES:
        raise InvalidOutput(f"category 값 오류: {category!r}")
    if isinstance(severity, float) and severity.is_integer():
        severity = int(severity)
    if not isinstance(severity, int) or isinstance(severity, bool):
        raise InvalidOutput(f"severity 값 오류: {severity!r}")
    if not isinstance(reason, str) or not reason.strip():
        raise InvalidOutput("reason 없음")

    fixes: list[str] = []
    if not 0 <= severity <= 5:
        clamped = min(max(severity, 0), 5)
        fixes.append(f"severity {severity}→{clamped} (범위 밖)")
        severity = clamped
    if verdict == "정상":
        if severity != 0:
            fixes.append(f"severity {severity}→0 (정상)")
            severity = 0
        if category != "없음":
            fixes.append(f"category {category}→없음 (정상)")
            category = "없음"
    else:
        if category == "없음":
            raise InvalidOutput("악성인데 category=없음")
        if severity == 0:
            fixes.append("severity 0→1 (악성)")
            severity = 1
    return Judgement(verdict=verdict, category=category, severity=severity, reason=reason.strip()), fixes


def fallback(cause: str) -> Judgement:
    return Judgement(verdict="정상", category="없음", severity=0, reason=f"{FAIL_PREFIX}{cause}")


def is_failure(j: Judgement) -> bool:
    return j.reason.startswith(FAIL_PREFIX)


# ───────────────────────────── OpenAI 호출 ─────────────────────────────
_clients: dict[tuple[str, float], object] = {}


def _make_client(api_key: str, timeout: float):
    """테스트에서는 이 함수를 mock으로 바꿉니다."""
    key = (api_key, timeout)
    if key not in _clients:
        from openai import OpenAI

        # SDK 자체 재시도는 끄고(max_retries=0) 재시도 정책은 이 모듈이 정합니다.
        _clients[key] = OpenAI(api_key=api_key, timeout=timeout, max_retries=0)
    return _clients[key]


class _Fail(Exception):
    """재시도하지 않고 바로 대체 결과로 가는 실패 (타임아웃, API 오류)."""


def _is_schema_unsupported(e: Exception) -> bool:
    msg = str(e).lower()
    return "response_format" in msg or "json_schema" in msg


@dataclass
class JudgeOutcome:
    judgement: Judgement
    situations: list[str]
    model: str
    version: str
    fewshot_count: int
    cached: bool = False
    failed: bool = False
    error: str | None = None
    retries: int = 0
    corrections: list[str] = field(default_factory=list)
    latency_ms: float = 0.0
    input_tokens: int = 0
    cached_input_tokens: int = 0
    output_tokens: int = 0
    response_mode: str = "json_schema"

    @property
    def situation_key(self) -> str:
        return "+".join(self.situations)


def _call_once(client, cfg: Config, messages: list[dict], out: JudgeOutcome):
    """API 1회 호출. json_schema 미지원이면 json_object로 바꿔 즉시 다시 부릅니다 (재시도로 세지 않음)."""
    import openai

    while True:
        mode = "json_object" if cfg.model in _json_object_models else "json_schema"
        fmt = RESPONSE_JSON_OBJECT if mode == "json_object" else RESPONSE_SCHEMA
        started = time.perf_counter()
        try:
            resp = client.chat.completions.create(
                model=cfg.model, messages=messages, temperature=0, response_format=fmt
            )
        except openai.APITimeoutError:
            _record_latency(out, started)
            raise _Fail(f"타임아웃({cfg.timeout:g}s)") from None
        except openai.BadRequestError as e:
            _record_latency(out, started)
            if mode == "json_schema" and _is_schema_unsupported(e):
                log.warning("모델 %s가 json_schema를 지원하지 않아 json_object로 대체", cfg.model)
                with _lock:
                    _json_object_models.add(cfg.model)
                _bump("json_object_fallbacks")
                continue
            raise _Fail(f"API 오류({type(e).__name__})") from None
        except openai.APIError as e:
            _record_latency(out, started)
            raise _Fail(f"API 오류({type(e).__name__})") from None
        _record_latency(out, started)
        out.response_mode = mode
        _record_usage(resp, cfg.model, out)
        return resp


def _record_latency(out: JudgeOutcome, started: float) -> None:
    ms = (time.perf_counter() - started) * 1000
    out.latency_ms += ms
    _bump("api_calls")
    _bump("api_latency_ms_total", ms)


def _record_usage(resp, model: str, out: JudgeOutcome) -> None:
    usage = getattr(resp, "usage", None)
    if usage is None:
        return
    p = int(getattr(usage, "prompt_tokens", 0) or 0)
    c = int(getattr(usage, "completion_tokens", 0) or 0)
    details = getattr(usage, "prompt_tokens_details", None)
    cached = int(getattr(details, "cached_tokens", 0) or 0) if details is not None else 0
    out.input_tokens += p
    out.output_tokens += c
    out.cached_input_tokens += cached
    with _lock:
        _stats["input_tokens"] += p
        _stats["output_tokens"] += c
        _stats["cached_input_tokens"] += cached
        _stats["est_cost_usd"] += estimate_cost(model, p, cached, c)


def _content_of(resp) -> str | None:
    choice = resp.choices[0]
    msg = choice.message
    if getattr(msg, "refusal", None):
        raise InvalidOutput("모델 거부")
    if getattr(choice, "finish_reason", None) == "length":
        raise InvalidOutput("출력 길이 초과")
    return msg.content


def judge_detailed(
    target: Msg,
    context: list[Msg],
    filt: FilterResult | None = None,
    warned: bool = False,
    *,
    model: str | None = None,
    version: str | None = None,
    fewshot: bool | None = None,
) -> JudgeOutcome:
    """judge()와 같지만 상황 블록·캐시·지연·토큰·실패 원인을 함께 반환합니다 (평가 스크립트용)."""
    cfg = load_config(model, version, fewshot)
    _bump("judge_calls")
    blocks = select_situations(context, filt, warned)
    out = JudgeOutcome(judgement=fallback("미판정"), situations=[b[0] for b in blocks],
                       model=cfg.model, version=cfg.version, fewshot_count=0)

    def fail(cause: str) -> JudgeOutcome:
        out.judgement, out.failed, out.error = fallback(cause), True, cause
        with _lock:
            _stats["failures"] += 1
            _stats["failure_reasons"][cause] = _stats["failure_reasons"].get(cause, 0) + 1
        log.warning("판정 실패 [%s] situations=%s target=%r", cause, out.situation_key, target.text[:40])
        return out

    if not cfg.api_key:
        return fail("API 키 없음")

    try:
        system = load_system_prompt(cfg.version)
        situation_text = render_situations(blocks, cfg.version)
    except OSError as e:
        return fail(f"프롬프트 파일 없음({Path(getattr(e, 'filename', '') or '').name or cfg.version})")
    fewshots = fewshots_for_version(cfg.version, load_fewshot()) if cfg.fewshot else []
    out.fewshot_count = len(fewshots)
    user_msg = render_user_message(target, context)

    key = (cfg.model, cfg.version, tuple(ex["assistant"] + ex["user"] for ex in fewshots),
           situation_text, user_msg)
    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
            _stats["cache_hits"] += 1
    if hit is not None:
        out.judgement, out.cached = hit, True
        log.info("judge cache hit situations=%s verdict=%s", out.situation_key, hit.verdict)
        return out

    messages = build_messages(system, fewshots, situation_text, user_msg)
    try:
        client = _make_client(cfg.api_key, cfg.timeout)
        last_cause = ""
        for attempt in range(2):
            if attempt:
                out.retries += 1
                _bump("retries")
                log.warning("응답 형식 오류로 재시도: %s", last_cause)
            resp = _call_once(client, cfg, messages, out)
            content = None
            try:
                content = _content_of(resp)
                judgement, fixes = parse_output(content)
            except InvalidOutput as e:
                last_cause = str(e)
                retry_tail = [{"role": "system", "content": RETRY_NOTICE.format(cause=last_cause)}]
                if content:
                    retry_tail.insert(0, {"role": "assistant", "content": content})
                messages = build_messages(system, fewshots, situation_text, user_msg) + retry_tail
                continue
            if fixes:
                out.corrections = fixes
                _bump("corrections", len(fixes))
                log.warning("응답 보정: %s", "; ".join(fixes))
            out.judgement = judgement
            with _lock:
                _cache[key] = judgement
                if len(_cache) > CACHE_MAX:
                    _cache.popitem(last=False)
            log.info(
                "judge model=%s version=%s fewshot=%d situations=%s verdict=%s category=%s severity=%d "
                "latency=%.0fms retries=%d",
                cfg.model, cfg.version, out.fewshot_count, out.situation_key, judgement.verdict,
                judgement.category, judgement.severity, out.latency_ms, out.retries,
            )
            return out
        return fail(f"응답 형식 오류({last_cause})")
    except _Fail as e:
        return fail(str(e))
    except Exception as e:  # 판정 실패가 채팅 처리 전체를 멈추지 않도록
        log.exception("judge 내부 오류")
        return fail(f"내부 오류({type(e).__name__})")


def judge(target: Msg, context: list[Msg], filt: FilterResult | None = None, warned: bool = False) -> Judgement:
    """HOLD 메시지를 맥락과 함께 판정합니다. 어떤 경우에도 예외를 던지지 않습니다.

    filt: 1차 필터 결과 (matched에서 보류 사유를 꺼냄), warned: 최근 경고를 받은 유저인지
    """
    return judge_detailed(target, context, filt, warned).judgement
