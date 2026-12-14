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
   supported, and why. A claim joining two sources must line up their
   periods and units, and a missing value is never a number. A claim with
   a citation that did not verify is unsupported. A figure set beside the
   company's own must come from a record that names the company. It writes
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
  `json_select`. The runs below used 1.7.5.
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

Run `f2728378-0a13-41fc-890b-71c38cef9d64`, on December 14, 2026, on
Azathoth 1.7.5, asked about Microsoft:

```bash
azathoth workflow run 4d150000-0000-4000-8000-000000000001 --input '{"company": "MSFT", "question": "How much federal contracting does Microsoft do, and how big is it next to its revenue?"}' --sensitivity public
```

It took 43 seconds, and all fifteen steps ran once. The drafter made 6
claims citing 16 segments, and Azathoth verified all 16 citations. The
judge found one claim unsupported, so 5 were published and 1 was rejected.
This is the brief it published; the run's whole result is in
[`examples/msft-contracts.json`](examples/msft-contracts.json).

```markdown
# Microsoft's federal contract awards compared with its revenue

- The profile lists 5 recent federal contract awards to Microsoft, with a combined total of $843,145,232.17. [1][2]
- All five of the listed federal contract awards are from the Department of Defense. [3][4][5][6][7]
- Microsoft's reported total revenue for the fiscal year ending June 30, 2026 was $331,839,000,000, as shown in its 10-K. [8][9][10]
- The $331,839,000,000 revenue figure is the revenue measure from contracts with customers under ASC 606, which the source describes as narrower than Revenues for a filer that reports both. [11]
- The listed awards have start dates from 2017 to 2024 and end dates from 2022 to 2027, so their amounts do not cover a single fiscal year that matches the revenue period. [12][13][14]

## Sources

1. `profile` s8: "federal_contracts.count: 5", sha256:750e45296414
2. `profile` s44: "843145232.1699998", sha256:750e45296414
3. `profile` s11: "Department of Defense", sha256:750e45296414
4. `profile` s18: "Department of Defense", sha256:750e45296414
5. `profile` s25: "Department of Defense", sha256:750e45296414
6. `profile` s32: "Department of Defense", sha256:750e45296414
7. `profile` s39: "Department of Defense", sha256:750e45296414
8. `revenue` s111: "fact.value: 331839000000", sha256:c24a8463afaf
9. `revenue` s62: "fact.period.end: 2026-06-30", sha256:c24a8463afaf
10. `revenue` s75: "fact.source.form: 10-K", sha256:c24a8463afaf
11. `revenue` s60: "NARROWER than Revenues for a filer that reports both", sha256:c24a8463afaf
12. `profile` s29: "2017-09-29", sha256:750e45296414
13. `profile` s43: "2024-06-01", sha256:750e45296414
14. `profile` s41: "2027-05-31", sha256:750e45296414
```

Each source ends with the first 12 characters of the SHA-256 of the
answer it quotes, the bytes Azathoth kept: every quote from one answer
shares one.

This is the claim the judge rejected:

> The $843 million in listed federal contract awards is about 0.25% of
> Microsoft's $331.8 billion in revenue for the fiscal year ending June 30,
> 2026.

Both of its quotes verified, and the arithmetic is right. The judge's
reason:

> The 0.25% figure is worked out from the sources rather than stated in
> profile s44 or revenue s111, and compares multi-year contract awards
> spanning 2017 to 2027 (profile s29–s43) against single-year FY2026
> revenue (revenue s62).

The awards started between 2017 and 2024, and end between 2022 and 2027.
Setting about ten years of contracts against one year's revenue is the
kind of mismatch the judge is there for, and the draft's own last claim
says the awards don't line up with the revenue year. Nobody planted this
claim, and the run was not repeated to get it. The question was picked to
check that the judge does not reject contracts that really are the
company's; every award in the profile names `MICROSOFT CORPORATION`, and
the judge called the claims about them supported.

## How Far the Judge Has Been Tested

The judge was tuned against a benchmark, and then tried on runs it was
never tuned on.

**Six live runs, December 13, judge 1.1.0.** Three questions about Apple,
each drafted once by `anthropic/claude-sonnet-5.5` and once by
`anthropic/claude-haiku-5.5`. The judge called all 37 claims supported.
Haiku's federal-contracting draft wrote whole lines where segment IDs go,
so none of its citations verified and `publish_brief` rejected all five of
its claims. One of them also set a $37.3 million contract total beside
Apple's revenue, though the awards behind it went to other companies, and
the judge had passed it.

