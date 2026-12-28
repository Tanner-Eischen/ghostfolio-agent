# Ghostfolio Agent

Ask questions about your Ghostfolio accounts and holdings. The model chooses tools, the app checks the numbers against the latest records, and the chat shows what passed. Try the recorded example where the model guessed **one MSFT share** and a fresh lookup returned **three**.

[Follow one answer](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html) · [Compare three models](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html#models) · [Read the RC5 evaluation](docs/evaluations/rc5/REPORT.md) · [Installation checks](docs/INSTALL_CHECK.md)

## Try it in Docker

1. [Download RC5 (ZIP)](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.5.zip) and extract it, or [download the main branch](https://github.com/Tanner-Eischen/ghostfolio-agent/archive/refs/heads/main.zip). The upstream Ghostfolio submodule is optional.
2. Start Docker with **Compose 2.24 or later**. Open a terminal in the extracted folder containing `docker-compose.yml`.
3. Run one command.

```sh
docker compose up --build
```

Open [localhost:3000](http://localhost:3000) when both services are healthy. The first build downloads dependencies. The demo needs no account, API key, `.env` file, Git history, Python or Node installation. Select **Portfolio total $180** and expect **Claim rejected**. Select **AAPL share price $180** and expect **Claim accepted**. The local app runs the verifier on each click. Open the execution lab for the recorded tool calls, model comparison and exact evidence. The lab works offline once downloaded. The [recorded example](docs/evaluations/replay/after-rc3.json) contains the same four decisions without running the checker.

![Guest demo showing why the checker rejects a $180 portfolio balance](docs/images/ghostfolio-demo.png)

Stop with Ctrl+C or `docker compose down`. Your local owner sessions and saved evaluation reports stay in the `ghostfolio-data` volume. Use `docker compose up -d` to restart. Keep that volume private.

## Owner setup

The demo is available before sign-in. Personal mode connects to an existing Ghostfolio instance. This project does not install Ghostfolio or import brokerage credentials.

Copy `.env.example` to `.env` beside `docker-compose.yml`. Use `Copy-Item .env.example .env` in PowerShell or `cp .env.example .env` on macOS and Linux. Keep this file out of Git. Restart after changes with `docker compose up -d --force-recreate`.

| Server setting | Purpose |
| --- | --- |
| `API_ACCESS_TOKEN` | Generate a random token of at least 32 characters in your password manager. Enter only this token under **Owner or member sign in**. The browser retains it in this tab. |
| `USE_MOCK_DATA=false` | Use personal Ghostfolio data. The default `true` keeps the workspace in sample mode. |
| `GHOSTFOLIO_API_URL` | Base URL of Ghostfolio, without `/api`. See networking below. |
| `GHOSTFOLIO_ACCESS_TOKEN` | Ghostfolio’s own access token. Keep it on the backend. |
| `OPENAI_API_KEY` | Optional for connection checks. Required for personal analysis and free-form chat with the default provider. Chat may incur charges. |
| `GHOSTFOLIO_BASE_CURRENCY` | Optional three-letter fallback when the user endpoint cannot supply the base currency. Use the actual base currency, never an instrument’s quote currency. |

Choose **Verify connection**. The backend authenticates afresh, checks the portfolio response and discards it. The result gives a status and next step. Without a model key this is the only personal-data operation available. A rejected Ghostfolio token does not sign you out of the app. The installation check uses a real Ghostfolio 3.107.0 server with disposable accounts and fictional holdings. Both the host gateway and a shared Compose network worked in Docker on Ubuntu under WSL2.

**Privacy.** Chat sends questions, conversation history and relevant tool results such as holdings and balances to the configured model provider. Server-side history can include tool results. Tracing is off by default. Enabling it can also send this information to LangSmith. Use one server worker and keep the ports local. The default configuration has one owner. For a small trusted group, [configure separate credentials and session stores](docs/OPERATIONS.md#optional-private-members). Generated tool execution is disabled by default.

### Networking and troubleshooting

- **Ghostfolio on the host** — use `http://host.docker.internal:3333` from Compose if Ghostfolio publishes that port. A native backend on the same host can use `http://localhost:3333`.
- **Separate Compose project** — use the published host port as above, or attach the backend to the existing Ghostfolio network. Find its actual name with `docker network ls`, run `docker network connect NETWORK_NAME "$(docker compose ps -q backend)"` and use the Ghostfolio service name and internal port, for example `http://ghostfolio:3333`. Reconnect after recreating the backend container. For a persistent setup declare the external network in a Compose override.
- **Port in use** — set `FRONTEND_PORT=3011` and `BACKEND_PORT=8011` in `.env`, restart Compose and visit [localhost:3011](http://localhost:3011).
- **Checker unavailable** — run `docker compose ps` and `docker compose logs backend`. Try [the public health endpoint](http://localhost:8000/health). Health is independent of Ghostfolio connectivity.
- **Owner sign-in unavailable** — check the token length and server restart. The private API, including `/docs` and `/openapi.json`, requires an `Authorization: Bearer …` header. For example, with the token exported in the shell, use `curl -H "Authorization: Bearer $API_ACCESS_TOKEN" http://localhost:8000/openapi.json` and import the response into your API client. Opening a protected URL in a new tab alone does not set the header.
- **Unexpected amounts** — check the selected account, date, currency and cash treatment in Ghostfolio. The assistant separates investments and cash from net worth. Missing evidence can result in a partial answer. Important amounts still need independent review.

## What changed in RC5

A model once put `MSFT` on one line and `7.5 shares` on the next. The checker rejected both that answer and a second, correct answer for 19 shares. It now checks adjacent ticker and quantity lines against a unique holding in the requested account. [Replay the original cases](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=heldout&case=split#models). The regression test also swaps the portfolios and requires both mismatches to fail.

For a clear balance, quantity, return or quote request, the app offers the relevant evidence tool first. If the model skips it, the app can make a single independent read from the original question. It checks the result and labels who made the call. [Compare a missing quote across three models](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-lab.html?panel=controls&case=partial#models).

On the same 75 synthetic trials, the final answer matched the key **70/75** times in RC5 and **46/75** in RC4. The app obtained correctly scoped evidence in 62 of 63 lookup requests. The model supplied that evidence without an app retry in 40. These are repeated regression cases. [See failures, model-specific results and methodology](docs/evaluations/rc5/REPORT.md).

## Evidence and observability

- A typed `report_facts` submission binds a number to an observation, field, currency or unit and, where relevant, a symbol, account and period. The server renders validated fields. Models that reply in prose still use the existing verifier.
- The chat records actual model, tool and verification timings, token usage across calls, and evidence references for structured answers. See [data handling, limits, monitoring and rollback](docs/OPERATIONS.md).
- The [RC4 baseline](docs/evaluations/rc4/REPORT.md) used six controls, 16 originally held-out synthetic questions and three repeated controls per model. Compare the same question with no tools, access to tools, the first verification decision and the final answer. The latter three stages share the same generation. The earlier 240-attempt score below belongs to RC3.

## Earlier RC3 study

If a question refers to an account without identifying it, the assistant asks which account to use before it can read portfolio data. The release grader checks the full answer, handles Markdown around quantities and checks extra holding values against the fixture. The [published RC2 study](docs/evaluations/rc2-live/REPORT.md) retains its original grades.

## Latest live evaluation

RC3 matched the revised answer key on **238/240 attempts (99.2%)**. It asked which account to use on 12 of 12 unspecified-account requests. The study used 40 familiar synthetic scenarios, each repeated six times on AI Horde with `koboldcpp/Qwen4-35B-A3B`.

| Live responses | Original grader | Revised grader |
| --- | ---: | ---: |
| Archived RC2 | 226/240 | 239/240 |
| New RC3 | 226/240 | 238/240 |

The grading changes explain most of the difference between the original RC2 headline and the latest score. Compare releases within a column to keep the scoring rule constant.

[Full report and limitations](docs/evaluations/rc3-live/REPORT.md) · [Inspect the account checks](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc3-live.html#account) · [Download the records](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc3-live-evidence.zip)

## Earlier RC2 live evaluation

The published RC2 app matched the fixed answer key on **226 of 240 attempts (94.2%)**. All 40 synthetic scenarios ran six times using `koboldcpp/Qwen4-35B-A3B` on AI Horde. The score covers the full application, including tool lookups, verification corrections and restored history. These scenarios were also used during development.

[Results and limitations](docs/evaluations/rc2-live/REPORT.md) · [Inspect the answers](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live.html) · [Download the records](https://tanner-eischen.github.io/assets/downloads/ghostfolio-rc2-live-evidence.zip)

## What the tests measure

The assistant can inspect portfolios, risk, current quotes, price history, trending crypto, transactions and compliance. The verifier checks supported English claim formats and can miss or misclassify other phrasings. A verification score is a heuristic.

| Check | What the result means |
| --- | --- |
| [Four fixed checks](docs/evaluations/replay/after-rc3.json) | Decisions on scripted claims using the real verifier. A rejected false claim is a passing test. |
| [Application suite](evals/application/README.md) | Scripted tool calls, synthetic providers, authenticated chat and restored history. The script is told which tool to call. |
| [Offline benchmark](evals/benchmark/README.md) | Comparison of two deterministic policies with injected errors. |
| [RC3 live study](docs/evaluations/rc3-live/REPORT.md) | 240 fresh attempts with the account fix, plus both graders applied to RC2 and RC3. |
| [RC2 live study](docs/evaluations/rc2-live/REPORT.md) | All 240 fresh attempts used the downloadable RC2 build. |
| [Earlier comparison](docs/evaluations/cloud-qwen/REPORT.md) | A separate 240 attempts split between the original app and RC1, followed by an offline recheck of the recorded drafts. |

## Verify a real connection without sharing an account

With Docker running and Python 3.11 or later on the host, run `python scripts/check_ghostfolio_install.py`. This builds the backend and starts an isolated Ghostfolio 3.107.0 stack with PostgreSQL and Redis. It registers a disposable user, verifies empty and populated accounts, and checks cash, share counts, fees and losses against known inputs. It publishes no ports, uses no model and removes its test services and volumes on exit. Your own Ghostfolio credentials are unnecessary.

## Developer setup

The tested developer environment uses Python 3.12 and Node 24. Create and activate a virtual environment, then run the backend from the repository root.

```sh
python -m pip install -e ".[dev]"
python -m uvicorn src.api.routes:app --host 127.0.0.1 --port 8002
```

On Windows, `.\scripts\run_backend.ps1` can create the virtual environment and start the backend. In another terminal start the React interface at [localhost:5173](http://localhost:5173).

```sh
cd frontend
npm ci
npm run dev
```

Run the following from the root with development dependencies installed. Choose a fresh output directory each time.

```sh
python -m pytest -q
python -m evals.run_evals --validate
python -m evals.application --output evals/results/release-check --publish
python -m evals.benchmark --repetitions 2 --require-candidate-pass --fail-on-regression
```

**Run free checks** in the developer workspace starts a separate scripted process. Live model trials are CLI-only. In `frontend/` run `npm run lint`, `npm test` and `npm run build`. For the browser check, start Compose, install Chromium with `npx playwright install chromium` and run `node scripts/release.mjs` in `frontend/`.

## Earlier work

The [November prompt comparison](docs/REAL_MODEL_COMPARISON_2026-11-16.md), [archived offline comparison](docs/evaluations/offline-demo-2026-11-16/REPORT.md), [deployment guide](docs/DEPLOYMENT.md), Streamlit interface and coursework documents describe earlier builds. The previous Railway deployment was removed. The supported local interface is React with FastAPI.

[MIT license](LICENSE)
