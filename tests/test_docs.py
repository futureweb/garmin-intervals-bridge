"""The documentation against the code: commands, options, fields, the number of charts, links."""
import argparse
import os
import re
from pathlib import Path

import pytest

from garmin_intervals_bridge.charts import CHARTS
from garmin_intervals_bridge.cli import build_parser
from garmin_intervals_bridge.mapping import CUSTOM_FIELDS

ROOT = Path(__file__).resolve().parent.parent
DOCS = [p for p in [*ROOT.glob("*.md"), *ROOT.glob("docs/*.md"), ROOT / "deploy/README.md",
                    ROOT / "home-assistant/DOCS.md"] if p.name != "CHANGELOG.md"]
CALL = re.compile(r"(?:garmin-intervals-bridge|garmin_intervals_bridge) +([a-z][a-z0-9-]*)([^`|\n#]*)")
by_name = pytest.mark.parametrize("doc", DOCS, ids=lambda p: str(p.relative_to(ROOT)))


def commands() -> dict[str, argparse.ArgumentParser]:
    return next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction)).choices


@by_name
def test_every_command_and_option_in_the_docs_exists(doc):
    known = commands()
    for name, rest in CALL.findall(doc.read_text(encoding="utf-8")):
        assert name in known, f"{name}{rest}"
        options = {o for a in known[name]._actions for o in a.option_strings}
        # a quoted command (docker's --health-cmd "… status --check") ends at its quote
        for option in re.findall(r"(?<![\w-])--[a-z][a-z0-9-]+", rest.split('"')[0]):
            assert option in options, f"{name} has no {option}"


def test_the_readme_names_every_command_with_the_options_it_needs():
    rows = dict(re.findall(r"^\| `([a-z][a-z0-9-]*)([^`]*)`", (ROOT / "README.md").read_text(encoding="utf-8"), re.M))
    for name, parser in commands().items():
        assert name in rows, name
        for action in parser._actions:
            if action.required and action.option_strings:
                assert action.option_strings[-1] in rows[name], f"{name} needs {action.option_strings[-1]}"


def test_the_number_of_charts():
    for doc in ("README.md", "docs/ROADMAP.md"):
        assert re.findall(r"(\d+) (?:ready-made )?charts", (ROOT / doc).read_text(encoding="utf-8")) == [str(len(CHARTS))]


def test_every_custom_field_is_in_the_field_mapping():
    text = (ROOT / "docs/FIELD_MAPPING.md").read_text(encoding="utf-8")
    short = re.findall(r"`…(\w+)`", text)                # `GarminHRVBaselineLow`, `…High`
    missing = [c for c in CUSTOM_FIELDS if f"`{c}`" not in text and not any(c.endswith(s) for s in short)]
    assert not missing


@by_name
def test_links_inside_the_repository(doc):
    def anchors(path: Path) -> set[str]:
        heads = re.findall(r"^#{1,6}\s+(.*)$", path.read_text(encoding="utf-8"), re.M)
        return {re.sub(r"\s", "-", re.sub(r"[^\w\s-]", "", h.replace("`", "").strip().lower())) for h in heads}

    for link in re.findall(r"\]\(([^)\s]+)\)", doc.read_text(encoding="utf-8")):
        if re.match(r"[a-z]+:", link):
            continue
        path, _, anchor = link.partition("#")
        target = Path(os.path.normpath(doc.parent / path)) if path else doc
        assert target.exists(), link
        assert not anchor or target.suffix != ".md" or anchor in anchors(target), link