**The benchmark.** [miskatonic-judge](../miskatonic-judge/README.md) runs
the judge alone on 14 cases: the six live drafts, seven that each add one
wrong claim to a live draft, and Haiku's contracts draft with its
citations repaired. The constructed and repaired cases are marked as
such. A judge passes when three executions in a row pass all 14.

| Judge | Cases | Passed | Execution | Billed |
| --- | --- | --- | --- | --- |
| 1.1.0 | 13 | 12 | `05138743` | $1.391204 |
| 1.1.0 | 14 | 12 | `392e61d7` | $1.380928 |
| 1.1.1 | 14 | 14 | `06fbbab5` | $1.496221 |
| 1.1.1 | 14 | 14 | `ca37d8c9` | $0.995066 |
| 1.1.1 | 14 | 14 | `33accbd3` | $0.635192 |

Judge 1.1.0 caught all seven constructed claims, and missed two things:
it passed claims whose citations had not verified, and, with those
citations repaired, it still passed the $37.3 million contract total. Judge
1.1.1 adds two rules for those. The second, that a figure set beside the
company's own must come from a record naming the company, was written
knowing the benchmark held that case. The cost fell across the last three
executions, most likely because OpenRouter cached the long prompts they
repeat.

**Four held-out runs, December 14, judge 1.1.1, Haiku drafting.** Lockheed
Martin's and Target's federal contracting, and Microsoft's latest year
against consumer prices, then Microsoft's federal contracting. Of their
23 verdicts, 22 matched how Eldritch first read the claims. Only the last
run was labelled before its verdicts were seen: the first three printed
their briefs, which show what the judge decided. The one difference was in
the last run: Eldritch first labelled the claim rejected above supported,
and on review the judge's reason held. Pipeworx's USAspending lookup failed for Lockheed and
Target, so neither run had a contract total to judge.

## When Pipeworx Changes a Tool

On December 14, 2026, Pipeworx added `value_numeric` to each observation
`fred_get_series` returns. Azathoth lists a tool before calling it, saw
that its schemas no longer matched the digest
`pipeworx_fred_get_series` 1.0.0 pinned, and refused the call:

```text
MCP tool 'fred_get_series' on https://gateway.pipeworx.io/fred/mcp no longer matches its pinned schemas: pinned eee4253227c9caf9f2b7b10552d66f3f88caba9ce8d0870c19e1bbd49b032861, served 1e499cd572588098dee56f35bd817d226badf99afa6bd6628faef557b210b927.
```

Three runs stopped at that step, before any model was called. The change
was reviewed: one optional output field, nothing else. miskatonic now asks
for prices with `pipeworx_fred_get_series` 1.0.1, pinned to the new
schemas. The first 1.0.1 reused 1.0.0's implementation ID, which Azathoth
refused to import; azathoth-tools now tests every MCP tool's IDs against
the ones `azathoth tool from-mcp` makes.

## What a Run Costs

The example run's two model calls were billed $0.127795 by OpenRouter:
$0.003603 for the drafter (21,453 prompt and 2,916 completion tokens) and
$0.124192 for the judge (24,778 and 1,254). Nothing was only estimated.
`azathoth spend` keeps billed and estimated cost apart, and from 1.7.4
`azathoth run show` labels each step's cost billed or estimated too.

Pipeworx calls are charged by Pipeworx, against your Pipeworx credits,
and are not in Azathoth's figures. A company with longer answers costs
more; no step loops, maps or retries, so a run makes five Pipeworx calls
and two model calls, never more.

## Testing It

`make check` runs this workflow end to end, offline, with no key and no
cost: the document itself, on the tools at the digests
[`trust.json`](trust.json) pins, with Pipeworx replayed from recorded
answers and the two models stood in. It needs azathoth-tools cloned beside
this repository, or wherever `AZATHOTH_TOOLS` names. The tests give it a
draft the checks must catch: a claim that Apple holds 3,715 federal
contracts, quoted exactly from Pipeworx's profile, is rejected by the
judge, because the contracts went to other companies; and a revenue figure
the filing does not hold is rejected by its citation.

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
