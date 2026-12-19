#!/usr/bin/env bash
# Identify the independently admitted wheel and qualified image for the stable tag.
set -euo pipefail
VERSION=${1:?stable version tag required}
[[ "$VERSION" =~ ^v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]]
tag_sha=$(gh api "repos/$GITHUB_REPOSITORY/commits/refs/tags/$VERSION" --jq .sha)
[[ "$tag_sha" =~ ^[a-f0-9]{40}$ ]]
run_for() {
  gh api --method GET "repos/$GITHUB_REPOSITORY/actions/workflows/$1/runs" \
    -f event=push -f branch="$2" -f head_sha="$tag_sha" -f status=success --jq '.workflow_runs[0].id'
}
QUALIFICATION_RUN=$(run_for package.yml main)
ADMISSION_RUN=$(gh api --method GET "repos/$GITHUB_REPOSITORY/actions/workflows/release-admission.yml/runs" \
  -f status=success --paginate --slurp |
  jq -er --arg title "Admit Edge $VERSION" --arg tag "$VERSION" --arg sha "$tag_sha" '
    [.[].workflow_runs[] | select(.display_title == $title and
       ((.event == "push" and .head_branch == $tag and .head_sha == $sha) or
        (.event == "workflow_dispatch" and .head_branch == "main")))] | max_by(.id) | .id')

[[ "$QUALIFICATION_RUN" =~ ^[1-9][0-9]*$ && "$ADMISSION_RUN" =~ ^[1-9][0-9]*$ ]]
verify_run() {
  gh api "repos/$GITHUB_REPOSITORY/actions/runs/$1" |
    jq -e --arg sha "$tag_sha" --arg event "$2" --arg branch "$3" --arg path "$4" '
      select(.head_sha == $sha and .event == $event and .head_branch == $branch and
      .path == $path and .head_repository.full_name == .repository.full_name and
      .conclusion == "success")
    '
}
admission=$(gh api "repos/$GITHUB_REPOSITORY/actions/runs/$ADMISSION_RUN" | jq -e \
  --arg sha "$tag_sha" --arg version "$VERSION" '
    select(.path == ".github/workflows/release-admission.yml" and .conclusion == "success" and
      .head_repository.full_name == .repository.full_name and
      ((.event == "push" and .head_sha == $sha and .head_branch == $version) or
       (.event == "workflow_dispatch" and .head_branch == "main")))')
admission_attempt=$(jq -er .run_attempt <<<"$admission")
admission_jobs=$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$ADMISSION_RUN/attempts/$admission_attempt/jobs?per_page=100" |
  jq -es '[.[].jobs[] | select(.conclusion == "success")]')
job=$(jq -er '.[] | select(.name == "Admit the exact Edge runtime wheel") | .id' <<<"$admission_jobs")
[[ "$job" =~ ^[1-9][0-9]*$ ]]
wheel=$(gh run view "$ADMISSION_RUN" --repo "$GITHUB_REPOSITORY" --attempt "$admission_attempt" --job "$job" --log |
  sed -nE 's/^.*(\{"admitted_version":.*\})\r?$/\1/p' |
  python3 scripts/verify_release_candidate.py "$VERSION" "$tag_sha")
qualified=$(verify_run "$QUALIFICATION_RUN" push main .github/workflows/package.yml)
qualification_attempt=$(jq -er .run_attempt <<<"$qualified")
package_job=$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$QUALIFICATION_RUN/attempts/$qualification_attempt/jobs?per_page=100" |
  jq -ers '
    [.[].jobs[] | select(.name == "package" and .conclusion == "success" and
      any(.steps[]; .name == "Advance moving TEST from qualified current main" and .conclusion == "success"))
      | .id] | select(length == 1) | .[0]
  ')
[[ "$package_job" =~ ^[1-9][0-9]*$ ]]
digest=$(gh run view "$QUALIFICATION_RUN" --repo "$GITHUB_REPOSITORY" --attempt "$qualification_attempt"             --job "$package_job" --log |
  sed -nE 's/^[^[:cntrl:]]+\t[^[:cntrl:]]+\t[^[:space:]]+ (test|latest): digest: (sha256:[a-f0-9]{64}) size: [0-9]+\r?$/\2/p')
[[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]
printf '%s %s %s\n' "$tag_sha" "$digest" "$wheel"
