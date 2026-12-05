"""Command-line entry point: ``syn <command>``.

Adapted from paleo-atlas ``src/paleo/cli.py``. Every pipeline step is a command with a
reliable exit code, so GitHub Actions (or any orchestrator) calls exactly the same thing.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

import typer

from synaptica import __version__, config

app = typer.Typer(help="SYNAPTICA data pipeline.", no_args_is_help=True)
report_app = typer.Typer(help="Run log in data/runs/ (one record per pipeline run).")
app.add_typer(report_app, name="report")
ingest_app = typer.Typer(help="Download new items from each source to data/raw/.")
app.add_typer(ingest_app, name="ingest")
news_app = typer.Typer(help="Neuro News: neuroscience filter, type and grouping.")
app.add_typer(news_app, name="news")
eval_app = typer.Typer(help="Evaluations against hand labels (eval/).")
app.add_typer(eval_app, name="eval")
mirror_app = typer.Typer(help="Weekly mirror of the marts in BigQuery (D1, step 29).")
review_app = typer.Typer(help="Sofía's review queue: her page and her Issues (ADR 0005).")
app.add_typer(review_app, name="review")
app.add_typer(mirror_app, name="mirror")
atlas_app = typer.Typer(help="Neuro Atlas: the viewer's data files, one folder per atlas.")
app.add_typer(atlas_app, name="atlas")
glossary_app = typer.Typer(help="Neuro Glossary: terms, their Wikipedia sources and texts.")
app.add_typer(glossary_app, name="glossary")
lab_app = typer.Typer(help="Neuro Lab: one page per laboratory technique.")
app.add_typer(lab_app, name="lab")
learn_app = typer.Typer(help="Neuro Learn (Phase 3): sources, nothing published yet.")
app.add_typer(learn_app, name="learn")
diseases_app = typer.Typer(help="Neuro Diseases (Phase 3): timeline and trials, unpublished.")
app.add_typer(diseases_app, name="diseases")


def _llm(provider: str | None, model: str | None):
    """The LLM to use, or None: no model is called unless a provider is given."""
    if provider is None:
        return None
    from synaptica.llm import LLM

    return LLM(provider, model or DEFAULT_MODELS[provider])


# Decision D4: Groq's writer model in Actions; Qwen 9B for the local initial load.
DEFAULT_MODELS = {"groq": "qwen/qwen3.8-27b", "ollama": "paleo-qwen3.5-9b"}
ProviderOption = Annotated[
    str | None, typer.Option(help="groq or ollama; without it, no model is called.")
]
ModelOption = Annotated[str | None, typer.Option(help="Model name (default per provider).")]

REQUIRED_PYTHON = (3, 14)


def _show_version(value: bool) -> None:
    if value:
        typer.echo(f"syn {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    verbose: Annotated[bool, typer.Option("--verbose", "-v")] = False,
    version: Annotated[
        bool,
        typer.Option("--version", callback=_show_version, is_eager=True, help="Show the version."),
    ] = False,
) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    # httpx logs every request URL at INFO, query string included: keys sent as a
    # parameter (OpenAlex's api_key) would end up in the Actions log with --verbose.
    logging.getLogger("httpx").setLevel(logging.WARNING)


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str
    required: bool = True


def run_checks() -> list[Check]:
    """Environment checks for `syn doctor`. No network access."""
    py = sys.version_info[:2]
    checks = [
        Check(
            "Python",
            py == REQUIRED_PYTHON,
            f"{py[0]}.{py[1]} (needs {REQUIRED_PYTHON[0]}.{REQUIRED_PYTHON[1]})",
        ),
        Check(
            "git",
            shutil.which("git") is not None,
            "on PATH" if shutil.which("git") else "not found",
        ),
    ]
    data = config.get_paths().data
    checks.append(
        Check(
            "Data directory",
            True,
            f"{data} ({'exists' if data.is_dir() else 'not created yet'})",
            required=False,
        )
    )
    for var in config.ENV_VARS:
        is_set = bool(os.environ.get(var.name))
        checks.append(
            Check(
                var.name,
                is_set or not var.required,
                f"{'set' if is_set else 'not set'} · {var.purpose}",
                required=var.required,
            )
        )
    return checks


@app.command()
def doctor(
    llm: Annotated[
        str | None,
        typer.Option(help="Also check that this provider accepts its API key (no tokens)."),
    ] = None,
) -> None:
    """Check the environment and the variables the pipeline needs (exit 1 on a failure)."""
    checks = run_checks()
    if llm:
        from synaptica.llm import check_key

        ok, detail = check_key(llm)
        checks.append(Check(f"{llm} API key", ok, detail))
    for c in checks:
        mark = "✓" if c.ok else "✗"
        note = "" if c.required else " (optional)"
        typer.echo(f"{mark} {c.name}{note}: {c.detail}")
    if any(c.required and not c.ok for c in checks):
        raise typer.Exit(code=1)


@report_app.command("start")
def report_start(
    trigger: Annotated[str, typer.Option(help="schedule, backup, manual or local.")] = "local",
    changed: Annotated[bool, typer.Option(help="Change detection found something new.")] = True,
) -> None:
    """Record that a run started and what change detection found (data/runs/)."""
    from synaptica import report

    try:
        run = report.start_run(config.get_paths().data, trigger=trigger, changed=changed)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--trigger") from exc
    typer.echo(f"Run started {run['started_at']} ({trigger}, changed={changed})")


@report_app.command("finish")
def report_finish(
    jobs: Annotated[
        Path | None, typer.Option(help="GitHub API dump of this run's jobs (step durations).")
    ] = None,
    outcome: Annotated[
        list[str] | None,
        typer.Option(
            help="'Step name=outcome' of a continue-on-error step (repeatable): the API "
            "shows such a step as a success even when it failed."
        ),
    ] = None,
) -> None:
    """Complete the current run record and print the report as Markdown."""
    from synaptica import report

    outcomes = dict(o.rsplit("=", 1) for o in outcome or [] if "=" in o)
    try:
        run = report.finish_run(
            config.get_paths().data,
            run_results=config.project_root() / "dbt" / "target" / "run_results.json",
            jobs=jobs,
            outcomes=outcomes,
        )
    except RuntimeError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(report.markdown(run))


@report_app.command("ran-today")
def report_ran_today() -> None:
    """Exit 0 if a run already finished without failures today (UTC), 1 otherwise."""
    from synaptica import report

    raise typer.Exit(0 if report.ran_today(config.get_paths().data) else 1)


@ingest_app.command("pubmed")
def ingest_pubmed(
    days: Annotated[
        int, typer.Option(min=1, max=30, help="Records that entered PubMed in the last N days.")
    ] = 3,
) -> None:
    """New neuroscience records from PubMed: metadata, MeSH; abstracts only to the cache."""
    from synaptica.http import HttpError, make_client
    from synaptica.ingest import pubmed

    try:
        with make_client() as client:
            result = pubmed.ingest(client, days=days)
    except HttpError as exc:
        typer.echo(f"PubMed failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"PubMed: {result.found} records in {days} day(s); "
        f"{result.summaries_requested} new summaries ({result.summaries_new_versions} stored); "
        f"{result.medline_requested} MEDLINE records checked "
        f"({result.medline_new_versions} new versions, {result.abstracts_cached} abstracts cached)"
    )


@ingest_app.command("crossref")
def ingest_crossref(
    days: Annotated[
        int, typer.Option(min=1, max=60, help="Notices deposited in the last N days.")
    ] = 3,
) -> None:
    """Retraction, correction and other notices from Crossref, for the study signals."""
    from synaptica.http import HttpError, make_client
    from synaptica.ingest import crossref

    try:
        with make_client() as client:
            result = crossref.ingest(client, days=days)
    except HttpError as exc:
        typer.echo(f"Crossref failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    listed = ", ".join(f"{k} {v}" for k, v in result.notices.items())
    typer.echo(f"Crossref: {listed}; {result.new_versions} new or changed notices stored")


@ingest_app.command("retractionwatch")
def ingest_retractionwatch() -> None:
    """Retraction Watch database (via Crossref), for retractions with no Crossref notice."""
    from synaptica.http import HttpError, make_client
    from synaptica.ingest import retractionwatch

    try:
        with make_client() as client:
            result = retractionwatch.ingest(client)
    except HttpError as exc:
        typer.echo(f"Retraction Watch failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if not result.downloaded:
        typer.echo("Retraction Watch: not modified since the last run")
        return
    typer.echo(
        f"Retraction Watch: {result.rows} rows, {result.kept} with a DOI or PMID; "
        f"{result.new_versions} new or changed records stored ({result.removed} removed)"
    )


@ingest_app.command("europepmc")
def ingest_europepmc(
    days: Annotated[
        int, typer.Option(min=1, max=30, help="Open-access records indexed in the last N days.")
    ] = 3,
) -> None:
    """Open-access records from Europe PMC: metadata and licence (full text on demand)."""
    from synaptica.http import HttpError, make_client
    from synaptica.ingest import europepmc

    try:
        with make_client() as client:
            result = europepmc.ingest(client, days=days)
    except HttpError as exc:
        typer.echo(f"Europe PMC failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Europe PMC: {result.found} open-access records in {days} day(s); "
        f"{result.new_versions} new or changed stored"
    )
    # v261: the Neuro Lab techniques found only in the methods. Never fails the step.
    from synaptica.lab.studies import methods_techniques

    with make_client() as client:
        kept = europepmc.ingest_methods(client, methods_techniques(), days=days)
    for tid, n in kept.items():
        typer.echo(f"Europe PMC methods, {tid}: " + ("query failed, file unchanged" if n is None
                                                     else f"{n} articles kept"))  # fmt: skip


@ingest_app.command("biorxiv")
def ingest_biorxiv(
    days: Annotated[
        int, typer.Option(min=1, max=60, help="Preprints posted in the last N days.")
    ] = 7,
) -> None:
    """Neuro preprints from bioRxiv and medRxiv, latest version per DOI."""
    from synaptica.http import HttpError, make_client
    from synaptica.ingest import biorxiv

    try:
        with make_client() as client:
            result = biorxiv.ingest(client, days=days)
            published = biorxiv.ingest_published(client)
    except HttpError as exc:
        typer.echo(f"bioRxiv/medRxiv failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    found = ", ".join(f"{k} {v}" for k, v in result.found.items())
    stored = ", ".join(f"{k} {v}" for k, v in result.new_versions.items())
    typer.echo(
        f"Preprints in {days} day(s): {found}; new or changed stored: {stored}; "
        f"{result.abstracts_cached} abstracts cached; published links stored: "
        + ", ".join(f"{k} {v}" for k, v in published.items())
    )


@ingest_app.command("journals")
def ingest_journals() -> None:
    """Nature, Science, Cell and sister journals: metadata and links (Crossref fallback)."""
    from synaptica.http import make_client
    from synaptica.ingest import journals

    with make_client() as client:
        result = journals.ingest(client)
    listed = ", ".join(f"{k} {v}" for k, v in result.items.items())
    typer.echo(f"Journals: {listed}; {result.new_versions} new or changed stored")
    if result.via_crossref:
        typer.echo(f"  via Crossref: {', '.join(result.via_crossref)}")
    if result.failed:
        typer.echo(f"  failed: {', '.join(result.failed)}", err=True)
        raise typer.Exit(code=1)


@ingest_app.command("news")
def ingest_news() -> None:
    """Popular-science news feeds (SINC, The Conversation, ScienceDaily)."""
    from synaptica.http import make_client
    from synaptica.ingest import news

    with make_client() as client:
        result = news.ingest(client)
    typer.echo(
        f"News: {result.items} articles in {result.feeds} feeds; "
        f"{result.new_versions} new or changed stored"
    )
    if result.failed:
        typer.echo(f"  failed: {', '.join(result.failed)}", err=True)
        raise typer.Exit(code=1)


@ingest_app.command("classics")
def ingest_classics() -> None:
    """OpenAlex: the most cited works of each neuroscience subfield, once a week, for the
    Clásicos proposal in Sofía's queue (step 24a)."""
    from synaptica.http import HttpError, RateLimited, make_client
    from synaptica.ingest import classics

    try:
        with make_client() as client:
            result = classics.ingest(client)
    except RateLimited as exc:  # its daily budget is used up: not red (D10), retried tomorrow
        typer.echo(f"OpenAlex (Clásicos): rate limited for today, tried again on the next run: "
                   f"{exc}", err=True)  # fmt: skip
        raise typer.Exit(code=0) from exc
    except HttpError as exc:
        typer.echo(f"OpenAlex (Clásicos) failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    if result.skipped:
        typer.echo("Clásicos: this week is already listed")
    else:
        typer.echo(f"Clásicos: {result.works} works in {result.subfields} subfields; "
                   f"{result.new_versions} stored")  # fmt: skip


@ingest_app.command("openalex")
def ingest_openalex() -> None:
    """OpenAlex topics and citations for the general-journal items (by DOI, filter only)."""
    from synaptica.http import HttpError, RateLimited, make_client
    from synaptica.ingest import openalex

    try:
        with make_client() as client:
            result = openalex.ingest(client)
    except RateLimited as exc:  # its daily budget is used up: not red (D10), retried tomorrow
        typer.echo(f"OpenAlex: rate limited for today, tried again on the next run: "
                   f"{exc}", err=True)  # fmt: skip
        raise typer.Exit(code=0) from exc
    except HttpError as exc:
        typer.echo(f"OpenAlex failed: {exc}", err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"OpenAlex: {result.asked} DOIs asked, {result.found} found; {result.new_versions} stored"
    )


@news_app.command("neuro")
def news_neuro(
    provider: ProviderOption = None,
    model: ModelOption = None,
    limit: Annotated[int | None, typer.Option(help="Ask the model about N items at most.")] = None,
) -> None:
    """Which items of the general journals and feeds are neuroscience: OpenAlex rules, then
    the LLM for the rest (derived/news/neuro.json)."""
    from synaptica.llm import QuotaExhausted
    from synaptica.news import neuro

    try:
        result = neuro.decide(_llm(provider, model), limit=limit)
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest stays undecided", err=True)
        raise typer.Exit(code=0) from exc
    basis = ", ".join(f"{k} {v}" for k, v in (result.by_basis or {}).items())
    typer.echo(
        f"Neuro filter: {result.items} items; {basis or 'nothing decided'}; "
        f"{result.llm_asked} answered by the LLM; {result.undecided} undecided"
    )


@news_app.command("classify")
def news_classify(
    provider: ProviderOption = None,
    model: ModelOption = None,
    limit: Annotated[int | None, typer.Option(help="Classify N items at most.")] = None,
    budget: Annotated[
        float, typer.Option(help="Seconds of LLM calls; then it stops (each batch is saved).")
    ] = 1020.0,
) -> None:
    """Type of the Neuro News items (studies that pass the prefilter and neuro news) with
    the LLM -> derived/news/types.json. Reads the warehouse: run `syn build` first. Stops
    itself after --budget seconds (the pipeline kills it at 20 minutes); the rest waits."""
    from synaptica.llm import QuotaExhausted
    from synaptica.news import classify

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: nothing classified.")
        raise typer.Exit(0)
    if not classify.warehouse_path().exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    try:
        result = classify.run(llm, limit=limit, budget=budget)
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest waits for the next run", err=True)
        raise typer.Exit(0) from exc
    typer.echo(
        f"Classified {result.classified} of {result.total} items "
        f"({result.up_to_date} up to date, {result.missing} left out by the model)"
        + (f"; time budget reached, {result.left} wait for the next run" if result.left else "")
    )


@news_app.command("classics")
def news_classics(
    titles: Annotated[Path, typer.Option(help="Her list: one title per line, in her order.")],
    start_week: Annotated[str, typer.Option(help="ISO week of the first five, e.g. 2026-W48.")],
    chosen_at: Annotated[str, typer.Option(help="Date of her answer (YYYY-MM-DD).")],
    source: Annotated[str, typer.Option(help="Where her answer is recorded.")],
    doi: Annotated[
        list[str] | None, typer.Option(help="N=DOI (or N=W… OpenAlex id) checked by hand.")
    ] = None,
    lang: Annotated[list[str] | None, typer.Option(help="N=es|de: a title not in English.")] = None,
) -> None:
    """Sofía's own Clásicos (v238): her titles with OpenAlex's metadata (CC0) →
    src/synaptica/news/classics_sofia.json. By hand, never in the pipeline; no LLM."""
    import json

    from synaptica.http import make_client
    from synaptica.news import sofia_classics

    def pairs(values: list[str] | None) -> dict[int, str]:
        return {int(k): v for k, v in (x.split("=", 1) for x in values or [])}

    names = [t.strip() for t in titles.read_text("utf-8").splitlines() if t.strip()]
    with make_client() as client:
        data = sofia_classics.resolve(client, names, chosen_at=chosen_at, source=source,
                                      start_week=start_week, dois=pairs(doi))  # fmt: skip
    for n, code in pairs(lang).items():
        data["works"][n - 1]["lang"] = code
    sofia_classics.LIST.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n",
                                   "utf-8")  # fmt: skip
    for n, w in enumerate(data["works"], 1):
        if w["match"] not in ("exact", "doi"):
            typer.echo(f"  {n} {w['match']}: {w['title_hers']} -> {w.get('title')}", err=True)
    typer.echo(
        f"Clásicos de Sofía: {len(names)} titles, "
        f"{sum(1 for w in data['works'] if w.get('doi') or w.get('openalex'))} found"
    )


