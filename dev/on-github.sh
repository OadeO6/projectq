#!/usr/bin/env bash
# Runs a command on a machine of GitHub's, waits for it, prints what it printed and ends with its exit code.
#
#   dev/on-github.sh 'make go-lint'
#   dev/on-github.sh --services 'make check'
#   dev/on-github.sh --keep server 'cd backend && go build -o ../server ./cmd/server'
#
#   --services     `make up` first
#   --ref REF      a branch, tag or commit on GitHub; otherwise the commit this folder is at, which must be there too
#   --keep PATH    bring this file or folder back, into dev/run/github/<run>/kept/; wildcards work; may be given again
#   --minutes N    how long the command may take: 60 unless said, 340 at most
#   --run ID       start nothing: wait for a run that was started before, and give its result, for 7 days.
#                  All of them: gh run list --workflow run.yml
#
# Everything there is public: the command, what it prints, what it keeps. 125 means that the command did not run to its
# end: it could not be started, or GitHub gave no result. The other side is .github/workflows/run.yml.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
usage() { sed -n '2,/^set /{/^#/s/^# \{0,1\}//p}' dev/on-github.sh >&2; exit 125; }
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
# One argument, in quotes: several would lose theirs on the way. None beside --run, whose result is another command's.
if [ -n "$run" ]; then [ $# = 0 ] || usage; else [ $# = 1 ] && [ -n "$1" ] || usage; fi
if ! [[ $minutes =~ ^[1-9][0-9]{0,2}$ ]] || ((minutes > 340)); then fail "--minutes is 1 to 340"; fi

repo='repos/{owner}/{repo}' # gh fills it in, from this folder's remote
if [ -n "$run" ]; then
  if ! [[ $run =~ ^[0-9]+$ ]] || ! gh api "$repo/actions/runs/$run" --silent; then fail "there is no run $run"; fi
else
  if [ -z "$ref" ] || [ "$ref" = HEAD ]; then # GitHub's HEAD is main
    ref=$(git rev-parse HEAD)
    [ -z "$(git status --porcelain)" ] || echo "what is not committed is not in it" >&2
  fi
  commit=$(gh api "$repo/commits/$ref" --jq .sha 2>&1) || fail "$ref is not on GitHub: push it, or name one that is with --ref ($commit)"
  run=$(gh api -X POST "$repo/actions/workflows/run.yml/dispatches" -F return_run_details=true -f ref=main \
    -f "inputs[command]=$1" -f "inputs[ref]=$commit" -f "inputs[services]=$services" -f "inputs[minutes]=$minutes" -f "inputs[keep]=$keep" \
    --jq .workflow_run_id) || fail "GitHub did not start it"
  [[ $run =~ ^[0-9]+$ ]] || fail "GitHub did not say which run it is: gh run list --workflow run.yml"
  echo "run $run on commit ${commit:0:7}. To wait for it again: $0 --run $run. To stop it: gh run cancel $run" >&2
fi

missed=0
until [ "${state:-}" = completed ]; do
  if state=$(gh api "$repo/actions/runs/$run" --jq .status); then missed=0
  elif ((++missed == 30)); then fail "GitHub has not answered for five minutes. Ask again later: $0 --run $run"; fi
  [ "$state" = completed ] || sleep 10
done

to=dev/run/github/$run
rm -rf "$to.new"
mkdir -p "$to.new"
gh run download "$run" --name result --dir "$to.new" || rm -f "$to.new/exit-code" # half a result is none
[ ! -e "$to.new/output.txt" ] || cat "$to.new/output.txt"
if [ ! -s "$to.new/exit-code" ]; then
  rm -rf "$to.new"
  echo "no result. The end of what GitHub's machine said:" >&2
  job=$(gh api "$repo/actions/runs/$run/jobs" --jq '.jobs[0].id') && gh api "$repo/actions/jobs/$job/logs" | tail -n 80 | cut -d' ' -f2- >&2 || true
  fail "$(gh run view "$run" --json conclusion,url --jq '"\(.conclusion): \(.url)"')"
fi
rm -rf "$to"
mv "$to.new" "$to"
if [ -e "$to/kept.tar.gz" ]; then
  mkdir "$to/kept"
  tar -xzf "$to/kept.tar.gz" -C "$to/kept" || fail "the command ended with $(cat "$to/exit-code"), but what was kept cannot be unpacked: $to/kept.tar.gz"
  rm "$to/kept.tar.gz"
fi
code=$(cat "$to/exit-code")
echo "exit code $code; the output, and what was kept: $to" >&2
exit "$code"
