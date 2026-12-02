"""The static website, in Spanish and English (plan, step 21): ``syn site``.

Structure adapted from paleo-atlas ``src/paleo/site/build.py`` (a table of paths per language,
interface strings in ``i18n/{es,en}.toml``, Jinja2 templates in ``site/templates/`` and files
in ``site/static/``); design, templates and styles from the «Noche» mock-up
(``spikes/web/build3.py``, SCOPE v79 to v97), rewritten for the package.

Every URL is relative, so the same build works at the root of a domain or under
``/synaptica/`` on GitHub Pages, and nothing is loaded from another domain. The pages of later
steps (Neuro News, the fixed pages…) have their paths here already; the navigation and the
footer only link to the pages that were built, so ``syn site --check`` never meets a link to a
page that does not exist yet.
"""

from __future__ import annotations

import csv
import functools
import hashlib
import json
import posixpath
import shutil
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

from synaptica import report
from synaptica.config import project_root
from synaptica.site import atlas as atlas_page
from synaptica.site import glossary as glossary_mod
from synaptica.site import news as news_mod

LANGS = ("es", "en")
HERE = Path(__file__).parent
I18N_DIR = HERE / "i18n"
SITE_DIR = project_root() / "site"
SEEDS_DIR = project_root() / "dbt" / "seeds"
MARKER = ".synaptica-site"  # marks a folder this module may wipe and rebuild

PATHS = {
    "es": {
        "home": "es/index.html", "news": "es/noticias.html", "study": "es/estudio/{key}.html",
        "week": "es/semana.html", "method": "es/como-evaluamos.html",
        "sources": "es/fuentes.html", "status": "es/estado.html",
        "about": "es/sobre-nosotros.html", "glossary": "es/glosario.html",
        "search": "es/buscar.html", "search_index": "es/buscar.json",
        "topic": "es/temas/{key}.html", "atlas": "es/atlas.html",
        "region": "es/atlas/regiones/{key}.html", "glossary_atlas": "es/glosario-atlas.json",
        "lab": "es/lab.html", "technique": "es/lab/{key}.html",
    },
    "en": {
        "home": "en/index.html", "news": "en/news.html", "study": "en/study/{key}.html",
        "week": "en/week.html", "method": "en/how-we-evaluate.html",
        "sources": "en/sources.html", "status": "en/status.html", "about": "en/about.html",
        "glossary": "en/glossary.html", "search": "en/search.html",
        "search_index": "en/search.json", "topic": "en/topics/{key}.html",
        "atlas": "en/atlas.html", "region": "en/atlas/regions/{key}.html",
        "glossary_atlas": "en/glossary-atlas.json",
        "lab": "en/lab.html", "technique": "en/lab/{key}.html",
    },
}  # fmt: skip
# The header, in this order, when built.
NAV = ("home", "news", "atlas", "lab", "method", "glossary", "about")
FOOTER_LINKS = ("method", "sources", "status", "about")

# Sofía's six sections, in her order; the phase each arrives in comes from SCOPE §4.
SECTIONS = [
    {"key": "atlas", "name": "Neuro Atlas", "phase": 2},
    {"key": "lab", "name": "Neuro Lab", "phase": 2},
    {"key": "learn", "name": "Neuro Learn", "phase": 3},
    {"key": "diseases", "name": "Neuro Diseases", "phase": 3},
    {"key": "history", "name": "Neuro History", "phase": 4},
    {"key": "experiments", "name": "Neuro Experiments", "phase": 4},
]
# The S3 prototype (ADR 0003, correction of v98): the Neuro Atlas card opens it while the
# atlas page is not built, and the atlas page links to it until the new viewer (step 3).
ATLAS_URL = "https://adaycuestacorrea.github.io/synaptica/spikes/s3/c/"
REGION_STUDIES = 10  # per species group on a region page (Aday, v188)
TECHNIQUE_STUDIES = 10  # per species group on a Neuro Lab page (as the regions, v202)
STYLESHEETS = ("noche.css", "base.css")  # joined, in this order, into static/synaptica.css
SCRIPTS = ("site.js", "search.js", "atlas.js", "glossary.js")
# Pages built so far (steps 21 to 23); one study page per study shown comes on top.
KINDS = ("home", "news", "week", "method", "sources", "status", "about", "search", "atlas",
         "lab", "glossary")  # fmt: skip
RECENT_RUNS = 14  # rows of the run table on «Estado de los datos»