@news_app.command("group")
def news_group(
    provider: ProviderOption = None,
    model: ModelOption = None,
    budget: Annotated[
        float, typer.Option(help="Seconds of LLM calls; then it stops and saves the groups.")
    ] = 150.0,
) -> None:
    """Group the neuro news items that tell the same story (LLM on each candidate pair)
    -> derived/news/groups.json. Reads the warehouse: run `syn build` first. Stops itself
    after --budget seconds (the pipeline kills it at 5 minutes); the rest waits."""
    from synaptica.llm import QuotaExhausted
    from synaptica.news import classify, group

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: nothing grouped.")
        raise typer.Exit(0)
    if not classify.warehouse_path().exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    try:
        result = group.run(llm, budget=budget)
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest waits for the next run", err=True)
        raise typer.Exit(0) from exc
    line = (
        f"Grouping: {result['items']} items, {result['candidates']} candidate pairs, "
        f"{result['same']} same story; {result['groups']} groups ({result['grouped']} items "
        "in groups of two or more)"
    )
    if result["pending"]:
        line += f"; time budget reached, {result['pending']} pairs wait for the next run"
    typer.echo(line)


@eval_app.command("news")
def eval_news(
    gold: Annotated[Path, typer.Option(help="Sofía's labels: key,type.")] = Path(
        "eval/news/labels.csv"
    ),
    pairs: Annotated[
        Path | None, typer.Option(help="Hand-labelled pairs: key_a,key_b,same (yes/no).")
    ] = None,
    out: Annotated[Path | None, typer.Option(help="Write the Markdown report here.")] = None,
) -> None:
    """Macro F1 of the LLM's stored types and of the TF-IDF baseline on the hand labels;
    with --pairs, precision and recall of the same-story pairs."""
    from synaptica.news import classify, evaluate, group

    report = ""
    if gold.exists():
        from synaptica.news import labels

        if not classify.warehouse_path().exists():
            typer.echo("No warehouse yet: run `syn build` first (headlines live there).", err=True)
            raise typer.Exit(1)
        rows = evaluate.load_gold(gold)
        llm_types = {k: r["type"] for k, r in classify.load_types(classify.types_path()).items()}
        texts = labels.label_texts([r["key"] for r in rows], classify.warehouse_path())
        report = evaluate.report_markdown(evaluate.evaluate(rows, llm_types, texts))
    elif pairs is None:
        typer.echo(f"No labels at {gold} yet (Sofía's labels arrive with step 14b).", err=True)
        raise typer.Exit(1)
    if pairs is not None:
        # The gold holds only keys and yes/no; the texts come from the warehouse.
        labelled = evaluate.load_pairs(pairs)
        if not classify.warehouse_path().exists():
            typer.echo("No warehouse yet: run `syn build` first (pair texts live there).", err=True)
            raise typer.Exit(1)
        keys = [p[k] for p in labelled for k in ("key_a", "key_b")]
        items = evaluate.news_texts(keys, classify.warehouse_path())
        texts = {k: evaluate.pair_text(v) for k, v in items.items()}
        answers = evaluate.load_answers(group.pairs_path())
        result = evaluate.evaluate_pairs(labelled, answers, texts)
        report += ("\n" if report else "") + evaluate.pairs_markdown(result)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(report, encoding="utf-8")
    typer.echo(report)


