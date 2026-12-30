#!/usr/bin/env bash
# Propose, as a pull request, each state bill the state legislative tracker
# approved and scored since the scorecard last read it (lane
# tracker-state-bills-2027). .github/workflows/tracker-state-bills-pr.yml
# runs it after its fetch job has read the tracker and uploaded the records;
# this script never sees the tracker's address or key. It never merges.
#
#   tracker_state_bills_pr.sh build    # job 2: stage, rebuild, every check;
#                                      # PyPI packages, no secret, no write
#                                      # credential
#   tracker_state_bills_pr.sh rebuild  # job 3: stage the same records on the
#                                      # same main with git and the standard
#                                      # library, and check job 2's commit
#                                      # against it
#   tracker_state_bills_pr.sh propose  # job 3, after the App token is
#                                      # minted: push and open the PR
#
# Jobs 2 and 3 run on separate runners, so nothing job 2's packages do (a
# $GITHUB_ENV write, a planted program) reaches the job that holds the App
# token. Job 3 pushes job 2's commit only if it adds exactly the snapshot and
# pin main's own code stages from the fetched records, and otherwise changes
# only data the build derives (data/, app/public/data/), which CI's no-drift
# check rebuilds on the pull request.
set -euo pipefail
: "${RUNNER_TEMP:?}" "${GITHUB_REPOSITORY:?}"
BASE=${BASE_BRANCH:-main}
BRANCH=tracker-state-bills-2027/sync
BOT_NAME='github-actions[bot]'
BOT_EMAIL='41898282+github-actions[bot]@users.noreply.github.com'
TRAILER='Tracker-Sync: tracker-state-bills-2027'
LANE=sources/tracker-state-bills-2027
SYNC=scorecard_db/sync_tracker_state_bills.py
FETCHED="$RUNNER_TEMP/tracker/bills.json"
PATCH="$RUNNER_TEMP/proposal/proposal.patch"
WORK="$RUNNER_TEMP/tracker-pr"
TREE="$WORK/tree"
BASE_REF="refs/remotes/origin/$BASE"
# Paths a proposal may change besides the lane's snapshot and source.json.
DERIVED='^(data|app/public/data)/[A-Za-z0-9._/-]+\.json$'
PREFLIGHT='^(passed|failed: [a-z ,-]+)$'

# One field of a JSON file: field FILE KEY...
field() {
  python3 -I -c 'import json, sys
value = json.load(open(sys.argv[1]))
for key in sys.argv[2:]:
    value = value[key]
print("" if value is None else value)' "$@"
}
output() {
  if [ -n "${GITHUB_OUTPUT:-}" ]; then
    printf '%s=%s\n' "$1" "$2" >> "$GITHUB_OUTPUT"
  fi
}
fail() {
  echo "::error::$1" >&2
  exit 1
}
hex() { [[ "$1" =~ ^[0-9a-f]{40}$ ]]; }

# The records are the ones the fetch job uploaded: its output names their
# SHA-256, which no later job can change.
verify_fetched() {
  [[ "${FETCHED_SHA256:-}" =~ ^[0-9a-f]{64}$ ]] || fail "FETCHED_SHA256 is malformed"
  [ "$(sha256sum "$FETCHED" | cut -d' ' -f1)" = "$FETCHED_SHA256" ] \
    || fail "the fetched records are not the ones the fetch job uploaded"
}

# stage_on COMMIT DIR NAME: a worktree of COMMIT at DIR, the fetched records
# staged in it by that commit's own sync script (the standard library, no
# site-packages), its plan and summary in $WORK/NAME.{json,md}.
stage_on() {
  local commit=$1 dir=$2 name=$3
  git worktree add -q --detach "$dir" "$commit"
  python3 -I -S "$dir/$SYNC" stage --repo "$dir" --fetched "$FETCHED" \
    --plan "$WORK/$name.json" --summary "$WORK/$name.md"
}

