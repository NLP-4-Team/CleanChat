"""정규화 (담당: A)

변형된 글자를 원래 형태로 되돌립니다.
- 특수문자·공백 삽입 제거, 반복 문자 축약, 영타→한글, 자모 결합, 비슷한 숫자·기호 치환
- 원문은 그대로 보관하고, 탐지용 문자열을 따로 만듭니다.

TODO(A): 아래 임시 구현을 실제 규칙으로 교체하세요. 함수 이름과 입출력 형식은 바꾸지 않습니다.
"""
from app.schemas import NormResult


def normalize(text: str) -> NormResult:
    # 임시 구현: 공백만 제거해서 그대로 반환
    cleaned = "".join(text.split())
    return NormResult(original_message=text, normalized_message=cleaned, jamo=cleaned)