@eval_app.command("pairs-sheet")
def eval_pairs_sheet(
    out: Annotated[Path, typer.Option(help="The sheet (CSV), outside the repository.")],
    top: Annotated[int, typer.Option(help="Pairs most alike by TF-IDF.")] = 30,
    sample: Annotated[int, typer.Option(help="Pairs at random from the rest.")] = 20,
) -> None:
    """Blind sheet of same-story pairs for Aday: every LLM "yes", the most alike, every
    pair across languages and a random control, without the LLM's answer (no LLM call)."""
    from synaptica.news import classify, evaluate, group, pair_sheet

    if not classify.warehouse_path().exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    if not pair_sheet.outside_repo(out):
        typer.echo(f"{out}: the sheet has the feeds' texts; write it outside the repository.",
                   err=True)  # fmt: skip
        raise typer.Exit(1)
    answers = evaluate.load_answers(group.pairs_path())
    keys = [k for p in answers for k in p]
    items = evaluate.news_texts(keys, classify.warehouse_path())
    pairs = pair_sheet.select(answers, items, top=top, sample=sample)
    pair_sheet.write_sheet(out, pairs, items)
    typer.echo(f"{len(pairs)} pairs of {len(answers)} judged to {out}. Fill `same` with yes or "
               "no, then `syn eval pairs-gold`.")  # fmt: skip


@eval_app.command("pairs-gold")
def eval_pairs_gold(
    sheet: Annotated[Path, typer.Option(help="The labelled sheet.")],
    out: Annotated[Path, typer.Option(help="The gold: keys and yes/no only.")] = Path(
        "eval/news/pairs.csv"
    ),
) -> None:
    """Keep only key_a,key_b,same of the labelled sheet (the texts stay out of the repo)."""
    from synaptica.news import pair_sheet

    try:
        n = pair_sheet.to_gold(sheet, out)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{n} labelled pairs to {out}.")


@eval_app.command("labels-gold")
def eval_labels_gold(
    out: Annotated[Path, typer.Option(help="The gold: keys and types only.")] = Path(
        "eval/news/labels.csv"
    ),
) -> None:
    """Sofía's headline labels (step 14b) from her review log to key,type (no texts)."""
    from synaptica.news import classify, labels
    from synaptica.review.apply import read_log

    keys = classify.load_types(classify.types_path()).keys()
    try:
        rows = labels.gold_rows(read_log(_review_dir()), keys)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(labels.gold_csv(rows), encoding="utf-8")
    typer.echo(f"{len(rows)} labels to {out} (target {labels.TARGET}).")


LimitOption = Annotated[int | None, typer.Option(help="Call the model for N studies at most.")]
UntilOption = Annotated[
    str | None, typer.Option(help="Start no new study after this local time (HH:MM).")
]
StudyOption = Annotated[
    list[str] | None, typer.Option("--study", help="Only this study_id (repeatable).")
]


def _narrative_studies(study: list[str] | None) -> list[dict]:
    from synaptica.narrative import pipeline
    from synaptica.news import classify

    if not classify.warehouse_path().exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    return pipeline.select(study_ids=study)


