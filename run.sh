#!/usr/bin/env bash
# Rebuild everything from GitHub. Needs git, Python 3.12, and the `gh` and `claude` CLIs, both signed in.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p data

if [ ! -d data/posthog.git ]; then
  git clone --bare --single-branch --branch master --filter=blob:none --shallow-since=2026-09-08 \
    https://github.com/PostHog/posthog.git data/posthog.git
fi
git -C data/posthog.git log --since=2026-09-10T00:00:00Z --no-renames --name-status \
  --format='%x01%cI%x02%an%x02%s' > data/gitlog.txt

python3 pipeline/pull.py numbers
python3 pipeline/pull.py details
python3 pipeline/pull.py threads
python3 pipeline/pull.py long_prs

python3 pipeline/score.py shortlist
python3 pipeline/read_projects.py
python3 pipeline/score.py rank
python3 pipeline/render.py
