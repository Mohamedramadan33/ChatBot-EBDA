#!/usr/bin/env bash
# Starts the bot. On a host where the association's files are not mounted, it can pull
# them from a private Hugging Face dataset first, so the files never sit in a public
# Space's git history.
set -euo pipefail
DATA_DIR="${DATA_DIR:-$PWD/data}"
mkdir -p "$DATA_DIR"

if [ -n "${HF_DATA_REPO:-}" ] && [ -n "${HF_TOKEN:-}" ] && [ -z "$(ls -A "$DATA_DIR" 2>/dev/null | head -1)" ]; then
  echo "fetching knowledge base from dataset ${HF_DATA_REPO}"
  files=$(curl -s -H "Authorization: Bearer ${HF_TOKEN}" \
    "https://huggingface.co/api/datasets/${HF_DATA_REPO}/tree/main" \
    | python -c "import sys,json;print('\n'.join(i['path'] for i in json.load(sys.stdin) if i.get('type')=='file'))")
  for f in $files; do
    echo "  - $f"
    curl -sL -H "Authorization: Bearer ${HF_TOKEN}" \
      "https://huggingface.co/datasets/${HF_DATA_REPO}/resolve/main/${f}" -o "${DATA_DIR}/$(basename "$f")"
  done
fi

# A second way to keep the association's files out of a public repo: they ship as an
# encrypted bundle and only the passphrase lives in the host's secrets.
if [ -n "${DATA_KEY:-}" ] && [ -f "${BUNDLE:-/app/data.bundle.enc}" ] && [ -z "$(ls -A "$DATA_DIR" 2>/dev/null | head -1)" ]; then
  echo "decrypting the knowledge bundle"
  mkdir -p "$DATA_DIR"
  openssl enc -d -aes-256-cbc -pbkdf2 -pass env:DATA_KEY -in "${BUNDLE:-/app/data.bundle.enc}" | tar -xzf - -C "$DATA_DIR"
fi

echo "knowledge files in ${DATA_DIR}:"; ls -l "$DATA_DIR" || true
exec python -m uvicorn python_backend.main:app --host 0.0.0.0 --port "${PORT:-8000}"
