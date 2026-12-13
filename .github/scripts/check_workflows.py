"""Check that every workflow says how far it is trusted and what it touches (TRUST.md).

    python .github/scripts/check_workflows.py [ROOT] [--tools AZATHOTH_TOOLS]

Each folder under `workflows/` must hold `workflow.json`, `README.md` and
`trust.json`. Its trust names a tier, the digest of its `workflow.json`,
the tools it calls, the side effects and data labels it declares, and,
unless it is a community workflow, who reviewed it. A workflow is trusted
no further than its least-trusted tool.

Given a checkout of azathoth-tools, each tool a workflow lists from it is
checked against that tool's own `trust.json`: its tier and digest, the side
effects the workflow must declare too, and the labels it accepts. And each
step that calls a tool passes it only inputs its definition names, read from
azathoth-tools or, for a standard tool, from the Azathoth installed here:
Azathoth 1.7 does not check a step's inputs against its tool's schema when
it runs, so an input a tool does not name, such as a key, would be sent as
given. Each workflow that breaks a rule is named, and the check fails.
"""

import argparse
import hashlib
import json
import sys
from collections.abc import Mapping, Sequence
from importlib import resources
from pathlib import Path
from typing import Final

TIERS: Final = ("official", "reviewed", "community")
"""How far a workflow or a tool is trusted, most first."""

SIDE_EFFECTS: Final = ("read", "write", "delete", "send", "spend")
"""What a workflow may do beyond returning its output."""

LABELS: Final = ("public", "internal", "restricted")
"""How sensitive the data a workflow handles may be, as Azathoth labels it."""

FIELDS: Final = ("tier", "digest", "tools", "side_effects", "data_labels", "reviewed_by")
"""What `trust.json` holds, and nothing else."""

SOURCES: Final = ("standard", "azathoth-tools")
"""Where a workflow's tools may come from."""

FILES: Final = ("workflow.json", "README.md", "trust.json")
"""What each workflow's folder holds."""


def article(
    word: str,
) -> str:
    """Return a word after its indefinite article: "an official", "a reviewed"."""

    return f"an {word}" if word[:1] in "aeiou" else f"a {word}"


def either(
    names: Sequence[str],
) -> str:
    """Return names as English: "a, b or c"."""

    return f"{', '.join(names[:-1])} or {names[-1]}"


def digest_of(
    path: Path,
) -> str:
    """Return the digest a definition is pinned by."""

    return f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}"


def listed(
    trust: Mapping[str, object],
    field: str,
    allowed: Sequence[str],
    found: list[str],
) -> list[str]:
    """Return the values a list field names, noting any it may not name."""

    values = trust.get(field, [])

    if not isinstance(values, list):
        found.append(f"{field} is not a list.")

        return []

    found += [
        f"{field} names {value!r}, not one of {either(allowed)}."
        for value in values
        if value not in allowed
    ]

    return [value for value in values if isinstance(value, str)]


def tool_problems(
    entry: object,
    workflow_tier: object,
    side_effects: Sequence[str],
    data_labels: Sequence[str],
    tools: Path | None,
) -> list[str]:
    """Return why one tool a workflow lists breaks the rules; empty when it does not."""

    if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
        return ["tools lists an entry with no name."]

    name = entry["name"]
    source = entry.get("source")

    if source not in SOURCES:
        return [f"tool {name} comes from {source!r}, not {either(SOURCES)}."]

    if source == "standard":
        extra = sorted(set(entry) - {"name", "source"})

        return (
            [
                f"standard tool {name} names {', '.join(extra)}; it is official, and versioned "
                "with Azathoth."
            ]
            if extra
            else []
        )

    found: list[str] = []
    tier = entry.get("tier")

    if tier not in TIERS:
        return [f"tool {name} names no tier of {either(TIERS)}."]

    if not isinstance(entry.get("digest"), str):
        found.append(f"tool {name} names no digest.")

    if workflow_tier in TIERS and TIERS.index(str(workflow_tier)) < TIERS.index(tier):
        found.append(
            f"{article(str(workflow_tier))} workflow calls {name}, {article(tier)} tool; it is "
            "trusted no further than its least-trusted tool."
        )

    if tools is None:
        return found

    own = tools / "tools" / name / "trust.json"

    if not own.is_file():
        return [*found, f"tool {name} is not in azathoth-tools."]

    declared = json.loads(own.read_text(encoding="utf-8"))

    if declared.get("tier") != tier:
        found.append(f"tool {name} is {declared.get('tier')} in azathoth-tools, not {tier}.")

    if declared.get("digest") != entry.get("digest"):
        found.append(f"tool {name}'s digest is not azathoth-tools' {declared.get('digest')}.")

    missing = [effect for effect in declared.get("side_effects", []) if effect not in side_effects]

    if missing:
        found.append(f"tool {name} declares {', '.join(missing)}, which the workflow does not.")

    unaccepted = [label for label in data_labels if label not in declared.get("data_labels", [])]

    if unaccepted:
        found.append(f"tool {name} does not accept {', '.join(unaccepted)} data.")

    return found


