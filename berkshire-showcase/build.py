"""Build the offline company studies and synthetic walkthrough from their registered sources."""

import argparse
from base64 import b64encode
from hashlib import sha1
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote

from engines.risk_xray_live import render_live_risk
from study_pages import HOME, LIBRARY, SLUGS, load_study, render_study, sources_of, validate_study

SOURCE = Path(__file__).resolve().parent
DEFAULT_OUTPUT = SOURCE / "dist" / "index.html"
CASE_OUTPUT = Path("cases/mastercard/index.html")
STUDY_OUTPUTS = tuple(Path(f"cases/{name}/index.html") for name in SLUGS)
CIO_OUTPUTS = tuple(Path("cio") / name for name in ("index.html", "style.css", "app.js", "model.js"))
REPOSITORY = "https://github.com/goldmansachs687-ctrl/ai-berkshire-codex"
PUBLIC_LINKS = {REPOSITORY, REPOSITORY + "#mastercard--万事达卡", "cio/"}
for path in (CASE_OUTPUT, *STUDY_OUTPUTS):
    PUBLIC_LINKS.update({path.as_posix(), path.as_posix() + "#valuation-analysis"})
CSP = "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'"
CASE_CSP = CSP + "; img-src data:"
PUBLISHED_REPLAY = SOURCE / "assets/mastercard-progress.png"
PUBLISHED_REPLAY_SHA = "0aa2a4b2362515e4a35b837294ee8c7017fcf9a3"
CASE_LINKS = {
    HOME, LIBRARY, REPOSITORY, REPOSITORY + "#mastercard--万事达卡",
    "https://www.sec.gov/Archives/edgar/data/1141391/000114139126000013/ma-20251231.htm",
    "https://www.sec.gov/Archives/edgar/data/1141391/000114139126000124/ma-20260930.htm",
    "https://www.sec.gov/Archives/edgar/data/1141391/000114139126000122/ma09302026-exx991xearnings.htm",
    "https://www.sec.gov/Archives/edgar/data/927628/000092762826000152/cof-20260930.htm",
    REPOSITORY + "/blob/main/docs/examples/mastercard-progress.png",
    "https://chartexchange.com/symbol/nyse-ma/historical/",
    "https://www.schwab.wallst.com/ser/perfMonitor/public/dmFetch.asp?doctag=SERP_C_1261_20261111&feed=7276&pageID=C#page=4",
    "https://www.sec.gov/Archives/edgar/data/1403161/000140316126000134/v-20260930.htm",
    "https://chartexchange.com/symbol/nyse-v/historical/",
    "https://s1.q4cdn.com/050606653/files/content_files/4Q26-Earnings-Deck_vFINAL.pdf#page=22",
}


def public_fixture():
    fixture = json.loads((SOURCE / "fixture.json").read_text(encoding="utf-8"))
    if fixture.get("synthetic") is not True or fixture.get("schema_version") != 1:
        raise ValueError("The showcase requires the version 1 synthetic fixture.")
    market = fixture["market"]
    symbols = market["candidates"]
    if not all(re.fullmatch(r"DEMO-[A-Z]+", symbol) for symbol in symbols):
        raise ValueError("All showcase securities must use the DEMO- namespace.")
    if fixture["hero_symbol"] not in symbols or market["positions"].keys() - symbols.keys():
        raise ValueError("Every showcase position must be a listed demo security.")
    return fixture


def browser_json(value):
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    return payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


class PublicPageAudit(HTMLParser):
    def __init__(self, links, approved_image):
        super().__init__()
        self.links = links
        self.approved_image = approved_image
        self.image_count = 0
        self.ids = set()
        self.anchors = set()
        self.csp = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        element_id = attributes.get("id")
        if element_id:
            if element_id in self.ids:
                raise ValueError(f"Duplicate HTML id: {element_id}")
            self.ids.add(element_id)
        if tag == "meta" and "http-equiv" in attributes:
            if attributes["http-equiv"].lower() != "content-security-policy" or self.csp is not None:
                raise ValueError("Only one CSP directive is allowed as HTML metadata.")
            self.csp = attributes.get("content")
        if tag in {"base", "iframe", "embed", "object", "form"}:
            raise ValueError(f"Unexpected element in the offline showcase: {tag}")
        if tag == "img" and self.approved_image is not None and attributes.get("src") == self.approved_image:
            self.image_count += 1
            attributes.pop("src")
        if attributes.keys() & {"src", "srcset", "action", "formaction", "poster"}:
            raise ValueError(f"Unexpected fetched resource on {tag}.")
        for name in ("href", "xlink:href"):
            href = attributes.get(name)
            if not href:
                continue
            if href.startswith("#"):
                self.anchors.add(href[1:])
                continue
            if tag != "a" or href not in self.links:
                raise ValueError(f"Unexpected public link: {href}")

    handle_startendtag = handle_starttag


