"""A: 사전/자모 유사도 필터. 상세 판정 규칙은 docs/filter_design.md 참조."""
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import os
import re

from app.normalize import _decompose_to_jamo
from app.schemas import FilterResult, Msg, NormResult

_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
_FILES = ("badwords.txt", "whitelist.txt", "sarcasm_signals.txt",
          "sarcasm_signals_weak.txt")


@dataclass(frozen=True)
class WordLists:
    badwords: tuple[str, ...]
    whitelist: tuple[str, ...]
    strong: tuple[str, ...]
    weak: tuple[str, ...]


@lru_cache(maxsize=8)
def _load_cached(directory: str, stamps: tuple, filenames: tuple[str, ...] = _FILES) -> WordLists:
    # stamps는 수정된 데이터 파일을 다음 호출부터 다시 읽게 하는 캐시 키이다.
    lists = []
    for name in filenames:
        text = (Path(directory) / name).read_text(encoding="utf-8-sig")
        words = {line.strip() for line in text.splitlines()
                 if line.strip() and not line.lstrip().startswith("#")}
        lists.append(tuple(sorted(words, key=lambda w: (-len(w), w))))
    if not lists[0]:
        raise ValueError("욕설 사전이 비어 있습니다: data/badwords.txt")
    return WordLists(*(lists + [()] * (4 - len(lists))))


def _wordlists(mode: str = "full") -> WordLists:
    # 필수 목록 누락을 조용히 무시해서 전체 PASS로 처리하지 않는다.
    filenames = _FILES if mode == "full" else _FILES[:1]
    stamps = tuple((p.stat().st_mtime_ns, p.stat().st_size)
                   for p in (_DATA_DIR / name for name in filenames))
    return _load_cached(str(_DATA_DIR), stamps, filenames)


@lru_cache(maxsize=1024)
def _pattern(word: str):
    escaped = r"[ \t]+".join(re.escape(part) for part in word.split())
    if re.fullmatch(r"[A-Za-z0-9 ]+", word):
        # 영어 단어 일부를 욕설로 보지 않는다. 한국어 조사 뒤붙임은 허용한다.
        escaped = r"(?<![A-Za-z0-9_])" + escaped + r"(?![A-Za-z0-9_])"
    return re.compile(escaped, re.IGNORECASE)


def _allowed_spans(text: str, words: tuple[str, ...]) -> list[tuple[int, int]]:
    return sorted({m.span() for word in words for m in _pattern(word).finditer(text)})


def _covered(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    # 한 허용 표현 안에 완전히 들어간 욕설 후보만 해제한다.
    return any(left <= start and end <= right for left, right in spans)


def _exact_matches(text: str, words: tuple[str, ...],
                   allowed: list[tuple[int, int]]) -> list[str]:
    hits = []
    occupied = []
    for word in words:  # 긴 사전 단어 우선, 중복 부분 문자열 사유는 억제
        for match in _pattern(word).finditer(text):
            start, end = match.span()
            if _covered(start, end, allowed) or _covered(start, end, occupied):
                continue
            hits.append(word)
            occupied.append((start, end))
    return list(dict.fromkeys(hits))


def _distance(left: str, right: str, limit: int) -> int:
    """삽입/삭제/치환 비용 1의 Levenshtein 거리. limit 초과는 조기 종료."""
    if abs(len(left) - len(right)) > limit:
        return limit + 1
    previous = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (a != b)))
        if min(current) > limit:
            return limit + 1
        previous = current
    return previous[-1]


@lru_cache(maxsize=8)
def _fuzzy_words(words: tuple[str, ...]):
    # 짧은 초성/영어/1음절의 편집거리 비교는 정상 표현 오탐이 매우 쉬워 제외.
    candidates = []
    for word in words:
        if not re.fullmatch(r"[가-힣]{2,}", word):
            continue
        jamo = _decompose_to_jamo(word)
        if len(jamo) >= 5:
            candidates.append((word, jamo))
    return tuple(candidates)


def _squash_vowel_extensions(text: str) -> str:
    """유사도 비교에서만 '지이랄' → '지랄'. 원문/정규화 결과는 바꾸지 않는다."""
    chars = []
    for char in text:
        code = ord(char) - 0xAC00
        if chars and code // 588 == 11 and code % 28 == 0:
            previous = ord(chars[-1]) - 0xAC00
            if previous % 28 == 0 and (previous % 588) // 28 == (code % 588) // 28:
                continue
        chars.append(char)
    return "".join(chars)