def standard_inputs() -> dict[str, set[str]]:
    """Return the inputs each standard tool's definition names, from the Azathoth installed here."""

    found: dict[str, set[str]] = {}

    for document in resources.files("azathoth.standard").joinpath("tools").iterdir():
        if document.name.endswith(".json"):
            definition = json.loads(document.read_text(encoding="utf-8"))["definition"]
            schema = definition["input_schema"]["json_schema"]
            found[definition["name"]] = set(schema.get("properties", {}))

    return found


def named_inputs(
    name: str,
    source: object,
    tools: Path,
    standard: Mapping[str, set[str]],
) -> set[str] | str:
    """Return the inputs a tool's definition names, or why they cannot be read."""

    if source == "standard":
        return standard.get(name, f"tool {name} is not in Azathoth's standard library.")

    document = tools / "tools" / name / "tool.json"

    if not document.is_file():
        return f"tool {name} has no tool.json in azathoth-tools."

    definition = json.loads(document.read_text(encoding="utf-8"))["definition"]

    return set(definition["input_schema"]["json_schema"].get("properties", {}))


def input_problems(
    folder: Path,
    called: Sequence[object],
    tools: Path,
) -> list[str]:
    """Return each input a step passes a tool whose definition does not name it."""

    sources = {
        entry["name"]: entry.get("source")
        for entry in called
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    }

    try:
        document = json.loads((folder / "workflow.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    steps = document.get("steps", []) if isinstance(document, dict) else []
    standard = standard_inputs() if "standard" in sources.values() else {}
    found: list[str] = []

    for step in steps if isinstance(steps, list) else []:
        requirement = step.get("specification", {}).get("requirement")

        if not isinstance(requirement, dict) or requirement.get("name") not in sources:
            continue

        name = requirement["name"]
        named = named_inputs(name, sources[name], tools, standard)

        if isinstance(named, str):
            found.append(named)
            continue

        found += [
            f"step {step.get('id')} passes {binding.get('name')} to {name}, whose definition "
            "names no such input."
            for binding in step.get("inputs", [])
            if binding.get("name") not in named
        ]

    return list(dict.fromkeys(found))


def problems(
    folder: Path,
    tools: Path | None,
) -> list[str]:
    """Return why one workflow's folder breaks TRUST.md's rules; empty when it does not."""

    found = [f"has no {name}." for name in FILES if not (folder / name).is_file()]

    if not (folder / "trust.json").is_file():
        return found

    try:
        trust = json.loads((folder / "trust.json").read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        return [*found, f"trust.json is not JSON: {error}."]

    if not isinstance(trust, dict):
        return [*found, "trust.json is not an object."]

    found += [f"trust.json has no {name}." for name in FIELDS if name not in trust]
    found += [
        f"trust.json has {name}, which TRUST.md does not define."
        for name in trust
        if name not in FIELDS
    ]
    tier = trust.get("tier")

    if "tier" in trust and tier not in TIERS:
        found.append(f"tier is {tier!r}, not {either(TIERS)}.")

    if "digest" in trust and (folder / "workflow.json").is_file():
        expected = digest_of(folder / "workflow.json")

        if trust["digest"] != expected:
            found.append(f"digest does not match workflow.json, whose digest is {expected}.")

    side_effects = listed(trust, "side_effects", SIDE_EFFECTS, found)
    data_labels = listed(trust, "data_labels", LABELS, found)

    if "data_labels" in trust and trust["data_labels"] == []:
        found.append("data_labels names none; a workflow handles public data at least.")

    reviewer = trust.get("reviewed_by")

    if tier in ("official", "reviewed") and not (isinstance(reviewer, str) and reviewer):
        found.append(f"{article(str(tier))} workflow names who reviewed it, as reviewed_by.")

    if tier == "community" and reviewer is not None:
        found.append("a community workflow has not been reviewed; its reviewed_by is null.")

    called = trust.get("tools", [])

    if not isinstance(called, list):
        return [*found, "tools is not a list."]

    for entry in called:
        found += tool_problems(entry, tier, side_effects, data_labels, tools)

    if tools is not None:
        found += input_problems(folder, called, tools)

    return found


def main(
    arguments: Sequence[str],
) -> int:
    """Check every workflow under `workflows/`; return 0 when each keeps the rules."""

    parser = argparse.ArgumentParser(prog="check_workflows.py")
    parser.add_argument("root", nargs="?", default=".", type=Path)
    parser.add_argument("--tools", type=Path, default=None)
    parsed = parser.parse_args(arguments)
    root: Path = parsed.root
    tools: Path | None = parsed.tools
    folders = (
        sorted(path for path in (root / "workflows").glob("*") if path.is_dir())
        if (root / "workflows").is_dir()
        else []
    )

    if not folders:
        print("No workflow yet.")

        return 0

    failing = 0

    for folder in folders:
        found = problems(folder, tools)
        failing += bool(found)

        for problem in found:
            print(f"workflows/{folder.name}: {problem}", file=sys.stderr)

    if failing:
        noun = "workflow" if len(folders) == 1 else "workflows"
        print(f"{failing} of {len(folders)} {noun} fail TRUST.md's rules.", file=sys.stderr)

        return 1

    print(
        "1 workflow says how far it is trusted and what it touches."
        if len(folders) == 1
        else f"{len(folders)} workflows say how far they are trusted and what they touch."
    )

    if tools is None:
        print("Their tools were not checked against azathoth-tools; pass --tools to check them.")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
