"""정규화 기능 검증. 평가용 data/test.csv와 별개의 단위 테스트."""
import pytest

from app.normalize import normalize
from app.schemas import NormResult


@pytest.mark.parametrize("text, expected", [
    # 정상 표현 및 맥락 신호 보존
    ("나 잘했지", "나 잘했지"),
    ("미드 갱 좀 와주세요", "미드 갱 좀 와주세요"),
    ("1ㄷ1", "1ㄷ1"), ("3데스", "3데스"),
    ("10킬 3데스", "10킬 3데스"),
    ("1000골드", "1000골드"), ("gg", "gg"),
    ("GG nice", "GG nice"), ("와 잘한다 ^^", "와 잘한다 ^^"),
    ("시 1분에 출발", "시 1분에 출발"),
    ("안녕! 반가워", "안녕! 반가워"),
    # 삽입 문자
    ("시1발", "시발"), ("시!발", "시발"),
    ("시.발", "시발"), ("시 발", "시발"),
    ("시 1 발", "시발"), ("씨_발", "씨발"),
    ("ㅅ   ㅂ", "ㅅㅂ"), ("시123발", "시발"),
    ("병-신", "병신"), ("ㅅ ㅂ", "ㅅㅂ"), ("ㅂ.ㅅ", "ㅂㅅ"),
    ("시1발 진짜", "시발 진짜"), ("시1발ㅋㅋㅋㅋ", "시발ㅋㅋ"),
    ("시^^발", "시^^발"),
    # 반복 축약
    ("ㅋ", "ㅋ"), ("ㅋㅋ", "ㅋㅋ"), ("ㅋㅋㅋ", "ㅋㅋ"),
    ("ㅋㅋㅋㅋㅋㅋ", "ㅋㅋ"), ("ㅎㅎㅎㅎ", "ㅎㅎ"),
    ("ㅠㅠㅠㅠ", "ㅠㅠ"), ("하하하하", "하하"),
    ("aaa", "aa"), ("!!!", "!!!"),
    # 영타 및 변환 제외
    ("tlqkf", "시발"), ("Tlqkf", "씨발"), ("qudtls", "병신"),
    ("tlqkf!", "시발!"), ("gg tlqkf", "gg 시발"),
    ("tlqkf123", "tlqkf123"),
    ("한글tlqkf", "한글tlqkf"), ("TLQKF", "씨빨"),
    # 경계 입력
    ("", ""), ("   ", "   "), ("\t\n", "\t\n"),
    ("  gg  ", "  gg  "),
    ("시\n발", "시\n발"), ("시발", "시발"),
])
def test_normalize(text, expected):
    result = normalize(text)
    assert isinstance(result, NormResult)
    assert result.original_message == text
    assert result.normalized_message == expected
    again = normalize(result.normalized_message)
    assert again.normalized_message == expected
    assert again.jamo == result.jamo


@pytest.mark.parametrize("text, expected", [
    ("시1발", "ㅅㅣㅂㅏㄹ"), ("한글", "ㅎㅏㄴㄱㅡㄹ"),
    ("가", "ㄱㅏ"), ("값", "ㄱㅏㅄ"), ("ㅅㅂ", "ㅅㅂ"),
    ("gg 1ㄷ1", "gg 1ㄷ1"),
    ("시1발ㅋㅋㅋㅋ", "ㅅㅣㅂㅏㄹㅋㅋ"), ("", ""),
])
def test_jamo(text, expected):
    assert normalize(text).jamo == expected


# 자료의 우회 표현/자모 결합/두벌식 요구사항 회귀 검증
@pytest.mark.parametrize("text, expected", [
    ("시@발", "시발"), ("시#발", "시발"), ("시$발", "시발"),
    ("시%발", "시발"), ("시/발", "시발"), ("시\\발", "시발"),
    ("개 새 끼", "개새끼"), ("개1새2끼", "개새끼"),
    ("느 금 마", "느금마"), ("지@랄", "지랄"),
    ("ㄱ ㅅ ㄲ", "ㄱㅅㄲ"), ("ㅈ!ㄹ", "ㅈㄹ"),
    ("ㅅㅣㅂㅏㄹ", "시발"), ("ㅅ ㅣ ㅂ ㅏ ㄹ", "시발"),
    ("ㅎㅏㄴㄱㅡㄹ", "한글"), ("ㄱㅘ", "과"),
    ("ㅅㅣㅂㅏㄹㅗ", "시바로"), ("ㅈㅗㅈㅓㅇ", "조정"),
    ("ㄱㅗㅏ", "과"), ("ㄱㅏㅂㅅ", "값"), ("ㄱㅏㅄㅣ", "갑시"),
    ("ㅆㅣㅂㅏㄹ", "씨발"), ("시１발", "시발"),
    ("시＠발", "시발"), ("ｔｌｑｋｆ", "시발"),
    ("rotoRl", "개새끼"), ("wl skf", "지 날"),
    ("wlfkf", "지랄"), ("smrmaak", "느금마"),
    ("dkssud", "안녕"), ("gksrmf", "한글"),
    ("rhk", "과"), ("rnj", "궈"), ("rhkfr", "괅"),
    ("rkqtdl", "값이"), ("rkqt", "값"),
    ("dlTwl", "있지"), ("Rk", "까"),
    ("ggwp", "ggwp"), ("wp", "wp"), ("gl hf", "gl hf"),
    ("go", "go"), ("top", "top"), ("mid", "mid"),
    ("nice play", "nice play"), ("afk", "afk"),
    ("시발점", "시발점"), ("새끼손가락", "새끼손가락"),
    ("10킬 3데스", "10킬 3데스"), ("레벨3이다", "레벨3이다"),
    ("1ㄷ1 하자", "1ㄷ1 하자"), ("3 데스", "3 데스"),
    ("와 개잘한다^^", "와 개잘한다^^"),
    ("고맙다 ㅋㅋㅋㅋ", "고맙다 ㅋㅋ"), ("진짜??", "진짜??"),
])
def test_extended_requirements(text, expected):
    result = normalize(text)
    assert result.original_message == text
    assert result.normalized_message == expected
    assert normalize(expected).normalized_message == expected