def _similar_matches(text: str, words: tuple[str, ...],
                     allowed: list[tuple[int, int]]) -> tuple[list[str], float]:
    masked = list(text)
    for start, end in allowed:
        masked[start:end] = " " * (end - start)
    tokens = [_squash_vowel_extensions(token)
              for token in re.findall(r"[가-힣]+", "".join(masked))]
    matches = []
    best = 0.0
    for word, target in _fuzzy_words(words):
        found = False
        for token in tokens:
            # 조사/어미가 붙은 표현도 비교하되, 단어보다 짧은 조각은 비교하지 않는다.
            for size in (len(word), len(word) + 1):
                for offset in range(len(token) - size + 1):
                    candidate = token[offset:offset + size]
                    # 정상 단어의 첫 음절까지 달라지는 느슨한 매칭은 제외한다.
                    if candidate[0] != word[0]:
                        continue
                    jamo = _decompose_to_jamo(candidate)
                    limit = 1 if len(target) < 9 else 2
                    distance = _distance(jamo, target, limit)
                    similarity = 1 - distance / max(len(jamo), len(target))
                    if distance <= limit and similarity >= 0.80:
                        matches.append("유사:" + word)
                        best = max(best, similarity)
                        found = True
                        break
                if found:
                    break
            if found:
                break
    return list(dict.fromkeys(matches)), best


def _signals(texts: tuple[str, ...], words: tuple[str, ...]) -> list[str]:
    return [word for word in words
            if any(_pattern(word).search(text) for text in texts)]


# ───────────── recall 모드 (재현율 우선, #37) ─────────────
# full이 PASS로 낸 메시지 중 "확실히 안전하다고 볼 수 없는" 것을 HOLD로 돌린다.
# 규칙은 단계(level)별로 누적해서 켠다. level 0은 full과 같다.
#   L1 집단지칭·우회흔적  L2 상대지칭  L3 실력비하  L4 갈등맥락(앞 대화 갈등 신호 + 평가 표현)
#   L5 갈등신호(앞 대화 갈등 신호만)
# 사유는 "검토:<규칙>"으로 기록한다. judge는 이 접두어를 무시하므로 LLM 입력은 LLM 단독과 같다.
REVIEW_PREFIX = "검토:"
RECALL_MAX_LEVEL = 5
_RECALL_FILE = "recall_signals.txt"
_RECALL_SECTIONS = ("group", "tier", "conflict", "eval")
_PARTICLES = r"(?:가|는|도|만|랑|한테|를|의|들|이|은|아|께서|네|희)?"
# 상대 지칭: 2인칭·지시 대명사(+조사)가 한 토큰을 이루는 경우, '포지션+님' 같은 '<말>님'.
_ADDRESS = re.compile(
    r"(?<![가-힣A-Za-z])(?:너|니|님|네가|너네|니네|너희|느그|쟤|쟤네|얘|걔|당신)" + _PARTICLES
    + r"(?![가-힣])|[가-힣]님(?:이|은|도|아|들|께서)?(?![가-힣])")
_GROUP_SUFFIX = re.compile(r"[가-힣]충(?:이|은|들|아)?(?![가-힣])")  # 'X충' 집단 비하
_TIER_SUFFIX = re.compile(r"[가-힣]딱이")  # '골딱이'처럼 티어 + 딱이
_STRAY_JAMO = re.compile(r"[가-힣][ㄱ-ㅎ][가-힣]")  # 음절 사이에 끼워 넣은 낱자음
_KDA = re.compile(r"\d+/\d+")  # 앞 대화의 '0/7' 같은 전적
_SQUASH = re.compile(r"[\s.,_\-*~!?'\"·/|]+")


@lru_cache(maxsize=4)
def _load_recall(path: str, stamp: tuple) -> dict[str, tuple[str, ...]]:
    sections: dict[str, list[str]] = {}
    current = None
    for raw in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = sections.setdefault(line[1:-1].strip(), [])
            continue
        if current is None:
            raise ValueError(f"recall 신호 목록 형식 오류(섹션 밖 항목): {line!r}")
        current.append(line)
    missing = [name for name in _RECALL_SECTIONS if not sections.get(name)]
    if missing:
        raise ValueError(f"recall 신호 목록에 빈 섹션: {', '.join(missing)} ({path})")
    return {name: tuple(dict.fromkeys(sections[name])) for name in _RECALL_SECTIONS}


def _recall_lists() -> dict[str, tuple[str, ...]]:
    path = _DATA_DIR / _RECALL_FILE
    stat = path.stat()
    return _load_recall(str(path), (stat.st_mtime_ns, stat.st_size))


def _has_signal(text: str, word: str) -> bool:
    if word.startswith("="):  # 독립 토큰만
        return re.search(r"(?<!\S)" + re.escape(word[1:]) + r"(?!\S)", text) is not None
    return word in text


def _recall_reasons(norm: NormResult, recent: list[Msg], lists: WordLists,
                    level: int) -> list[str]:
    signals = _recall_lists()
    text = norm.normalized_message
    texts = (norm.original_message, text)
    squashed = _SQUASH.sub("", text)
    reasons = []
    if level >= 1:
        if (any(_has_signal(t, w) for t in (text, squashed) for w in signals["group"])
                or _GROUP_SUFFIX.search(text)):
            reasons.append("집단지칭")
        squashed_allowed = _allowed_spans(squashed, lists.whitelist)
        if (_STRAY_JAMO.search(text)
                or _exact_matches(squashed, lists.badwords, squashed_allowed)
                or any(w.replace(" ", "") in squashed for w in lists.strong)):
            reasons.append("우회흔적")
    if level >= 2 and _ADDRESS.search(text):
        reasons.append("상대지칭")
    if level >= 3 and (any(_has_signal(text, w) for w in signals["tier"])
                       or _TIER_SUFFIX.search(text)):
        reasons.append("실력비하")
    if level >= 4:
        conflict = any(_has_signal(m.text, w) or _KDA.search(m.text)
                       for m in recent for w in signals["conflict"])
        evaluative = any(_has_signal(t, w) for t in texts for w in signals["eval"])
        if conflict and evaluative:
            reasons.append("갈등맥락")
        elif conflict and level >= 5:
            reasons.append("갈등신호")
    return [REVIEW_PREFIX + r for r in reasons]


