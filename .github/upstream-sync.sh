#!/usr/bin/env bash
# Merges awslabs/loom's main into a branch sync/<date> and opens a pull request for it. With conflicts the branch is upstream's
# commit as it is, so that the pull request shows them, and the script fails. Run by the workflow Upstream sync.
set -euo pipefail

upstream=${UPSTREAM:-https://github.com/awslabs/loom.git}
branch=sync/$(date -u +%F)
say() { echo "$1" | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"; }

open=$(gh pr list --state open --base main --limit 200 --json url,headRefName --jq '[.[] | select(.headRefName | startswith("sync/"))][0].url // ""')
if [ -n "$open" ]; then
  say "$open is still open. The next merge is offered once it is closed."
  exit 0
fi

git fetch --quiet "$upstream" main
new=$(git rev-parse FETCH_HEAD)
if git merge-base --is-ancestor "$new" HEAD; then
  say "Nothing new in awslabs/loom."
  exit 0
fi
count=$(git rev-list --count --no-merges "HEAD..$new")
version=$(git show "$new:frontend/package.json" | jq -r .version)
title="Merge awslabs/loom $version"

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git checkout --quiet -b "$branch"
conflicts=
if ! git merge --quiet --no-ff --signoff -m "chore: merge awslabs/loom $version" "$new"; then
  conflicts=$(git diff --name-only --diff-filter=U)
  git merge --abort
  [ -n "$conflicts" ] || { say "The merge failed without a conflict."; exit 1; }
  git reset --quiet --hard "$new"
fi

body="$count new commits of awslabs/loom, up to $new.

Merge this with a merge commit. A squash or a rebase loses upstream's history, and the next merge then meets the same changes again."
if [ -n "$conflicts" ]; then
  title="$title (has conflicts)"
  body="$body

**This doesn't merge by itself.** The branch is upstream's commit as it is. Merge \`main\` into it and resolve these files:

$(while read -r file; do echo "- \`$file\`"; done <<<"$conflicts")

FORK_PATCHES.md says why the fork changed each of them."
fi

git push --quiet origin "$branch" || {
  say "The branch could not be pushed. A workflow's token may not push workflow files that are new or changed upstream: merge \`$new\` by hand then."
  exit 1
}
url=$(gh pr create --base main --head "$branch" --title "$title" --body "$body")
say "$url: $title"
[ -z "$conflicts" ] || exit 1
echo "head=$(git rev-parse HEAD)" >> "${GITHUB_OUTPUT:-/dev/null}"