def test_dictionary_extension(tmp_path, monkeypatch):
    from app import normalize as module
    path = tmp_path / "badwords.txt"
    path.write_text("# 팀 사전에 추가된 항목\n멍청이\n", encoding="utf-8")
    monkeypatch.setattr(module, "_WORDLIST", path)
    assert normalize("멍@청1이").normalized_message == "멍청이"
    # 새 사전 항목을 추가해도 공백 결합까지 자동 허용되지는 않는다.
    assert normalize("멍 @ 청 1 이").normalized_message == "멍 @ 청 1 이"


def test_all_dictionary_korean_entries():
    """팀 사전의 한글·초성 표현 전체에 삽입 문자 처리 적용."""
    from app import normalize as module
    import re
    for word in module._DEFAULT_WORDS:
        if len(word) > 1 and re.fullmatch(r"[가-힣ㄱ-ㅣ]+", word):
            result = normalize("@1".join(word))
            assert result.normalized_message == word, word


def test_all_modern_syllables_decompose():
    """유니코드 현대 한글 전체에서 초/중/종성 분리 결과가 원 음절과 대응."""
    from app import normalize as module
    for code in range(0xAC00, 0xD7A4):
        char = chr(code)
        jamo = module._decompose_to_jamo(char)
        assert module._compose_jamo(jamo) == char


@pytest.mark.parametrize("word", ["fuck", "shit", "bitch", "stfu", "kys", "retard"])
@pytest.mark.parametrize("case", [str.lower, str.upper, str.title])
def test_english_badwords_preserved(word, case):
    text = f"{case(word)}! gg"
    result = normalize(text)
    assert result.original_message == text
    assert result.normalized_message == text
    assert result.jamo == text


def test_new_english_dictionary_entry_is_protected(tmp_path, monkeypatch):
    from app import normalize as module
    path = tmp_path / "badwords.txt"
    # 두벌식으로 완성 음절이 되는 토큰도 팀 사전에 등록되면 보존한다.
    path.write_text("rhk\n", encoding="utf-8")
    monkeypatch.setattr(module, "_WORDLIST", path)
    assert normalize("rhk RHk RHK").normalized_message == "rhk RHk RHK"
    path.write_text("시발\n", encoding="utf-8")
    assert normalize("rhk").normalized_message == "과"


@pytest.mark.parametrize("filename", [
    "badwords.txt", "whitelist.txt", "sarcasm_signals.txt", "sarcasm_signals_weak.txt",
])
def test_team_dictionary_entries_preserved(filename):
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "data" / filename
    if not path.exists():
        pytest.skip("최신 develop에 추가된 목록이 아직 없는 체크아웃")
    entries = [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines()
               if line.strip() and not line.lstrip().startswith("#")]
    if not entries:
        pytest.skip("초기 체크아웃의 빈 목록")
    for word in entries:
        result = normalize(word)
        assert result.original_message == word
        assert result.normalized_message == word, (filename, word, result)
        assert normalize(result.normalized_message).normalized_message == word


@pytest.mark.parametrize("text", [
    "개 새로 산 스킨", "1 시 바로 갈게", "병 신발 샀음", "애 비 와서",
    "개 새끼손가락", "시 발점부터", "애 미리 와서", "한 남자가 왔다",
    "개 새 로 산 스킨", "시 바 로 갈게", "애 비", "애 미", "개 새",
    "개 새끼", "씨 발언은", "씨앗 발", "병 신발", "병\t신발 샀음",
    "개 @ 새로 산 스킨", "병 1 신발 샀음", "시\n발",
])
def test_space_join_preserves_normal_word_boundaries(text):
    result = normalize(text)
    assert result.original_message == text
    assert result.normalized_message == text
    assert normalize(result.normalized_message).normalized_message == text


@pytest.mark.parametrize("text, expected", [
    ("씨 발", "씨발"), ("씨   발", "씨발"), ("씨\t발", "씨발"),
    ("(씨 발)", "(씨발)"), ("야 씨 발 진짜", "야 씨발 진짜"),
    ("ㅅ ㅂ", "ㅅㅂ"), ("개 새 끼", "개새끼"), ("병 신", "병신"),
    ("시 1 발", "시발"), ("씨 @ 발", "씨발"),
    ("시1발", "시발"), ("시@발", "시발"), ("개1새2끼", "개새끼"),
    ("개 @ 새 @ 끼", "개새끼"), ("씨 발! 씨 발!", "씨발! 씨발!"),
])
def test_explicit_space_join_and_symbol_obfuscation(text, expected):
    result = normalize(text)
    assert result.original_message == text
    assert result.normalized_message == expected
    assert normalize(expected).normalized_message == expected