def _outcomes(verb: str, result) -> str:
    counts = ", ".join(f"{k} {v}" for k, v in sorted(result.counts.items())) or "nothing new"
    line = (f"{verb} {result.done} of {result.total} studies "
            f"({result.up_to_date} up to date): {counts}")  # fmt: skip
    if result.stopped == "deadline":
        line += "; deadline reached, the rest stays pending"
    return line


def _until(until: str | None):
    import datetime as dt

    from synaptica.narrative import pipeline

    return pipeline.deadline(until, dt.datetime.now())


@app.command()
def facts(
    provider: ProviderOption = None,
    model: ModelOption = None,
    limit: LimitOption = None,
    study: StudyOption = None,
    until: UntilOption = None,
) -> None:
    """Verified facts of the studies to summarize -> derived/facts/ (quotes only in
    data/cache/). Reads the warehouse: run `syn build` and `syn news classify` first."""
    from synaptica.http import make_client
    from synaptica.llm import QuotaExhausted
    from synaptica.narrative import pipeline

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: no facts extracted.")
        raise typer.Exit(0)
    studies = _narrative_studies(study)
    try:
        with make_client() as client:  # Europe PMC full text, on demand
            result = pipeline.run_facts(
                llm, studies, client=client, limit=limit, until=_until(until)
            )
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest waits for the next run", err=True)
        raise typer.Exit(0) from exc
    typer.echo(_outcomes("Facts for", result))


@app.command()
def write(
    provider: ProviderOption = None,
    model: ModelOption = None,
    limit: LimitOption = None,
    study: StudyOption = None,
    until: UntilOption = None,
) -> None:
    """English and Spanish summaries from the facts, checked -> derived/texts/ (or
    derived/texts_review/ when they fail; the site then shows the fallback text)."""
    from synaptica.llm import QuotaExhausted
    from synaptica.narrative import pipeline

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: nothing written.")
        raise typer.Exit(0)
    studies = _narrative_studies(study)
    try:
        result = pipeline.run_write(llm, studies, limit=limit, until=_until(until))
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest waits for the next run", err=True)
        raise typer.Exit(0) from exc
    typer.echo(_outcomes("Wrote", result))


@app.command()
def recheck() -> None:
    """Today's Spanish checks again on the failed Spanish texts, with no model call: those
    that pass now move to derived/texts/ (still to be judged)."""
    from synaptica.narrative import pipeline

    result = pipeline.run_recheck()
    counts = ", ".join(f"{k} {v}" for k, v in sorted(result.counts.items())) or "nothing"
    typer.echo(f"Rechecked {result.done} Spanish texts: {counts}")


# Decision D4: the judge is of another family than the writer.
DEFAULT_JUDGE_MODELS = {"groq": "openai/gpt-oss-120b"}


@app.command()
def judge(
    provider: ProviderOption = None,
    model: ModelOption = None,
    limit: LimitOption = None,
    study: StudyOption = None,
    until: UntilOption = None,
) -> None:
    """Independent judge (another model family) on the verified summaries: a text is
    published only if it passes; a rejected one goes to derived/texts_review/."""
    from synaptica.llm import LLM, QuotaExhausted
    from synaptica.narrative import pipeline

    if provider is None:
        typer.echo("No --provider given: nothing judged.")
        raise typer.Exit(0)
    name = model or DEFAULT_JUDGE_MODELS.get(provider)
    if name is None:
        typer.echo(f"No default judge for {provider}: pass --model.", err=True)
        raise typer.Exit(1)
    studies = _narrative_studies(study)
    try:
        result = pipeline.run_judge(LLM(provider, name), studies, limit=limit, until=_until(until))
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest waits for the next run", err=True)
        raise typer.Exit(0) from exc
    except ValueError as exc:  # same family as the writer
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(_outcomes("Judged", result))


@app.command()
def weekly(
    provider: ProviderOption = None,
    model: ModelOption = None,
    judge_model: Annotated[
        str | None, typer.Option(help="Judge model (default per provider, D4).")
    ] = None,
    week: Annotated[
        str | None, typer.Option(help="ISO week such as 2026-W45 (default: last week).")
    ] = None,
) -> None:
    """Weekly summary of the studies whose summaries were published that week: same
    chain, checks and judge -> derived/weekly/ (or weekly_review/, with the fallback)."""
    from synaptica.llm import LLM, QuotaExhausted
    from synaptica.narrative import weekly as weekly_mod
    from synaptica.news import classify
    from synaptica.store import utc_today

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: nothing written.")
        raise typer.Exit(0)
    judge_name = judge_model or DEFAULT_JUDGE_MODELS.get(provider)
    if judge_name is None:
        typer.echo(f"No default judge for {provider}: pass --judge-model.", err=True)
        raise typer.Exit(1)
    if not classify.warehouse_path().exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    key = week or weekly_mod.last_week(utc_today())
    chosen = weekly_mod.choose(weekly_mod.candidates(key))
    if weekly_mod.is_up_to_date(key, chosen):
        typer.echo(f"Weekly summary {key}: up to date ({len(chosen)} studies)")
        raise typer.Exit(0)
    try:
        status = weekly_mod.write_weekly(llm, LLM(provider, judge_name), key, chosen)
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the weekly summary waits", err=True)
        raise typer.Exit(0) from exc
    except ValueError as exc:  # judge of the writer's family
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Weekly summary {key}: {status} ({len(chosen)} studies)")


@app.command()
def build(
    as_of: Annotated[
        str | None, typer.Option(help="Pin 'today' (YYYY-MM-DD) for date-based tests (CI).")
    ] = None,
) -> None:
    """Rebuild the warehouse: ``dbt build`` (models and tests) on data/raw/."""
    dbt_dir = config.project_root() / "dbt"
    env = {**os.environ, "SYN_DATA_DIR": str(config.get_paths().data)}
    # --full-refresh: the warehouse is rebuilt from data/ on every run (D1), so a seed whose
    # columns changed is recreated instead of loaded into the old table.
    cmd = ["dbt", "build", "--full-refresh", "--project-dir", str(dbt_dir),
           "--profiles-dir", str(dbt_dir)]  # fmt: skip
    if as_of:
        cmd += ["--vars", f"{{as_of: '{as_of}'}}"]
    raise typer.Exit(subprocess.run(cmd, env=env, check=False).returncode)


@atlas_app.command("build")
def atlas_build(
    out: Annotated[
        str | None, typer.Option(help="Output folder [default: site/static/atlas].")
    ] = None,
    cache: Annotated[
        str | None, typer.Option(help="Download cache [default: data/cache/atlas].")
    ] = None,
    offline: Annotated[
        bool, typer.Option("--offline", help="Only the cache: fail instead of downloading.")
    ] = False,
    no_nissl: Annotated[
        bool, typer.Option("--no-nissl", help="Skip the rat's Nissl sections (146 images).")
    ] = False,
) -> None:
    """Build the Neuro Atlas data from the atlases (by hand when an atlas changes; ADR D3).

    Needs the optional group: `uv sync --group atlas`. Never part of the daily pipeline."""
    try:
        from synaptica.atlas.build import build, http_fetch
    except ImportError as exc:  # numpy, nibabel, siibra… live in the optional group
        typer.echo(f"Missing the atlas group ({exc.name}): run `uv sync --group atlas`.", err=True)
        raise typer.Exit(1) from exc
    out_dir = Path(out) if out else config.project_root() / "site" / "static" / "atlas"
    cache_dir = Path(cache) if cache else config.get_paths().cache / "atlas"
    report = build(out_dir, cache_dir, nissl_sections=not no_nissl,
                   fetch=None if offline else http_fetch())  # fmt: skip
    for brain, r in report["initial_load"].items():
        flag = "" if r["within_budget"] else "  OVER THE 3 MB BUDGET"
        typer.echo(f"{brain:6} initial load {r['bytes'] / 1e6:5.2f} MB{flag}")
    for folder, n in report["on_demand"].items():
        typer.echo(f"{folder:8} on request  {n / 1e6:5.2f} MB")
    typer.echo(f"Neuro Atlas data → {out_dir}")


