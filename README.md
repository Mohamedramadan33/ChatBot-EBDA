---
title: Chatbot Ebda
emoji: 🦀
colorFrom: indigo
colorTo: red
sdk: gradio
sdk_version: 6.32.0
python_version: '3.12'
app_file: app.py
pinned: false
license: mit
short_description: AgriPulse RAG Chatbot for EBDA
---

# AgriPulse — EBDA & Economy of Love organic advisor

An agricultural advisor for the **Egyptian Biodynamic Association (EBDA)** and the
**Economy of Love (EoL)** / **DEMETER** standards, in Egyptian Arabic, English and German.
It is retrieval-first: an answer is quoted from the association's own files and carries its
source. With no `GEMINI_API_KEY` the advisor still works in retrieval-only mode and says so
on the page; a question the files do not cover is refused in plain language instead of being
answered from thin air. Recommendations stay organic (the organic guard refuses chemical
inputs), a per-sender rate limiter protects the free Gemini quota, and an answer that is not
grounded, or that escalates, closes with the engineer's phone line.

## What is in this repo

Three runnable pieces, and they do not call each other:

| Piece | Entry point | Port | What it serves |
| --- | --- | --- | --- |
| Advisor page | `app.py` | 7860 | FastAPI + Gradio: one page with a WhatsApp skin, a Messenger skin and a website-widget skin, all calling the same turn function; `GET /api/health` |
| Webhook + API service | `python_backend/main.py` (FastAPI app) | 8000 | Meta webhooks for WhatsApp and Messenger, the embeddable widget (`/widget.js`, `/embed`, `/webhooks/widget`), `/api/chat`, knowledge upload/query, feedback, admin dashboard |
| React console | `server.ts` + `src/` | 3000 | Vite/React UI with an Express API (`/api/chat`, `/api/chat/stream`, `/api/tts`, `/api/health`); serves `dist/` when `NODE_ENV=production` |

`app.py` and `server.ts` are independent: the page does not use the console's API, and the
console does not use the page. `python_backend/` is the same pipeline split into modules
(RAG, channels, connectors, rate limiting, persona) and is what `app.py` imports.

## Quickstart — Docker

```bash
cp .env.example .env          # then fill in GEMINI_API_KEY at minimum
docker compose up --build
```

- Advisor page: <http://localhost:7860>
- React console: <http://localhost:3000>

One service only:

```bash
docker compose up --build api     # Gradio page + /api/health
docker compose up --build web     # React console
```

Meta webhooks are served by `python_backend/main.py`, which is behind a compose profile so
the default stack stays small:

```bash
docker compose --profile webhooks up --build    # adds the service on :8000
```

Without compose:

```bash
docker build -t agripulse-api . && docker run --rm -p 7860:7860 --env-file .env agripulse-api
docker build -f Dockerfile.web -t agripulse-web . && docker run --rm -p 3000:3000 --env-file .env agripulse-web
```

Health check: `curl localhost:7860/api/health` (the page) and `curl localhost:3000/api/health`
(the console).

## Quickstart — local, no Docker