def load_i18n() -> dict[str, dict[str, str]]:
    return {lang: tomllib.loads((I18N_DIR / f"{lang}.toml").read_text("utf-8")) for lang in LANGS}


def load_images() -> dict[str, dict[str, Any]]:
    return tomllib.loads((HERE / "images.toml").read_text("utf-8"))


def load_seed(name: str, seeds_dir: Path = SEEDS_DIR) -> list[dict[str, str]]:
    """Rows of a dbt seed, read directly: the fixed pages do not need the warehouse."""
    with (seeds_dir / f"{name}.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def recent_runs(data_dir: Path | None, limit: int = RECENT_RUNS) -> list[dict[str, Any]]:
    """The last runs of the run log, newest first; none without a data folder."""
    if data_dir is None or not report.runs_dir(data_dir).exists():
        return []
    return list(reversed(report.all_runs(data_dir)))[:limit]


def other(lang: str) -> str:
    return "en" if lang == "es" else "es"


class SiteBuilder:
    """Renders the pages of ``kinds`` in both languages into ``out``."""

    def __init__(
        self,
        out: Path,
        *,
        kinds: Iterable[str] = KINDS,
        data_dir: Path | None = None,
        seeds_dir: Path = SEEDS_DIR,
        i18n: dict[str, dict[str, str]] | None = None,
        images: dict[str, dict[str, Any]] | None = None,
        site_dir: Path = SITE_DIR,
    ) -> None:
        self.out = out
        self.kinds = tuple(kinds)
        self.i18n = i18n or load_i18n()
        self.images = images or load_images()
        self.site_dir = site_dir
        self.data_dir = data_dir
        self.seeds_dir = seeds_dir
        self.env = Environment(
            loader=FileSystemLoader(site_dir / "templates"),
            autoescape=select_autoescape(["html", "j2"]),
            undefined=StrictUndefined,
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.asset_v = ""
        self.written: list[Path] = []
        self.lab_counts: dict[str, dict[str, int]] | None = None  # set with the studies
        # Neuro Glossary (Phase 2): only what Sofía approved. With nothing approved yet
        # there is no page and no link to it (v181), rather than an empty page.
        self.gl: dict[str, glossary_mod.Glossary] = {}
        if "glossary" in self.kinds:
            from synaptica.glossary.texts import published

            entries = published(data_dir / "review" if data_dir is not None else None)
            self.gl = {lang: glossary_mod.Glossary(entries, lang) for lang in LANGS}
            if not entries:
                self.kinds = tuple(k for k in self.kinds if k != "glossary")
        self.news_data: news_mod.NewsData | None = None
        if data_dir is not None and {"home", "news", "week", "method"} & set(self.kinds):
            self.news_data = news_mod.load(
                data_dir / "warehouse.duckdb", data_dir / "derived", data_dir / "review"
            )

    # -- files ---------------------------------------------------------------------------

    def _clean(self) -> None:
        """Start from an empty folder, but never wipe one this module did not create."""
        if self.out.exists():
            if not (self.out / MARKER).exists() and any(self.out.iterdir()):
                raise RuntimeError(f"{self.out} is not empty and was not built by `syn site`")
            shutil.rmtree(self.out)
        self.out.mkdir(parents=True)
        (self.out / MARKER).write_text("Built by `syn site`; rebuilt from scratch each time.\n")

    def _static(self) -> None:
        src, dst = self.site_dir / "static", self.out / "static"
        dst.mkdir()
        css = "".join((src / name).read_text("utf-8") for name in STYLESHEETS)
        (dst / "synaptica.css").write_text(css, encoding="utf-8")
        for name in (*SCRIPTS, "favicon.svg"):
            shutil.copy(src / name, dst / name)
        for folder in ("fonts", "img"):
            shutil.copytree(src / folder, dst / folder)
        if "atlas" in self.kinds:  # the viewer, Niivue, and its data, each atlas with its licence
            for folder in ("atlas", "viewer", "vendor"):
                shutil.copytree(src / folder, dst / folder)
        # A fingerprint of CSS and JS in their URLs: a browser never keeps an old copy.
        digest = hashlib.sha256()
        extra = [dst / "viewer" / "viewer.js"] if "atlas" in self.kinds else []
        for name in ("synaptica.css", *SCRIPTS):
            digest.update((dst / name).read_bytes())
        for path in extra:
            digest.update(path.read_bytes())
        self.asset_v = digest.hexdigest()[:10]

    def _figures(self) -> None:
        """Copy each study figure from the private cache to ``static/fig/`` (step 23b), so
        the site loads nothing from other domains. A figure whose files are not in the
        cache (``syn figures`` has not fetched them again yet) is not shown."""
        self.figures = 0
        if self.news_data is None or self.data_dir is None:
            return
        n = self.news_data
        src, dst = self.data_dir / "cache" / "figures", self.out / "static" / "fig"
        # A study can be in several lists as separate records: every copy is updated.
        records = [*n.latest, *n.nsc, *n.week_studies, *(e for e in n.examples.values() if e),
                   *n.by_id.values()]  # fmt: skip
        copied: set[str] = set()
        for s in records:
            f = s.get("figure")
            if not f:
                continue
            if not ((src / f["file"]).is_file() and (src / f["thumb"]).is_file()):
                s["figure"] = None
                continue
            if f["file"] not in copied:
                dst.mkdir(parents=True, exist_ok=True)
                for name in (f["file"], f["thumb"]):
                    shutil.copyfile(src / name, dst / name)
                copied.add(f["file"])
        self.figures = len(copied)

    # -- pages ---------------------------------------------------------------------------

    def path(self, lang: str, kind: str, key: str | None = None) -> str:
        p = PATHS[lang][kind]
        return p.format(key=key) if key is not None else p

    def render(self, lang: str, kind: str, template: str, key: str | None = None,
               **ctx: Any) -> Path:  # fmt: skip
        rel = self.path(lang, kind, key)
        here = posixpath.dirname(rel)

        def url(k: str, a: str | None = None) -> str:
            return posixpath.relpath(self.path(lang, k, a), here)

        def static(name: str) -> str:
            return posixpath.relpath(f"static/{name}", here)

        t = self.i18n[lang]
        search = None
        if "search" in self.kinds:
            search = {"action": url("search"), "index": url("search_index"),
                      "base": posixpath.relpath(".", here) + "/"}  # fmt: skip
        nav = [(k, t[k], url(k)) for k in NAV if k in self.kinds]
        footer_links = [(t[k], url(k)) for k in FOOTER_LINKS if k in self.kinds]
        hero = self.images["hero"]
        gaps: dict[str, tuple[str, str]] = ctx.pop("gaps", {})
        # C2 (row 36): published glossary terms in the study summaries and the featured
        # excerpt, the first time each on this page; the stored text never changes.
        gl, used = self.gl.get(lang), set()

        def gl_mark(text: str | None, context: str | None = None) -> Markup | str:
            if not text or not gl or "glossary" not in self.kinds:
                return text or ""
            return Markup(gl.mark_text(text, used, url("glossary"), context))

        page = self.env.get_template(template).render(
            lang=lang, t=t, page_kind=kind, url=url, static=static, asset_v=self.asset_v,
            other_lang=other(lang),
            other_url=posixpath.relpath(self.path(other(lang), kind, key), here),
            nav=nav, footer_links=footer_links, sections=SECTIONS, prototype_url=ATLAS_URL,
            atlas_url=url("atlas") if "atlas" in self.kinds else ATLAS_URL,
            lab_url=url("lab") if "lab" in self.kinds else None,
            hero_licence=hero["licence"] or t["licence_pending"], hero_author=hero["author"],
            gaps=gaps, search=search, news=self.news_data,
            date=lambda v, long=False: news_mod.fmt_date(v, lang, long),
            month=lambda v: news_mod.fmt_month(v, lang),
            sj=news_mod.short_journal, signals=lambda s: news_mod.signals(s, t),
            licence=lambda s: news_mod.licence_lines(s, lang, t), types=news_mod.TYPES,
            title=lambda s: news_mod.shown_title(s, lang),
            page_size=news_mod.PAGE, gl_mark=gl_mark, **ctx,
        )  # fmt: skip
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(page, encoding="utf-8")
        self.written.append(path)
        return path

    # -- gaps shared by the pages that show studies ------------------------------------------

    def study_gaps(self, lang: str, studies: Iterable[dict[str, Any]]) -> dict[str, Any]:
        """The gaps a list of studies needs: the Spanish title (missing until one passes its
        checks, step 23c), the provisional name of the «journal» signal and the missing
        types."""
        t, studies = self.i18n[lang], list(studies)
        gaps: dict[str, tuple[str, str]] = {}
        if self.news_data is None:
            gaps["no_data"] = ("gap", t["gap_no_data"])
        if lang == "es" and any(not s.get("title_es") for s in studies):
            gaps["title_es"] = ("gap", t["gap_title_es"])
        if any(s["review_status"] == "journal" for s in studies):
            gaps["journal_name"] = ("gap", t["gap_journal_name"])
        if any(s["type"] is None for s in studies):
            gaps["types"] = ("gap", t["gap_types"])
        return gaps

    def home(self, lang: str) -> None:
        gaps = {}
        if not self.images["hero"]["licence"]:
            gaps["hero_licence"] = ("gap", self.i18n[lang]["gap_hero_licence"])
        n = self.news_data
        shown = ([n.lead] if n and n.lead else []) + (n.headlines if n else [])
        gaps |= self.study_gaps(lang, shown)
        if self.topic_hits:
            gaps["topics"] = ("proposal", self.i18n[lang]["gap_topics"])
        from synaptica.news.topics import TOPICS

        self.render(lang, "home", "home.html.j2", gaps=gaps, topic_hits=self.topic_hits,
                    topic_names=TOPICS, lead_excerpt=news_mod.lead_excerpt,
                    lead=n.lead if n else None, headlines=n.headlines if n else [])  # fmt: skip

    def news(self, lang: str) -> None:
        n, t = self.news_data, self.i18n[lang]
        gaps = self.study_gaps(lang, [*n.latest, *n.nsc] if n else [])
        if n and n.stories and all(len(story) == 1 for story in n.stories):
            gaps["groups"] = ("gap", t["gap_groups"])
        counts = {k: sum(s["type"] == k for s in n.latest) if n else 0 for k in news_mod.TYPES}
        self.render(lang, "news", "news.html.j2", gaps=gaps, type_counts=counts,
                    classics=self.classics())  # fmt: skip

    @functools.cached_property
    def topic_hits(self) -> dict[str, dict[str, Any]]:
        """The topics shown today and their studies and news (step 23 back from the
        backlog; Aday, option B): none without data."""
        n = self.news_data
        if self.data_dir is None or n is None:
            return {}
        from synaptica.news import topics

        studies = n.latest + n.nsc
        news = [i for story in n.stories for i in story]
        tags = topics.tag_studies(self.data_dir / "warehouse.duckdb", studies,
                                  cache_root=self.data_dir / "cache")  # fmt: skip
        return topics.hits(studies, news, tags, topics.switched_off(self.data_dir / "review"))

    def topic(self, lang: str, key: str) -> None:
        from synaptica.news.topics import TOPICS

        t, hit = self.i18n[lang], self.topic_hits[key]
        gaps = self.study_gaps(lang, hit["studies"])
        gaps["topics"] = ("proposal", t["gap_topics"])
        self.render(lang, "topic", "topic.html.j2", key=key, topic=key,
                    name=TOPICS[key][lang], hit=hit, gaps=gaps)  # fmt: skip

    def classics(self) -> list[dict[str, Any]]:
        """Her newest pick of Clásicos (step 24a); [] until she has chosen: nothing shown."""
        if self.data_dir is None or self.news_data is None:
            return []
        from synaptica.news.classics import approved

        return approved(self.data_dir / "raw", self.data_dir / "review", self.news_data.as_of,
                        self.data_dir / "warehouse.duckdb")  # fmt: skip

    def week(self, lang: str) -> None:
        n, t = self.news_data, self.i18n[lang]
        gaps = self.study_gaps(lang, n.week_studies if n else [])
        if n is None or n.week_text[lang]["kind"] != "verified":
            gaps["week"] = ("gap", t["gap_week"])
        self.render(lang, "week", "week.html.j2", gaps=gaps)

    def study(self, lang: str, s: dict[str, Any]) -> None:
        gaps = self.study_gaps(lang, [s])
        self.render(lang, "study", "study.html.j2", key=s["slug"], s=s, gaps=gaps)

    def method(self, lang: str) -> None:
        t = self.i18n[lang]
        gaps = {k: ("gap", t[f"gap_{k}"]) for k in ("method_review", "journal_name")}
        found = self.news_data.examples if self.news_data else {}
        examples = [(k, found.get(k)) for k in news_mod.EXAMPLE_STATES]
        gaps |= {k: v for k, v in self.study_gaps(lang, [e for _, e in examples if e]).items()
                 if k != "journal_name"}  # fmt: skip
        for k, e in examples:
            if e is None:
                gaps[f"example_{k}"] = ("gap", t[f"gap_example_{k}"])
        self.render(lang, "method", "method.html.j2", gaps=gaps, examples=examples)

    def search(self, lang: str) -> None:
        self.render(lang, "search", "search.html.j2")

    def search_index(self, lang: str) -> None:
        """``[kind, text, extra words, url]`` per entry, for search.js (from the mock-up's
        ``search_index`` in ``spikes/web/build3.py``, without topics or glossary: those
        come in Phase 2). Local URLs are relative to the site root."""
        t = self.i18n[lang]
        out = [[t["kind_page"], t[k], "", self.path(lang, k)]
               for k in ("news", "week", "method", "sources", "status", "about")
               if k in self.kinds]  # fmt: skip
        out += [[t["kind_section"], sec["name"], t["sec_" + sec["key"]],
                 self.atlas_link(lang) if sec["key"] == "atlas"
                 else self.path(lang, "lab") if sec["key"] == "lab" and "lab" in self.kinds
                 else ""]
                for sec in SECTIONS]  # fmt: skip
        if "lab" in self.kinds:
            from synaptica.lab.studies import techniques

            out += [[t["kind_technique"], tech[f"name_{lang}"], tech[f"name_{other(lang)}"],
                     self.path(lang, "technique", tech["id"])]
                    for tech in techniques()]  # fmt: skip
        if "atlas" in self.kinds:
            out += [[t["kind_region"], r["name"],
                     " ".join(filter(None, [r["acronym"], t["brain_" + r["brain"]],
                                            t["fam_" + r["family"]]])),
                     self.path(lang, "region", r["page"])]
                    for r in self.atlas_data["pages"]]  # fmt: skip
        if self.news_data:
            # A translated title is found by its English original too.
            out += [[t["kind_study"], news_mod.shown_title(s, lang)["text"],
                     " ".join(filter(None, [s["journal"], s["type"] and t["type_" + s["type"]],
                                            lang == "es" and s.get("title_es") and s["title"]])),
                     self.path(lang, "study", s["slug"])]
                    for s in self.news_data.by_id.values()]  # fmt: skip
            out += [[t["kind_news"], i["title"], i["outlet"], i["url"]]
                    for story in self.news_data.stories for i in story]  # fmt: skip
            from synaptica.news.topics import TOPICS

            out += [[t["kind_topic"], TOPICS[k][lang], k, self.path(lang, "topic", k)]
                    for k in self.topic_hits]  # fmt: skip
        path = self.out / self.path(lang, "search_index")
        path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), "utf-8")

    def sources(self, lang: str) -> None:
        self.render(lang, "sources", "sources.html.j2",
                    sources=load_seed("sources", self.seeds_dir),
                    journals=load_seed("journals", self.seeds_dir))  # fmt: skip

    def status(self, lang: str) -> None:
        self.render(lang, "status", "status.html.j2", runs=recent_runs(self.data_dir))

    def atlas_link(self, lang: str) -> str:
        return self.path(lang, "atlas") if "atlas" in self.kinds else ATLAS_URL

    @functools.cached_property
    def atlas_data(self) -> dict[str, Any]:
        """Region lists, credits and region pages, read once from site/static/atlas/."""
        src = self.site_dir / "static" / "atlas"
        credits = {b: atlas_page.credits(src, b) for b in atlas_page.BRAINS}
        pages = atlas_page.region_pages(src, self.pair_grades)
        pairs = json.loads((src / "pairs.json").read_text("utf-8"))["pairs"]
        for p in pairs:  # her grade (v265), never the seed's
            p["grade"] = (self.pair_grades.get(p["kind"]) or {}).get("grade")
        return {
            "brains": [{"key": b, "credits": credits[b],
                        "families": atlas_page.regions(src, b, {r["key"] for r in pages})}
                       for b in atlas_page.BRAINS],
            "credit": {c["atlas"]: c for cs in credits.values() for c in cs},
            "pages": pages,
            "by_page": {r["page"]: r for r in pages},
            "pairs": pairs,
        }  # fmt: skip

    @functools.cached_property
    def pair_grades(self) -> dict[str, dict[str, Any]]:
        """Pair kind -> Sofía's grade of the pair as it is today (v265)."""
        from synaptica.atlas.equivalence import graded

        return graded(self.data_dir / "review" if self.data_dir is not None else None,
                      self.site_dir / "static" / "atlas" / "pairs.json")  # fmt: skip

    def atlas(self, lang: str) -> None:
        t, d = self.i18n[lang], self.atlas_data
        gaps = {k: ("gap", t[f"gap_{k}"]) for k in ("atlas_names", "pair_grade")}
        if all(p.get("grade") for p in d["pairs"]):
            del gaps["pair_grade"]
        # Pair n: the rat page and the human pages (step 5), for the «Parejas» section.
        pair_pages = [
            {"rat": next(r for r in d["pages"] if r["brain"] == "rat"
                         and any(x["index"] == n for x in r["pairs"])),
             "human": [r for r in d["pages"] if r["brain"] == "human"
                       and any(x["index"] == n for x in r["pairs"])],
             "grade": p.get("grade")}
            for n, p in enumerate(d["pairs"])
        ]  # fmt: skip
        here = posixpath.dirname(self.path(lang, "atlas"))  # the viewer links from the atlas page
        region_urls = {r["key"]: posixpath.relpath(self.path(lang, "region", r["page"]), here)
                       for r in d["pages"]}  # fmt: skip
        # P6: the viewer's region names show their glossary definition (only approved terms).
        glossary_index = None
        if "glossary" in self.kinds:
            from synaptica.glossary.regions import atlas_index

            rel = self.path(lang, "glossary_atlas")
            index = atlas_index(self.gl[lang],
                                posixpath.relpath(self.path(lang, "glossary"), here))  # fmt: skip
            (self.out / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.out / rel).write_text(json.dumps(index, ensure_ascii=False), "utf-8")
            glossary_index = posixpath.relpath(rel, here)
        # Her approved introduction (v221), or its gap.
        intro = self.atlas_intro if self.atlas_intro and self.atlas_intro[lang] else None
        if intro is None:
            gaps["atlas_intro"] = ("gap", t["gap_atlas_intro"])
        # «More differences» (v248): a fold below the brains, only once she approved it.
        more = self.atlas_more if self.atlas_more and self.atlas_more[lang] else None
        self.render(lang, "atlas", "atlas.html.j2", gaps=gaps, brains=d["brains"],
                    pair_pages=pair_pages, region_urls=region_urls,
                    glossary_index=glossary_index, intro=intro, more=more)  # fmt: skip

    @functools.cached_property
    def pair_studies(self) -> dict[str, list[dict[str, Any]]] | None:
        """Pair kind -> its studies (v188-v189); None without a warehouse (a gap)."""
        if self.data_dir is None or not (self.data_dir / "warehouse.duckdb").exists():
            return None
        from synaptica.atlas import studies

        found = studies.pair_studies(self.data_dir / "warehouse.duckdb", news_mod.STUDY_COLUMNS,
                                     cache_root=self.data_dir / "cache")  # fmt: skip
        return {k: [news_mod.list_record(s) for s in v] for k, v in found.items()}

    @functools.cached_property
    def reviewed_pairs(self) -> dict[str, str]:
        """Pair kind -> the date Sofía approved its search terms, as on the table today."""
        from synaptica.atlas.studies import reviewed

        return reviewed(self.data_dir / "review" if self.data_dir is not None else None)

    def region(self, lang: str, r: dict[str, Any]) -> None:
        from synaptica.atlas.studies import by_species

        t, d = self.i18n[lang], self.atlas_data
        gaps = {
            k: ("gap", t[f"gap_{k}"])
            for k in ("region_text", "region_diseases", "pair_grade", "atlas_names")
        }
        if r["pairs"] and all(p["grade"] for p in r["pairs"]):
            del gaps["pair_grade"]
        if lang == "en" and any(p["note"] and not p["note"]["en"] for p in r["pairs"]):
            gaps["pair_note_en"] = ("gap", t["gap_pair_note_en"])
        # No techniques on a region page, nor regions on a technique page: Sofía does not want
        # a region tied to a method (sheet row 15, 2026-11-24; v237, Aday's OK).
        # Only what Sofía approved (v212); a page of a pair with several pages in its brain
        # says the text is about the whole structure (CA1 shows the hippocampus's text).
        shown = self.atlas_texts
        texts = [{**shown[p["kind"]], "kind": p["kind"],
                  "whole": sum(x["brain"] == r["brain"] for x in self.pair_pages[p["kind"]]) > 1}
                 for p in r["pairs"] if p["kind"] in shown and shown[p["kind"]][lang]]  # fmt: skip
        if texts:
            del gaps["region_text"]
        groups, reviewed_at = None, None
        if self.pair_studies is not None:
            # Per pair (Aday, v188): every page of a pair lists the same studies.
            seen: dict[str, dict[str, Any]] = {}
            for p in r["pairs"]:
                for s in self.pair_studies.get(p["kind"], []):
                    seen.setdefault(s["study_id"], s)
            groups = by_species(list(seen.values()), REGION_STUDIES)
            # «Propuesta» until she approves the terms of every pair on the page (A2.1).
            dates = [self.reviewed_pairs.get(p["kind"]) for p in r["pairs"]]
            if r["pairs"] and all(dates):
                reviewed_at = max(d for d in dates if d)
            else:
                gaps["region_match"] = ("proposal", t["gap_region_match"])
            shown = [s for g in groups for s in g["studies"]]
            found = self.study_gaps(lang, shown)
            gaps.update({k: found[k] for k in ("title_es", "journal_name") if k in found})
        else:
            gaps["region_studies"] = ("gap", t["gap_region_studies"])
        pages = set(self.news_data.by_id) if self.news_data else set()
        self.render(lang, "region", "region.html.j2", key=r["page"], r=r, gaps=gaps,
                    credit=d["credit"][r["atlas"]], by_page=d["by_page"], groups=groups,
                    study_pages=pages, reviewed_at=reviewed_at,
                    texts=texts)  # fmt: skip

    @functools.cached_property
    def technique_found(self) -> dict[str, list[dict[str, Any]]] | None:
        """Technique id -> its studies (B2, v202); None without a warehouse (a gap)."""
        if self.data_dir is None or not (self.data_dir / "warehouse.duckdb").exists():
            return None
        from synaptica.lab import studies

        found = studies.technique_studies(self.data_dir / "warehouse.duckdb",
                                          news_mod.STUDY_COLUMNS,
                                          cache_root=self.data_dir / "cache",
                                          raw_root=self.data_dir / "raw")  # fmt: skip
        self.lab_counts = studies.counts(found)
        return {k: [news_mod.list_record(s) for s in v] for k, v in found.items()}

    def lab(self, lang: str) -> None:
        """Neuro Lab: the techniques of SCOPE §4 in its order, each with its page."""
        from synaptica.lab.studies import techniques

        t, found = self.i18n[lang], self.technique_found
        gaps = {"lab_texts": ("gap", t["gap_lab_texts"])}
        if found is None:
            gaps["lab_studies"] = ("gap", t["gap_lab_studies"])
        else:
            gaps["lab_match"] = ("proposal", t["gap_lab_match"])
        rows = [{"id": x["id"], "name": x[f"name_{lang}"],
                 "count": None if found is None else len(found.get(x["id"], []))}
                for x in techniques()]  # fmt: skip
        self.render(lang, "lab", "lab.html.j2", gaps=gaps, techniques=rows)

    def technique(self, lang: str, tech: dict[str, Any]) -> None:
        from synaptica.atlas.studies import by_species

        t, found = self.i18n[lang], self.technique_found
        gaps = {k: ("gap", t[f"gap_{k}"]) for k in ("lab_texts",)}
        # Only what Sofía approved (B2-4, v210); a section without it keeps its gap.
        texts = {k: v for k, v in self.lab_texts.get(tech["id"], {}).items() if v[lang]}
        if all(k in texts for k in ("what", "limit")):
            del gaps["lab_texts"]
        groups, reviewed_at = None, None
        if found is not None:
            groups = by_species(found.get(tech["id"], []), TECHNIQUE_STUDIES)
            # «Propuesta» until she approves its search terms as the table is today (B2-3).
            reviewed_at = self.reviewed_techniques.get(tech["id"])
            if reviewed_at is None:
                gaps["lab_match"] = ("proposal", t["gap_lab_match"])
            shown = [s for g in groups for s in g["studies"]]
            got = self.study_gaps(lang, shown)
            gaps.update({k: got[k] for k in ("title_es", "journal_name") if k in got})
        else:
            gaps["lab_studies"] = ("gap", t["gap_lab_studies"])
        pages = set(self.news_data.by_id) if self.news_data else set()
        from synaptica.lab.images import load as lab_images  # v252: its protocol's image

        gaps["lab_protocol"] = ("gap", t["gap_lab_protocol"])
        self.render(lang, "technique", "technique.html.j2", key=tech["id"], tech=tech,
                    image=lab_images().get(tech["id"]),
                    name=tech[f"name_{lang}"], gaps=gaps, groups=groups,
                    study_pages=pages, reviewed_at=reviewed_at,
                    texts=texts)  # fmt: skip

    @functools.cached_property
    def pair_pages(self) -> dict[str, list[dict[str, Any]]]:
        """Pair kind -> the region pages of that pair, rat first (for Neuro Lab's links)."""
        out: dict[str, list[dict[str, Any]]] = {}
        for r in sorted(self.atlas_data["pages"], key=lambda r: r["brain"] != "rat"):
            for p in r["pairs"]:
                out.setdefault(p["kind"], []).append(r)
        return out

    @functools.cached_property
    def lab_texts(self) -> dict[str, dict[str, dict[str, Any]]]:
        """Technique -> section -> the text Sofía approved or corrected (``lab.texts``)."""
        from synaptica.lab.texts import published

        return published(self.data_dir / "review" if self.data_dir is not None else None)

    @functools.cached_property
    def atlas_texts(self) -> dict[str, dict[str, Any]]:
        """Pair kind -> the region text Sofía approved or corrected (``atlas.texts``)."""
        from synaptica.atlas.texts import published

        return published(self.data_dir / "review" if self.data_dir is not None else None)

    @functools.cached_property
    def atlas_intro(self) -> dict[str, Any] | None:
        """Neuro Atlas's introduction as Sofía approved or corrected it (``atlas.intro``)."""
        from synaptica.atlas.intro import published

        return published(self.data_dir / "review" if self.data_dir is not None else None)

    @functools.cached_property
    def atlas_more(self) -> dict[str, Any] | None:
        """«More differences» between the two brains as Sofía approved it (v248)."""
        from synaptica.atlas.intro import MORE, published

        review = self.data_dir / "review" if self.data_dir is not None else None
        return published(review, part=MORE)

    @functools.cached_property
    def reviewed_techniques(self) -> dict[str, str]:
        """Technique id -> the date Sofía approved its search terms, as on the table today."""
        from synaptica.lab.studies import reviewed

        return reviewed(self.data_dir / "review" if self.data_dir is not None else None)

    def glossary(self, lang: str) -> None:
        gl, t = self.gl[lang], self.i18n[lang]
        entries = gl.page_entries()
        gaps = {}
        if any(e["pending"] for e in entries):
            gaps["glossary_en"] = ("gap", t["gap_glossary_en"])
        labels = {k: t[k] for k in ("gl_also", "gl_see", "gl_review", "gl_pending")}
        page_data = json.dumps(
            {"glossary": gl.page_data(), "labels": labels},
            ensure_ascii=False,
            separators=(",", ":"),
        ).replace("</", "<\\/")
        self.render(lang, "glossary", "glossary.html.j2", entries=entries, gaps=gaps,
                    page_data=Markup(page_data))  # fmt: skip

    def about(self, lang: str) -> None:
        t = self.i18n[lang]
        gaps = {k: ("gap", t[f"gap_{k}"]) for k in ("about_intro", "contact")}
        self.render(lang, "about", "about.html.j2", gaps=gaps)

    def root(self) -> None:
        """``index.html`` at the root: sends to the Spanish home page, links to both."""
        page = self.env.get_template("root.html.j2").render(
            t=self.i18n, homes={lang: self.path(lang, "home") for lang in LANGS},
            static=lambda name: f"static/{name}", asset_v=self.asset_v,
        )  # fmt: skip
        (self.out / "index.html").write_text(page, encoding="utf-8")
        self.written.append(self.out / "index.html")

    def build(self) -> dict[str, Any]:
        self._clean()
        self._static()
        self._figures()
        for lang in LANGS:
            for kind in self.kinds:
                getattr(self, kind)(lang)
            if self.news_data and "news" in self.kinds:
                for s in self.news_data.by_id.values():
                    self.study(lang, s)
                for key in self.topic_hits:
                    self.topic(lang, key)
            if "atlas" in self.kinds:
                for r in self.atlas_data["pages"]:
                    self.region(lang, r)
            if "lab" in self.kinds:
                from synaptica.lab.studies import techniques

                for tech in techniques():
                    self.technique(lang, tech)
            if "search" in self.kinds:
                self.search_index(lang)
        self.root()
        return {"pages": len(self.written), "kinds": list(self.kinds), "out": str(self.out),
                "figures": self.figures, "lab": self.lab_counts}  # fmt: skip


def build_site(out: Path, data_dir: Path | None = None) -> dict[str, Any]:
    return SiteBuilder(out, data_dir=data_dir).build()
