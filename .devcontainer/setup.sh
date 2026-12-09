#!/usr/bin/env bash
# One-time setup for the hosted demo: dependencies, then the association's files.
set -euo pipefail
cd "$(dirname "$0")/.."

python -m pip install --quiet --upgrade pip
python -m pip install --quiet \
  "fastapi>=0.115.0" "uvicorn[standard]>=0.34.0" "pydantic>=2.10.0" "httpx>=0.28.0" \
  "python-dotenv>=1.0.1" "python-multipart>=0.0.20" "google-genai>=1.10.0" "pypdf>=5.3.0"

# The knowledge base is deliberately not in git. It is pulled from a release asset in
# this same private repo, so the files never enter the repository history.
if [ ! -f data/ebda_tor_knowledge_base.md ]; then
  asset_url=$(curl -s -H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/Mohamedramadan33/ChatBot-EBDA/releases/tags/ebda-data" | jq -r '.assets[0].url')
  if [ -z "$asset_url" ] || [ "$asset_url" = "null" ]; then
    echo "!! data release asset not found; the bot will start with 0 chunks" >&2
  else
    curl -sL -H "Authorization: Bearer ${GITHUB_TOKEN}" -H "Accept: application/octet-stream" \
      "$asset_url" -o /tmp/ebda-data.tar.gz
    tar -xzf /tmp/ebda-data.tar.gz -C data/
  fi
fi
echo "data files:"; ls -l data