@atlas_app.command("mesh")
def atlas_mesh() -> None:
    """MeSH descriptors of the brain and their entry terms (NLM's SPARQL endpoint) ->
    src/synaptica/atlas/mesh/, which matches studies to the rat ↔ human pairs. By hand,
    never in the pipeline; the same MeSH writes the same file."""
    from synaptica.atlas import studies
    from synaptica.http import make_client

    with make_client() as client:
        rows = studies.fetch(client)
    changed = studies.write_vocabulary(rows)
    descriptors = len({r["ui"] for r in rows})
    typer.echo(f"MeSH {studies.TREE}: {descriptors} descriptors, {len(rows)} rows"
               + ("; changed" if changed else "; no change"))  # fmt: skip


@lab_app.command("mesh")
def lab_mesh() -> None:
    """MeSH descriptors under the roots of technique_terms.toml and their entry terms
    (NLM's SPARQL endpoint) -> src/synaptica/lab/mesh/, which matches studies to Neuro
    Lab's techniques. By hand, never in the pipeline; the same MeSH writes the same file."""
    from synaptica.http import make_client
    from synaptica.lab import studies

    with make_client() as client:
        rows = studies.fetch(client)
    changed = studies.write_vocabulary(rows)
    descriptors = len({r["ui"] for r in rows})
    typer.echo(f"MeSH (Neuro Lab): {descriptors} descriptors, {len(rows)} rows"
               + ("; changed" if changed else "; no change"))  # fmt: skip


@lab_app.command("images")
def lab_images() -> None:
    """The illustration of each technique's protocol (v252): the Wikimedia Commons file in
    its table row, only under a free licence, as WebP -> site/static/img/lab/ and its credit
    -> src/synaptica/lab/images.json. By hand, never in the pipeline; no LLM."""
    from synaptica.http import make_client
    from synaptica.lab import images
    from synaptica.lab.studies import techniques

    with make_client() as client:
        stored, failed = images.update(client, techniques())
    typer.echo(f"Neuro Lab images: {len(stored)} stored ({', '.join(stored) or 'none new'})")
    for f in failed:
        typer.echo(f"  failed: {f}", err=True)
    if failed:
        raise typer.Exit(1)


@lab_app.command("sources")
def lab_sources(
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Look up every technique again.")
    ] = False,
) -> None:
    """The Wikipedia lead (EN and ES) each Neuro Lab technique's texts will be written from,
    and the «limits» section of those with one in the table, at the lead's revision (or of
    a PMC article, v245: its text committed only under an open licence, else to the cache)
    -> src/synaptica/lab/sources.json. By hand, never in the pipeline; no LLM."""
    from synaptica.http import make_client
    from synaptica.lab import sources

    with make_client() as client:
        r = sources.update_sources(client, refresh=refresh, cache_root=config.get_paths().cache)
    typer.echo(f"Neuro Lab sources: {r.asked} asked, accepted EN {r.accepted['en']} / "
               f"ES {r.accepted['es']}, {r.sections} sections stored («limits», protocol), "
               f"{r.changed} changed")  # fmt: skip
    for f in r.failed:
        typer.echo(f"  failed: {f}", err=True)
    if r.failed:
        raise typer.Exit(1)


@atlas_app.command("sources")
def atlas_sources(
    refresh: Annotated[bool, typer.Option("--refresh", help="Look up every lead again.")] = False,
) -> None:
    """Per rat-human pair: its Wikidata item (by MeSH), the Wikipedia lead (EN and ES) its
    text will be written from, and the diseases located in it (Wikidata P927; saved, not
    published) -> src/synaptica/atlas/. By hand, never in the pipeline; no LLM."""
    from synaptica.atlas import sources
    from synaptica.http import make_client

    with make_client() as client:
        r = sources.update(client, refresh=refresh)
    typer.echo(f"Neuro Atlas sources: {r.items} Wikidata items; {r.leads.asked} leads asked, "
               f"accepted EN {r.leads.accepted['en']} / ES {r.leads.accepted['es']}; diseases "
               + ", ".join(f"{k} {n}" for k, n in r.diseases.items()))  # fmt: skip
    for a in r.ambiguous:
        typer.echo(f"  ambiguous (left empty): {a}", err=True)
    for f in r.leads.failed:
        typer.echo(f"  failed: {f}", err=True)
    if r.leads.failed:
        raise typer.Exit(1)


@lab_app.command("write")
def lab_write(
    provider: ProviderOption = None,
    model: ModelOption = None,
    only: Annotated[
        str | None, typer.Option(help="Comma-separated technique ids (redrafts them).")
    ] = None,
    spanish_only: Annotated[
        bool,
        typer.Option(
            "--spanish-only",
            help="Only texts whose Spanish failed: today's checks "
            "first, then (with --provider) their Spanish asked again.",
        ),
    ] = False,
    failed_only: Annotated[
        bool,
        typer.Option(
            "--failed-only",
            help="Only sections whose English failed, asked again alone (their facts "
            "taken again from the same source); the other section is not touched.",
        ),
    ] = False,
    protocol: Annotated[
        bool,
        typer.Option(
            "--protocol",
            help="Only the protocol (v253), from the article's procedure section; the "
            "other sections are not touched.",
        ),
    ] = False,
) -> None:
    """Draft «what it lets us see» and «limits» of each technique from its Wikipedia lead
    (facts -> EN -> ES, with the summaries' checks) -> src/synaptica/lab/texts.json. Not
    published: the drafts wait for Sofía. By hand, only with Aday's OK; never in the
    pipeline."""
    from synaptica.lab import texts

    llm = _llm(provider, model)
    if spanish_only:  # v223: with no --provider, no model at all
        again = texts.spanish_again(llm, only=only.split(",") if only else None)
        for key, st in again.items():
            typer.echo(f"{key}: {st}")
        typer.echo(
            f"Spanish again: {len(again)} techniques with a failed Spanish"
            + ("" if llm else " (checks only, no model)")
        )
        return
    if llm is None:
        typer.echo("No --provider given: nothing written.")
        raise typer.Exit(0)
    if protocol:  # v253
        done = texts.protocol(llm, only=only.split(",") if only else None)
        for tid, st in done.items():
            typer.echo(f"{tid}: protocol {st}")
        typer.echo(f"Protocols: {len(done)} asked, "
                   f"{sum(v == 'drafted' for v in done.values())} drafted")  # fmt: skip
        return
    if failed_only:  # v232
        from synaptica.http import make_client

        with make_client() as client:  # v245: a PMC section is read from the cache or fetched
            again = texts.english_again(
                llm,
                only=only.split(",") if only else None,
                cache_root=config.get_paths().cache,
                client=client,
            )
        for tid, by_section in again.items():
            typer.echo(f"{tid}: " + ", ".join(f"{k} {v}" for k, v in by_section.items()))
        done = sum(v == "drafted" for by in again.values() for v in by.values())
        typer.echo(f"English again: {len(again)} techniques, {done} sections drafted")
        return
    from synaptica.http import make_client

    with make_client() as client:  # v245: a PMC section is read from the cache or fetched
        status = texts.write(
            llm,
            only=only.split(",") if only else None,
            cache_root=config.get_paths().cache,
            client=client,
        )
    for tid, by_section in status.items():
        typer.echo(f"{tid}: " + ", ".join(f"{k} {v}" for k, v in by_section.items()))
    done = sum(v == "drafted" for by in status.values() for v in by.values())
    typer.echo(f"Neuro Lab texts: {len(status)} techniques asked, {done} sections drafted")


