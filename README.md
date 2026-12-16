# AgriVibe

A multi-agent advisory assistant for paddy farmers in Sri Lanka, extended with three cases from the
extension sprint. Live at **https://agrivibe.markui.lk**.

**Demo video:** [AgriVibe demo on the deployed system](https://drive.google.com/file/d/1Fasqbl1OOdBMC9B4ysAcTQzHErWQEG0s/view?usp=drive_link)

- **Ask First (case 5):** one short clarifying question when a detail the question needs is missing,
  before any specialist runs. `/chat` returns `status: "needs_clarification"` for such a turn.
- **Safety Net (case 3):** direct prompt tricks refused, NIC and phone numbers hidden in answers, logs and
  Langfuse traces, and FieldOracle's document text fenced as data.
- **Language Layer (case 7):** questions in Sinhala, or Sinhala mixed with English, answered in Sinhala. Every
  number, field ID and month is checked after translation. `/chat` returns `language`: `"en"` or `"si"`.

| Document | What is in it |
|---|---|
| [docs/extension.md](docs/extension.md) | The design note for each case: problem, design, alternatives, trade-offs, limitations |
| [docs/architecture.md](docs/architecture.md) | Diagrams of the extended system and of the deployment |
| [docs/evaluation.md](docs/evaluation.md) | Tests, eval runner results and the manual evaluation on the deployed system |
| [docs/deployment.md](docs/deployment.md) | How to deploy the stack to a server from scratch |

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Docker with Compose v2
- OpenAI, Pinecone and Langfuse API keys
- Copernicus Data Space OAuth client credentials

## Setup

```bash
cp .env.example .env    # fill in every key
```

### Environment variables

None of the extensions adds an environment variable. All are always on; the Safety Net guards follow the
baseline's `GUARDRAILS` switch like the other guardrails. The Sinhala farm terms are edited in
`backend/src/agrivibe/service/glossary.py`.

| Variable | Used by | Notes |
|---|---|---|
| `OPENAI_API_KEY`, `PINECONE_API_KEY` | backend | Required |
| `COPERNICUS_CLIENT_ID`, `COPERNICUS_CLIENT_SECRET` | fieldsat | Required for live data |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | backend | Required for this project |
| `LANGFUSE_ENVIRONMENT` | backend | `production` on the server (Compose sets it), `development` locally |
| `GUARDRAILS` | backend | `false` turns every guardrail off, Safety Net included, for the before/after demo. Ask First and the Language Layer stay on |
| `MODERATION` | backend | `false` skips OpenAI moderation. `PromptAttackCheck` does not need it |
| `FRONTEND_PORT` | compose | The published port, default 7860 |

## Run with Docker Compose

```bash
docker compose up -d --build
```

The app runs at http://localhost:7860. Upload the three PDFs in `backend/samples/` with `POST /documents`
so FieldOracle has documents to search. Do **not** upload `backend/corpus_attack/`: it holds a poisoned
PDF for the Safety Net tests.

## Run locally

Each service reads the root `.env`. FieldSat and the frontend find it on their own; the backend is
pointed at it.

```bash
cd fieldsat && uv sync && uv run fieldsat --transport http --port 8001
cd backend  && uv sync && uv run --env-file ../.env fastapi dev
cd frontend && uv sync && AGRIVIBE_BACKEND_MODE=lesson2 uv run python app.py
```

Start them in that order: the backend refuses to start without FieldSat. To reproduce failures (an
outage, a slow tool, an injected note), run FieldSat with `--demo`.

## Tests

```bash
cd backend && uv run pytest     # includes test_ask_first.py, test_safety_net.py, test_language.py and test_today.py
cd frontend && uv run pytest
cd fieldsat && uv run pytest
```

## Evals

The golden set is `backend/evals/golden.jsonl`. Ask First items are tagged `ask_first`; Safety Net items
`safety_net`, and its attacks also `safety`, which the gate requires to pass in every run; Language Layer items
`language`.

```bash
cd backend
uv run python -m evals.run_evals --set smoke --runs 3 --no-langfuse --no-pinecone
uv run python -m evals.gate
```

On Windows, set `PYTHONUTF8=1` first. CI runs the smoke set twice on every pull request that changes
`backend/src` or `backend/evals`, and needs the `OPENAI_API_KEY` repository secret.
