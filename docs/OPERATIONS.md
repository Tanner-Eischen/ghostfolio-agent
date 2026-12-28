# Operating Ghostfolio Agent RC5

The default deployment listens locally and has a single administrator. The free demo runs without credentials. Chat requires a server model key. The free public inference path is restricted to fictional evaluation cases.

## How a turn works

1. Authentication selects a workspace. Neither the session ID nor the body’s user ID can select an account. An unspecified account gets a clarification without a portfolio read.
2. LangGraph has seven core tools. For a recognized direct read it offers only the matching evidence tool on the first model call. Model context includes the last 12 conversational messages and current results. Old raw tool messages and selected fields such as provider display names and notes are omitted. Questions, prior answers, symbols and balances can still reach the model. Never put secrets into chat.
3. A model can finish a numeric answer with `report_facts`. Pydantic rejects unknown fields, numeric strings, non-finite values and empty submissions. The server resolves each proposed field against a unique observation from this turn, checks scope, currency, units, timestamps and periods where applicable, then writes the text itself. A model that sends prose still goes through the financial verifier. This compatibility path has less structure and can miss errors.
4. The verifier runs before delivery. A missed lookup can trigger one independent read under the rules below. A missing quote can produce a partial answer where evidence supports one. The app checks any replacement again. The saved session contains the visible answer, verification decision, tool evidence and timing metadata. Heuristic confidence is not a probability.
5. Open **How this answer was checked** in chat to inspect the draft decision, evidence fields where available, timings and usage. A callback measures each model and tool operation. Verification has its own timers. Calls can overlap. Wall time also includes orchestration. A missing usage count stays marked as missing. Cost estimates use the static rates in `src/utils/usage_tracker.py`, exclude provider-specific discounts and are not invoices.

## Evidence routing and multiline answers

A typed read plan is built from the question, separately from the model's text. It supports direct first-turn questions about a portfolio total, a balance with an explicit account ID, a single holding's share count, YTD/MTD/WTD percentage performance or a current quote for up to eight explicit tickers. Unscoped share-count follow-ups can use earlier questions for intent, never earlier values as evidence. Other multi-turn requests, complex comparisons, recommendations and historical questions remain on the general route. The automatic path deliberately recognizes a limited set of English requests and uppercase tickers.

The first SDK request specifies one tool and requests that tool by name. The anonymous AI Horde adapter sends the restricted tool list. It omits forced tool choice and records the tool names sent. A provider can still answer without calling a tool. Before a routed read reaches a provider, the app checks that the name and arguments match the planned symbols, account and timeframe. A placeholder cannot turn a named account into a global read.

When the model skips the lookup or supplies arguments rejected before a read, the app can issue one 20-second, read-only request. It uses the planned arguments, never code or tool syntax in the model's text. A real outage does not trigger a duplicate read. Where possible, the server builds typed claims from the resulting observations and verifies them again. A missing or stale quote has no current numeric claim. An ambiguous account requires clarification before any lookup. The execution record marks each tool event with `origin` set to `model` or `app`. An app-supplied read does not count as a successful model tool choice.

A two-line share row must be adjacent, use shares or units, and match a unique holding within scope. The parser rejects unmatched headings, gaps, duplicate holdings and mismatched amounts. A genuinely empty position with zero quantity, value and weight does not imply that portfolio weights should add to 100%. The exception requires a zero portfolio total and zero cash.

[RC5 study and paired comparison](evaluations/rc5/REPORT.md) · [Recorded cases](evaluations/rc5/records.zip)

## Optional private members

For a small group that trusts the same server administrator, give each member a different app token and a different Ghostfolio account on the same server. Use a password manager for long random app tokens. Keep all settings in the backend environment. One private entry in `.env` looks like this after replacing both placeholders.

```dotenv
WORKSPACE_USERS='{"alex":{"access_token":"<unique app token of 32 or more characters>","ghostfolio_token":"<their Ghostfolio token>","base_currency":"USD"}}'
```

Set the owner token, shared Ghostfolio URL and model key as in the README. Currency is an optional fallback. Restart the service after a change. A member enters only their app token on the sign-in screen and verifies their connection. The API allows chat, portfolio reads, connection setup and that member's sessions. Without a model key they can only sign in, view setup and check connectivity. They cannot enable developer features, configure the app, connect repositories, run evaluations or read other sessions. Member tracing is disabled. The operator owns the model key and pays any provider fees.

There is a limit of 32 configured members. This is a single-process deployment for a trusted group. It has no public registration, federated sign-in, per-user billing, distributed locks or high availability. Do not expose it as an open Internet service. Keep the data volume private and use protected transport for remote access. Server administrators can read stored data. Existing JSON records migrate on first open to each workspace's SQLite database. Index and messages are written together. Legacy files stay intact for rollback. Deleting a session removes its active database row, leaving any prior backups or legacy copies. The 24-hour memory eviction does not erase disk history. Credential rotation can create a new workspace directory. Review and retire old copies under your own retention rules.

## Failure handling and verification

- `GET /health` checks the application process. Use **Verify connection** for actual Ghostfolio connectivity. A healthy process does not certify model or data-provider availability.
- The authenticated owner endpoint `GET /metrics` exposes recent chat latency, count and the initialized owner model guard. Its counters reset on restart. Check `model_service.state`, `timeouts`, `rejected` and `latency_p95_ms`. The service limits the model graph to four active runs per workspace, a 90-second graph budget, 12 graph steps and a 30-second model request timeout with one SDK retry on retryable errors. A separate recovery lookup can take up to 20 seconds. Waiting on the same conversation lock is outside the graph deadline.
- Three consecutive transient provider failures open the circuit. During the next 30 seconds the app returns an availability message. One probe can then close the circuit on success. A capacity rejection or outage is never evidence for a zero balance. The live study injects its own public transport with retries and no production credentials.
- Run `python scripts/load_probe.py` for 40 local ASGI requests with four concurrent sessions and a scripted model. The probe requires every answer to match a read back from storage. [Recorded RC5 results](evaluations/rc5/load.json) describe one machine, including local contention. They do not measure Internet throughput or live model latency.
- Before release, check `python -m pytest -q`, `python -m evals.application --output evals/results/check`, and the frontend lint, test and build commands. CI also builds from a checkout and a ZIP, checks the guest flow in a browser, and uses disposable accounts on an isolated Ghostfolio server. The offline replay test regenerates the viewer and recomputes the published scores. An incomplete panel, changed answer key or unaccounted model call fails that check.

## Upgrade and rollback

Stop writes and back up the entire Docker volume and protected configuration before migrating. Use a consistent volume snapshot with the service stopped. Start the new build with the same Compose project name and volume. Confirm the demo rejects a share price used as a total, verify the Ghostfolio connection, then inspect a saved conversation and check isolation before admitting members. If checks fail, stop the new containers, retain the failed volume for diagnosis, restore the pre-upgrade snapshot to a separate volume and start the [previous release](https://tanner-eischen.github.io/assets/downloads/ghostfolio-agent-0.2.0-rc.4.zip) with the original owner configuration. RC4 uses SQLite and supports member workspaces, but its chat viewer lacks lookup attribution. Preserve any newer data separately. Do not use `docker compose down -v` to roll back.
