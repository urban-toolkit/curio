"""The report of a run of whole builds: a table of the builds by model, and a page with what each one came to.

The Skill evaluations workflow's job ``builds`` has each model build the
dataflows its scope asks for (``scripts/ci_skill_evals.py build``), or, for a
capture, runs the ones Curio ships for them with no model. Each leaves a
folder, ``results/<model>/<run>/<request>/``, with ``build.json``
(``agent_eval.py run``) and ``page.png``, the dataflow as Chrome showed it.
This reads them and writes:

- ``curio-builds-report.html``, self-contained: how many builds of each model
  work, the table of the builds, then each build with its request, its picture
  and every node that failed, with its error;
- ``summary.md``, the same tables for the run's page.

A build **works** when every node that runs finished without an error and
every chart, map and Simple View drew something (``evaluation/builds.py``). How
close it is to the dataflow Curio ships is a number of its own, which says
nothing of whether it works. Tokens are those of every agent the build ran;
the ones a cache answered are in the input's count and shown apart, and priced
at their own rate (``scripts/skill_eval_prices.json``).

A build that does not work is a measure, and fails nothing. The run fails for
a model that did not answer its probe, a build that could not be judged or has
no result, and, for a capture, a dataflow Curio ships that does not work.

    python scripts/builds_report.py <out folder>
"""

from __future__ import annotations

import argparse
import html
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import skill_evals_report as shared  # noqa: E402

PAGE = "curio-builds-report.html"
#: The longest side of a build's picture on the page, in pixels.
SIDE = 1100
#: How much of a node's error the page shows, its end, where a Python error says what it is.
ERROR_CHARS = 3000
#: What the page says of a build, by its ``works``.
ENDED = {True: "works", False: "does not work", None: "not judged"}


@dataclass
class Builds:
    """What one model built: each request's ``build.json``, by its name."""

    model: str
    asked: list[str]
    found: dict[str, dict] = field(default_factory=dict)
    pictures: dict[str, Path] = field(default_factory=dict)
    price: dict | None = None
    probe: dict | None = None
    exit_code: int | None = None

    def count(self, part: str) -> int:
        return sum(1 for one in self.found.values() if (one.get("parts") or {}).get(part) is True)

    def ended(self, works: bool | None) -> list[str]:
        """The builds that work, that do not, or that could not be judged (None), as they were asked for."""
        return [name for name in self.asked if name in self.found and self.found[name].get("works") is works]

    @property
    def works(self) -> int:
        return len(self.ended(True))

    @property
    def missing(self) -> list[str]:
        return [name for name in self.asked if name not in self.found]


def read(model: str, folder: Path, asked: list[str], *, price: dict | None = None) -> Builds:
    """What *model* left under *folder*, its last run of each request it was asked."""
    found = Builds(model=model, asked=list(asked), price=price)
    for path in sorted(folder.glob("*/*/build.json")):
        record = shared._json(path)
        if isinstance(record, dict) and record.get("fixtureId") in found.asked:
            found.found[record["fixtureId"]] = record
            found.pictures[record["fixtureId"]] = path.with_name("page.png")
    return found


# --- the numbers ---------------------------------------------------------------------


def dollars(usage: dict, price: dict | None) -> float | None:
    """What *usage* costs at *price*, in dollars per million tokens: the tokens
    a cache answered at their own rate, when it has one."""
    if not price:
        return None
    cached = int(usage.get("cacheReadTokens") or 0) if "cachedRead" in price else 0
    return ((int(usage.get("inputTokens") or 0) - cached) * price["input"] + cached * price.get("cachedRead", 0)
            + int(usage.get("outputTokens") or 0) * price["output"]) / 1_000_000


def _sum(records, key: str) -> int:
    return sum(int((one.get("usage") or {}).get(key) or 0) for one in records)


def _said(value: bool | None) -> str:
    return {True: "yes", False: "no", None: "?"}[value]


def _close(record: dict) -> str:
    score = record.get("score") or {}
    return f"{score['total']:.0%}" if isinstance(score.get("total"), (int, float)) else ""


def _tokens(usage: dict) -> str:
    cached = int(usage.get("cacheReadTokens") or 0)
    return (f"{int(usage.get('inputTokens') or 0):,} in" + (f" ({cached:,} cached)" if cached else "")
            + f", {int(usage.get('outputTokens') or 0):,} out")


def _money(value: float | None) -> str:
    return "" if value is None else f"${value:.2f}"


def _minutes(record: dict) -> float:
    """How long the agents worked on it, or, where none did, how long it took to run and to draw."""
    return (record.get("agentsMs") or record.get("latencyMs") or 0) / 60_000


#: The columns of a build's own row, after its name: heading, and its value of a record and a price.
COLUMNS = (
    ("Works", lambda one, price: _said(one.get("works"))),
    ("Built", lambda one, price: _said(one["parts"]["built"])),
    ("Ran", lambda one, price: _said(one["parts"]["ran"])),
    ("Drew", lambda one, price: _said(one["parts"]["drew"])),
    ("How close", lambda one, price: _close(one)),
    ("Minutes", lambda one, price: f"{_minutes(one):.1f}"),
    ("Tokens", lambda one, price: _tokens(one.get("usage") or {})),
    ("Dollars", lambda one, price: _money(dollars(one.get("usage") or {}, price))),
)
#: Those of a capture, which asks no model and compares nothing.
CAPTURE_COLUMNS = tuple(column for column in COLUMNS if column[0] in ("Works", "Ran", "Drew", "Minutes"))


