# 🎮 맥락 기반 게임 채팅 악성 발언 탐지·제재 시스템

> CS1544 자연어처리 기말 팀 프로젝트 · 4팀

게임 채팅 메시지를 **정규화 → 1차 필터 → (애매할 때만) LLM 맥락 판정** 순서로 검사하고, 악성이면 벌점을 쌓아 **경고 → 채팅 금지 → 신고**로 단계별 제재합니다. 빠르고 비용이 없는 1차 필터가 대부분을 처리하고, 맥락이 필요한 메시지만 LLM에 넘기는 하이브리드 구조입니다.

## 처리 흐름

```
채팅 입력 (C)
  → 채팅 금지 확인 (C)
  → 정규화 (A) → 1차 필터 (A) ─┬─ PASS  → 화면 표시
                               ├─ BLOCK → 제재 (C)
                               └─ HOLD  → LLM 맥락 판정 (B) → (악성이면) 제재 (C)
  → 채팅 화면 · 관리자 대시보드 반영 (C)

전체 연결: app/pipeline.py (B)
```

## 레포 구조

```
app/
├─ schemas.py       공통 자료형                 B
├─ normalize.py     정규화                      A
├─ filter.py        1차 필터                    A
├─ judge.py         LLM 맥락 판정               B
├─ pipeline.py      전체 연결                   B
├─ sanction.py      제재·벌점 장부              C
└─ main.py          FastAPI 서버                C
static/             index.html(채팅), admin.html(대시보드)   C
data/               사전·few-shot·테스트셋     D
docs/               라벨 기준표                 D
tests/              테스트                      A, B, C
eval/evaluate.py    비교 실험                   B
```

모든 모듈에는 **임시 구현**이 들어 있어서 처음부터 전체 흐름이 돌아갑니다. 각자 자기 파일의 `TODO`만 실제 구현으로 바꾸면 됩니다. 입출력 형식은 `app/schemas.py`를 따릅니다.

## 시작하기

```bash
git clone https://github.com/<조직명>/<레포명>.git
cd <레포명>

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env             # Windows: copy .env.example .env  → API 키 입력

uvicorn app.main:app --reload    # http://localhost:8000  (대시보드: /admin)
pytest                           # 테스트
```

## 협업

- 브랜치·커밋·PR 규칙: [CONTRIBUTING.md](CONTRIBUTING.md)
- 기획·일정·역할: 팀 노션 페이지

## 일정

| 날짜 | 마일스톤 |
| --- | --- |
| 11/25(수) | 라벨 기준표 확정 |
| 12/2(수) | 전체 기능 1차 통합 |
| 12/5(토) | 필수 기능 데모 완성 |
| 12/9(수) | 최종 비교 실험 |
| 12/14(월) | 발표 및 제출 |
