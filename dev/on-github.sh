#!/usr/bin/env bash
# Runs a command on a machine of GitHub's, waits for it, prints what it printed and ends with its exit code.
#
#   dev/on-github.sh 'make go-lint'
#   dev/on-github.sh --services 'make check'
#   dev/on-github.sh --keep server 'cd backend && go build -o ../server ./cmd/server'
#
#   --services     `make up` first
#   --ref REF      a branch, tag or commit on GitHub; otherwise the commit this folder is at, which must be there too
#   --keep PATH    bring this file or folder back, into dev/run/github/<run>/; wildcards work; may be given again
#   --minutes N    how long the command may take: 60 unless said, 340 at most
#   --run ID       start nothing: wait for a run that was started before, and give its result
#
# Everything there is public: the command, what it prints, what it keeps. 125 means that the command did not run to its
# end: it could not be started, or GitHub gave no result. The other side is .github/workflows/run.yml.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
usage() { sed -n '2,/^set /{/^#/s/^# \{0,1\}//p}' "${BASH_SOURCE[0]}" >&2; exit 125; }
fail() { echo "$*" >&2; exit 125; }

services=false ref='' keep='' minutes=60 run=''
while [[ ${1:-} == --* ]]; do
  case "$1" in
    --services) services=true; shift; continue ;;
    --ref | --keep | --minutes | --run) [ -n "${2:-}" ] || usage ;;
    *) usage ;;
  esac
  case "$1" in --ref) ref=$2 ;; --keep) keep+="$2 " ;; --minutes) minutes=$2 ;; --run) run=$2 ;; esac
  shift 2
done

repo='repos/{owner}/{repo}' # gh fills it in, from this folder's remote
if [ -z "$run" ]; then
  [ $# = 1 ] && [ -n "$1" ] || usage # one argument, in quotes: several would lose theirs on the way
  if [ -z "$ref" ]; then
    ref=$(git rev-parse HEAD)
    [ -z "$(git status --porcelain)" ] || echo "what is not committed is not in it" >&2
  fi
  commit=$(gh api "$repo/commits/$ref" --jq .sha 2>&1) || fail "$ref is not on GitHub: push it, or name one that is with --ref ($commit)"
  run=$(gh api -X POST "$repo/actions/workflows/run.yml/dispatches" -f ref=main -f "inputs[command]=$1" -f "inputs[ref]=$commit" \
    -f "inputs[services]=$services" -f "inputs[minutes]=$minutes" -f "inputs[keep]=$keep" --jq .workflow_run_id) || fail "GitHub did not start it"
  echo "run $run on commit ${commit:0:7}. To wait for it again: $0 --run $run. To stop it: gh run cancel $run" >&2
fi

[[ $run =~ ^[0-9]+$ ]] || fail "$run is not the number of a run"

missed=0
until [ "${state:-}" = completed ]; do
  if state=$(gh api "$repo/actions/runs/$run" --jq .status); then missed=0
  elif ((++missed == 30)); then fail "GitHub has not answered for five minutes. Ask again later: $0 --run $run"; fi
  [ "$state" = completed ] || sleep 10
done

to=dev/run/github/$run
rm -rf "$to"
mkdir -p "$to"
if ! gh run download "$run" --name result --dir "$to" || [ ! -s "$to/exit-code" ]; then
  gh run view "$run" --log-failed >&2 || true
  fail "no result: $(gh run view "$run" --json conclusion,url --jq '"\(.conclusion), \(.url)"')"
fi
cat "$to/output.txt"
code=$(cat "$to/exit-code")
if [ -e "$to/kept.tar.gz" ]; then
  tar -xzf "$to/kept.tar.gz" -C "$to"
  rm "$to/kept.tar.gz"
fi
echo "exit code $code; output and what was kept: $to" >&2
exit "$code"