# scope: every path the staged commit changes is added or modified as a
# regular file, and is the plan's snapshot, the lane's source.json or derived
# data. Reads `git diff --cached --raw --no-renames` output on stdin.
scope() {
  local snapshot=$1 seen_snapshot=false seen_source=false line meta path
  while IFS= read -r line; do
    meta=${line%%$'\t'*}
    path=${line#*$'\t'}
    [[ "$meta" =~ ^:(000000|100644)\ 100644\ [0-9a-f]+\ [0-9a-f]+\ [AM]$ ]] \
      || fail "the commit changes $path in a way a proposal may not ($meta)"
    [[ "$path" != *..* ]] || fail "the commit names a path with .. in it: $path"
    if [ "$path" = "$snapshot" ]; then
      seen_snapshot=true
    elif [ "$path" = "$LANE/source.json" ]; then
      seen_source=true
    elif ! [[ "$path" =~ $DERIVED ]]; then
      fail "the commit changes $path, outside the lane's snapshot and derived data"
    fi
  done
  [ "$seen_snapshot" = true ] && [ "$seen_source" = true ] \
    || fail "the commit does not add the snapshot and its pin"
}

build() {
  verify_fetched
  mkdir -p "$WORK"
  git fetch -q --no-tags origin "+refs/heads/$BASE:$BASE_REF"
  local base
  base=$(git rev-parse "$BASE_REF")
  stage_on "$base" "$TREE" plan
  if [ "$(field "$WORK/plan.json" action)" != stage ]; then
    echo "::notice::Nothing new from the tracker: $(field "$WORK/plan.json" approved_and_scored) approved, scored bills, every one already staged or in the 2026 lane"
    output action skip
    exit 0
  fi
  # What a hand-made lane PR regenerates (rebuild-feeds.yml, #280).
  (
    cd "$TREE"
    export PYTHONPATH=.
    uv run python "$LANE/adapter.py"
    uv run python -m scorecard_db.build_db data/scorecard.db > "$WORK/build1.json"
    uv run python -m scorecard_db.export_populations data/scorecard.db
    uv run python -m scorecard_db.comparables index
    (cd app && bun scripts/copy-data.ts)
    git add -A
    git diff --cached --raw --no-renames "$base" | scope "$(field "$WORK/plan.json" snapshot)"
    printf '%s\n\n%s\n' "$(field "$WORK/plan.json" title)" "$TRAILER" > "$WORK/COMMIT_MESSAGE"
    git -c user.name="$BOT_NAME" -c user.email="$BOT_EMAIL" commit -q -F "$WORK/COMMIT_MESSAGE"
    git format-patch -q --binary -1 --stdout HEAD > "$WORK/proposal.patch"
  )
  local tree
  tree=$(git -C "$TREE" rev-parse 'HEAD^{tree}')
  preflight
  output base "$base"
  output tree "$tree"
  output preflight "$(cat "$WORK/preflight.txt")"
  output action build
  echo "verified tree $tree on $base: $(cat "$WORK/preflight.txt")"
}

# CI's checks on the commit, as ci.yml's python job runs them: the format
# check, two builds that agree, no drift, and the suite. A failure is
# reported, not fatal: the pull request opens as a draft that names it. The
# variables that name the step's command files are unset for the checks, and
# workflow commands in their output are paused until they end, as
# uk_replay_results_pr.sh does; job 3 takes this job's outputs as its word,
# checked for shape.
preflight() (
  local RUFF=(uvx ruff format --check be nz scorecard_db tests pipeline)
  local SUITE=(uv run --with pytest --with hypothesis --with pypdf --with pyyaml --with numpy --with psutil --with rfc8785==0.1.4 --with jsonschema pytest tests/ -q)
  if [ -n "${GH_TOKEN:-}${GITHUB_TOKEN:-}" ]; then
    fail "CI's checks run with no GitHub token in the environment"
  fi
  unset GITHUB_ENV GITHUB_OUTPUT GITHUB_PATH GITHUB_STATE GITHUB_STEP_SUMMARY
  local failed=() resume
  resume=$(python3 -I -c 'import os; print(os.urandom(16).hex())')
  printf '\n::stop-commands::%s\n' "$resume"
  cd "$TREE"
  export PYTHONPATH=.
  "${RUFF[@]}" || failed+=("ruff format")
  uv run python -m scorecard_db.build_db "$WORK/build2.db" > "$WORK/build2.json" || failed+=("build")
  if [ "$(field "$WORK/build1.json" content_hash)" != "$(field "$WORK/build2.json" content_hash 2>/dev/null || true)" ]; then
    failed+=("deterministic build")
  fi
  [ -z "$(git status --porcelain)" ] || failed+=("no drift")
  "${SUITE[@]}" || failed+=("test suite")
  [ -z "$(git status --porcelain)" ] || failed+=("clean tree")
  printf '\n::%s::\n' "$resume"
  if [ ${#failed[@]} -eq 0 ]; then
    echo passed > "$WORK/preflight.txt"
  else
    local IFS=,
    echo "failed: ${failed[*]}" | sed 's/,/, /g' > "$WORK/preflight.txt"
  fi
)

rebuild() {
  : "${BUILT_BASE:?}" "${BUILT_TREE:?}" "${BUILT_PREFLIGHT:?}"
  if ! hex "$BUILT_BASE" || ! hex "$BUILT_TREE" || ! [[ "$BUILT_PREFLIGHT" =~ $PREFLIGHT ]]; then
    fail "the build job's outputs are malformed"
  fi
  verify_fetched
  mkdir -p "$WORK"
  git fetch -q --no-tags origin "+refs/heads/$BASE:$BASE_REF"
  # The build job's base is real history of main, no older than this run.
  git merge-base --is-ancestor "$BUILT_BASE" "$BASE_REF" \
    || fail "the build job's base is not on $BASE"
  if [ -n "${GITHUB_SHA:-}" ] && ! git merge-base --is-ancestor "$GITHUB_SHA" "$BUILT_BASE"; then
    fail "the build job's base is older than this workflow's commit $GITHUB_SHA"
  fi
  # 1. The snapshot and pin main's own code stages from the fetched records.
  stage_on "$BUILT_BASE" "$WORK/staged" plan
  [ "$(field "$WORK/plan.json" action)" = stage ] \
    || fail "on the build job's base, the fetched records stage nothing"
  local snapshot
  snapshot=$(field "$WORK/plan.json" snapshot)
  # 2. The build job's commit on the same base: only that snapshot and pin,
  # byte for byte, and derived data.
  git worktree add -q --detach "$TREE" "$BUILT_BASE"
  git -C "$TREE" apply --index "$PATCH"
  git -C "$TREE" diff --cached --raw --no-renames "$BUILT_BASE" | scope "$snapshot"
  local path
  for path in "$snapshot" "$LANE/source.json"; do
    [ "$(git -C "$TREE" rev-parse ":$path")" = "$(git -C "$WORK/staged" hash-object "$path")" ] \
      || fail "$path is not what main's code stages from the fetched records"
  done
  printf '%s\n\n%s\n' "$(field "$WORK/plan.json" title)" "$TRAILER" > "$WORK/COMMIT_MESSAGE"
  git -C "$TREE" -c user.name="$BOT_NAME" -c user.email="$BOT_EMAIL" \
    commit -q -F "$WORK/COMMIT_MESSAGE"
  [ "$(git -C "$TREE" rev-parse 'HEAD^{tree}')" = "$BUILT_TREE" ] \
    || fail "this job's commit is not the tree the build job verified"
  # 3. Decide again on main as it is now: records main has gained since the
  # build job ran (an earlier proposal merged) propose nothing.
  local tip
  tip=$(git rev-parse "$BASE_REF")
  if [ "$tip" != "$BUILT_BASE" ]; then
    stage_on "$tip" "$WORK/tip" tip
    if [ "$(field "$WORK/tip.json" action)" != stage ]; then
      echo "::notice::Nothing new from the tracker on $BASE as it is now"
      output action skip
      exit 0
    fi
  fi
  local draft=false
  {
    cat "$WORK/plan.md"
    echo
    if [ "$BUILT_PREFLIGHT" = passed ]; then
      echo "CI's checks passed on this commit before it was proposed: the format check, two builds that agree, no drift and the test suite."
    else
      draft=true
      echo "This pull request is a draft. Of CI's checks on this commit, these failed: ${BUILT_PREFLIGHT#failed: }. The log is in the build job of the workflow run that opened it."
    fi
    echo
    echo "Opened by \`.github/workflows/tracker-state-bills-pr.yml\`, which reads the tracker read-only each day and never merges. The next run replaces this branch, so add fixes in a separate branch."
  } > "$WORK/BODY.md"
  output commit "$(git -C "$TREE" rev-parse HEAD)"
  output draft "$draft"
  output action build
  echo "rebuilt $BRANCH at $(git -C "$TREE" rev-parse HEAD), tree $BUILT_TREE"
}

propose() {
  : "${BUILT_COMMIT:?}" "${BUILT_DRAFT:?}" "${GH_TOKEN:?}"
  local head title
  head=$(git -C "$TREE" rev-parse HEAD)
  [ "$head" = "$BUILT_COMMIT" ] || fail "the commit changed after it was assembled"
  [ "$BUILT_DRAFT" = true ] || [ "$BUILT_DRAFT" = false ] || fail "BUILT_DRAFT must be true or false"
  title=$(field "$WORK/plan.json" title)
  # The token reaches git only through gh, for these commands alone.
  pushgit() { git -C "$TREE" -c credential.helper= -c 'credential.helper=!gh auth git-credential' "$@"; }

  local number remote pushed=false
  number=$(gh pr list --repo "$GITHUB_REPOSITORY" --head "$BRANCH" --base "$BASE" \
    --state open --json number --jq '.[0].number // empty')
  remote=$(git ls-remote --heads origin "refs/heads/$BRANCH" | cut -f1)
  if [ -z "$remote" ]; then
    pushgit push -q origin "HEAD:refs/heads/$BRANCH"
    pushed=true
  else
    git fetch -q --no-tags origin "+refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"
    if [ "$(git rev-parse "$remote^{tree}")" = "$(git -C "$TREE" rev-parse 'HEAD^{tree}')" ]; then
      echo "$BRANCH already holds this tree"
      head=$remote
    else
      # Exactly one commit, the bot's, with this workflow's trailer: an
      # amended or added commit is a person's work. A branch main already
      # holds (its pull request merged with a merge commit, and the branch
      # kept) is replaced.
      local commits
      commits=$(git rev-list "$BASE_REF..$remote")
      if [ -n "$commits" ] && { [ "$(printf '%s\n' "$commits" | grep -c .)" != 1 ] \
        || [ "$(git log -1 --format=%ae "$remote")" != "$BOT_EMAIL" ] \
        || [ "$(git log -1 --format=%ce "$remote")" != "$BOT_EMAIL" ] \
        || ! grep -qxF "$TRAILER" <<< "$(git log -1 --format=%B "$remote")"; }; then
        fail "$BRANCH holds work this workflow did not write; merge or close its pull request, delete the branch and run the workflow again"
      fi
      # A rebuild whose checks failed turns its open pull request back into a
      # draft before the push. Nothing here marks one ready: a person does.
      if [ -n "$number" ] && [ "$BUILT_DRAFT" = true ]; then
        gh pr ready "$number" --repo "$GITHUB_REPOSITORY" --undo
      fi
      # The token has no workflows permission; the rebuilt branch carries
      # main's commits since $remote, and GitHub may refuse a push that
      # brings a workflow change with it.
      if ! pushgit push -q --force-with-lease="refs/heads/$BRANCH:$remote" \
        origin "HEAD:refs/heads/$BRANCH"; then
        if [ -n "$(git -C "$TREE" log --full-history --format=%H "$remote..HEAD" -- .github/workflows)" ]; then
          echo "::error::$BRANCH was not updated. Main has changed .github/workflows since the branch was pushed, and the App token has no workflows permission: close the pull request, delete the branch and run this workflow again" >&2
        fi
        exit 1
      fi
      pushed=true
    fi
  fi

  # Opening the pull request, or pushing to its branch, starts CI on it.
  if [ -z "$number" ]; then
    local create=(--repo "$GITHUB_REPOSITORY" --base "$BASE" --head "$BRANCH"
      --title "$title" --body-file "$WORK/BODY.md")
    if [ "$BUILT_DRAFT" = true ]; then
      create+=(--draft)
    fi
    gh pr create "${create[@]}"
  elif [ "$pushed" = true ]; then
    gh pr edit "$number" --repo "$GITHUB_REPOSITORY" --title "$title" \
      --body-file "$WORK/BODY.md"
  fi
  echo "::notice::Tracker state bills pull request on $BRANCH at $head"
  if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then
    cat "$WORK/BODY.md" >> "$GITHUB_STEP_SUMMARY"
  fi
}

case "${1:-}" in
  build) build ;;
  rebuild) rebuild ;;
  propose) propose ;;
  *)
    echo "usage: tracker_state_bills_pr.sh build|rebuild|propose" >&2
    exit 2
    ;;
esac
