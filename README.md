# Azathoth Workflows

Shared workflows for [Azathoth](https://github.com/EldritchInc/azathoth),
the open-source AI workflow engine: ready-made ones, such as triage or a
cost audit, to import, run and change. Each workflow says how far it is
trusted, and what it touches, and is trusted no further than the tools it
calls.

## A Workflow

Each workflow has a folder of its own:

```text
workflows/<name>/workflow.json   the definition Azathoth imports
workflows/<name>/README.md       what it does, what it needs, and an example run
workflows/<name>/trust.json      its trust tier, the tools it calls, and what it touches
```

`workflows/<name>/workflow.json` is a workflow document, as
`azathoth workflow import` reads it. `workflows/<name>/README.md` says what
the workflow does, the tools and models it needs, and what its input and
output mean.

## Importing One

A workflow needs the tools it calls. Install those first: the ones from
Azathoth's standard library with `azathoth tool install-standard`, and the
ones from [azathoth-tools](https://github.com/EldritchInc/azathoth-tools)
with `azathoth tool import`, as its README says. Then import the workflow:

```bash
git clone https://github.com/EldritchInc/azathoth-workflows.git
cd azathoth-workflows
azathoth workflow import workflows/<name>/workflow.json
```

```powershell
git clone https://github.com/EldritchInc/azathoth-workflows.git
cd azathoth-workflows
azathoth workflow import workflows/<name>/workflow.json
```

Read its `README.md` and its `trust.json` first: a workflow runs on your
machine, with your data, and may ask paid models.

## How Far a Workflow Is Trusted

Every workflow is in one of three tiers. An **official** workflow is
written or adopted by Eldritch, Inc. and reviewed by it. A **reviewed**
workflow was submitted by someone else and reviewed by Eldritch, and is
pinned by its digest. A **community** workflow is listed here unreviewed,
and is imported only by name and digest, never by default. A workflow is
trusted no further than the tools it calls: its tier is never higher than
its least-trusted tool's, and it declares everything its tools do.
[TRUST.md](TRUST.md) is the policy.

## Contributing

Every commit is signed off by its author, and every workflow comes with
its `trust.json`. [CONTRIBUTING.md](CONTRIBUTING.md) says how to submit
one.

## License

MIT; see [LICENSE](LICENSE).
