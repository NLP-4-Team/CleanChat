"""scripts/try_judge.py의 few-shot 유출 검사 테스트 (API 호출 없음)

문장은 형식 검증용 자리표시 값입니다 (실제 dev·few-shot 문장을 쓰지 않음).
"""
from scripts.try_judge import find_fewshot_leaks, line_content


def _fs(fid, target, context=()):
    return {"id": fid, "target": target, "context": list(context)}


def _row(rid, text, context=""):
    return {"id": rid, "text": text, "context": context}


def test_line_content_strips_team_and_speaker():
    assert line_content("[아군] 미드: 예시 문장 가") == "예시 문장 가"
    assert line_content("형식 없는 줄") == "형식 없는 줄"


def test_target_overlap_with_dev_text_is_reported():
    leaks = find_fewshot_leaks([_fs("fs01", "[아군] 탑: 예시 문장 가")], [_row("X001", "예시 문장 가")])
    assert leaks == ['fs01 판정 대상 "예시 문장 가" = X001 판정 대상']


def test_fewshot_context_overlap_with_dev_text_is_reported():
    fs = [_fs("fs02", "[아군] 탑: 예시 문장 나", ["[아군] 원딜: 예시 문장 다"])]
    leaks = find_fewshot_leaks(fs, [_row("X002", "예시 문장 다")])
    assert leaks == ['fs02 맥락 "예시 문장 다" = X002 판정 대상']


def test_fewshot_context_overlap_with_dev_context_is_reported():
    fs = [_fs("fs03", "[아군] 탑: 예시 문장 라", ["[아군] 미드: 예시 문장 마"])]
    rows = [_row("X003", "다른 문장", "[아군] 탑: 예시 문장 마 | [아군] 탑: 또 다른 줄")]
    assert find_fewshot_leaks(fs, rows) == ['fs03 맥락 "예시 문장 마" = X003 맥락']


def test_json_array_context_in_dev_is_parsed():
    fs = [_fs("fs04", "[아군] 탑: 예시 문장 바", ["[아군] 미드: 예시 문장 사"])]
    rows = [_row("X004", "다른 문장", '["[적군] 정글: 예시 문장 사"]')]
    assert find_fewshot_leaks(fs, rows) == ['fs04 맥락 "예시 문장 사" = X004 맥락']


def test_no_overlap_and_partial_match_are_not_reported():
    fs = [_fs("fs05", "[아군] 탑: 예시 문장 아", ["[아군] 미드: 예시 문장 자"])]
    rows = [_row("X005", "예시 문장 아 ㅋㅋ", "[아군] 탑: 예시 문장 자도"), _row("X006", "")]
    assert find_fewshot_leaks(fs, rows) == []
