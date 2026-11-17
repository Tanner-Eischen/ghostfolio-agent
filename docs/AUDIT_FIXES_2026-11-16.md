# Audit fixes — 2026-11-16

This change addresses all 13 numbered findings in [the original audit](AUDIT_2026-11-16.md), plus the dependency advisory and related integration failures exposed by regression tests. The original audit remains a record of revision `c467c12`; it describes the pre-fix behavior.

## Resolution and regression coverage

| Audit finding | Change | Regression evidence |
| --- | --- | --- |
| 1. Anonymous access | Fail-closed single-owner bearer authentication on private routes, constant-time token comparison, shared request and expensive-operation limits | `tests/test_api/test_security.py`: anonymous reads/mutations, missing configuration, wrong token, short token, forwarded-header and limit-reset tests |
| 2. Server-file disclosure | Explicit local-root allowlist and Git marker; shared file policy rejects hidden/sensitive files, symlinks, traversal, and oversized input; same policy applies to analysis and file trees | `tests/test_api/test_repo_security.py` |
| 3. Chat XSS | ReactMarkdown with raw HTML disabled | `frontend/src/pages/AgentWorkspace.test.tsx`: safe user/model/history rendering in a simulated DOM |
| 4. Invented live prices | Yahoo/CoinGecko live failures raise typed errors; only explicit mock mode produces synthetic data, with provenance exposed; fixed live cache calls and per-symbol Yahoo requests | `tests/test_api/test_data_integrity_regressions.py`: HTTP/transport failures, successful provider parsing/caching, observation timestamps, mock labels |
| 5. Mutated allocations | Independent mock/cache holdings and account-specific results | Same data integrity suite: full portfolio → account → full portfolio remains unchanged |
| 6. Wrong account totals | Provider-filtered account positions using `accounts=<id>`; valid empty accounts remain zero, invalid accounts fail explicitly; no position reconstruction from incomplete activity history | Same suite: shared ticker across two accounts, empty and invalid accounts, exact query parameters |
| 7. Duplicate/resurrected history | Removed LangGraph checkpoint duplication; disk history is the source of truth; current-turn tool extraction; shared per-store session coordination survives model replacement and invalidates cleared in-flight turns | `tests/test_agent/test_session_regressions.py`: real LangGraph with local fake model, restart/clear, concurrent turns, replacement-agent clear race, old-tool exclusion |
| 8. Signed numeric claims | Preserve signs and units; convert only known fractional return fields for explicit percent claims; wrong numeric claims fail verification; explanatory parentheses remain positive | `tests/test_verification/test_audit_regressions.py`, `test_numeric_units.py` |
| 9. Generated-tool registration | Recognize async AST nodes, reject forbidden imports, register static proxies without importing supplied source; execution only through explicit restricted Docker sandbox | `tests/test_tools/test_generated_security.py`, API registration/dispatch test in `test_audit_contracts.py` |
| 10. Replies in wrong chat | Abort and generation guards for pending replies, history loading, chat changes, and unmount | `frontend/src/pages/AgentWorkspace.test.tsx` |
| 11. Lost evaluation evidence | Complete typed result serialization, nullable unmeasured hallucination rate, honest `completed` status after the awaited run, no redundant frontend polling | `tests/test_api/test_audit_contracts.py`, `frontend/src/pages/VerificationEvals.test.tsx` |
| 12. Inert verification controls | Validated shared configuration; stage switches control execution; existing pipelines read current saved settings; evaluations use their explicit configuration; unscored confidence is null | `test_audit_regressions.py`, config round-trip endpoint test, eval runner tests |
| 13. Hidden verification signals | Active and restored chats retain/display failures, escalation, confidence, and tool names; historical messages without metadata are explicitly unverified | API history/serialization tests and frontend chat tests |

Related fixes: verification never fabricates source evidence from the answer itself; a disabled verification pipeline does not report success; generated-tool changes refresh the API's actual agent and the execute endpoint resolves current tool proxies. Numeric fact checks require every numeric claim to match rather than allowing one wrong claim among four correct ones. Confidence remains a heuristic, not proof of financial accuracy.

