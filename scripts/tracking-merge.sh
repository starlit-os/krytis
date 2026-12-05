#!/usr/bin/env bash
# Merge a tracking PR whose update is due, if its CI is green.
#
# Usage:
#   tracking-merge.sh <pr-number> <head-sha>
#
# scripts/tracking-cooldown.sh calls this once the open PR's head is past its
# Tracking-Merge-At trailer, before it decides whether a newer candidate
# replaces the PR's update. A due update therefore gets its merge chance
# before a cooled successor can take its place. The call also comes before
# this run edits the PR. A body edit re-runs checks.yml and ci-passed.yml on
# the same head, which --match-head-commit cannot see, so an edit made in the
# same run could restart CI under the merge decision.
#
# The gate: "CI passed" must pass (skipped is not enough: it is the rollup),
# and every other check on the head must pass or be skipped. "CI passed" (scripts/ci-rollup.sh) waits for
# every pull_request workflow on the head, including Build changed elements.
# That workflow concludes skipped only when its planner found no targets. The
# wider filter adds the checks that are not workflows in this repo (CodeQL,
# Codacy). "Proof" is legitimately skipped on tracking PRs.
#
# Exits 0 only when GitHub merged the PR. Exits 1 when it did not: a blocked
# gate (logged) or a refused merge (logged as a warning). It never edits the
# PR, because the next hourly run retries anyway.
# See docs/skills/bst.md § Tracking cooldown: ready at 12h, auto-merge at 24h.
#
# Requires: gh (authenticated with a token that can merge), jq,
# GITHUB_REPOSITORY.

set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: $0 <pr-number> <head-sha>" >&2
  exit 2
fi

PR_NUMBER="$1"
HEAD_SHA="$2"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY not set}"
log() { echo "tracking-merge: PR #$PR_NUMBER: $*"; }

if ! CHECKS=$(gh pr checks "$PR_NUMBER" -R "$REPO" --json name,bucket 2>/dev/null); then
  # gh pr checks exits non-zero while any check is pending, but it still prints
  # the JSON. Only a missing or unparsable result counts as a failed lookup.
  if ! jq -e 'type == "array"' <<<"${CHECKS:-}" >/dev/null 2>&1; then
    log "not merging: checks lookup failed"
    exit 1
  fi
fi

BLOCKERS=$(jq -r '
  (if any(.[]; .name == "CI passed" and .bucket == "pass") then empty
   elif any(.[]; .name == "CI passed") then "CI passed: \(map(select(.name == "CI passed"))[0].bucket) (must pass)"
   else "CI passed: missing" end),
  (.[] | select(.bucket != "pass" and .bucket != "skipping") | "\(.name): \(.bucket)")
' <<<"$CHECKS")
if [ -n "$BLOCKERS" ]; then
  log "not merging yet, blocked by:"
  while IFS= read -r line; do echo "  $line"; done <<<"$BLOCKERS"
  exit 1
fi

log "merging (head $HEAD_SHA, CI passed)"
if ! gh pr merge "$PR_NUMBER" -R "$REPO" --merge --match-head-commit "$HEAD_SHA"; then
  echo "::warning::tracking-merge: GitHub refused to merge PR #$PR_NUMBER at $HEAD_SHA; leaving it open for the next run"
  exit 1
fi
log "merged"
