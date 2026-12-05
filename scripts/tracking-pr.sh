#!/usr/bin/env bash
# Open or update the PR for a tracking branch. The PR stays a draft until the
# update on that branch has cooled.
#
# Usage:
#   tracking-pr.sh <branch> <title> <body-file>
#
# Run it right after scripts/commit-tracking-update.sh has moved <branch>. The
# cooldown state is read from the trailers scripts/tracking-cooldown.sh
# decided, on the branch head commit:
#   Tracking-First-Seen: <UTC>  when this exact update was first seen
#   Tracking-Ready-At:   <UTC>  First-Seen + 12h
#   Tracking-Merge-At:   <UTC>  First-Seen + 24h (First-Seen when exempt): from
#                               then on scripts/tracking-merge.sh may merge it
#   Tracking-Cooldown: exempt   source is first-party (kitten-lily/, starlit-os/)
#   Tracking-Next-First-Seen / Tracking-Next-Ready-At: <UTC>
#                               a newer update, held back until this one
#                               merges or the newer one has cooled
#
# Before Ready-At, the PR is opened as a draft, or converted back to one, so
# it cannot be merged by accident. From Ready-At on, it is marked ready for
# review. A head commit with no trailers fails closed and counts as cooling.
# This is the BST-tracking counterpart of Renovate's minimumReleaseAge (see
# docs/skills/bst.md § Tracking cooldown: ready at 12h, auto-merge at 24h).
#
# This script never merges: tracking-cooldown.sh does, at the start of the
# next run, before anything edits the PR. The note below therefore carries only
# stable policy and dates. A transient state such as "CI pending" would change
# the body, and every body edit re-runs checks.yml and ci-passed.yml.
#
# When tracking-cooldown.sh merged the PR in this run, there is nothing left to
# do: the state file says TRACKING_MERGED=1 and this script exits.
#
# Requires: gh (authenticated, pull-requests:write), GITHUB_REPOSITORY.

set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: $0 <branch> <title> <body-file>" >&2
  exit 2
fi

BRANCH="$1"
TITLE="$2"
BODY_FILE="$3"
REPO="${GITHUB_REPOSITORY:?GITHUB_REPOSITORY not set}"

STATE_FILE="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/tracking-cooldown/${BRANCH//\//_}.env"
TRACKING_MERGED=""
# shellcheck source=/dev/null
[ -f "$STATE_FILE" ] && source "$STATE_FILE"
if [ "$TRACKING_MERGED" = 1 ]; then
  echo "tracking-pr: $BRANCH was merged earlier in this run; nothing to update"
  exit 0
fi

HEAD_SHA=$(gh api "repos/$REPO/git/ref/heads/$BRANCH" --jq '.object.sha')
MESSAGE=$(gh api "repos/$REPO/git/commits/$HEAD_SHA" --jq '.message')
trailer() { sed -n "s/^$1: //p" <<<"$MESSAGE" | tail -n 1; }

FIRST_SEEN=$(trailer Tracking-First-Seen)
READY_AT=$(trailer Tracking-Ready-At)
MERGE_AT=$(trailer Tracking-Merge-At)
EXEMPT=$(trailer Tracking-Cooldown)
NEXT_SEEN=$(trailer Tracking-Next-First-Seen)
NEXT_READY=$(trailer Tracking-Next-Ready-At)

# One merge sentence, decided once, so an opted-out or pre-Merge-At head never
# also claims that it merges itself.
if [ "${TRACKING_AUTOMERGE:-true}" = false ]; then
  MERGE_NOTE="**Not auto-merged:** this job needs a manual merge (\`TRACKING_AUTOMERGE: \"false\"\` in track-bst-sources.yml)."
elif [ -z "$MERGE_AT" ]; then
  MERGE_NOTE="**Not auto-merged:** the head commit predates the \`Tracking-Merge-At\` trailer. The next tracking run that recommits it adds one."
elif [ -n "$EXEMPT" ]; then
  MERGE_NOTE="Merges itself once CI passes."
else
  MERGE_NOTE="Merges itself from ${MERGE_AT} once CI passes."
