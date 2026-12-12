<div align="center">

# CleanChat

<img width="720" alt="CleanChat 배너. 채팅 시뮬레이터의 판정 상세 화면과 팀원 이름" src="https://raw.githubusercontent.com/NLP-4-Team/.github/main/profile/banner.png" />

### 바꿔 쓴 욕설부터 비꼬는 말까지

**게임 채팅 악성 발언을 맥락과 함께 판정하고 제재합니다**

[**프로젝트 소개**](https://github.com/NLP-4-Team) | [**사용 방법**](#6-사용-방법) | [**위키**](https://github.com/NLP-4-Team/CleanChat/wiki)

[![CI](https://github.com/NLP-4-Team/CleanChat/actions/workflows/ci.yml/badge.svg?branch=develop)](https://github.com/NLP-4-Team/CleanChat/actions/workflows/ci.yml)
![Python 3.11](https://img.shields.io/badge/python-3.11-3776AB)

</div>

---

## 목차

1. [프로젝트 개요](#1-프로젝트-개요)
2. [시연](#2-시연)
3. [데이터](#3-데이터)
4. [방법](#4-방법)
5. [실험](#5-실험)
6. [사용 방법](#6-사용-방법)
7. [한계](#7-한계)
8. [저장소 구조](#8-저장소-구조)
9. [팀과 협업](#9-팀과-협업)

---

## 1. 프로젝트 개요

**문제 정의**

- 욕은 사전을 피해 갑니다(`닥1쳐`).
- 조롱에는 욕이 없습니다(`와 진짜 잘한다^^`).
- 그래서 단어 사전만으로는 판정하기 어렵습니다.

**개발 목표**

- 사전으로 판단할 수 있는 메시지는 바로 처리합니다.
- 더 살펴봐야 하는 메시지만 앞 대화와 함께 LLM으로 판정합니다.
- 악성이면 벌점을 쌓아 단계별로 제재합니다.

### 처리 흐름

```text
채팅 입력 → 채팅금지 확인 → 정규화 → 1차 필터 ─┬─ PASS  → 그대로 표시
                                              ├─ BLOCK → 가리고 제재
                                              └─ HOLD  → LLM 맥락 판정 → 악성이면 가리고 제재
```

---

## 2. 시연

<img width="720" alt="필터가 차단한 메시지의 판정 상세" src="https://github.com/user-attachments/assets/8955aec5-c07f-498c-b228-ab839298bb25" />

> 차단된 메시지를 누르면 판정 결과와 이유가 나옵니다.

<img width="720" alt="관리자 대시보드" src="https://github.com/user-attachments/assets/2ea9cffa-3f7b-4c00-808f-0af4e9f0acf7" />

> 관리자 대시보드에서 채팅 통계와 유저별 제재 상태를 봅니다.

---

## 3. 데이터

| 자료 | 수 | 용도 |
| --- | ---: | --- |
| 욕설 사전 | 113 | 정확히 맞으면 차단, 비슷하면 LLM 판정으로 |
| 허용 표현 | 59 | `개잘함`처럼 욕처럼 보이는 정상 은어를 차단에서 제외 |
| 비꼼 신호 | 강한 51, 약한 19 | 강한 신호가 있으면 LLM 판정으로, 약한 신호만으로는 넘기지 않음 |
| few-shot 예시 | 12 | LLM 프롬프트 예시 (기본 설정에서 사용. 최종 버전 v5a는 측정에 쓴 fs01~fs08 8개만 넣음) |
| 개발용 데이터 | 120 (dev.csv 50건 + testset_B 70건, 프롬프트 튜닝에 사용) | 사전과 프롬프트 조정 |
| 평가용 데이터 | 210 (A·C·D 팀원이 70건씩 직접 작성, 튜닝에 미사용) | 최종 비교 실험에만 사용 |
| 2차 평가용 데이터 (`test2.csv`) | 120 (필터 개선 전에 동결, 튜닝에 미사용) | 필터 개선 후 2차 실험에만 사용 |

> **출처**: 욕설 사전은 [doublems/korean-bad-words](https://github.com/doublems/korean-bad-words), [yoonheyjung/badwords-ko](https://github.com/yoonheyjung/badwords-ko)(MIT)를 참고해 팀이 정리했습니다.

> **라벨**: 메시지마다 악성 여부, 유형, 심각도(0~5)를 붙입니다. 유형별 기준은 [`docs/label_guide.md`](docs/label_guide.md)에 있습니다.

> **평가용 데이터**: 팀원이 직접 작성하고 AI로 만들지 않습니다. 최종 실험 전까지 조정에 쓰지 않습니다.

---

## 4. 방법

### 정규화

> 끼워 넣은 숫자와 기호를 지우고, 영문 자판으로 친 글자를 한글로 바꿔 사전과 비교합니다. 바꾼 문자열은 판정에만 씁니다.

| 입력 | 정규화 결과 | 바꾼 방법 |
| --- | --- | --- |
| `닥1쳐` | `닥쳐` | 끼워 넣은 숫자 제거 |
| `qkqh` | `바보` | 영문 자판 입력을 한글로 변환 |
| `ㅋㅋㅋㅋㅋㅋ` | `ㅋㅋ` | 반복 문자 축약 |
| `1ㄷ1` | `1ㄷ1` | 숫자가 섞인 게임 용어는 그대로 |

### 1차 필터

> 메시지마다 통과(PASS), 차단(BLOCK), 보류(HOLD) 중 하나를 정합니다. 자세한 기준은 [`docs/filter_design.md`](docs/filter_design.md)에 있습니다.

- **BLOCK**: 사전에 있는 욕과 정확히 맞는 경우
- **허용 표현**: `개잘함`, `킬각` 같은 게임 은어는 그 표현만으로 차단하지 않음
- **HOLD**: 바로 차단하지 않은 메시지 중 사전과 비슷한 표현, 강한 비꼼 신호(`^^`, `잘한다`), 경고 상태 중 하나에 해당하는 경우
- **PASS**: 나머지

### LLM 맥락 판정

> 보류한 메시지만 앞 대화 최대 8줄과 함께 판정합니다. 자세한 설계는 [`docs/prompt_design.md`](docs/prompt_design.md)에 있습니다.

출력 예시:

```json
{"reason": "직전 대화에서 같은 유저를 반복해서 비꼼", "verdict": "악성", "category": "조롱", "severity": 2}
```

- **모델**: 기본값 `gpt-4o`, temperature 0 (dev에서 gpt-4o-mini와 비교해 확정)
- **형식이 틀릴 때**: 고칠 수 있으면 보정하고, 그래도 틀리면 한 번 다시 묻습니다.
- **판정에 실패하면**: API 호출이 3초 안에 끝나지 않거나(기본값), API 오류가 나거나, 다시 물어도 형식이 틀리면 정상으로 처리합니다. 장애 때문에 잘못 제재하지 않기 위해서입니다.

### 제재

> 악성 메시지마다 심각도만큼 벌점이 쌓입니다. 1차 필터가 차단한 메시지는 심각도 3입니다.

예를 들어 사전에 있는 욕을 두 번 보내면 6점이 되어 60초 동안 채팅할 수 없습니다.

| 누적 벌점 | 상태 | 달라지는 것 |
| --- | --- | --- |
| 0~2점 | 정상 | 없음 |
| 3~5점 | 경고 | 사전으로 바로 차단되지 않은 메시지는 LLM이 한 번 더 확인 |
| 6~9점 | 채팅금지 | 60초 동안 채팅을 막고, 풀리면 경고로 돌아감 |
| 10점 이상 | 신고 | 대시보드에 신고 대상으로 표시, 60초 채팅금지도 함께 적용 |

- 벌점은 시간이 지나도 줄지 않고 전체 초기화로만 지웁니다.
- 신고는 대시보드의 표시이며 외부로 접수하지는 않습니다.

---

## 5. 실험

> 평가용 `data/test.csv` 210건(A·C·D 팀원이 70건씩 직접 작성, 튜닝에 미사용)으로 다섯 방법을 1회 비교한 결과입니다. LLM은 gpt-4o · 프롬프트 v5a · few-shot 8개, 타임아웃 10초(dev 튜닝과 같은 조건)이고, 비용은 210건 전체 기준입니다. 실험 조건, 유형별 감지율, dev 비교, 3초 조건 분석, 오판 사례는 [`docs/experiment.md`](docs/experiment.md)에 있습니다.

| 방법 | 악성 F1 | 정상 오탐률 | LLM 판정 비율 | 평균 처리 시간 | 비용 |
| --- | :---: | :---: | :---: | :---: | :---: |
| 사전 단독 | 0.385 | 4.7% | 0% | 0.43 ms | $0 |
| 정규화 + 사전 | 0.486 | 4.7% | 0% | 1.59 ms | $0 |
| TF-IDF (선택) | 0.659 | 17.0% | 0% | 25.48 ms | $0 |
| LLM 단독 | 0.893 | 4.7% | 100% | 990.75 ms | $0.700 |
| 단계형 (CleanChat) | 0.579 | 3.8% | 7.1% | 69.00 ms | $0.057 |

> **LLM 판정 비율**: LLM 판정까지 간 메시지의 비율입니다. 캐시를 쓰거나 판정에 실패한 경우도 들어가 실제 API 호출 비율과는 다릅니다.

### 2차 실험 (필터 개선 후, test2 120건)

> 1차에서 하이브리드가 놓친 악성 대부분이 1차 필터의 PASS에서 나와, 필터를 "확실히 안전할 때만 PASS"하는 재현율 우선 모드(`FILTER_MODE=recall`, 단계 L4)로 바꿨습니다. 단계는 dev 120건에서 미리 정한 기준(악성 F1 ≥ 0.80, LLM 호출 ≤ 40%, 오탐률 ≤ 10%)으로 골랐고, 필터 수정 전에 동결한 `data/test2.csv` 120건으로 각 1회 측정했습니다. LLM 설정(gpt-4o · v5a · few-shot 8개 · 타임아웃 10초)은 1차와 같습니다. 괄호는 부트스트랩 95% 신뢰구간입니다. 설계·dev 단계별 결과·검정·한계는 [`docs/experiment_v2.md`](docs/experiment_v2.md)에 있습니다.

| 방법 | 악성 F1 (95% CI) | 정상 오탐률 | LLM 판정 비율 | 평균 처리 시간 | 비용 (120건) |
| --- | :---: | :---: | :---: | :---: | :---: |
| 사전 단독 | 0.250 (0.118~0.384) | 5.0% | 0% | 0.15 ms | $0 |
| 정규화 + 사전 | 0.364 (0.216~0.500) | 5.0% | 0% | 0.82 ms | $0 |
| TF-IDF (선택) | 0.724 (0.615~0.806) | 11.7% | 0% | 17.20 ms | $0 |
| LLM 단독 | 0.911 (0.848~0.960) | 1.7% | 100% | 1,036 ms | $0.390 |
| 단계형 (CleanChat, recall L4) | 0.733 (0.628~0.828) | 6.7% | 29.2% | 296 ms | $0.121 |

> 같은 test2에서 개선 전 필터(full)로 계산한 단계형의 F1은 0.584(LLM 판정 비율 15.8%)입니다. 단계형의 처리 시간과 비용은 캐시를 쓰지 않았을 때 기준으로 환산한 값입니다. 단계형의 F1은 LLM 단독의 80%, 비용은 31% 수준이며, dev에서 정한 목표(F1 0.80)에는 test2에서 미치지 못했습니다.

---

## 6. 사용 방법

### 설치

Python 3.11을 설치한 뒤 저장소 루트에서 실행합니다.

```bash
# 저장소 받기
git clone https://github.com/NLP-4-Team/CleanChat.git
cd CleanChat

# 가상환경 만들기
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1

# 라이브러리 설치
pip install -r requirements.txt

# 환경 변수 파일 만들기 (OPENAI_API_KEY 입력)
cp .env.example .env               # Windows: copy .env.example .env
```

> API 키가 없어도 서버와 테스트는 동작합니다. 이때 LLM 판정으로 넘어간 메시지는 정상으로 처리되고, 판정 상세에 "판정 실패: API 키 없음"이 보입니다.

### 실행

```bash
# 채팅 시뮬레이터 http://localhost:8000, 관리자 대시보드 http://localhost:8000/admin
uvicorn app.main:app --reload

# 별도 터미널에서 테스트 실행 (API 키 불필요)
pytest

# LLM 단독 채점 (API 키 필요, 호출 비용 발생)
python -m scripts.try_judge --data data/dev.csv --version v5a --model gpt-4o --fewshot on
```

### API

| 경로 | 설명 |
| --- | --- |
| `GET /` | 채팅 시뮬레이터 |
| `GET /admin` | 관리자 대시보드 |
| `POST /api/chat` | 메시지 판정과 제재 |
| `GET /api/users` | 채팅한 유저의 팀과 제재 상태 |
| `GET /api/chat-stats` | 채팅 통계 |
| `POST /api/reset` | LLM 캐시를 뺀 전체 초기화 |
| `GET /health` | 서버 상태 확인 |

---

## 7. 한계

- 사전에 있는 단어는 자기 자신에게 한 욕이나 농담도 차단합니다.
- 경고 상태인 유저의 메시지는 바로 차단되지 않으면 모두 LLM 판정으로 갑니다. 경고받은 유저가 많을수록 LLM 호출과 응답 대기가 늘어납니다.
- LLM 판정에 실패하면 정상으로 처리하므로, 해당 메시지의 악성 발언을 놓칠 수 있습니다.
- 지금은 사람의 확인 없이 메시지를 가리고 채팅을 막습니다. 실제 서비스에는 모더레이터가 판정을 확인하는 절차가 필요합니다.
- 서버를 다시 시작하면 벌점과 통계가 모두 초기화됩니다. 서버 메모리에만 보관하기 때문입니다.

---

## 8. 저장소 구조

```text
CleanChat
├── app/
│   ├── normalize.py    정규화
│   ├── filter.py       1차 필터
│   ├── judge.py        LLM 맥락 판정
│   ├── sanction.py     제재
│   ├── pipeline.py     단계 연결
│   └── main.py         API 서버
├── static/             채팅 시뮬레이터와 관리자 대시보드
├── data/               사전과 평가 데이터
├── docs/               라벨 기준과 설계 문서
├── eval/               비교 실험 평가
├── scripts/            LLM 단독 채점
└── tests/              pytest 테스트
```

---

## 9. 팀과 협업

| 사진 | 이름 | 맡은 일 |
| :-: | --- | --- |
| <img src="https://github.com/2021301057.png" width="60" alt="윤현식 GitHub 프로필"> | [윤현식](https://github.com/2021301057) | 정규화, 1차 필터 |
| <img src="https://github.com/jung32111.png" width="60" alt="신정우 GitHub 프로필"> | [신정우](https://github.com/jung32111) | LLM 판정, 전체 연결, 실험 |
| <img src="https://github.com/jominho37.png" width="60" alt="조민호 GitHub 프로필"> | [조민호](https://github.com/jominho37) | 제재, API 서버, 시연 화면 |
| <img src="https://github.com/yuupl0125.png" width="60" alt="조재호 GitHub 프로필"> | [조재호](https://github.com/yuupl0125) | PM, 라벨 기준과 데이터, 발표 |

### 일정

| 날짜 | 목표 |
| --- | --- |
| 12월 2일 | 1차 통합 |
| 12월 5일 | 필수 데모 |
| 12월 9일 | 비교 실험 |
| 12월 14일 | 발표와 제출 |

### 협업 방식

- 이슈 하나마다 브랜치를 하나 만들고 `develop`으로 PR을 올립니다.
- PR은 리뷰를 받은 뒤에 합칩니다.
- 브랜치와 커밋 규칙은 [`CONTRIBUTING.md`](CONTRIBUTING.md)에 있습니다.
- 작업 보드와 회의 기록은 노션에서 관리합니다.