## Required configuration

1. Generate a random owner token with `python -c "import secrets; print(secrets.token_urlsafe(32))"` and set `API_ACCESS_TOKEN` on the backend. Minimum length is 32 characters. Enter the token in the frontend sign-in form; it is retained for the current tab and cleared on sign-out or authentication failure. Never put it in a frontend build variable.
2. Private routes return 503 until a token is configured, and 401 for absent/invalid credentials. `/health` and CORS preflight remain public. API documentation requires bearer authentication too.
3. Keep one trusted owner and one backend worker per deployment. Every authenticated request has that owner's access. Session coordination and request limits are process-local; this is not a multi-user authorization or distributed-storage implementation.
4. Set `REPO_ALLOWED_ROOTS` to comma-separated absolute approved directories only if local repository attachment is needed. It is disabled by default. Secret files remain inaccessible even under approved roots.
5. Use `USE_MOCK_DATA=false` only with configured live providers. Live outages now produce unavailable/error results rather than demo values.

## Generated-tool sandbox

Registration validates and stores a definition and constructs a static proxy. It does not execute Python in the backend. Existing generated templates remain implementation stubs until their logic is supplied.

Build the dedicated image on a host with Docker:

```sh
docker build -f Dockerfile.generated-tool -t ghostfolio-generated-tools:local .
```

Then set `GENERATED_TOOL_EXECUTION_ENABLED=true` and, if necessary, `GENERATED_TOOL_IMAGE`. The backend must have the Docker CLI and access to a suitable dedicated daemon. Ordinary Railway/backend containers do not automatically supply that daemon. Execution fails closed when disabled or unavailable; there is no local-Python fallback.

Each invocation uses a non-root, read-only container, no network, no host mounts or forwarded secrets, dropped capabilities, no-new-privileges, memory/CPU/process/file-descriptor limits, bounded temporary storage, 64 KiB input/output limits, and a 15-second execution deadline with container cleanup. Repository context and host credentials are deliberately not mounted into generated tools. Docker isolation still depends on the host/container runtime; static code validation is not treated as a sandbox.

The dedicated CI job builds the image and exercises synchronous and asynchronous tool execution. It requires Docker availability rather than silently skipping. Locally, the equivalent integration tests skip only when the engine/image is unavailable.

## Verification results

Final combined checks on the finished source:

- Backend: **586 passed, 6 skipped**, **69% statement coverage** (audit baseline: 468 passed, 4 skipped, 60%). Four real-model tests skipped without an API key; two real-Docker sandbox tests skipped without the engine/image. The suite still emits 894 warnings, predominantly existing datetime deprecations. Local log: `scratch/audit/final-pytest.txt`.
- Frontend: **14 tests passed** across four files; ESLint and TypeScript/Vite production build passed.
- Dependency audit: **0 vulnerabilities** with `npm audit --audit-level=moderate`, including development dependencies.
- Backend documented lint (`E9,F63,F7,F82`, also run over `evals`) passed. Full configured Ruff checks passed on the new security, coordination, sandbox, and regression modules, plus the changed agent/verification implementation.
- Independent review found and verified fixes for the replacement-agent clear race and generated-tool refresh/dispatch integration. Regression tests cover both.

The documented backend lint gate remains syntax/undefined-name checking. The broader configured Ruff policy has 179 findings remaining (the audit baseline was 190), chiefly pre-existing style/import cleanup; this work does not claim the entire repository passes that broader policy. Newly added security, coordination, sandbox, and regression modules were checked with the full configured rules.

No browser or platform UI was accessed. Frontend tests use a simulated DOM. No real model calls, account credentials, deployment, or live-portfolio acceptance tests were performed. Actual Docker sandbox execution and container builds could not be verified locally because the Docker engine was unavailable. The CI workflow was updated, but has not been pushed or observed running.

Longer-term audit recommendations—transactional/distributed persistence, dependency locking, splitting the large routes module, and removing inactive pages—remain separate maintenance work, rather than numbered bug fixes.