def audit_public(page, *, links=PUBLIC_LINKS, approved_image=None):
    audit = PublicPageAudit(links, approved_image)
    audit.feed(page)
    audit.close()
    expected_csp = CASE_CSP if approved_image else CSP
    if audit.csp != expected_csp or audit.image_count != (1 if approved_image else 0):
        raise ValueError("The showcase must retain its strict offline CSP.")
    missing_anchors = audit.anchors - audit.ids
    if missing_anchors:
        raise ValueError(f"Unresolved public anchors: {', '.join(sorted(missing_anchors))}")
    for marker in ("/Users/", "file://", "01 公司研报", "model-portfolio/", "berkshire-team/", "ledger.jsonl"):
        if marker in page:
            raise ValueError(f"Private workspace marker in public HTML: {marker}")
    if re.search(r"@import|url\(\s*['\"]?https?://|\b(?:fetch|XMLHttpRequest|WebSocket)\s*\(", page):
        raise ValueError("External requests are outside the showcase's offline design.")


def fill_template(template, values):
    for key, value in values.items():
        token = "{{" + key + "}}"
        if template.count(token) != 1:
            raise ValueError(f"Missing or duplicate template token: {token}")
        template = template.replace(token, value)
    return template


def build():
    fixture = public_fixture()
    market = fixture["market"]
    market_en = {
        **market,
        "sector_labels": fixture["sector_labels_en"],
        "candidates": {
            symbol: {**item, "company": item["company_en"]}
            for symbol, item in market["candidates"].items()
        },
    }
    values = {
        "FIXTURE_JSON": browser_json(fixture),
        "SHOWCASE_CSS": (SOURCE / "showcase.css").read_text(encoding="utf-8"),
        "SHOWCASE_JS": (SOURCE / "showcase.js").read_text(encoding="utf-8"),
        "RISK_BLOCK": render_live_risk(market),
        "RISK_BLOCK_EN": render_live_risk(market_en, language="en"),
    }
    page = fill_template((SOURCE / "index.template.html").read_text(encoding="utf-8"), values)
    audit_public(page)
    return page


def build_cio():
    """Read only the published static assets, with no workspace input."""
    directory = SOURCE / "cio"
    if directory.is_symlink() or set(directory.iterdir()) != {SOURCE / path for path in CIO_OUTPUTS}:
        raise ValueError("Unexpected CIO publication assets")
    pages = {}
    for path in CIO_OUTPUTS:
        asset = SOURCE / path
        if not asset.is_file() or asset.is_symlink() or asset.stat().st_size > 500_000:
            raise ValueError(f"Invalid CIO publication asset: {path}")
        contents = asset.read_text(encoding="utf-8")
        scan = unquote(contents)
        if re.search(r"/Users/|file://|01 公司研报|ledger\.jsonl|institute\.sqlite|"
                     r"-----BEGIN [A-Z ]*PRIVATE KEY-----|github_pat_[a-zA-Z0-9_]+|"
                     r"sk-[a-zA-Z0-9_-]{20,}|\b(?:fetch|XMLHttpRequest|WebSocket|sendBeacon)\s*\(", scan):
            raise ValueError(f"Private marker or external connection in CIO publication asset: {path}")
        pages[path] = contents
    return pages


