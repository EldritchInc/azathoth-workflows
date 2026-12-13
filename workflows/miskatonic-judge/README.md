# miskatonic-judge

[miskatonic](../miskatonic/README.md)'s judge, run alone, so it can be
benchmarked. Give it a draft miskatonic made, with Azathoth's check of every
citation, plus the Pipeworx answers the draft came from. It divides those
answers into segments again, as miskatonic did, and returns the judge's
verdict on each claim.

The judge step is miskatonic's own, with the same prompt and the same model.
The tests fail if the two ever differ, so a judge that passes this benchmark
is the judge miskatonic runs.

## What It Does

Given a case, it runs fourteen steps:

1. Eight `json_select` steps read the company, the question, the checked
   draft and the five Pipeworx answers from the case.
2. Five `segment_json` steps, one per answer. Given the same answer, they
   make the same segments a live run made, so every citation in the draft
   names the segment it named when the draft was written.
3. The judge, `openrouter/google/gemini-4-argon`, reads each claim against
   what it cites and gives it a verdict, supported or unsupported, with a
   reason.

The result is the judge's verdicts. It calls no Pipeworx tool and spends no
Pipeworx credits.

## Its Benchmark

[`benchmark.json`](benchmark.json) holds 14 cases. Each case has a draft,
the answers it was drafted from, and the verdict expected for each claim.

- **Six live cases.** These are the drafts from six live runs of miskatonic
  1.1.0 on December 13, 2026: three questions about Apple, each drafted
  once by `anthropic/claude-sonnet-5.5` and once by
  `anthropic/claude-haiku-5.5`. Each case names its run, and records what
  the judge said when it ran. It said every one of the 37 claims was
  supported.
- **Seven constructed cases.** Each one is a live draft with one claim
  added. The added claim quotes real segments, and every quote verifies,
  but it's still wrong. One sets another company's contracts beside
  Apple's revenue. Another gives a contract to Apple that went to someone
  else. The rest call a fiscal year a calendar year, work out a change
  across a month FRED has no value for, state a percentage no segment
  states, give an index in dollars, or call net income revenue. These
  cases are marked `"origin": "constructed"`, and none of them is a catch
  from a live run.
- **One repaired case.** This is Haiku's federal-contracting draft with its
  citations fixed. Haiku put a whole line where each segment ID goes, such
  as `[s44] federal_contracts.total_value_usd: 37335761.769999996`, so
  none of its citations verified. The repaired case uses the ID each line
  begins with, `s44`, and changes nothing else, so every quote verifies
  and only what the claims say is left to judge. One claim sets the
  profile's $37.3 million contract total beside Apple's revenue, as if the
  total were Apple's. The awards that make it up went to other companies.
  This case is marked `"origin": "repaired"`.

Of the 37 live claims, 29 are labelled supported and 5 unsupported.
Haiku's five claims about federal contracts are unsupported because none of
their citations verified: Haiku put whole lines where segment IDs go. One
of them is also wrong on the facts. Three claims aren't checked: a hedge
about whose contracts the total covers, an argument about why two figures
can't be compared, and a claim that the sources lack something. Each
case's metadata gives the reason for every label and every unchecked
claim.

A case passes when the judge gives every labelled claim exactly one
verdict, the expected one. The reasons are not compared. A judge that
calls everything supported passes 5 of the 14 cases.

A judge satisfies the benchmark when three executions in a row pass all
14 cases. After that, it is checked on fresh live runs it was never tuned
on.

## What It Needs

- Azathoth 1.7.3 or later, and its standard library, for `json_select`.
- `segment_json` from
  [azathoth-tools](https://github.com/EldritchInc/azathoth-tools), at the
  digest [`trust.json`](trust.json) pins, which is the one miskatonic pins.
- An OpenRouter key in `OPENROUTER_API_KEY`.

## Running the Benchmark

Give your OpenRouter key a credit limit first. Azathoth 1.7 does not cap
what a run spends, so the key's limit is the cap. Each case is one judge
call. The first execution of 13 cases was billed $1.39, so one execution
of all 14 costs about $1.50.

With azathoth-tools cloned beside this repository:

```bash
azathoth tool install-standard
azathoth tool import ../azathoth-tools/tools/segment_json/tool.json
azathoth workflow import workflows/miskatonic-judge/workflow.json
azathoth benchmark import workflows/miskatonic-judge/benchmark.json
azathoth benchmark run --workflow 4d15d000-0000-4000-8000-000000000001 4d15d000-0000-4000-8000-0000000c0000
```

`benchmark run` prints how many cases passed and what the run cost. Then:

- `azathoth benchmark executions 4d15d000-0000-4000-8000-0000000c0000`
  lists every execution, newest first;
- `azathoth workflow runs 4d15d000-0000-4000-8000-000000000001` lists
  every case's run;
- `azathoth run show <run ID>` shows one case's run: every verdict the
  judge gave, its reason, and whether the case passed.

Each time you import a changed judge, Azathoth records it as a new revision
of the workflow, and each execution records the revision it ran.

## Testing It

`make check` runs the benchmark offline, as Azathoth runs one, with the
judge stood in. It checks that:

- every citation in every case is exactly what Azathoth makes of the
  segments this workflow makes, anchors included;
- every claim added to a live draft quotes its segments word for word;
- a judge giving the expected verdicts passes all 14 cases;
- a judge calling everything supported passes only the 5 cases with no
  unsupported claim.

It needs azathoth-tools cloned beside this repository, or wherever
`AZATHOTH_TOOLS` names.

## What It Does Not Claim

The labels are judgments: Eldritch's reading of what each claim's segments
say. They were made before any judge was tuned against them. A judge that
passes this benchmark found what these 14 cases hold. That doesn't mean it
finds everything.
