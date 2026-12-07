#!/usr/bin/env bash
# Publish the data changes of a workflow as a pull request, and merge it when allowed.
#
#   publish.sh <branch> <title> <body file>
#
# Only data/, logos/, sources/ and missing/ are committed (never code, workflows or instructions). The pull request
# body is the body file followed by the reviewer's report (temp/verdict.json, written by `logos verdict`). The pull
# request is merged only when the reviewer said `ready` and `logos validate` passes, unless the repository variable
# AUTO_MERGE is `false`. A review that did not finish, or that said `hold`: label review:redo, and the retry
# workflow closes the pull request and starts the work again (redo.sh): nobody is waited for.
set -euo pipefail
branch=$1 title=$2 body=$3

source "$(dirname "$0")/sync.sh"
git_setup
# A gated review (harvest.yml: temp/gate/kind): code decides what is merged (worldwide_tv_logos/gate.py: proofs read
# again, logos nobody vouched for put back as on main, more than 15 removals held); the reviewer's answer is its
# structured output (REVIEW_OUTPUT: state, notes) and the report is made from its decisions.
gated=false
gate_hold=False
if [ "$(cat temp/gate/kind 2>/dev/null)" = harvest ]; then
  gated=true
  uv run logos gate --base ../base --report temp/gate-report.md --result temp/gate.json
  gate_hold=$(python3 -c 'import json; print(json.load(open("temp/gate.json"))["hold"])')
fi
uv run logos validate
git add data logos sources missing
if git diff --cached --quiet; then echo "nothing to publish"; exit 0; fi

state=hold
if [ "$gated" = true ]; then
  notes="No answer from the reviewer (Claude did not finish)."
  if [ -n "${REVIEW_OUTPUT:-}" ]; then
    state=$(python3 -c 'import json, os; print(json.loads(os.environ["REVIEW_OUTPUT"])["state"])')
    notes=$(python3 -c 'import json, os; print(json.loads(os.environ["REVIEW_OUTPUT"]).get("notes", ""))')
  fi
  [ "$gate_hold" = True ] && state=hold
  { cat "$body"; echo; echo "---"; echo; cat temp/gate-report.md; echo; echo "### Reviewer notes"; echo; echo "$notes"; } > temp/pr-body.md
elif [ -s temp/verdict.json ]; then
  state=$(python3 -c 'import json; print(json.load(open("temp/verdict.json"))["state"])')
  { cat "$body"; echo; echo "---"; echo; python3 -c 'import json; print(json.load(open("temp/verdict.json"))["text"])'; } > temp/pr-body.md
else
  { cat "$body"; echo; echo "---"; echo; echo "No review recorded: a maintainer must review this pull request."; } > temp/pr-body.md
fi
# GitHub refuses a body over 65,536 characters (a country with hundreds of logos found): cut it, keep the review
python3 - <<'EOF'
from pathlib import Path
p = Path('temp/pr-body.md'); text = p.read_text(encoding='utf-8'); limit = 60000
if len(text) > limit:
    head, sep, review = text.rpartition('\n---\n')
    cut = '\n\n*(list cut: too long for a pull request body, see the files changed)*\n'
    keep = max(0, limit - len(cut) - len(sep) - len(review))
    p.write_text((head[:keep] + cut + sep + review)[:limit], encoding='utf-8')
EOF

if [ "${DRY_RUN:-false}" = true ]; then
  { echo "## Dry run: nothing pushed nor merged"; echo; git diff --cached --stat | tail -1; echo; echo "Review: $state."
    echo; cat temp/pr-body.md; } >> "${GITHUB_STEP_SUMMARY:-/dev/stdout}"
  git diff --cached --stat > temp/changes.diff
  exit 0
fi

# On top of the current main (sync.sh: no rebase, rows merged row by row, our logo files applied on top).
git switch -q -C "$branch"
git commit -q -m "$title"
rc=0; sync || rc=$?
if [ $rc = 2 ]; then echo "nothing to publish once on top of main"; exit 0; fi
[ $rc = 0 ] || state=hold
push -q -f origin "$branch"
number=$(gh pr list --head "$branch" --state open --json number --jq '.[0].number')
if [ -z "$number" ]; then
  gh pr create --head "$branch" --base main --title "$title" --body-file temp/pr-body.md > /dev/null
  number=$(gh pr view "$branch" --json number --jq .number)
else
  gh pr edit "$number" --body-file temp/pr-body.md > /dev/null
fi
echo "pull request #$number, review: $state"
[ -n "${GITHUB_OUTPUT:-}" ] && echo "pr=$number" >> "$GITHUB_OUTPUT"

if [ "$state" = ready ]; then
  # review:ready: merged now, or by the retry workflow when main moved meanwhile
  gh label create review:ready --color 0e8a16 --description "reviewed and ready: merged automatically" > /dev/null 2>&1 || true
  gh pr edit "$number" --remove-label review:redo --add-label review:ready > /dev/null 2>&1 || true
  if [ "${AUTO_MERGE:-true}" != false ]; then bash "$(dirname "$0")/merge.sh" "$number" "$branch" || true; fi
elif [ "$gate_hold" = True ]; then
  # held by the gate (too many removals): a maintainer looks, it is not done again
  gh label create needs-human --color d93f0b --description "held by the gate of the review: a maintainer looks" > /dev/null 2>&1 || true
  gh pr edit "$number" --remove-label review:ready --add-label needs-human > /dev/null 2>&1 || true
else
  gh label create review:redo --color fbca04 --description "review not finished: closed and done again automatically" > /dev/null 2>&1 || true
  gh pr edit "$number" --remove-label review:ready --add-label review:redo > /dev/null 2>&1 || true
fi