Python 3.12, the same version the Space uses:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export GEMINI_API_KEY=...            # optional: the advisor starts without it
python app.py                        # http://localhost:7860
```

Webhook + API service, when you need the Meta channels:

```bash
uvicorn python_backend.main:app --host 0.0.0.0 --port 8000
```

React console:

```bash
npm ci
npm run dev                          # http://localhost:3000, Vite middleware
npm run build && NODE_ENV=production npm start   # serve the built bundle
```

`npm run build` first compiles the knowledge chunks (`scripts/buildKnowledge.ts` →
`public/knowledge-chunks.json`) and then builds the Vite bundle.

## Environment variables

`app.py` and `python_backend/` read these (the Space expects them as secrets):

| Variable | Required | Purpose |
| --- | --- | --- |
| `GEMINI_API_KEY` | for generated answers and vision | Without it the advisor runs retrieval-only; `/api/health` reports `gemini_configured` |
| `GEMINI_MODEL` | no | Python default is `gemini-3.5-flash-lite`; the TypeScript console defaults to `gemini-3.1-flash-lite` with a `gemini-4-hydrogen` fallback |
| `GEMINI_EMBEDDING_MODEL` | no | Defaults to `gemini-embedding-001` |
| `META_APP_SECRET` | **yes, for any POST webhook** | Verifies `x-hub-signature-256`; when empty the webhook routes refuse the traffic instead of accepting it unsigned |
| `WHATSAPP_VERIFY_TOKEN` / `WHATSAPP_ACCESS_TOKEN` / `WHATSAPP_PHONE_NUMBER_ID` | for WhatsApp | Cloud API handshake and replies |
| `MESSENGER_VERIFY_TOKEN` / `MESSENGER_PAGE_ACCESS_TOKEN` | for Messenger | Page handshake and replies |
| `INSTAGRAM_VERIFY_TOKEN` / `INSTAGRAM_ACCESS_TOKEN` | for Instagram | Used by the console's webhook routes |
| `ADMIN_PROMOTE_TOKEN` | for `/api/feedback/promote` | Empty disables promotion: a thumbs-up is not proof an answer is correct |
| `ENGINEER_PHONE` | no | Number in the closing line; without it the closing line names no number |
| `RATE_LIMIT_MAX` / `RATE_LIMIT_WINDOW_SECONDS` | no | Default 15 requests per 600 s, per sender, in process |
| `DATA_DIR` | no | Where the association's files live, defaults to `./data` |
| `PORT` | no | Page defaults to 7860, console to 3000 |

`server.ts` also reads `APP_URL` and its own `GEMINI_MODEL` / `GEMINI_FALLBACK_MODEL`.

## Knowledge data

The association's data files are **not** in this repository. `data/` is gitignored apart from
its README, and the app loads whatever is in `DATA_DIR` at startup. Two scripts guard that:

```bash
python3 python_backend/scripts/check_no_private_data.py   # fails if data or a key got tracked
```

## Deploy

### Hugging Face Spaces

1. Create a Gradio Space with `app_file: app.py` and Python 3.12 — the YAML block at the top
   of this file is the Space card.
2. Add `GEMINI_API_KEY`, `META_APP_SECRET` and the channel tokens under
   **Settings → Variables and secrets**.
3. Push this repo to the Space, or let GitHub do it: add a repository secret `HF_TOKEN`
   (a Hugging Face write token) and `.github/workflows/sync-huggingface.yml` mirrors `main`
   to the Space on every push. Without `HF_TOKEN` the job prints a line and skips.

The earlier copy of that workflow sat in `github/workflows/` (no leading dot), so Actions
never ran it. The copy in `.github/workflows/` is the one that runs. If you do not want an
automatic mirror, delete that file — nothing else uses it.

### Any VPS

```bash
docker compose up -d --build
```

Then put a reverse proxy in front of 7860 / 3000 / 8000. Meta webhooks need a public HTTPS
URL registered in the Meta app dashboard.

## What was verified, and what was not

Verified on 10 December 2026 with Node 22.23.5, on the current `main`:

- `npm ci` from the committed `package-lock.json` installs cleanly (414 packages).
- `npm run build` compiles the knowledge chunks (990 chunks, 97 crops, 5 sources) and the
  Vite bundle.
- `NODE_ENV=production PORT=3111 npx tsx server.ts` serves the console: `GET /` → 200 and
  `GET /api/health` → 200 with `{"status":"ok","chunks":990,...}`. The `PORT` override works.

Not verified:

- `docker build` and `docker compose up`: no Docker daemon was available where this was
  prepared, so both images and the compose stack are untested.
- The Python side: only `python3 -m py_compile` (syntax) was run, because the Python
  dependencies were not installed in that environment. `app.py` and
  `python_backend/main.py` were not started.
- Gemini answers, image diagnosis, voice notes and the Meta webhooks: they need real
  credentials and a public URL.

## Repository layout

```
app.py                     FastAPI + Gradio page (three channel skins)
server.ts                  Express server for the React console
src/                       React 19 + Vite UI
server/rag/                Chunking and retrieval used by the console
python_backend/            The modular pipeline: RAG, channels, persona, rate limit, connectors
data/                      Association files, loaded at runtime from DATA_DIR (not committed)
public/                    Static assets and the built knowledge chunks
Dockerfile                 Advisor page image
Dockerfile.web             React console image
docker-compose.yml         Page + console (+ the webhook service under a profile)
requirements.txt           Python dependencies
```

## Known limitations

- No authentication on the page or the console: anyone with the URL can chat and upload
  knowledge. Put them behind a proxy, or keep the Space private.
- The Chroma store lives in `.local_store/`; inside Docker it survives restarts only through
  the `agripulse-store` volume.
- The rate limiter is per process, so a restart clears it and replicas do not share it.
- Webhook handling assumes one instance; there is no shared queue between replicas.
- `python_backend/` reads its Gemini key at import time, so it needs `GEMINI_API_KEY` set
  before it starts, unlike `app.py`.