@atlas_app.command("write")
def atlas_write(
    provider: ProviderOption = None,
    model: ModelOption = None,
    only: Annotated[
        str | None, typer.Option(help="Comma-separated pair kinds (redrafts them).")
    ] = None,
    spanish_only: Annotated[
        bool,
        typer.Option(
            "--spanish-only",
            help="Only texts whose Spanish failed: today's checks "
            "first, then (with --provider) their Spanish asked again.",
        ),
    ] = False,
) -> None:
    """Draft «what it is and what it does» of each rat <-> human pair from its Wikipedia
    lead (facts -> EN -> ES, with the summaries' checks; clinical facts never written) ->
    src/synaptica/atlas/texts.json. Not published: the drafts wait for Sofía. By hand, only
    with Aday's OK; never in the pipeline."""
    from synaptica.atlas import texts

    llm = _llm(provider, model)
    if spanish_only:  # v223: with no --provider, no model at all
        again = texts.spanish_again(llm, only=only.split(",") if only else None)
        for key, st in again.items():
            typer.echo(f"{key}: {st}")
        typer.echo(
            f"Spanish again: {len(again)} pairs with a failed Spanish"
            + ("" if llm else " (checks only, no model)")
        )
        return
    if llm is None:
        typer.echo("No --provider given: nothing written.")
        raise typer.Exit(0)
    status = texts.write(llm, only=only.split(",") if only else None)
    for kind, st in status.items():
        typer.echo(f"{kind}: {st}")
    done = sum(v == "drafted" for v in status.values())
    typer.echo(f"Neuro Atlas texts: {len(status)} pairs asked, {done} drafted")


@atlas_app.command("intro-sources")
def atlas_intro_sources() -> None:
    """The Wikipedia sections Neuro Atlas's introduction (3) and its «more differences» (4,
    v248) are drafted from, each at its pinned revision ->
    src/synaptica/atlas/intro_sources.json. By hand, never in the pipeline; no LLM."""
    from synaptica.atlas import intro
    from synaptica.http import make_client

    fetched, failed = 0, []
    with make_client() as client:
        for part in intro.PARTS:  # v250: a PMC section's text to the cache (no CC licence)
            n, bad = intro.update(client, part=part, cache_root=config.get_paths().cache)
            fetched, failed = fetched + n, failed + bad
    total = sum(len(p.pinned) for p in intro.PARTS)
    typer.echo(f"Neuro Atlas introduction: {total} sections, {fetched} fetched")
    for f in failed:
        typer.echo(f"  failed: {f}", err=True)
    if failed:
        raise typer.Exit(1)


@atlas_app.command("intro-write")
def atlas_intro_write(
    provider: ProviderOption = None,
    model: ModelOption = None,
    redraft: Annotated[bool, typer.Option("--redraft", help="Ask again anyway.")] = False,
    more: Annotated[
        bool, typer.Option("--more", help="Draft «more differences» (v248) instead.")
    ] = False,
) -> None:
    """Draft Neuro Atlas's introduction, «human and rat: how to read the pairs», from its
    three sections (or, with --more, «more differences» from its four), facts per section
    -> EN -> ES with the summaries' checks, clinical facts never written ->
    src/synaptica/atlas/intro.json. Not published: the draft waits for Sofía. By hand, only
    with Aday's OK; never in the pipeline."""
    from synaptica.atlas import intro

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: nothing written.")
        raise typer.Exit(0)
    from synaptica.http import make_client

    part = intro.MORE if more else intro.INTRO
    with make_client() as client:  # v250: a PMC section is read from the cache or fetched
        status = intro.write(
            llm, redraft=redraft, part=part, cache_root=config.get_paths().cache, client=client
        )
    typer.echo(f"Neuro Atlas introduction ({part.key}): {status}")


@atlas_app.command("measure")
def atlas_measure() -> None:
    """How the Neuro Atlas abstract rule (two mentions) behaves at 1, 2 or 3 mentions, with
    the abstracts of the private cache: counts and PMIDs only, no text (A2.2). Reads the
    warehouse (syn build first); no network, no LLM."""
    from synaptica.atlas import studies

    paths = config.get_paths()
    warehouse = paths.data / "warehouse.duckdb"
    if not warehouse.exists():
        typer.echo(f"No warehouse at {warehouse}: run syn build first.", err=True)
        raise typer.Exit(2)
    m = studies.measure(warehouse, cache_root=paths.data / "cache")
    typer.echo(studies.measure_markdown(m), nl=False)


@app.command()
def figures() -> None:
    """Figure 1 of the «Latest» studies in PMC's open-access bucket, as WebP (reads the
    warehouse: run ``syn build`` first). Metadata to derived/figures/, files to cache/."""
    from synaptica import figures as figures_mod
    from synaptica.http import make_client
    from synaptica.news.classify import warehouse_path

    warehouse = warehouse_path()
    if not warehouse.exists():
        typer.echo("No warehouse: run `syn build` first", err=True)
        raise typer.Exit(1)
    with make_client() as client:
        r = figures_mod.run(client, figures_mod.studies_to_show(warehouse))
    typer.echo(
        f"Figures: {r.shown} studies with a PMCID; {r.found} new, {r.without} without one, "
        f"{r.up_to_date} up to date, {r.refetched} fetched again, {r.failed} failed, "
        f"{r.removed} old files removed"
    )


@app.command()
def titles(
    provider: ProviderOption = None,
    model: ModelOption = None,
    limit: Annotated[int | None, typer.Option(help="Translate N titles at most.")] = None,
) -> None:
    """Spanish titles of the studies the site shows («Latest» and Nature · Science · Cell)
    with the LLM, each checked against its English title -> derived/titles/es.json. Reads
    the warehouse: run `syn build` first. A title that fails shows the English original."""
    from synaptica.llm import QuotaExhausted
    from synaptica.news import titles as titles_mod

    llm = _llm(provider, model)
    if llm is None:
        typer.echo("No --provider given: nothing translated.")
        raise typer.Exit(0)
    if not titles_mod.warehouse_path().exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    try:
        r = titles_mod.run(llm, limit=limit)
    except QuotaExhausted as exc:
        typer.echo(f"LLM quota used up: {exc}; the rest waits for the next run", err=True)
        raise typer.Exit(0) from exc
    typer.echo(
        f"Titles: {r.translated} translated and {r.failed} failed the checks (original "
        f"kept) of {r.total}; {r.up_to_date} up to date, {r.missing} left out by the model"
    )


@app.command()
def site(
    out: Annotated[str | None, typer.Option(help="Output folder [default: site/_build].")] = None,
    check: Annotated[
        bool, typer.Option("--check", help="Only check the built site (links, hreflang…).")
    ] = False,
) -> None:
    """Render the static website (ES + EN), or check it (adapted from paleo-atlas)."""
    out_dir = Path(out) if out else config.project_root() / "site" / "_build"
    if check:
        from synaptica.site.check import check_site

        result = check_site(out_dir)
        for problem in result.problems[:50]:
            typer.echo(f"  {problem}")
        typer.echo(f"Checked {result.pages} pages: {len(result.problems)} problems")
        raise typer.Exit(0 if result.passed else 1)
    from synaptica.site.build import build_site

    try:
        built = build_site(out_dir, data_dir=config.get_paths().data)
    except RuntimeError as exc:  # a folder `syn site` did not create
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Site: {built['pages']} pages ({', '.join(built['kinds'])}) → {out_dir}")
    if built.get("lab"):  # B2's measure in the run log: counts only, never text
        typer.echo(
            "Neuro Lab studies (MeSH + text only + methods only): "
            + ", ".join(
                f"{k} {c['studies']} ({c['mesh']} + {c['text']} + {c['methods']})"
                for k, c in built["lab"].items()
            )
        )


@app.command()
def check() -> None:
    """Exit 0 if any source has something new, 1 if nothing changed and 2 if the check
    itself failed (adapted from paleo-atlas, its ADR D10). On 2 the workflow runs
    everything, so the error surfaces in the ingestion and the run report instead of
    passing for "no changes" (a lesson from Paleo)."""
    import httpx

    from synaptica.http import HttpError, make_client
    from synaptica.ingest import biorxiv, crossref, europepmc, journals, news, pubmed

    changed = []
    try:
        with make_client() as client:
            if pubmed.has_new_records(client):
                changed.append("pubmed")
            if crossref.has_new_notices(client):
                changed.append("crossref")
            if europepmc.has_new_records(client):
                changed.append("europepmc")
            if biorxiv.has_new_preprints(client):
                changed.append("biorxiv")
            if journals.has_new_items(client):
                changed.append("journals")
            if news.has_new_items(client):
                changed.append("news")
    except (HttpError, httpx.HTTPError) as exc:
        typer.echo(f"check failed: {exc}", err=True)
        raise typer.Exit(2) from exc
    if changed:
        typer.echo("changed: " + ", ".join(changed))
        raise typer.Exit(0)
    typer.echo("no changes")
    raise typer.Exit(1)


