#!/usr/bin/env bash
set -euo pipefail
tag=$(gh api repos/javycoder/fnos_music_ext/releases/latest --jq \
  'select(.draft == false and .prerelease == false) | .tag_name')
[[ "$tag" =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]]
echo "tag=$tag" >> "$GITHUB_OUTPUT"
python3 -B .github/sync/candidate.py "$tag"