def filter_options_from_env() -> dict:
    """hybrid·pipeline용 필터 옵션. FILTER_MODE=full(기본)|recall, FILTER_RECALL_LEVEL=0~5.

    full이면 빈 dict를 돌려 기존 호출(filter_msg(norm, recent, warned=...))과 똑같이 부른다.
    """
    mode = (os.getenv("FILTER_MODE") or "full").strip().lower()
    if mode == "full":
        return {}
    if mode != "recall":
        raise ValueError(f"지원하지 않는 FILTER_MODE: {mode!r} (full 또는 recall)")
    raw = (os.getenv("FILTER_RECALL_LEVEL") or str(RECALL_MAX_LEVEL)).strip()
    if not raw.isdigit() or not 0 <= int(raw) <= RECALL_MAX_LEVEL:
        raise ValueError(f"FILTER_RECALL_LEVEL은 0~{RECALL_MAX_LEVEL} 정수여야 합니다: {raw!r}")
    return {"mode": "recall", "level": int(raw)}


def describe_filter_options(options: dict) -> str:
    return f"recall L{options['level']}" if options.get("mode") == "recall" else "full"


def filter_msg(norm: NormResult, recent: list[Msg], mode: str = "full", *,
               warned: bool = False, level: int | None = None) -> FilterResult:
    """BLOCK(허용 예외 없는 정확 일치) > HOLD(보류 사유) > PASS.

    mode: dict_only는 원문+사전, norm_dict는 정규화 문자열+사전,
    full은 기존 전체 필터. 사전 모드에는 허용 목록/유사도/보류 처리가 없다.
    recall은 full과 같이 판정한 뒤, PASS 중 검토 신호가 있는 것을 HOLD로 돌린다 (level 0~5).
    norm_dict/full/recall에서는 호출자가 normalize() 결과를 전달해야 한다.
    warned는 pipeline이 현재 발언자의 제재 상태로 계산한다 (full·recall에서만 사용).
    recent는 full에서는 쓰지 않고, recall L4 이상에서 앞 대화의 갈등 신호를 찾는 데만 쓴다.
    score는 규칙 점수(확률 아님). 유사 표현만으로는 자동 차단하지 않는다.
    """
    if mode not in ("dict_only", "norm_dict", "full", "recall"):
        raise ValueError(f"지원하지 않는 필터 모드: {mode!r}")
    if mode == "recall":
        level = RECALL_MAX_LEVEL if level is None else level
        if isinstance(level, bool) or not isinstance(level, int) or not 0 <= level <= RECALL_MAX_LEVEL:
            raise ValueError(f"recall 모드 level은 0~{RECALL_MAX_LEVEL} 정수여야 합니다: {level!r}")
        result = filter_msg(norm, recent, "full", warned=warned)
        if result.decision != "PASS" or level == 0:
            return result
        reasons = _recall_reasons(norm, recent, _wordlists("full"), level)
        if reasons:
            return FilterResult(decision="HOLD", score=0.5, matched=reasons)
        return result
    if level is not None:
        raise ValueError("level은 recall 모드에서만 쓸 수 있습니다.")
    lists = _wordlists(mode)
    text = norm.original_message if mode == "dict_only" else norm.normalized_message
    if mode != "full":
        exact = _exact_matches(text, lists.badwords, [])
        return FilterResult(decision="BLOCK" if exact else "PASS",
                            score=1.0 if exact else 0.0, matched=exact)
    allowed = _allowed_spans(text, lists.whitelist)
    exact = _exact_matches(text, lists.badwords, allowed)
    if exact:
        return FilterResult(decision="BLOCK", score=1.0, matched=exact)

    similar, similarity = _similar_matches(text, lists.badwords, allowed)
    # 허용 표현 마스킹 전의 문장에서 검사: '개잘한다^^'도 보류되어야 한다.
    texts = (norm.original_message, text)
    strong = _signals(texts, lists.strong)
    reasons = ["비꼼:" + word for word in strong] + similar
    if warned:
        reasons.append("경고유저")
    if reasons:
        # 약한 신호만 여러 개 있어도 HOLD를 만들지 않는다.
        reasons.extend("비꼼:" + word for word in _signals(texts, lists.weak))
        score = max(0.65 if strong else 0.60, min(similarity, 0.95))
        return FilterResult(decision="HOLD", score=score,
                            matched=list(dict.fromkeys(reasons)))
    return FilterResult(decision="PASS", score=0.0, matched=[])
