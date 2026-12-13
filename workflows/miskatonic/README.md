# miskatonic

Answer a question about a US public company from what
[Pipeworx](https://pipeworx.io) says about it and about US consumer prices,
and publish only what those sources hold up. Every claim cites the segment
of Pipeworx's answer it came from, Azathoth checks every citation against
the bytes Pipeworx sent, a judge on a different model weighs every claim,
and only the claims both checks support reach the brief. The rest are
listed, with who rejected each and why.

It is named for Miskatonic University, and its library.

## What It Does

Given a company and a question, such as
`{"company": "AAPL", "question": "How did Apple do in fiscal 2026?"}`, it
runs fifteen steps:

1. Two `json_select` steps read the company and the question from the
   request.
2. Five read-only calls to Pipeworx: the company's latest annual revenue
   and net income from SEC filings (`pipeworx_company_facts`, twice), its
   profile from several public sources (`pipeworx_entity_profile`), what
   changed in the last 30 days (`pipeworx_recent_changes`), and the latest
   15 months of the US consumer price index from FRED
   (`pipeworx_fred_get_series`, for `CPIAUCSL`).
3. Five `segment_json` steps, one per answer. Azathoth keeps each answer's
   exact bytes, and the segments made of them, in its content store.
4. A drafter, `openrouter/anthropic/claude-haiku-5.5`, answers the
   question in five to eight claims, each citing the segments it came
   from, from one source or more. Azathoth checks every citation with no
   model involved, and records the checks. The drafter is a small, cheap
   model on purpose: the judge is the stronger one, and the checks are
   there to catch what a cheap draft gets wrong.
5. A judge, `openrouter/google/gemini-4-argon`, a model of another family,
   reads each claim against what it cites and says whether it is
   supported, and why: a claim joining two sources must line up their
   periods and units, and a missing value is never a number. It writes
   nothing of the brief.
6. `publish_brief` keeps a claim only when every citation it makes
   verified and the judge said it is supported. No model decides this
   step.

The result is the brief in Markdown, the published claims with their
sources and the digests of what they quote, and every rejected claim.

## What Each Step Proves

- **A Pipeworx call** proves what Pipeworx answered, and that the tool it
  called is still the one reviewed: Azathoth lists the tool first, and
  refuses to call it if its schemas no longer match the digest its
  definition pins. Your key goes to Pipeworx's gateway as a bearer token,
  read from the environment on each call, and is written nowhere.
- **`segment_json`** proves what was cited. Azathoth computes the bytes of
  the answer itself, keeps them, and refuses an extraction that is not
  made of them, so every segment ID points into bytes it holds.
- **A verified citation** proves the quote is word for word in the segment
  it names, of the answer it names. Azathoth checks it without a model,
  and keeps the check, with the digest of the bytes it quotes.
- **A supported verdict** is the judge's opinion that what a claim cites
  says what the claim says, about this company, for this period, in this
  unit. A quote can be real and the claim still wrong.
- **`publish_brief`** proves the brief holds only claims that passed both.
  It is code, not a model, and lists everything it rejected.

## What It Needs

- Azathoth 1.7.3 or later, with its MCP extra:
  `pip install "azathoth-ai[mcp]>=1.7.3"`, and its standard library, for
  `json_select`.
- Six tools from
  [azathoth-tools](https://github.com/EldritchInc/azathoth-tools), all
  official: `pipeworx_company_facts`, `pipeworx_entity_profile`,
  `pipeworx_recent_changes`, `pipeworx_fred_get_series`, `segment_json`
  and `publish_brief`. [`trust.json`](trust.json) pins each by digest.
- A Pipeworx API key in `PIPEWORX_API_KEY`, and an OpenRouter key in
  `OPENROUTER_API_KEY`, in the environment Azathoth runs in.

## Setting It Up

Give your OpenRouter key a credit limit first, in its settings on
openrouter.ai: $5 covers many runs. Azathoth 1.7 does not cap what a run
spends, so the key's limit is the cap. Keep an eye on your Pipeworx credits
too: each run uses five calls.

Put both keys in a `.env` copied from [`.env.example`](.env.example). Git
ignores `.env`; never commit a real key. Load it into the shell Azathoth
runs in:

```bash
cp workflows/miskatonic/.env.example workflows/miskatonic/.env
set -a; source workflows/miskatonic/.env; set +a
```

Then, with [azathoth-tools](https://github.com/EldritchInc/azathoth-tools)
cloned beside this repository, import the tools and the workflow, and check
that OpenRouter serves both models:

```bash
azathoth tool install-standard
for tool in pipeworx_company_facts pipeworx_entity_profile pipeworx_recent_changes pipeworx_fred_get_series segment_json publish_brief; do
  azathoth tool import ../azathoth-tools/tools/$tool/tool.json
done
azathoth workflow import workflows/miskatonic/workflow.json
azathoth model show openrouter/anthropic/claude-haiku-5.5
azathoth model show openrouter/google/gemini-4-argon
```

## Running It

```bash
azathoth workflow run 4d150000-0000-4000-8000-000000000001 --input '{"company": "AAPL", "question": "How did Apple do in fiscal 2026, and how did US consumer prices move over that year?"}' --sensitivity public
```

The workflow declares its input as a JSON object of a `company` and a
`question`. Azathoth checks every production invocation against that;
`workflow run` is not checked, so give it both. A ticker and a question
about public filings are public, and the workflow takes public data only,
so the run says so: without `--sensitivity`, Azathoth treats a run's input
as internal. Each step prints a line as it starts, and the last line is the
result, with the run's ID. Then:

- `azathoth run show <run ID>` shows every step: what Pipeworx answered,
  the bytes kept, the draft with each citation's check, the judge's
  verdicts, and each model call's tokens and cost;
- `azathoth run annotations <run ID>` prints every verified citation as a
  W3C Web Annotation, naming the bytes it quotes by their digest;
- `azathoth spend --workflow 4d150000-0000-4000-8000-000000000001` shows
  what runs cost, billed and estimated apart.

## An Example Run

This run is of miskatonic 1.0.0, which took a ticker alone and asked
Pipeworx four things, before it answered questions or read consumer
prices. Run `a9008910-6be9-425f-bcbc-406effaba0e8`, for `"AAPL"`, on
December 9, 2026, on Azathoth 1.7.3, took 35 seconds. All eleven steps ran once. The
drafter made 8 claims citing 27 segments, Azathoth verified all 27
citations, and the judge said all 8 claims were supported, so all 8 were
published and none rejected. This is the brief it published; the run's
whole result is in [`examples/aapl.json`](examples/aapl.json).

```markdown
# Apple Inc. (AAPL): fiscal 2026 annual figures and recent filing activity

- Apple Inc. reported annual revenue of 478,834,000,000 USD for the fiscal year 2026 period ending 2026-09-26. [1][2][3][4][5][6]
- Apple's net income for the same annual period ending 2026-09-26 was 132,175,000,000 USD, measured as net income attributable to the parent. [7][8][9][10][11]
- The revenue figure comes from a 10-K filed on 2026-11-03 under accession 0000320193-26-000026. [12][13][14]
- The revenue figure is supported by the SEC alone, and no independent corroboration has been performed. [15]
- Apple's diluted earnings per share for the period ending 2026-09-26 were 8.98 USD per share. [16][17][18]
- Apple's net cash provided by operating activities for the period ending 2026-09-26 was 145,097,000,000 USD. [19][20][21]
- Apple's cash and cash equivalents at carrying value were 36,305,000,000 USD for the period ending 2026-09-26. [22][23][24]
- The changes source records 19 total changes for Apple over a 30-day window starting 2026-11-10. [25][26][27]

## Sources

1. `revenue` s50: "Apple Inc.", sha256:abfb9ed81adb
2. `revenue` s111: "478834000000", sha256:abfb9ed81adb
3. `revenue` s57: "USD", sha256:abfb9ed81adb
4. `revenue` s62: "2026-09-26", sha256:abfb9ed81adb
5. `revenue` s66: "annual", sha256:abfb9ed81adb
6. `revenue` s64: "2026", sha256:abfb9ed81adb
7. `net_income` s108: "132175000000", sha256:b9ab7a204095
8. `net_income` s54: "USD", sha256:b9ab7a204095
9. `net_income` s59: "2026-09-26", sha256:b9ab7a204095
10. `net_income` s63: "annual", sha256:b9ab7a204095
11. `net_income` s57: "Net income attributable to the PARENT — after non-controlling interests are removed.", sha256:b9ab7a204095
12. `revenue` s75: "10-K", sha256:abfb9ed81adb
13. `revenue` s73: "2026-11-03", sha256:abfb9ed81adb
14. `revenue` s71: "0000320193-26-000026", sha256:abfb9ed81adb
15. `revenue` s9: "Supported by sec alone. No independent corroboration has been performed.", sha256:abfb9ed81adb
16. `profile` s54: "8.98", sha256:60140f5dd50d
17. `profile` s53: "USD/shares", sha256:60140f5dd50d
18. `profile` s52: "2026-09-26", sha256:60140f5dd50d
19. `profile` s64: "145097000000", sha256:60140f5dd50d
20. `profile` s63: "USD", sha256:60140f5dd50d
21. `profile` s62: "2026-09-26", sha256:60140f5dd50d
22. `profile` s49: "36305000000", sha256:60140f5dd50d
23. `profile` s48: "USD", sha256:60140f5dd50d
24. `profile` s47: "2026-09-26", sha256:60140f5dd50d
25. `changes` s122: "19", sha256:6732d43d569f
26. `changes` s115: "30d", sha256:6732d43d569f
27. `changes` s116: "2026-11-10", sha256:6732d43d569f
```

Each source ends with the first 12 characters of the SHA-256 of the
answer it quotes, the bytes Azathoth kept: every quote from one answer
shares one.

Nothing was rejected because this drafter wrote nothing its sources did
not hold. The tests in
[`tests/test_miskatonic_run.py`](../../tests/test_miskatonic_run.py) run the
workflow offline on recorded answers with a draft that does: a claim that
Apple holds 3,715 federal contracts, quoted exactly from Pipeworx's
profile, is rejected by the judge, because the contracts went to other
companies; and a revenue figure the filing does not hold is rejected by
its citation.

## What a Run Costs

The example run's two model calls were billed $0.163116 by OpenRouter:
$0.056968 for the drafter (18,134 prompt and 2,070 completion tokens) and
$0.106148 for the judge (23,202 and 667). Nothing was only estimated.
`azathoth spend` keeps billed and estimated cost apart. In Azathoth 1.7.3,
`azathoth run show` labels each step's cost "Estimated Cost" even when it
was billed, so read billed cost from `azathoth spend`.

Pipeworx calls are charged by Pipeworx, against your Pipeworx credits,
and are not in Azathoth's figures; the example run made four, and a run of
1.1.0 makes five. A company with longer answers
than Apple's costs more; no step loops, maps or retries, so a run makes
five Pipeworx calls and two model calls, never more.

## Testing It

`make check` runs this workflow end to end, offline, with no key and no
cost: the document itself, on the tools at the digests
[`trust.json`](trust.json) pins, with Pipeworx replayed from recorded
answers and the two models stood in. It needs azathoth-tools cloned beside
this repository, or wherever `AZATHOTH_TOOLS` names.

## What It Does Not Claim

A verified citation proves a claim's words are in the answer Pipeworx gave,
not that Pipeworx is right. The judge is a model, and can be wrong too; it
is there to catch a quote that is real but does not say what the claim
says, such as a figure from a record about another company. Pipeworx's
profile matches some sections by name, and its answers for Apple have
counted other companies' federal contracts as Apple's: see
[`pipeworx_entity_profile`](https://github.com/EldritchInc/azathoth-tools/blob/main/tools/pipeworx_entity_profile/README.md).

A run's receipts are the records Azathoth keeps in your database: each
step, each answer's bytes, each citation's check, and each call's cost.
They are not tamper-evident. Whoever can write to that database can change
them.