# --- review queue (plan, step R; ADR 0005) -------------------------------------------------

QueueOption = Annotated[Path, typer.Option(help="Review queue (JSON) the page shows.")]


def _review_dir() -> Path:
    """Her decision log: ``review/`` in the data folder (the data branch, from step 28)."""
    return config.get_paths().data / "review"


@review_app.command("queue")
def review_queue(
    out: Annotated[Path, typer.Option(help="Write the queue (JSON) here.")],
    today: Annotated[str | None, typer.Option(help="Day (ISO, UTC); default today.")] = None,
    run: Annotated[
        list[Path] | None,
        typer.Option(help="Also a past run's texts (its derived/ and summary.json); repeatable."),
    ] = None,
) -> None:
    """Today's queue: every source of items, minus what she decided, all of it but the
    optional spot-checks (v260). Then ``syn review page --queue`` on the same file."""
    import datetime as dt

    from synaptica.review.collect import collect, run_spot_checks

    paths = config.get_paths()
    day = dt.date.fromisoformat(today) if today else dt.datetime.now(dt.UTC).date()
    extra = [item for r in run or [] for item in run_spot_checks(r)]
    q = collect(
        paths.data / "warehouse.duckdb",
        paths.derived,
        _review_dir(),
        day,
        extra,
        cache_root=paths.cache,
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(q.model_dump_json(indent=1) + "\n", encoding="utf-8")
    held = sum(bool(i.warnings) for i in q.items)
    typer.echo(f"queue: {len(q.items)} items ({held} held edits) -> {out}")


@review_app.command("page")
def review_page(
    queue: QueueOption,
    out: Annotated[Path, typer.Option(help="Folder for the pages.")],
    label: Annotated[str, typer.Option(help="Round label, in the file names.")] = "",
) -> None:
    """Her two review pages (public, and private for Neuro Diseases) from a queue."""
    from synaptica.news.labels import labelled
    from synaptica.review.apply import read_log
    from synaptica.review.models import Queue
    from synaptica.review.page import OUT, page_items, render

    q = Queue.model_validate_json(queue.read_text("utf-8"))
    done = len(labelled(read_log(_review_dir())))  # her headline labels so far (v255)
    out.mkdir(parents=True, exist_ok=True)
    for variant, default in OUT.items():
        items = page_items(q, variant)
        if not items:
            continue  # no empty page to send her
        name = f"{default.stem}-{label}{default.suffix}" if label else default.name
        (out / name).write_text(render(q, variant, label, done), encoding="utf-8")
        typer.echo(f"{variant}: {len(items)} items -> {out / name}")


@review_app.command("round")
def review_round(
    queue: QueueOption, out: Annotated[Path, typer.Option(help="Folder of the round.")]
) -> None:
    """Next round: apply her log to the queue and write what still waits for her."""
    from synaptica.review.apply import publishable
    from synaptica.review.models import Queue
    from synaptica.review.rounds import round_pages

    q = Queue.model_validate_json(queue.read_text("utf-8"))
    waiting, sts = round_pages(q, _review_dir(), out)
    published = sum(publishable(st) for st in sts.values())
    typer.echo(f"waiting: {len(waiting.items)} · publishable: {published} -> {out}")


@review_app.command("intake")
def review_intake(
    event: Annotated[Path, typer.Option(help="The GitHub `issues` event (JSON).")],
    reviewer: Annotated[str, typer.Option(help="Her GitHub login (a repository variable).")],
    reply: Annotated[Path, typer.Option(help="Write the reply for the Issue here.")],
    cache_root: Annotated[Path | None, typer.Option(help="Abstract cache.")] = None,
    efetch: Annotated[
        list[Path] | None,
        typer.Option(help="PubMed efetch XML for abstracts not in the cache; repeatable."),
    ] = None,
    queue: Annotated[Path | None, typer.Option(help="Review queue (JSON) the page showed.")] = None,
    queue_dir: Annotated[
        Path | None, typer.Option(help="Or pick queue-<day>.json here by the Issue's header.")
    ] = None,
) -> None:
    """Read one of her Issues: applied, held (back to her queue) or refused; exit 2 when an
    edited text has no source to check it against (the Issue waits)."""
    import json

    from synaptica.review.intake import queue_for, run

    if queue is None and queue_dir is not None:
        queue = queue_for(event, queue_dir)
    if queue is None:
        typer.echo("No queue: pass --queue, or --queue-dir with a queue-<day>.json.", err=True)
        raise typer.Exit(1)
    result = run(event, queue, _review_dir(), reviewer, reply, cache_root=cache_root, efetch=efetch)
    typer.echo(json.dumps(result))
    if result["status"] == "error":
        raise typer.Exit(2)


@review_app.command("sweep")
def review_sweep(
    issues: Annotated[
        Path, typer.Option(help="Her open Issues: `gh issue list --json number,title,body,…`.")
    ],
    queue_dir: Annotated[Path, typer.Option(help="The queue-<day>.json files.")],
    reviewer: Annotated[str, typer.Option(help="Her GitHub login (a repository variable).")],
    out: Annotated[Path, typer.Option(help="Folder for plan.json and the replies.")],
    cache_root: Annotated[Path | None, typer.Option(help="Abstract cache.")] = None,
    efetch: Annotated[
        list[Path] | None,
        typer.Option(help="PubMed efetch XML for abstracts not in the cache; repeatable."),
    ] = None,
) -> None:
    """Every open review Issue of hers, oldest first (the intake workflow): exit 2 when one
    waits for Aday (an edited text without its source)."""
    import json

    from synaptica.review.sweep import sweep

    rows = json.loads(issues.read_text("utf-8"))
    plan = sweep(rows, queue_dir, _review_dir(), reviewer, out, cache_root, efetch)
    for row in plan:
        typer.echo(json.dumps({"number": row["number"]} | row["result"]))
    if any(row["status"] == "error" for row in plan):
        raise typer.Exit(2)


@review_app.command("recheck-held")
def review_recheck_held(
    queue: Annotated[Path, typer.Option(help="The review queue (JSON) her held edits came from.")],
    cache_root: Annotated[Path | None, typer.Option(help="Abstract cache.")] = None,
    efetch: Annotated[
        list[Path] | None,
        typer.Option(help="PubMed efetch XML for abstracts not in the cache; repeatable."),
    ] = None,
) -> None:
    """Her held edits checked again with today's code: those that pass now are applied
    (same decision, `rechecked_at` set); exit 2 when a source has no text to check against."""
    import datetime as dt
    import json

    from synaptica.review import recheck
    from synaptica.review.intake import source_texts
    from synaptica.review.models import Queue

    q = Queue.model_validate_json(queue.read_text("utf-8"))
    texts = source_texts(q, cache_root or config.get_paths().cache, efetch or [])
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    result = recheck.run(_review_dir(), q, texts, now)
    typer.echo(json.dumps(result))
    if result["without_source"]:
        raise typer.Exit(2)


@mirror_app.command("export")
def mirror_export(
    out: Annotated[Path, typer.Option(help="Folder for the Parquet files.")],
) -> None:
    """The marts to Parquet for `bq load` (refused above the size limit), and a manifest."""
    import json

    from synaptica import mirror

    warehouse = config.get_paths().data / "warehouse.duckdb"
    if not warehouse.exists():
        typer.echo("No warehouse yet: run `syn build` first.", err=True)
        raise typer.Exit(1)
    try:
        tables = mirror.export(warehouse, out)
    except mirror.TooBig as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    manifest = [{"name": t.name, "rows": t.rows, "bytes": t.bytes} for t in tables]
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    for t in tables:
        typer.echo(f"{t.name}: {t.rows} rows, {t.bytes} bytes")


@mirror_app.command("record")
def mirror_record(
    folder: Annotated[Path, typer.Option("--dir", help="The folder of `syn mirror export`.")],
    stored: Annotated[
        Path | None, typer.Option(help="JSON {table: bytes} that BigQuery reports as stored.")
    ] = None,
) -> None:
    """Append the mirror to mirror/bigquery.jsonl in the data folder (the measured usage)."""
    import json

    from synaptica import mirror

    rows = json.loads((folder / "manifest.json").read_text("utf-8"))
    tables = [mirror.Table(r["name"], r["rows"], r["bytes"], folder / f"{r['name']}.parquet")
              for r in rows]  # fmt: skip
    sizes = json.loads(stored.read_text("utf-8")) if stored and stored.exists() else None
    entry = mirror.record(config.get_paths().data / "mirror" / "bigquery.jsonl", tables, sizes)
    typer.echo(json.dumps(entry))


@glossary_app.command("awaiting-en")
def glossary_awaiting_en() -> None:
    """Terms whose Spanish Sofía corrected alone, waiting for their English (sheet row 34):
    her Spanish, split, and the English draft she corrected the Spanish of."""
    from synaptica.glossary.texts import awaiting_en

    found = awaiting_en(_review_dir())
    if not found:
        typer.echo("No term waits for its English.")
    for w in found:
        typer.echo(f"{w.term.term_id} ({w.source})")
        typer.echo(f"  es meaning:    {w.meaning_es}")
        typer.echo(f"  es definition: {w.definition_es}")
        typer.echo(f"  en before:     {w.english_now}")


@glossary_app.command("draft-en")
def glossary_draft_en(
    term: Annotated[str, typer.Option(help="Term id (as `awaiting-en` lists it).")],
    meaning: Annotated[str, typer.Option(help="English meaning (the expansion).")],
    definition: Annotated[str, typer.Option(help="English definition.")],
    model: Annotated[str, typer.Option(help="Who drafted it, for `llm-draft:`.")],
) -> None:
    """Her Spanish and an English draft to texts.csv, only if both pass the checks; the
    term goes back to her queue. Each draft needs Aday's OK (row 34). Exit 1: not written."""
    from synaptica.glossary.texts import awaiting_en, with_english_draft
    from synaptica.store import utc_today

    waiting = next((w for w in awaiting_en(_review_dir()) if w.term.term_id == term), None)
    if waiting is None:
        typer.echo(f"{term}: no Spanish-only correction of hers waits for its English.", err=True)
        raise typer.Exit(1)
    problems = with_english_draft(waiting, meaning, definition, model, utc_today())
    if problems:
        typer.echo("Not written:\n" + "\n".join(f"- {p}" for p in problems), err=True)
        raise typer.Exit(1)
    typer.echo(f"{term}: her Spanish ({waiting.source}) and the English draft in texts.csv.")


@glossary_app.command("sources")
def glossary_sources(
    refresh: Annotated[
        bool, typer.Option("--refresh", help="Look up every term again, not only new ones.")
    ] = False,
) -> None:
    """Wikipedia lead (EN and ES) of each glossary term -> src/synaptica/glossary/sources.json.
    By hand, never in the pipeline; exit 1 if a lookup failed."""
    from synaptica.glossary import load_terms
    from synaptica.glossary.sources import update_sources
    from synaptica.http import make_client

    terms = load_terms()
    with make_client() as client:
        r = update_sources(client, terms, refresh=refresh)
    typer.echo(
        f"Glossary sources: {r.asked} of {r.terms} terms asked; accepted EN {r.accepted['en']}, "
        f"ES {r.accepted['es']}; {r.changed} changed"
    )
    if r.failed:
        typer.echo(f"Failed: {', '.join(r.failed)}", err=True)
        raise typer.Exit(code=1)


# ---- Neuro Diseases (Phase 3, v267): the data side, nothing published -------------------


def _only(only: str | None) -> list[dict]:
    from synaptica.diseases.table import diseases

    rows = diseases()
    if not only:
        return rows
    want = set(only.split(","))
    unknown = want - {d["id"] for d in rows}
    if unknown:
        raise typer.BadParameter(f"unknown disease: {', '.join(sorted(unknown))}")
    return [d for d in rows if d["id"] in want]


@diseases_app.command("mesh")
def diseases_mesh() -> None:
    """English entry terms of each disease's MeSH descriptor and those under it (NLM's
    SPARQL endpoint) -> src/synaptica/diseases/mesh.json, which decides which REec trials
    are the disease's. By hand, never in the pipeline; the same MeSH writes the same file."""
    from synaptica.diseases import table
    from synaptica.http import make_client

    with make_client() as client:
        body = table.fetch(client)
    changed = table.write_mesh(body)
    for k, v in body.items():
        typer.echo(f"{k}: {len(v['descriptors'])} descriptors, {len(v['terms'])} terms")
    typer.echo("changed" if changed else "no change")


@diseases_app.command("timeline")
def diseases_timeline(
    only: Annotated[str | None, typer.Option(help="Disease ids, comma-separated")] = None,
) -> None:
    """PubMed studies per year (counts only) and the most cited works of each disease ->
    raw/diseases/timeline/<id>.json. By hand while Phase 1 is open; nothing published."""
    import datetime as dt
    import os

    from synaptica.diseases import timeline
    from synaptica.http import Throttle, make_client
    from synaptica.ingest.openalex import auth_params
    from synaptica.ingest.pubmed import base_params
    from synaptica.wiki import write_json

    key = os.environ.get("NCBI_API_KEY") or None
    params, throttle = base_params(key), Throttle(10 if key else 2.5)  # 3/s gave 429s
    raw, today = config.get_paths().raw, dt.datetime.now(dt.UTC).date()
    with make_client() as client:
        for d in _only(only):
            body = timeline.build(client, d, today, params, throttle, auth_params())
            out = timeline.path(raw, d["id"])
            out.parent.mkdir(parents=True, exist_ok=True)
            changed = write_json(out, body)
            total = sum(y["studies"] for y in body["per_year"])
            typer.echo(f"{d['id']}: {total} studies since {timeline.FIRST_YEAR}, "
                       f"{len(body['most_cited'])} most cited"
                       + ("" if changed else " (no change)"))  # fmt: skip


@diseases_app.command("trials")
def diseases_trials(
    only: Annotated[str | None, typer.Option(help="Disease ids, comma-separated")] = None,
) -> None:
    """Open trials in Spain: ClinicalTrials.gov (strict filter) and REec (its English
    indication must name the disease), joined by EU number -> raw/diseases/trials/<id>.json.
    No personal data. By hand while Phase 1 is open; nothing published."""
    import datetime as dt

    from synaptica.diseases import table, trials
    from synaptica.http import Throttle, make_client
    from synaptica.wiki import write_json

    raw, today = config.get_paths().raw, dt.datetime.now(dt.UTC).date()
    with make_client() as client:
        for d in _only(only):
            terms = table.terms_for(d)
            if terms is None:
                typer.echo(f"{d['id']}: no MeSH terms; run `syn diseases mesh` first", err=True)
                raise typer.Exit(1)
            body = trials.build(client, d, terms, today, Throttle(1))
            out = trials.path(raw, d["id"])
            out.parent.mkdir(parents=True, exist_ok=True)
            changed = write_json(out, body)
            c = body["counts"]
            note = "" if changed else " (no change)"
            typer.echo(f"{d['id']}: CT.gov {c['ctgov']}, REec {c['reec_kept']} of "
                       f"{c['reec_search']} found, {c['both']} in both, "
                       f"{len(body['trials'])} trials{note}")  # fmt: skip


@learn_app.command("myth-sources")
def learn_myth_sources() -> None:
    """The Wikipedia sections the neuromyths may be drafted from (Spanish «Neuromito», one
    per myth, and the English «Neuromyths»), each at a pinned revision ->
    src/synaptica/learn/myth_sources.json. By hand; no LLM, nothing published."""
    from synaptica.http import make_client
    from synaptica.learn import myths

    with make_client() as client:
        fetched, failed = myths.update(client)
    typer.echo(f"Neuromyths: {len(myths.PINNED)} sections pinned, {fetched} fetched")
    for f in failed:
        typer.echo(f"  failed: {f}", err=True)
    if failed:
        raise typer.Exit(1)
