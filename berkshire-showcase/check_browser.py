"""Check the built case pages in offline Chromium against Python's Decimal model."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from unittest import TestCase

from playwright.sync_api import expect, sync_playwright
from test_study_model import compare, reference_vectors

ROOT = Path(__file__).resolve().parent
CHAPTERS = ["business-model", "valuation-analysis", "margin-of-safety"]


@contextmanager
def offline_page(browser, width):
    context = browser.new_context(offline=True, viewport={"width": width, "height": 900})
    try:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("request", lambda request: errors.append(request.url)
                if request.url.startswith(("http:", "https:", "ws:", "wss:")) else None)
        page.add_init_script("""window.cspViolations = [];
            addEventListener('securitypolicyviolation', e => cspViolations.push(e.violatedDirective));""")
        yield page
        if errors:
            raise AssertionError(errors)
    finally:
        context.close()


def check_controls(page, test):
    nav = page.locator(".chapter-bar nav a")
    test.assertEqual(nav.evaluate_all("links => links.map(a => a.hash.slice(1))"), CHAPTERS)
    test.assertEqual(page.locator("main > section").evaluate_all("els => els.map(e => e.id)"), CHAPTERS)
    page.locator('[data-language="zh"]').click()
    nav.last.click()
    expect(page.locator("#pinned-conclusion")).to_be_visible()
    marker = page.locator('#value-ruler [data-point="personal"]')
    reset = page.locator("#reset-study")
    reset.click()
    reference = marker.inner_text()
    dot = marker.locator(".ruler-dot")
    start = dot.evaluate("el => el.style.left")
    moved = False
    for field in page.locator(".workbench .fields input[type=number]").all():
        field.fill(field.get_attribute("max"))
        if marker.is_visible() and marker.inner_text() != reference:
            moved |= dot.evaluate("el => el.style.left") != start
        reset.click()
    test.assertTrue(moved, "editing the model should move the personal estimate")
    for view in page.locator("#views button").all():
        view.click()
        expect(view).to_have_attribute("aria-pressed", "true")
        for endpoint in page.locator("#view-detail button").all():
            endpoint.click()
            expect(marker).to_be_visible()
    reset.click()
    test.assertEqual(marker.inner_text(), reference)
    field = page.locator(".workbench .fields input[type=number]").first
    field.fill("")
    expect(field).to_have_attribute("aria-invalid", "true")
    expect(marker).to_be_hidden()
    reset.click()
    expect(marker).to_be_visible()
    tabs = page.locator("#method-tabs button")
    expect(tabs).to_have_count(5)
    for language in ("zh", "en"):
        page.locator(f'[data-language="{language}"]').click()
        expect(page.locator("html")).to_have_attribute("lang", language if language == "en" else "zh-CN")
        panels = set()
        for tab in tabs.all():
            tab.click()
            panels.add(page.locator("#method-content").inner_text())
            test.assertLessEqual(page.evaluate("document.documentElement.scrollWidth - innerWidth"), 1)
        test.assertEqual(len(panels), 5)
        test.assertNotIn("", panels)
    page.locator("#sources summary").click()
    expect(page.locator("#sources")).to_have_attribute("open", "")
    test.assertEqual(page.evaluate("window.cspViolations"), [])


def check(executable):
    files = sorted((ROOT / "cases").glob("*/case.json"))
    test = TestCase()
    cases, references = reference_vectors(test, [json.loads(p.read_text()) for p in files])
    dist = ROOT / "dist" / "cases"
    test.assertEqual({p.parent.name for p in dist.glob("*/index.html")}, {p.parent.name for p in files})
    totals = sum(len(case["queries"]) for case in cases)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable)
        try:
            for width in (1440, 360):
                with offline_page(browser, width) as page:
                    for source, case, expected in zip(files, cases, references):
                        slug = source.parent.name
                        page.goto((dist / slug / "index.html").as_uri())
                        try:
                            result = page.evaluate("""queries => {
                                const data = JSON.parse(document.querySelector('#study-data').textContent).case;
                                return queries.map(({operation, args}) => StudyModel[operation](data, ...args));
                            }""", case["queries"])
                            compare(test, result, expected, slug)
                            check_controls(page, test)
                        except Exception as exc:
                            raise AssertionError(f"{slug} at {width}px: {exc}") from exc
                print(f"{width}px: {len(files)} case pages, {totals} valuations matched", flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", help="use an installed Chromium or Chrome binary")
    check(parser.parse_args().executable)
