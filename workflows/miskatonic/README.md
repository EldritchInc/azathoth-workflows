# miskatonic

Brief a US public company from what [Pipeworx](https://pipeworx.io) says
about it, and publish only what its sources hold up. Every claim cites the
segment of Pipeworx's answer it came from, Azathoth checks every citation
against the bytes Pipeworx sent, a judge on a different model weighs every
claim, and only the claims both checks support reach the brief. The rest
are listed, with who rejected each and why.

It is named for Miskatonic University, and its library.

## What It Does

Given a ticker, such as `"AAPL"`, it runs eleven steps:

1. Four read-only calls to Pipeworx: the company's latest annual revenue
   and net income from SEC filings (`pipeworx_company_facts`, twice), its
   profile from several public sources (`pipeworx_entity_profile`), and
   what changed in the last 30 days (`pipeworx_recent_changes`).
2. Four `segment_json` steps, one per answer. Azathoth keeps each answer's
   exact bytes, and the segments made of them, in its content store.
3. A drafter, `openrouter/anthropic/claude-sonnet-5.5`, writes five to
   eight claims, each citing the segments it came from. Azathoth checks
   every citation with no model involved, and records the checks.
4. A judge, `openrouter/google/gemini-4-argon`, a model of another family,
   reads each claim against what it cites and says whether it is
   supported, and why. It writes nothing of the brief.
5. `publish_brief` keeps a claim only when every citation it makes
   verified and the judge said it is supported. No model decides this
   step.

The result is the brief in Markdown, the published claims with their
sources and the digests of what they quote, and every rejected claim.

## What It Needs

- Azathoth 1.7.3 or later, with its MCP extra:
  `pip install "azathoth-ai[mcp]>=1.7.3"`.
- The five tools it calls, from
  [azathoth-tools](https://github.com/EldritchInc/azathoth-tools), all
  official: `pipeworx_company_facts`, `pipeworx_entity_profile`,
  `pipeworx_recent_changes`, `segment_json` and `publish_brief`.
  [`trust.json`](trust.json) pins each by digest.
- A Pipeworx API key in `PIPEWORX_API_KEY`, and an OpenRouter key in
  `OPENROUTER_API_KEY`, in the environment Azathoth runs in.
  [`.env.example`](.env.example) names both; copy it to `.env`, which git
  ignores, and never commit a real key.

## What a Run Costs

Each run makes exactly four Pipeworx calls and two model calls: no step
loops, maps or retries. Azathoth 1.7 does not cap what a run spends, so
give your OpenRouter key a credit limit, and keep an eye on your Pipeworx
plan. At OpenRouter's list prices in December 2026, a run over Apple's
answers is estimated at roughly a quarter in model calls; a run's own
record says what it was billed, and what was only estimated, apart.

## Running It

The full walkthrough, with a recorded run, comes with the workflow's first
release. In short, from a clone of this repository with the tools
imported:

```bash
azathoth workflow import workflows/miskatonic/workflow.json
azathoth workflow run 4d150000-0000-4000-8000-000000000001 --input '"AAPL"' --output result
```

## What It Does Not Claim

A verified citation proves a claim's words are in the answer Pipeworx gave,
not that Pipeworx is right. The judge is a model, and can be wrong too; it
is there to catch a quote that is real but does not say what the claim
says, such as a figure from a record about another company. Pipeworx's
profile matches some sections by name, and its answers for Apple have
counted other companies' federal contracts as Apple's: see
[`pipeworx_entity_profile`](https://github.com/EldritchInc/azathoth-tools/blob/main/tools/pipeworx_entity_profile/README.md).
