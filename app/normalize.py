"""채팅 정규화: 원문 보존, 사전 기반 우회 정리, 두벌식 변환, 자모 분리.

정규화는 판정하지 않는다. 숫자/기호 제거는 사전 표현에 적용한다.
공백 결합은 명시적으로 허용한 표현이 한 글자 토큰으로 분리된 경우만 적용한다.
일반 문장과 1ㄷ1, 3데스, ^^ 같은 신호는 보존한다.
영타는 전체 토큰이 완성 음절로 조합되는 경우만 변환한다. 이는 의미 판별이
아닌 구조적 휴리스틱이므로 정상 영문 예외는 _ENGLISH_KEEP에 추가한다.
"""
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from app.schemas import NormResult

_WORDLIST = Path(__file__).resolve().parents[1] / "data" / "badwords.txt"
# 로컬 초기 사전이 비어 있어도 동작하도록 D의 2026-12-01 목록을 기본값으로 둔다.
# 실제 사전에 항목이 있으면 그 파일을 사용한다. 영어 사전 항목은 이 단계에서 보존한다.
_DEFAULT_WORDS = "씨발 시발 씨바 시바 씨팔 시팔 씨빨 씨벌 시벌 쉬발 썅 씹새끼 씹창 씹할 개새끼 개새기 개색기 개색끼 개새 새끼 개년 개놈 개자식 개같은 개같네 개소리 개지랄 개쓰레기 개돼지 병신 븅신 빙신 등신 좆 좆같 좆밥 좆까 조까 지랄 염병 옘병 육갑 미친놈 미친년 미친새끼 또라이 도라이 돌아이 꺼져 닥쳐 닥치라 아가리 주둥이 엿먹어 뒤져 뒈져 디져 뒤질래 죽어라 자살해 호로새끼 후레자식 쌍년 쌍놈 찐따 찌질이 정신병자 정병 애자 ㅅㅂ ㅆㅂ ㅂㅅ ㅄ ㅈㄹ ㄲㅈ ㅅㄲ ㄱㅅㄲ ㅁㅊ ㄷㅊ ㄴㄱㅁ ㅗㅗ 니애미 니애비 니엄마 느금마 느그엄마 니미 애미 애비 에미 엠창 앰창 엠생 패륜아 한남 한남충 김치녀 된장녀 한녀 홍어 짱깨 쪽바리 틀딱 급식충 맘충 개저씨 깜둥이".split()
_INITIALS = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_DEFAULT_WORDS += "fuck shit bitch stfu kys retard".split()
_VOWELS = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_FINALS = ("", "ㄱ", "ㄲ", "ㄳ", "ㄴ", "ㄵ", "ㄶ", "ㄷ", "ㄹ", "ㄺ",
           "ㄻ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅀ", "ㅁ", "ㅂ", "ㅄ", "ㅅ",
           "ㅆ", "ㅇ", "ㅈ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ")
_VOWEL_PAIRS = {"ㅗㅏ": "ㅘ", "ㅗㅐ": "ㅙ", "ㅗㅣ": "ㅚ", "ㅜㅓ": "ㅝ",
                "ㅜㅔ": "ㅞ", "ㅜㅣ": "ㅟ", "ㅡㅣ": "ㅢ"}
_FINAL_PAIRS = {"ㄱㅅ": "ㄳ", "ㄴㅈ": "ㄵ", "ㄴㅎ": "ㄶ", "ㄹㄱ": "ㄺ",
                "ㄹㅁ": "ㄻ", "ㄹㅂ": "ㄼ", "ㄹㅅ": "ㄽ", "ㄹㅌ": "ㄾ",
                "ㄹㅍ": "ㄿ", "ㄹㅎ": "ㅀ", "ㅂㅅ": "ㅄ"}
_KEYS = dict(zip("rsefaqtdwczxvgkoijpuhynbml",
                 "ㄱㄴㄷㄹㅁㅂㅅㅇㅈㅊㅋㅌㅍㅎㅏㅐㅑㅓㅔㅕㅗㅛㅜㅠㅡㅣ"))
_SHIFT = dict(zip("REQTWOP", "ㄲㄸㅃㅆㅉㅒㅖ"))
_ENGLISH_KEEP = frozenset(
    "gg ggwp wp gl hf glhf afk brb lol lmao rofl omg ok okay yes no go "
    "nice good great hello hi bye sorry thanks thank you ty thx pls please "
    "top mid bot jungle sup support adc ad ap cs cc hp mp xp exp ff fps "
    "ping lag gank tank carry baron dragon win lose ace gg ez".split()
)
# 비꼼 신호 (^, ;, ?)와 줄바꿈은 제거하지 않는다.
_GAP = r"[0-9 \t!@#$%&*()_+\-=|\\/:.,~·\[\]{}<>]*"
# 짧고 문맥상 중의적인 애비/애미/개새/시바 등은 공백 결합하지 않는다.
# 목록에 추가할 때 정상 문장 경계 테스트를 반드시 함께 작성한다.
_SPACE_JOIN_WORDS = frozenset({
    "씨발", "시발", "씨팔", "씨빨", "씨벌", "시벌", "쉬발",
    "개새끼", "개새기", "개색기", "개색끼", "씹새끼",
    "병신", "븅신", "빙신", "지랄", "개지랄", "느금마",
})


def _wordlist() -> tuple[str, ...]:
    try:
        text = _WORDLIST.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        text = ""
    entries = [s.strip() for s in text.splitlines()
               if s.strip() and not s.lstrip().startswith("#")]
    words = entries if entries else _DEFAULT_WORDS
    return tuple(sorted(set(words),
                        key=lambda w: (-len(w), w)))