fi

BODY=$(cat "$BODY_FILE")
if [ -n "$EXEMPT" ]; then
  READY=1
  NOTE="> First-party source: no cooldown (\`Tracking-Cooldown: ${EXEMPT}\`). ${MERGE_NOTE}"
elif [ -n "$READY_AT" ] && [ "$(date -u +%s)" -ge "$(date -u -d "$READY_AT" +%s)" ]; then
  READY=1
  NOTE="> Cooled: first seen ${FIRST_SEEN}, ready since ${READY_AT}. ${MERGE_NOTE}"
elif [ -n "$READY_AT" ]; then
  READY=0
  NOTE="> [!IMPORTANT]
> **Cooling until ${READY_AT}.** This update was first seen ${FIRST_SEEN}. The PR stays a draft until then. ${MERGE_NOTE} A newer upstream release waits for this one instead of replacing it; closing the PR restarts the clock. See \`docs/skills/bst.md\` § Tracking cooldown: ready at 12h, auto-merge at 24h."
else
  READY=0
  NOTE="> [!WARNING]
> **Cooling: the head commit carries no \`Tracking-Ready-At\` trailer**, so this PR stays a draft until a tracking run recommits it."
fi
if [ -n "$NEXT_SEEN" ]; then
  NOTE="${NOTE}
>
> A newer update, first seen ${NEXT_SEEN}, is held back. A tracking run proposes it after this PR merges, or replaces this update with it once it has cooled (${NEXT_READY})."
fi
printf '%s\n\n%s\n' "$NOTE" "$BODY" >"$BODY_FILE.cooldown"

EXISTING=$(gh pr list -R "$REPO" --head "$BRANCH" --state open --json number,isDraft,url,title,body \
  --jq '.[0] // empty' 2>/dev/null || true)

# The PR body links the run that generated it, so it differs on every run.
# Compare without the run id, and leave the PR alone when nothing else
# changed: every edit is an `edited` event, and checks.yml re-runs on those.
# The link then points at the run that last changed the PR.
normalize() { tr -d '\r' | sed -E 's#/actions/runs/[0-9]+#/actions/runs/N#g'; }

if [ -n "$EXISTING" ]; then
  PR_NUMBER=$(jq -r '.number' <<<"$EXISTING")
  IS_DRAFT=$(jq -r '.isDraft' <<<"$EXISTING")
  PR_URL=$(jq -r '.url' <<<"$EXISTING")
  if [ "$(jq -r '.title' <<<"$EXISTING")" = "$TITLE" ] &&
    [ "$(jq -r '.body' <<<"$EXISTING" | normalize)" = "$(normalize <"$BODY_FILE.cooldown")" ]; then
    echo "PR #$PR_NUMBER title and body unchanged"
  else
    echo "Updating existing PR #$PR_NUMBER"
    gh pr edit "$PR_NUMBER" -R "$REPO" --title "$TITLE" --body-file "$BODY_FILE.cooldown" >/dev/null
  fi
  if [ "$READY" -eq 1 ] && [ "$IS_DRAFT" = "true" ]; then
    echo "Cooled or exempt: marking PR #$PR_NUMBER ready for review"
    gh pr ready "$PR_NUMBER" -R "$REPO" >/dev/null
  elif [ "$READY" -eq 0 ] && [ "$IS_DRAFT" = "false" ]; then
    echo "Not cooled: converting PR #$PR_NUMBER back to draft"
    gh pr ready --undo "$PR_NUMBER" -R "$REPO" >/dev/null
  fi
else
  DRAFT=()
  [ "$READY" -eq 0 ] && DRAFT=(--draft)
  PR_URL=$(gh pr create -R "$REPO" "${DRAFT[@]}" \
    --base main \
    --head "$BRANCH" \
    --title "$TITLE" \
    --body-file "$BODY_FILE.cooldown")
fi
rm -f "$BODY_FILE.cooldown"

if [ "$READY" -eq 1 ]; then
  echo "PR (ready): $PR_URL"
else
  echo "PR (draft, cooling until ${READY_AT:-unknown}): $PR_URL"
fi
