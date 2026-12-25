#!/bin/sh
# Repeats the saved runs in this folder against this repository's own history.
#
#   ./evidence/repeat.sh
#
# The pull requests, builds and deploy runs are real and live on GitHub. The service is a
# stand-in: a local web server with two addresses. /version answers with the commit of the
# last successful deploy run. /old answers with the merge commit of pull request 1. So
# these runs show liveyet reading real GitHub history and making a real GET. They do not
# show it against a hosted service.
#
# Needs uv, python3 and a logged-in gh.
set -u
cd "$(dirname "$0")/.."

REPO=hrmasss/liveyet
PORT=41100
OLD=6e18925
export GITHUB_TOKEN="${GITHUB_TOKEN:-$(gh auth token)}"

site=$(mktemp -d)
gh api "repos/$REPO/actions/workflows/deploy.yml/runs?status=success&per_page=1" \
  --jq '.workflow_runs[0].head_sha' > "$site/version"
echo "$OLD" > "$site/old"
python3 -m http.server "$PORT" --bind 127.0.0.1 --directory "$site" >/dev/null 2>&1 &
server=$!
trap 'kill "$server"; rm -r "$site"' EXIT
sleep 1

run() {
  echo "\$ liveyet $1 http://127.0.0.1:$PORT/$2 --repo $REPO"
  uv run liveyet "$1" "http://127.0.0.1:$PORT/$2" --repo "$REPO"
  echo "exit code $?"
  echo
}

run 1 version   # shipped: all four steps pass
run 2 version   # its build was cancelled by the next merge, the deploy after it was green
run 3 old       # merged, built and deployed, but the service is still on an old commit
