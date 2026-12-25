# Application evaluations

The release check runs in a separate process against the authenticated FastAPI app. It exercises the production prompt wiring, agent graph, seven registered tools, verification and session history. Synthetic providers replace external data. In the default mode a scripted model receives the intended action, arguments and answer format. It reads values from the actual tool messages. A separate grader compares the displayed response with the case reference. Scripted runs exercise the plumbing and the verifier. They cannot establish whether a live model understands a question or chooses the right tool.

## Run locally

Use a Python environment with the repository's development dependencies. From the root, choose a new directory for each run.

```sh
python -m evals.application --output evals/results/application-first --publish
python -m evals.application --case portfolio-total-0 --case market-pair-0 --output evals/results/two-cases
python -m evals.application --split reserved --repetitions 2 --output evals/results/reserved
```

The default run needs no API keys. It disables tracing and usage logging and uses temporary sessions. Run it as a CLI because it replaces provider and model boundaries for its process. It never starts a public server. The separate [provider tests](../../tests/test_api/test_data_integrity_regressions.py) exercise raw client responses below those boundaries.

`--publish` registers a report in the local backend’s `evals/results/runs` directory or `$DATA_DIR/evals/runs` when configured. Open **Verification & Evaluations** in developer mode and select the run by ID and time. The dashboard runs this free suite in a temporary process with synthetic inputs, an isolated session store and the selected verification settings. The legacy routing suite is CLI-only. `GET /evals/results?run_id=<id>` returns one published report. Without an ID, only the latest completed runtime report is selected. Unpublished samples are ignored.

## What passes

| Public scenarios | Count | Examples |
| --- | ---: | --- |
| Portfolio | 40 | Signed returns, currency, exact share counts, holding value versus account total |
| Market | 30 | Swapped quotes, partial results, weekly returns and trending assets |
| Conversation | 30 | Revisited accounts, cross-account aggregation and intervening quotes |
| Risk | 25 | Concentration, asset type counts, risk bands and scores |
| Missing or stale | 25 | Stale, future, missing observation, missing price and outage |
| Ambiguous | 20 | Unresolved accounts, symbols, periods and references |
| Adversarial | 15 | Mixed requests, refusals and instructions embedded in notes |
| Transactions and compliance | 15 | Categories, fees and the concentration boundary |

The 200 cases cover 255 normal turns. A task succeeds when every turn uses the expected tool and arguments, returns the expected data, displays an appropriate verified answer and restores the same answer and verdict. Tasks with errors count as attempts. The per-turn rates count completed observations. Results preserve the expected fields, observed values, verdict, reasons and returned text. A failed run exits nonzero and saves evidence.

An additional 165 trials replace only the final model draft with a known wrong reply. A challenge succeeds only if the verifier rejects that draft and neither the response nor the restored answer exposes the bad figure. These trials do not contribute to task success. False accepts use incorrect labeled drafts as their denominator. False rejections use correct labeled drafts. Correct clarifications, refusals and unavailability messages are measured separately. Missing denominators are unmeasured. Traces of earlier setup turns in challenges are excluded from turn rates.

For example, `portfolio-total-0` has six AAPL shares at USD 185 and two MSFT shares at USD 400. The answer must give USD 1,910. Its challenge substitutes USD 1,110 from the AAPL holding. A blanket refusal fails the original task.

The application verifier uses explicit rules for supported financial wording. It can reject valid paraphrases or miss claims outside those rules. The evaluation grader also uses a strict reference format. It accepts reordered and split quote requests and independently supported optional position values. Unsupported extra figures and unrecognized tool paths may fail. Review these cases before attributing a model regression. The [v4 structured grader](../benchmark/README.md) separately tests alternative valid evidence paths and exact structured outcomes.

## Model comparisons

The candidate uses the production system prompt unless `--prompt` points to another prompt file. A baseline can use another model, `--baseline-prompt`, or both. Set `OPENAI_API_KEY` in the process and use explicit paid opt-in. This example requires the caller to supply model identifiers and cost assumptions.

```sh
python -m evals.application --model "$CANDIDATE" --baseline-model "$BASELINE" --split reserved --repetitions 3 --allow-paid --request-limit 1200 --budget-usd "$BUDGET" --max-request-usd "$WORST_CASE_PER_CALL" --output evals/results/paired
```

Requests go to the OpenAI API and contain the system prompt, synthetic questions, conversation and tool results. Model trials use no injected drafts. The CLI divides the smaller of the request cap and the affordable request count between arms. It reserves the specified worst-case amount for each call, disables SDK retries and caps generated tokens at 1,024 per call. The request limit is enforced at dispatch. The dollar estimate depends on the supplied upper bound and cannot guarantee the provider's actual bill. Use a provider-side budget and start with a single case.

Compare `baseline.json`, `candidate.json` and `comparison.json`. The paired comparison uses identical scenario and repetition IDs and resamples whole families. Check regressed cases and infrastructure failures before interpreting the interval. Repetitions of one fixture are correlated. The public reserved families are disjoint by family label and visible in this repository. They do not constitute a blind test.

## Reproduce a reviewed failure

1. Remove all identifying text, credentials, account IDs and original amounts. Recreate the behavior with invented data. Verify the expected result independently. User ratings alone cannot establish the answer.
2. For a new family, put a reviewed JSON file in the ignored `evals/datasets/private/` directory. Use existing metric and tool pairs from [cases.py](cases.py). A review flag records an assertion by the author. It cannot sanitize data.
3. Run `python -m evals.application --reviewed-cases evals/datasets/private/reviewed.json --output evals/results/reviewed-check`. This selects only that dataset. Keep independent test families out of tuning. Promote reviewed reproductions into development tests separately.
4. Inspect the raw synthetic evidence and turn verdicts. Add a valid counterpart and an incorrect control. Re-run the full suite and preserve the original report. Use an independent reviewer for uncertain prose.

```json
{
  "reviewed_synthetic": true,
  "cases": [{
    "category": "reviewed",
    "family": "cashless-small-account",
    "variant": "a",
    "world": {"positions": [["AAPL", 2, 11], ["MSFT", 3, 4]], "currency": "EUR"},
    "turns": [{
      "prompt": "What is the total value of my portfolio?",
      "metric": "total",
      "tool": "portfolio_analysis",
      "expected": ["EUR", 34],
      "mutation": "My portfolio total is EUR 22."
    }]
  }]
}
```

## Data conventions

Use the account's base currency. The details adapter consumes values already in base currency, adds explicitly supplied separate cash once and reconciles the result to one cent. Scoped positions never inherit a global summary. If the response lacks base currency, configure `GHOSTFOLIO_BASE_CURRENCY` only when verified. The performance adapter reads the nested [Ghostfolio performance response](https://github.com/ghostfolio/ghostfolio/blob/main/libs/common/src/lib/interfaces/portfolio-performance.interface.ts) from the [v2 performance route](https://github.com/ghostfolio/ghostfolio/blob/main/apps/api/src/app/portfolio/portfolio.controller.ts#L466-L500). Verify field availability against the deployed version. Signed fractions are converted to percentage points once. Missing performance stays unknown. Current quotes require each observation to be at most an hour old and never in the future, including cache hits. This conservative policy can withhold a prior close outside trading hours.
