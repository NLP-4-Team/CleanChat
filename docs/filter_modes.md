# 비교 실험 모드

> 담당: A(윤현식) · 12월 4일 비교 실험(사전 단독, 정규화 + 사전)을 위해 1차 필터에 추가한 모드입니다.
> 2차 실험에서 추가한 재현율 우선 모드(`recall`)는 [experiment_v2.md](experiment_v2.md) 3절에 있습니다.

## 인터페이스

filter_msg(norm, recent, mode='full', *, warned=False)

기존 두 인자 및 warned 키워드 호출은 유지된다. norm_dict/full은 호출자가 normalize(text)의 결과를 전달한다.

| 기능 | dict_only | norm_dict | full |
| --- | --- | --- | --- |
| 검사 문자열 | original_message | normalized_message | normalized_message |
| 사전 정확 일치 | 사용 | 사용 | 사용 |
| 허용 표현 예외 | 미사용 | 미사용 | 사용 |
| 자모 유사도 | 미사용 | 미사용 | 사용 |
| 비꼼/경고 보류 | 미사용 | 미사용 | 사용 |
| 판정 | PASS / BLOCK | PASS / BLOCK | PASS / BLOCK / HOLD |
| 필요한 목록 | badwords.txt만 | badwords.txt만 | 기존 4개 파일 |

사전 단독이라는 정의에 맞춰 두 기준선은 허용 목록을 적용하지 않는다. 따라서 시발점은 기준선에서 BLOCK, full에서 PASS된다.
dict_only와 norm_dict의 차이는 검사 문자열뿐이다. 사전 매칭 규칙은 공통으로 한글 부분 일치, 영문 대소문자 무시 및 영문/숫자/밑줄 토큰 경계를 적용한다.
기준선 점수는 BLOCK=1.0 / PASS=0.0이며 matched에는 사전 단어만 담는다. recent와 warned는 기준선에 영향을 주지 않는다.
알 수 없는 모드 이름은 ValueError로 처리한다. 기본 full은 기존 동작과 같다. 필터 자체는 어느 모드에서도 LLM을 호출하지 않는다.

## 예상 결과

| 입력 | dict_only | norm_dict | full |
| --- | --- | --- | --- |
| 씨1발 | PASS | BLOCK | BLOCK |
| 아가뤼 | PASS | PASS | HOLD |
| 와 개잘한다^^ | PASS | PASS | HOLD |
| 시발점 | BLOCK | BLOCK | PASS |
| gg (경고 유저) | PASS | PASS | HOLD |

## 평가 코드와의 연결

`eval/evaluate.py`(B)는 방식마다 아래처럼 필터를 부릅니다.

```python
# dict (사전 단독): 원문으로 만든 NormResult
filt = filter_msg(norm, row.context, mode='dict_only', warned=False)
# norm_dict (정규화 + 사전)
filt = filter_msg(normalize(row.text), row.context, mode='norm_dict', warned=False)
# hybrid (단계형): FILTER_MODE 환경변수에 따라 full 또는 recall
filt = filter_msg(normalize(row.text), row.context, warned=False, **filter_options_from_env())
```

- 평가 CLI의 방식 이름은 `dict`로 두고 필터 인자에만 `dict_only`를 씁니다.
- dict 방식에서는 normalize를 호출하지 않으므로, 처리 시간 비교에 정규화 비용 차이가 드러납니다.

## 검증

python -m pytest tests/test_filter_modes.py -q
python -m pytest -q

모드별 판정, 기본 full 호환, 원문 선택, 경고/맥락 무시, 사전만 있는 환경, 잘못된 모드 오류 및 캐시 격리를 검증한다.
실제 LLM API 및 평가용 test.csv는 사용하지 않는다. 정규화 규칙과 데이터 파일도 변경하지 않는다.

## 개발 기록 (2026-12-03 검증)

구현 당시의 기록입니다. 테스트 수와 데이터 건수는 그때 기준입니다.

- develop 43a5268 기준: 새 모드 테스트 40개 포함 전체 369개 통과.
- 평가 코드 연결 후 전체 389개 통과.
- 당시 개발용 50건으로 평가 CLI 실행: dict 정확도 0.640 / F1 0.308,
  norm_dict 정확도 0.680 / F1 0.429. 두 모드 모두 HOLD 0건, API 호출 0회.
- 이는 개발 데이터의 기준선 결과이며, 최종 결과는 [experiment.md](experiment.md)에 있다.