def _columns(scope: dict) -> tuple:
    return CAPTURE_COLUMNS if scope.get("capture") else COLUMNS


def totals(models: list[Builds], scope: dict) -> tuple[list[str], list[list[str]]]:
    """The table of the models: its headings and a row for each."""
    headings = ["Model", "Work", *(name for name, _ in _columns(scope)[1:])]
    rows = []
    for one in models:
        records, asked = list(one.found.values()), len(one.asked)
        closeness = [record["score"]["total"] for record in records if (record.get("score") or {}).get("total") is not None]
        usage = {key: _sum(records, key) for key in ("inputTokens", "outputTokens", "cacheReadTokens")}
        values = {
            "Built": f"{one.count('built')} of {asked}", "Ran": f"{one.count('ran')} of {asked}",
            "Drew": f"{one.count('drew')} of {asked}",
            "How close": f"{sum(closeness) / len(closeness):.0%}" if closeness else "",
            "Minutes": f"{sum(map(_minutes, records)):.0f}",
            "Tokens": _tokens(usage), "Dollars": _money(dollars(usage, one.price)),
        }
        rows.append([one.model, f"{one.works} of {asked}", *(values[name] for name in headings[2:])])
    return headings, rows


def rows_of(models: list[Builds], scope: dict) -> tuple[list[str], list[list[str]]]:
    """The table of the builds: its headings and a row for each request and model, in the scope's order."""
    several = len(models) > 1
    columns = _columns(scope)
    headings = ["Build", *(["Model"] if several else []), *(name for name, _ in columns)]
    rows = []
    for name in scope.get("builds") or []:
        for one in models:
            record = one.found.get(name)
            values = [value(record, one.price) for _, value in columns] if record else ["no result"] + [""] * (len(columns) - 1)
            rows.append([name, *([one.model] if several else []), *values])
    return headings, rows


# --- what fails the run --------------------------------------------------------------


def gate(models: list[Builds], scope: dict) -> list[str]:
    """Why the run fails, a line for each reason: what kept a build from being
    measured, and a shipped dataflow that does not work."""
    problems = []
    for one in models:
        if one.probe and not one.probe.get("ok"):
            problems.append(f"{one.model} did not answer its probe: {one.probe.get('error')}")
            continue
        if one.exit_code:
            problems.append(f"{one.model}'s driver ended with {one.exit_code}")
        for said, names in (("have no result", one.missing), ("could not be judged", one.ended(None))):
            if names:
                problems.append(f"{one.model}: {len(names)} of {len(one.asked)} {said}: {', '.join(names)}")
        broken = one.ended(False)
        if scope.get("capture") and broken:
            problems.append(f"{len(broken)} of the dataflows Curio ships do not work: {', '.join(broken)}")
    return problems


# --- the summary and the page --------------------------------------------------------


def _markdown_table(headings: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(headings) + " |", "|" + "---|" * len(headings),
            *("| " + " | ".join(row) + " |" for row in rows), ""]


def _intro(scope: dict) -> str:
    return ("The dataflows Curio ships, each run on the server and opened in Chrome, with no model asked."
            if scope.get("capture") else
            "Each model built a dataflow from each request with Curio's Dataflow Builder, on a live Curio. A build works "
            "when every node that runs finished and every chart, map and Simple View drew something; how close it is to "
            "the dataflow Curio ships is a number of its own.")


def markdown(models: list[Builds], problems: list[str], *, scope: dict) -> str:
    lines = ["## Whole builds", "", _intro(scope), ""]
    lines += [f"- {line}" for line in scope.get("why") or []] + [""]
    if problems:
        lines += ["**Failed:**", "", *(f"- {problem}" for problem in problems), ""]
    lines += _markdown_table(*totals(models, scope)) + _markdown_table(*rows_of(models, scope))
    uncovered = scope.get("uncovered") or {}
    if uncovered:
        lines += [f"<details><summary>Not covered: {len(uncovered)} request(s) that need a GPU or the open web</summary>",
                  "", *(f"- {name}: {needs}" for name, needs in uncovered.items()), "", "</details>", ""]
    return "\n".join(lines)


def _html_table(headings: list[str], rows: list[list[str]], *, links: bool = False) -> list[str]:
    parts = ['<div class="wrap"><table><tr>' + "".join(f"<th>{html.escape(name)}</th>" for name in headings) + "</tr>"]
    for row in rows:
        first = (f'<td><a href="#{html.escape(row[0])}">{html.escape(row[0])}</a></td>' if links
                 else shared._cell(row[0], False))
        parts.append("<tr>" + first + "".join(shared._cell(value, value[:1].isdigit() or value[:1] == "$")
                                              for value in row[1:]) + "</tr>")
    return [*parts, "</table></div>"]