def validate_case_references(case):
    """Require the case registry for external links and nested evidence/model references."""
    sources = sources_of(case)
    urls = {row["url"] for row in sources.values()}

    def check(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in ("source", "cross_check") and isinstance(value, str) and value not in sources:
                    raise ValueError(f"Unknown {key}: {value}")
                if key in ("sources", "source_ids") and isinstance(value, list):
                    for source_id in value:
                        if isinstance(source_id, str) and source_id not in sources:
                            raise ValueError(f"Unknown source ID: {source_id}")
                check(value)
        elif isinstance(obj, list):
            for item in obj:
                check(item)
        elif isinstance(obj, str) and obj.startswith(("http://", "https://")) and obj not in urls:
            raise ValueError(f"Unregistered public URL: {obj}")

    check(case)
    return urls


def valuation_snapshot(case_dir, *, registered_urls=None):
    if str(case_dir) not in sys.path:
        sys.path.insert(0, str(case_dir))
    from valuation_data import build_valuation
    from valuation_other_methods import build_other_methods

    snapshot = build_valuation()
    supplements = build_other_methods(snapshot)
    supplements["sotp"]["controls"]["services_revenue_share"] = supplements["sotp"]["services_revenue_share"]
    forward = supplements["forward"]
    forward["controls"]["reference_price"] = snapshot["quote"]["value"]
    for metric, (low, high) in forward["assumed_multiple_ranges"].items():
        forward["controls"][metric + "_low"] = low
        forward["controls"][metric + "_high"] = high
    peer = supplements["peer"]
    urls = [source["url"] for source in snapshot["sources"].values()]
    urls.extend(peer[key] for key in ("filing_url", "quote_url", "guidance_url"))
    if registered_urls is None:
        case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
        registered_urls = validate_case_references(case)
    if any(url not in CASE_LINKS or url not in registered_urls for url in urls):
        raise ValueError("The public valuation must link to approved sources.")
    snapshot["other_methods"] = supplements
    return snapshot


def build_case():
    case_dir = SOURCE / CASE_OUTPUT.parent
    case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
    registered = validate_case_references(case)
    if not registered <= CASE_LINKS:
        raise ValueError("The historical Mastercard replay needs its approved public sources.")
    validate_study(case, "mastercard", allowed_links=CASE_LINKS)
    png = PUBLISHED_REPLAY.read_bytes()
    blob = b"blob %d\0" % len(png) + png
    if sha1(blob).hexdigest() != PUBLISHED_REPLAY_SHA:
        raise ValueError("The replay image differs from its previously published version.")
    inline_image = "data:image/png;base64," + b64encode(png).decode("ascii")
    figure = (
        '<figure class="case-progress">'
        f'<img src="{inline_image}" width="1160" height="845" loading="lazy" '
        'alt="原已公开的研究进度截图，四角色已交稿，独立多空正在交换质询" data-alt="imageAlt">'
        '<figcaption data-copy="imageCaption">原公开回放 · 2026-11-10 20:17:33 HKT</figcaption>'
        '</figure>'
    )
    replay = {key: case[key] for key in ("base_value", "scenarios", "timeline", "audit", "sources")}
    appendix = fill_template((case_dir / "index.template.html").read_text(encoding="utf-8"), {
        "CASE_CSS": (case_dir / "case.css").read_text(encoding="utf-8"),
        "CASE_JS": (case_dir / "case.js").read_text(encoding="utf-8"),
        "CASE_DATA": browser_json(replay),
        "PROGRESS_IMAGE": figure,
        "VALUATION_CSS": (case_dir / "valuation-panel.css").read_text(encoding="utf-8"),
        "VALUATION_DATA": browser_json(valuation_snapshot(case_dir, registered_urls=registered)),
        "VALUATION_ENGINE": (case_dir / "valuation-engine.js").read_text(encoding="utf-8"),
        "VALUATION_PANEL": (case_dir / "valuation-panel.js").read_text(encoding="utf-8"),
    })
    page = render_study(case, *study_assets(), fill_template, extra=appendix, csp=CASE_CSP)
    audit_public(page, links={HOME, LIBRARY, *registered}, approved_image=inline_image)
    return page


def study_assets():
    assets = SOURCE / "cases"
    return tuple((assets / name).read_text(encoding="utf-8")
                 for name in ("study.template.html", "study.css", "study-ui.js"))


def build_studies():
    template, style, script = study_assets()
    pages = {}
    for path in STUDY_OUTPUTS:
        case = load_study(SOURCE / path.parent)
        registered = validate_case_references(case)
        page = render_study(case, template, style, script, fill_template)
        audit_public(page, links={HOME, LIBRARY, *registered})
        pages[path] = page
    return pages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    pages = {Path(args.output.name): build(), CASE_OUTPUT: build_case(), **build_studies(), **build_cio()}
    for relative, contents in pages.items():
        output = args.output.parent / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(contents, encoding="utf-8")
        print(output.resolve())
    if args.output.resolve() == DEFAULT_OUTPUT:
        DEFAULT_OUTPUT.with_name(".nojekyll").write_bytes(b"")


if __name__ == "__main__":
    main()
