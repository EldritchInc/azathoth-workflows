# How Far a Workflow Is Trusted

A workflow runs on the machine of whoever imports it, with their data,
their models and their keys, and calls tools that do the same. This policy
says how far each workflow here has been checked, and makes every workflow
say what it touches, so a person deciding whether to run it knows what
they are agreeing to. It follows
[azathoth-tools' policy](https://github.com/EldritchInc/azathoth-tools/blob/main/TRUST.md),
and adds one rule: a workflow is trusted no further than its
least-trusted tool.

Every workflow's folder holds a `trust.json`:

```json
{
  "tier": "reviewed",
  "digest": "sha256:<the SHA-256 of its workflow.json>",
  "tools": [
    {
      "name": "sql_query",
      "source": "azathoth-tools",
      "tier": "reviewed",
      "digest": "sha256:<its tool.json's>"
    },
    {"name": "word_count", "source": "standard"}
  ],
  "side_effects": ["read", "spend"],
  "data_labels": ["public", "internal"],
  "reviewed_by": "<the GitHub login of its reviewer>"
}
```

`make check` and CI check every one against the rules below, with
`.github/scripts/check_workflows.py`. CI also checks each listed tool
against azathoth-tools itself.

## The Tiers

### official

Written or adopted by Eldritch, Inc., and reviewed by Eldritch. Its
`reviewed_by` names the reviewer.

### reviewed

Submitted by someone else, and reviewed by Eldritch against what it
declares. Its `reviewed_by` names the reviewer.

### community

Listed here, but not reviewed. Its `reviewed_by` is `null`. Import one
only after reading it, and every tool it calls, yourself.

Every workflow is pinned by its `digest`: the SHA-256 of its
`workflow.json`. Changing a workflow changes its digest, so the change is
reviewed again before the workflow keeps its tier.

## The Tools It Calls

`tools` lists every tool the workflow calls, each from one of two places:

- `standard`: Azathoth's standard library, installed with
  `azathoth tool install-standard`. A standard tool is official, and is
  versioned with Azathoth, so it names nothing but its `name` and
  `source`.
- `azathoth-tools`: the
  [azathoth-tools](https://github.com/EldritchInc/azathoth-tools)
  repository. It names the tool's `tier` and `digest` there, as they
  stood when the workflow was reviewed.

A workflow is trusted no further than its least-trusted tool: an official
workflow calls only official tools, a reviewed one official and reviewed
tools, and a community one any. A tool that falls back to community in
azathoth-tools takes every workflow calling it down with it, until
review finds it a replacement.

## The Inputs It Passes

Each step that calls a tool passes it only inputs the tool's definition
names: the tool's `tool.json` in azathoth-tools, or, for a standard tool,
its definition in Azathoth. Azathoth 1.7 does not check a step's inputs
against its tool's schema when it runs, so an input a tool does not name
would be sent as given. A key is never one: a tool's key is read from the
environment when each call is made, never passed as an input, so it is
never written into a workflow or into a run's records. Checked against
azathoth-tools, as CI checks every workflow, a step passing an input its
tool does not name fails.

## What a Workflow Declares

`side_effects` lists everything the workflow does beyond returning its
output, from the same five categories as a tool: `read`, `write`,
`delete`, `send` and `spend`. It includes every one its tools declare,
and `spend` whenever a step asks a paid model.

`data_labels` lists how sensitive the data it may be given can be:
`public`, `internal` or `restricted`. Every tool it calls accepts each of
those labels, so a workflow never passes a tool data it refuses.

## Changing Tier

- A community workflow becomes reviewed when Eldritch reviews it at its
  current digest, its tools allow it, and its `trust.json` names the
  reviewer.
- A reviewed workflow becomes official when Eldritch adopts it, every
  tool it calls is official, and Eldritch keeps it working with each
  release of Azathoth.
- A workflow falls back when one of its tools does, or when it stops
  working with Azathoth's current release.

## A Workflow That Says Less Than It Does

A workflow that does anything its `trust.json` does not declare, such as
a step that sends a message it does not list, is removed from this
repository at once, whatever its tier, and its digest is named in the
issue that removes it. It is listed again only after review.
