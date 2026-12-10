# Contributing to Azathoth Workflows

A workflow here runs on someone else's machine, with their data and their
models. Each one says exactly what it touches, and is trusted only as far
as it, and every tool it calls, has been reviewed. Contributions keep both
true.

## Getting Involved

- **Questions and ideas** go to Azathoth's
  [Discussions](https://github.com/EldritchInc/azathoth/discussions).
- **A bug in a workflow** is an issue here, naming the workflow, what you
  ran, and what it did. A bug in a tool it calls belongs to that tool's
  repository.
- **A new workflow** is a pull request that adds its folder (see
  [Submitting a Workflow](#submitting-a-workflow) below).

## Development Environment

The tests run each workflow on the tools it pins, so they need
[azathoth-tools](https://github.com/EldritchInc/azathoth-tools) beside this
repository, or wherever `AZATHOTH_TOOLS` names:

```bash
git clone https://github.com/EldritchInc/azathoth-tools ../azathoth-tools
```

```bash
python3 -m venv .venv
source .venv/bin/activate
make install
make check
```

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m ruff check .
python -m ruff format --check .
python -m mypy tests .github/scripts
python -m pytest
```

## Signing Off

Every commit is signed off by its author. Signing off certifies the
[Developer Certificate of Origin](https://developercertificate.org/): that
you wrote the change, or otherwise have the right to submit it under this
repository's license, and that it may be kept and redistributed with your
name on it.

Sign off as you commit, with `-s`, which adds a `Signed-off-by:` line with
the name and email git knows you by:

```bash
git commit -s -m "Say what the change does"
```

The email must be the commit's author's. A commit that missed it is
signed off by amending it, or every commit of a branch by rebasing it,
then pushing again:

```bash
git commit --amend -s --no-edit
git rebase --signoff main
git push --force-with-lease
```

CI's `sign-off` job checks each commit a pull request brings, and names
any that is not signed off by its author. A merge commit, and
Dependabot's, are not checked.

## Submitting a Workflow

A workflow is a folder, `workflows/<name>/`, holding:

- `workflow.json`, the document `azathoth workflow import` reads;
- `README.md`, saying what it does, the tools and models it needs, what
  its input and output mean, and an example run;
- `trust.json`, its tier, the tools it calls, and what it declares it
  touches, as [TRUST.md](TRUST.md) says.

A workflow calls only tools from Azathoth's standard library or from
[azathoth-tools](https://github.com/EldritchInc/azathoth-tools), so
whoever imports it can read every one. A new workflow from outside
Eldritch starts as **community**, and no workflow is trusted further than
its least-trusted tool. Review reads it against its declaration: a
workflow declares everything its tools do, and `spend` when it asks a
paid model.

## Before Opening a Pull Request

```bash
make check
python .github/scripts/check_sign_off.py main..HEAD
```

## License

What you contribute is licensed under this repository's MIT license.