def _ended_html(record: dict) -> list[str]:
    """What kept a build from working, or from being judged, each with its
    error whole, and the views that are right to draw nothing."""
    escape, parts = html.escape, []
    why = "It could not be judged" if record.get("works") is None else "Chrome did not show it"
    for said in filter(None, (record.get("error"), record.get("fault"))):
        parts.append(f'<p class="bad">{why}: {escape(str(said))}</p>')
    for problem in record.get("problems") or []:
        error = str(problem.get("error") or "")
        whole = f"<pre>{escape(error[-ERROR_CHARS:])}</pre>" if "\n" in error or len(error) > 200 else escape(error)
        parts.append(f'<p><b>{escape(problem["part"])}</b>, {escape(problem.get("name") or "the dataflow")}: {whole}</p>')
    for node in record.get("nodes") or []:
        if (node.get("page") or {}).get("meant"):
            parts.append(f'<p class="muted">{escape(node["name"])} draws nothing, as it is meant to: '
                         f'{escape(str(node["page"].get("error") or ""))}</p>')
    for line in record.get("pageSaid") or [] if record.get("works") is not True else []:
        parts.append(f'<p class="muted">The page\'s console: {escape(str(line)[:400])}</p>')
    return parts


def page(models: list[Builds], problems: list[str], *, scope: dict, run_url: str | None) -> str:
    """The report page, self-contained."""
    escape, title = html.escape, "Whole builds"
    parts = ["<!doctype html>", '<html lang="en"><head><meta charset="utf-8">',
             '<meta name="viewport" content="width=device-width, initial-scale=1">',
             f"<title>{title}</title>", f"<style>{shared._STYLE}"
             "pre { white-space: pre-wrap; font-size: 12px; background: var(--head); padding: 8px; }</style></head><body>",
             f"<h1>{title}</h1>", f"<p>{escape(_intro(scope))}</p>"]
    if run_url:
        parts.append(f'<p class="muted"><a href="{escape(run_url)}">The CI run</a>.</p>')
    parts += ["<ul>", *(f"<li>{escape(line)}</li>" for line in scope.get("why") or []), "</ul>"]
    if problems:
        parts += ['<h2 class="bad">Failed</h2><ul>', *(f'<li class="bad">{escape(one)}</li>' for one in problems), "</ul>"]
    parts += ["<h2>Models</h2>", *_html_table(*totals(models, scope)),
              "<h2>Builds</h2>", *_html_table(*rows_of(models, scope), links=True)]
    for name in scope.get("builds") or []:
        parts.append(f'<h2 id="{escape(name)}">{escape(name)}</h2>')
        request = next((one.found[name].get("request") for one in models if name in one.found), None)
        if request:
            parts.append(f"<p>{escape(request)}</p>")
        for one in models:
            record = one.found.get(name)
            said = ENDED[record["works"]] if record else "no result"
            parts.append(f'<h3>{escape(one.model)}: <span class="{"good" if said == "works" else "bad"}">{said}</span></h3>')
            parts += _ended_html(record) if record else []
            picture = one.pictures.get(name)
            if picture and picture.is_file():
                parts.append(f'<figure><img src="{shared._data_url(picture, SIDE)}" '
                             f'alt="{escape(name)}, {escape(one.model)}"></figure>')
    uncovered = scope.get("uncovered") or {}
    if uncovered:
        parts += ["<h2>Not covered</h2><ul>",
                  *(f"<li>{escape(name)}: {escape(needs)}</li>" for name, needs in uncovered.items()), "</ul>"]
    parts.append('<p class="muted">Curio\'s sample photos are from Mapillary, '
                 '<a href="https://creativecommons.org/licenses/by-sa/4.0/">CC BY-SA 4.0</a>. Dollars are at the list '
                 "prices of scripts/skill_eval_prices.json.</p></body></html>")
    return "\n".join(parts) + "\n"


def build(out: Path, models: list[str], *, scope: dict, probes: dict | None = None, exits: dict | None = None,
          prices: Path = shared.PRICES, run_url: str | None = None) -> tuple[list[Builds], list[str]]:
    """Read every model's folder under ``out/results/``, write the page and the
    summary under *out*, and return what was read and what fails the run."""
    table, runs = shared.load_config(prices, "prices"), []
    for model in models:
        one = read(model, out / "results" / shared.slug(model), scope.get("builds") or [], price=table.get(model))
        one.probe, one.exit_code = (probes or {}).get(model), (exits or {}).get(model)
        runs.append(one)
    problems = gate(runs, scope)
    (out / PAGE).write_text(page(runs, problems, scope=scope, run_url=run_url), encoding="utf-8")
    (out / shared.SUMMARY).write_text(markdown(runs, problems, scope=scope), encoding="utf-8")
    return runs, problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path, help="the folder ci_skill_evals.py build wrote")
    args = parser.parse_args(argv)
    scope = json.loads((args.out / "scope.json").read_text(encoding="utf-8"))
    models = [path.name for path in sorted((args.out / "results").iterdir()) if path.is_dir()]
    _, problems = build(args.out, models, scope=scope)
    print((args.out / shared.SUMMARY).read_text(encoding="utf-8"))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