@lru_cache(maxsize=8)
def _patterns(words: tuple[str, ...]):
    words = tuple(w for w in words if re.fullmatch(r"[가-힣ㄱ-ㅣ]+", w))
    variants = [(w, w) for w in words if len(w) > 1]
    variants += [(_decompose_to_jamo(w), w) for w in words if re.search(r"[가-힣]", w)]
    variants.sort(key=lambda item: -len(item[0]))
    return tuple((re.compile(_GAP.join(map(re.escape, spelling))), word,
                  re.compile((_GAP[:-1] + "+").join(map(re.escape, spelling))))
                 for spelling, word in variants)


def _compose_jamo(text: str) -> str:
    """호환 자모를 음절로 조합. 모음 없는 초성/웃음은 그대로 둔다."""
    # 명시적인 겹받침 뒤 모음: ㄱㅏㅄㅣ → 갑시. 단독 ㅄ는 그대로 보존.
    reverse_finals = {value: key for key, value in _FINAL_PAIRS.items()}
    text = re.sub(r"([ㄳㄵㄶㄺㄻㄼㄽㄾㄿㅀㅄ])(?=[ㅏ-ㅣ])",
                  lambda m: reverse_finals[m.group()], text)
    output = []
    i = 0
    while i < len(text):
        if (text[i] not in _INITIALS or i + 1 >= len(text)
                or text[i + 1] not in _VOWELS):
            output.append(text[i])
            i += 1
            continue
        initial, vowel = text[i], text[i + 1]
        i += 2
        if i < len(text) and vowel + text[i] in _VOWEL_PAIRS:
            vowel = _VOWEL_PAIRS[vowel + text[i]]
            i += 1
        final = ""
        if i < len(text) and text[i] in _FINALS[1:]:
            # 다음 모음이 있으면 해당 자음은 다음 음절의 초성이다.
            if not (i + 1 < len(text) and text[i + 1] in _VOWELS):
                final = text[i]
                i += 1
                if i < len(text) and final + text[i] in _FINAL_PAIRS:
                    if not (i + 1 < len(text) and text[i + 1] in _VOWELS):
                        final = _FINAL_PAIRS[final + text[i]]
                        i += 1
        output.append(chr(0xAC00 + _INITIALS.index(initial) * 588
                          + _VOWELS.index(vowel) * 28 + _FINALS.index(final)))
    return "".join(output)


def _convert_keyboard_tokens(text: str, words: tuple[str, ...]) -> str:
    # 영어 사전 단어는 탐지 근거이므로 대소문자에 관계없이 원래 표기를 유지한다.
    protected = _ENGLISH_KEEP | {w.casefold() for w in words
                                 if re.fullmatch(r"[A-Za-z]+", w)}
    def convert(match):
        token = match.group()
        if token.casefold() in protected:
            return token
        # 대문자는 실제 Shift 두벌식 키로 처리한다.
        jamo = "".join(_SHIFT.get(c, _KEYS[c.lower()]) for c in token)
        composed = _compose_jamo(jamo)
        return composed if re.fullmatch(r"[가-힣]+", composed) else token
    return re.sub(r"(?<!\w)[A-Za-z]+(?!\w)", convert, text)


def _clean_obfuscation(text: str, words: tuple[str, ...]) -> str:
    for pattern, replacement, separated in _patterns(words):
        def replace(match):
            raw = match.group()
            if not re.search(r"\s", raw):
                return replacement
            permitted = (replacement in _SPACE_JOIN_WORDS
                         or re.fullmatch(r"[ㄱ-ㅎ]{2,}", replacement))
            start, end = match.span()
            # 긴 정상 단어의 일부를 떼어 합치거나, 이미 붙은 글자 묶음과 합치지 않음.
            left_attached = start > 0 and re.match(r"\w", text[start - 1])
            right_attached = end < len(text) and re.match(r"\w", text[end])
            if permitted and not left_attached and not right_attached and separated.fullmatch(raw):
                return replacement
            return raw
        text = pattern.sub(replace, text)
    return text


def _collapse_repeats(text: str) -> str:
    # 숫자·문장부호·공백의 반복은 수치와 맥락 보존을 위해 축약하지 않는다.
    return re.sub(r"([가-힣ㄱ-ㅣA-Za-z])\1{2,}", r"\1\1", text)


def _decompose_to_jamo(text: str) -> str:
    parts = []
    for char in text:
        offset = ord(char) - 0xAC00
        if 0 <= offset < 11172:
            initial, rest = divmod(offset, 588)
            vowel, final = divmod(rest, 28)
            parts.extend((_INITIALS[initial], _VOWELS[vowel], _FINALS[final]))
        else:
            parts.append(char)
    return "".join(parts)


def normalize(text: str) -> NormResult:
    """원본을 보존하고, 탐지용 문자열과 그 호환 자모 분리본을 반환."""
    words = _wordlist()
    normalized = unicodedata.normalize("NFC", text)
    # 전체 문자열 NFKC는 ㅋㅋ, ㅅㅂ 등의 호환 자모를 바꾸므로 사용하지 않는다.
    normalized = "".join(chr(ord(c) - 0xFEE0) if "！" <= c <= "～" else c
                         for c in normalized)
    # 연속 자모는 먼저 조합해 사전의 짧은 자모 접두사가 잘라 먹지 않게 한다.
    normalized = _compose_jamo(normalized)
    normalized = _clean_obfuscation(normalized, words)
    normalized = _compose_jamo(normalized)
    normalized = _convert_keyboard_tokens(normalized, words)
    normalized = _collapse_repeats(normalized)
    return NormResult(original_message=text, normalized_message=normalized,
                      jamo=_decompose_to_jamo(normalized))
