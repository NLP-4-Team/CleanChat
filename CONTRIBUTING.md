# Git 컨벤션

이 문서만 지키면 서로 코드가 꼬이지 않습니다. 헷갈리면 B에게 물어보세요.

## 1. 브랜치 전략

```
main      ← 발표·배포용 최종본. 직접 push 금지
  └ develop   ← 기본 브랜치. 모든 작업은 여기로 합칩니다
       ├ feat/3-normalize
       ├ feat/7-judge
       └ fix/12-filter-threshold
```

| 브랜치 | 용도 | 누가 합치나 |
| --- | --- | --- |
| `main` | 데모·발표·배포 버전 | B (develop → main PR) |
| `develop` | 통합 브랜치, 기본 브랜치 | 리뷰 승인 후 B |
| `타입/이슈번호-설명` | 이슈 하나당 브랜치 하나 | 작성자 |

- 작업 브랜치는 **항상 `develop`에서** 만들고, PR도 **`develop`으로** 올립니다.
- `develop` → `main`은 마일스톤(12/2 통합, 12/5 데모, 12/14 발표) 시점에 B가 올립니다.

## 2. 작업 순서

```bash
# 1) GitHub에서 이슈 만들기 (템플릿 선택, 라벨·마일스톤·담당자 지정) → 이슈 번호 확인 (예: #3)

# 2) 최신 develop에서 브랜치 만들기
git switch develop
git pull origin develop
git switch -c feat/3-normalize

# 3) 작업하고 커밋
git add app/normalize.py tests/test_normalize.py
git commit -m "feat: 영타→한글 변환 추가 (#3)"

# 4) push 후 GitHub에서 develop 대상으로 PR 생성
git push -u origin feat/3-normalize
```

5) PR 본문에 `Closes #3`을 적으면 develop에 합쳐질 때 이슈가 자동으로 닫힙니다.
6) 노션 작업 보드 상태를 `리뷰 중`으로 바꾸고 PR 링크를 붙입니다.
7) 리뷰 승인 → **Squash and merge** → 브랜치는 자동 삭제됩니다.

> 이슈 생성 화면 오른쪽 **Development → Create a branch**를 눌러도 브랜치가 만들어집니다. 이때 브랜치 이름을 위 규칙으로 바꾸고, base를 `develop`으로 선택하세요.

## 3. 브랜치 이름

`타입/이슈번호-짧은-설명` (영어 소문자, 단어는 `-`로 연결)

```
feat/3-normalize
feat/7-llm-judge
fix/12-filter-threshold
data/5-testset-a
docs/9-label-guide
```

## 4. 커밋 메시지

`타입: 무엇을 했는지 (#이슈번호)` — 한글로, 마침표 없이

| 타입 | 언제 | 예시 |
| --- | --- | --- |
| `feat` | 기능 추가 | `feat: ㅋ 반복 축약 추가 (#3)` |
| `fix` | 버그·오판 수정 | `fix: 편집거리 임계값 오류 수정 (#12)` |
| `data` | 테스트셋·사전·few-shot | `data: 테스트셋 70건 추가 (#5)` |
| `docs` | 문서 | `docs: 라벨 기준표 수정 (#9)` |
| `test` | 테스트만 추가·수정 | `test: 정규화 테스트 케이스 추가 (#3)` |
| `refactor` | 동작 변화 없는 정리 | `refactor: 필터 함수 분리 (#8)` |
| `chore` | 설정·패키지·CI | `chore: openai 패키지 추가` |

커밋은 작게 자주 해도 됩니다. Squash merge로 합쳐지면 develop에는 PR 제목 하나로 남기 때문에, **PR 제목도 커밋 메시지 규칙**을 따릅니다.

## 5. PR 규칙

- 대상 브랜치는 `develop` (main 아님!)
- PR 하나는 이슈 하나. 여러 기능을 한 PR에 섞지 않습니다.
- PR 템플릿의 체크리스트를 채웁니다.
- CI(테스트)가 통과해야 합칠 수 있습니다.
- 리뷰는 **24시간 안에**. "돌아가는가, 인터페이스를 지켰는가, 테스트가 통과하는가"만 봐도 충분합니다.

| 코드 | 리뷰어 |
| --- | --- |
| A (정규화·필터) | C |
| B (LLM·통합·실험) | A 또는 C |
| C (제재·API·화면) | B |
| D (문서·데이터) | B |

## 6. 충돌이 났을 때

```bash
git switch develop && git pull origin develop
git switch feat/3-normalize
git merge develop        # 충돌 파일 수정 → git add → git commit
git push
```

다른 사람 파일에서 충돌이 나면 혼자 고치지 말고 그 파일 담당자에게 먼저 물어봅니다.

## 7. 라벨

| 라벨 | 의미 |
| --- | --- |
| `feat` `fix` `data` `docs` `refactor` `test` `chore` | 작업 종류 (커밋 타입과 동일) |
| `A-필터` `B-LLM·통합` `C-제재·화면` `D-PM·데이터` | 담당 역할 |
| `필수` `선택` | 개발 범위 (선택 = TF-IDF·FastText 등, 3주차 초 미완성 시 제외) |
| `긴급` | 다른 사람 작업을 막고 있는 이슈 |

## 8. 절대 하지 말 것

- `main`·`develop`에 직접 push
- `.env`(API 키) 커밋 → 실수로 올렸다면 **즉시 B에게 알리고 키 재발급**
- `app/schemas.py`의 형식을 혼자 바꾸기 (B와 먼저 이야기)
- 평가용 테스트셋(`data/test.csv`)을 AI로 생성하기
- `git push --force` (본인 브랜치에서만, 꼭 필요할 때만)
