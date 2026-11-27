#!/usr/bin/env bash
# GitHub 레포 초기 설정 (B가 한 번만 실행)
#
# 사전 조건: gh CLI 로그인(gh auth login), 레포에 main·develop 브랜치가 push된 상태
# 사용법:   bash scripts/setup_github.sh <조직명>/<레포명>
#
# 하는 일
#   1. 기본 라벨 삭제 후 팀 라벨 생성
#   2. 마일스톤 생성 (노션 핵심 일정 기준)
#   3. 기본 브랜치를 develop으로 변경 (PR 기본 대상 + 이슈 자동 닫힘)
#   4. 병합 방식: Squash·Merge commit만 허용, 병합 후 브랜치 자동 삭제
#   5. main·develop 브랜치 보호 (직접 push 금지, PR 필수, CI 통과 필수)
set -euo pipefail

REPO="${1:?사용법: bash scripts/setup_github.sh <조직명>/<레포명>}"
echo "▶ 대상 레포: $REPO"

# ── 1. 라벨 ──────────────────────────────────────────────
echo "▶ 기본 라벨 삭제"
for l in bug documentation duplicate enhancement "good first issue" "help wanted" invalid question wontfix; do
  gh label delete "$l" --repo "$REPO" --yes 2>/dev/null || true
done

echo "▶ 팀 라벨 생성"
mk() { gh label create "$1" --repo "$REPO" --color "$2" --description "$3" --force >/dev/null; echo "  - $1"; }
# 작업 종류 (커밋 타입과 동일)
mk "feat"      "1D76DB" "기능 추가"
mk "fix"       "D73A4A" "버그·오판 수정"
mk "data"      "0E8A16" "테스트셋·사전·few-shot"
mk "docs"      "0075CA" "문서"
mk "refactor"  "C5DEF5" "동작 변화 없는 정리"
mk "test"      "BFD4F2" "테스트"
mk "chore"     "EDEDED" "설정·패키지·CI"
# 담당 역할
mk "A-필터"      "FBCA04" "정규화·1차 필터"
mk "B-LLM·통합"  "5319E7" "LLM 판정·전체 통합·실험"
mk "C-제재·화면" "F9A825" "제재·FastAPI·화면"
mk "D-PM·데이터" "006B75" "라벨·사전·테스트셋·발표"
# 범위·우선순위
mk "필수"  "B60205" "필수 개발 범위"
mk "선택"  "C2E0C6" "선택 범위 (3주차 초 미완성 시 제외)"
mk "긴급"  "E11D21" "다른 작업을 막고 있음"

# ── 2. 마일스톤 ──────────────────────────────────────────
echo "▶ 마일스톤 생성"
ms() {
  gh api "repos/$REPO/milestones" -f title="$1" -f due_on="$2" -f description="$3" >/dev/null 2>&1 \
    && echo "  - $1" || echo "  - $1 (이미 있음, 건너뜀)"
}
# due_on은 UTC 기준. 한국시간 당일 23:59 ≈ UTC 14:59
ms "1차 통합"    "2026-12-02T14:59:00Z" "①→③→④ 전체 연결"
ms "필수 데모"   "2026-12-05T14:59:00Z" "필수 범위 데모 완성"
ms "비교 실험"   "2026-12-09T14:59:00Z" "최종 비교 실험 완료"
ms "발표·제출"   "2026-12-14T14:59:00Z" "발표 자료·시연 리허설·제출"

# ── 3. 기본 브랜치 / 4. 병합 설정 ─────────────────────────
echo "▶ 기본 브랜치 develop, 병합 설정"
gh api -X PATCH "repos/$REPO" \
  -f default_branch=develop \
  -F allow_squash_merge=true \
  -F allow_merge_commit=true \
  -F allow_rebase_merge=false \
  -F delete_branch_on_merge=true \
  -f squash_merge_commit_title=PR_TITLE \
  -f squash_merge_commit_message=PR_BODY >/dev/null
echo "  - 완료"

# ── 5. 브랜치 보호 ───────────────────────────────────────
# 무료 플랜의 비공개(private) 레포는 브랜치 보호를 지원하지 않습니다.
# 실패하면 경고만 출력하고 넘어갑니다 → 그 경우 규칙은 CONTRIBUTING.md로 지킵니다.
protect() {
  local branch="$1" approvals="$2"
  if gh api -X PUT "repos/$REPO/branches/$branch/protection" --input - >/dev/null 2>&1 <<EOF
{
  "required_status_checks": { "strict": false, "contexts": ["test"] },
  "enforce_admins": false,
  "required_pull_request_reviews": { "required_approving_review_count": $approvals },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
EOF
  then echo "  - $branch 보호 완료 (승인 ${approvals}명 필요)"
  else echo "  ⚠ $branch 보호 실패 — 비공개 레포 + 무료 플랜이면 정상입니다. 레포를 public으로 하거나 규칙으로 운영하세요."
  fi
}
echo "▶ 브랜치 보호"
protect develop 1
protect main 1

echo "✅ 설정 완료: https://github.com/$REPO"
