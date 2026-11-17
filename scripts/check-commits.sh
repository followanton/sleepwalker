#!/usr/bin/env bash
# Check the commits in a git revision range against the repository rules:
#   - no Co-authored-by or Signed-off-by trailers;
#   - author and committer emails are GitHub noreply addresses;
#   - no em dashes in commit messages.
#
# Usage: scripts/check-commits.sh <revision range>
# Example: scripts/check-commits.sh origin/main..HEAD
#
# Any arguments are passed to git rev-list, so "-n 1 HEAD" also works.

set -euo pipefail
export LC_ALL=C

if [ "$#" -eq 0 ]; then
  echo "Usage: scripts/check-commits.sh <revision range>, for example origin/main..HEAD" >&2
  exit 2
fi

# 12345+name@users.noreply.github.com, name@users.noreply.github.com,
# name[bot]@users.noreply.github.com, and noreply@github.com (web commits).
noreply_pattern='^([0-9]+\+)?[A-Za-z0-9-]+(\[bot\])?@users\.noreply\.github\.com$'
web_flow_email='noreply@github.com'
em_dash=$'\xe2\x80\x94'

if ! commits=$(git rev-list "$@"); then
  echo "Could not read the revision range: $*" >&2
  exit 2
fi

if [ -z "$commits" ]; then
  echo "No commits to check."
  exit 0
fi

is_noreply() {
  [[ "$1" == "$web_flow_email" || "$1" =~ $noreply_pattern ]]
}

problems=0
checked=0

report() {
  echo "commit $1: $2" >&2
  problems=$((problems + 1))
}

while IFS= read -r sha; do
  [ -n "$sha" ] || continue
  checked=$((checked + 1))
  short=$(git rev-parse --short "$sha")
  author_email=$(git show -s --format='%ae' "$sha")
  committer_email=$(git show -s --format='%ce' "$sha")
  message=$(git show -s --format='%B' "$sha")

  if ! is_noreply "$author_email"; then
    report "$short" "the author email is not a GitHub noreply address"
  fi
  if ! is_noreply "$committer_email"; then
    report "$short" "the committer email is not a GitHub noreply address"
  fi
  if grep -qiE '^[[:space:]]*co-authored-by[[:space:]]*:' <<<"$message"; then
    report "$short" "the message has a Co-authored-by trailer"
  fi
  if grep -qiE '^[[:space:]]*signed-off-by[[:space:]]*:' <<<"$message"; then
    report "$short" "the message has a Signed-off-by trailer"
  fi
  if grep -qF "$em_dash" <<<"$message"; then
    report "$short" "the message contains an em dash"
  fi
done <<<"$commits"

if [ "$problems" -gt 0 ]; then
  echo "Found $problems problem(s) in $checked commit(s)." >&2
  echo "Use your GitHub noreply email (see CONTRIBUTING.md), drop trailers and replace em dashes." >&2
  exit 1
fi

echo "Checked $checked commit(s): no problems found."
