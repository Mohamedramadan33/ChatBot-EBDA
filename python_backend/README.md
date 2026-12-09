# AgriPulse backend — retrieval-first Arabic agronomy advisor

FastAPI service over the association's own files: it retrieves the passage that answers a
farmer's question, answers from it, and cites the crop, the axis and the document it came
from. When the files do not cover the question, it says so.

## How it works

```
message ──► router ──► retrieval (hybrid) ──► prompt ──► answer + citations
             │            │
             │            ├─ lexical (BM25, always on, no API key)
             │            └─ vector (ChromaDB + Gemini embeddings, optional)
             └─ only explicit "القائمة" / "تسجيل" enter a flow; everything else is a question
```

**Chunking (`chunking.py`, `agronomy_axes.py`).** Each crop is split into one chunk per
axis — بيئة، بذور، ري، تسميد، مكافحة، حصاد، بعد الحصاد — and every chunk carries the crop,
the axis, the source file and the survey row it came from. Guides are split per heading,
FAQs one chunk per question, videos one per video. A question about irrigation now
retrieves the irrigation passage instead of the whole crop record.

**Retrieval (`rag_pipeline.py`, `lexical.py`, `axis_intent.py`, `evidence_gate.py`).**
Three cheap signals decide what comes back:

* crop intent — the crop the farmer named, matched without the Arabic definite article
  (`المورينجا` matches `مورينجا`), scoping both retrievers to that crop;
* axis intent — the subject of the question, from its own vocabulary
  (`بيتسقى` → الري, `بترش` → المكافحة), lifted in the ranking;
* an evidence gate — a question with neither a crop nor an agronomic subject, and little
  overlap with the files, returns nothing, so the answer layer declines instead of
  answering a price question from a tomato record.

The lexical and vector ranked lists are fused with Reciprocal Rank Fusion, weighted by
chunk kind (a video summary does not outrank the crop's own record).

**Answers (`answers.py`, `persona.py`).** Citations are built in code from the retrieved
chunks, never written by the model. With no chunk above the floors, the reply opens with
"مفيش في ملفات الجمعية سجل يغطي السؤال ده" and labels anything after it as general advice.

## Run it

```bash
pip install -r python_backend/requirements.txt
export GEMINI_API_KEY=...        # optional: without it the service answers by quoting the passage
export META_APP_SECRET=...       # required for any POST webhook
uvicorn python_backend.main:app --port 8000
```

Endpoints: `GET /api/health`, `POST /api/chat` (alias `POST /webhooks/widget`),
`GET|POST /webhooks/whatsapp`, `GET|POST /webhooks/messenger`,
`POST /api/knowledge/query`, `POST /api/knowledge/upload`, `POST /api/google-sheets/sync`,
`POST /api/connectors/sync`, `POST /api/feedback`, `POST /api/feedback/promote` (admin token).

## Measure it

```bash
python3 -m python_backend.eval.build_eval_set     # rebuild the question set from the files
python3 -m python_backend.eval.run_eval           # retrieval + refusals (no API key needed)
python3 -m python_backend.eval.run_eval --answers  # also generate answers (needs GEMINI_API_KEY)
python3 -m python_backend.eval.run_eval --sweep    # grid-search the retrieval floors
```

`eval/questions.jsonl` is generated from the association's own passages: the expected
answer for each question is the source cell, and the expected keywords are substrings
lifted verbatim from it, so no agronomic content is invented by the harness.
`eval/holdout_questions.jsonl` is hand-written in different phrasing, so the numbers are
not inflated by the templates. `run_eval` exits non-zero below `--min-hit-rate`.

## Test

```bash
pip install -r python_backend/requirements-dev.txt
python3 -m pytest python_backend/tests -q
```

## Security posture

* Every POST webhook verifies Meta's `x-hub-signature-256` against `META_APP_SECRET` over
  the raw body. Empty secret → 503, missing or wrong signature → 403.
* No default verification tokens. Unset token → the handshake is refused (503).
* Registrations live in SQLite (`registrations` table), not in a module-level list, so a
  restart or a second worker does not lose them or restart the `BIO-1001` numbering.
* Knowledge promotion needs `ADMIN_PROMOTE_TOKEN`; a farmer's thumbs-up is not evidence.
* `scripts/check_no_private_data.py` fails when a data file, `.env`, credential or
  API-key-shaped string is tracked by git. Install it as `.git/hooks/pre-commit`.
* Data lives outside the repository and is read from `DATA_DIR` at runtime (see
  `data/README.md`).

## Configuration

See `.env.example`. Retrieval floors are `RAG_MIN_SIMILARITY` (vector, default 0.55),
`RAG_MIN_LEXICAL_SCORE` (BM25, default 3.0) and `RAG_TOP_K` (default 6). Calibrate them
with `run_eval --sweep` against your own data before trusting the defaults.

## Unverified

* Real embedding quality: the vector half needs a working `GEMINI_EMBEDDING_MODEL` on the
  account. Run `python3 -m python_backend.scripts.check_embeddings` to confirm the model id.
  All measurements above are from the lexical path.
* Answer quality with a live model: the offline harness scores retrieval and refusals;
  `--answers` scores generated text once a key is present.
