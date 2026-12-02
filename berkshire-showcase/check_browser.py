"""Check the built case pages in offline Chromium against Python's Decimal model."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
from unittest import TestCase

from playwright.sync_api import expect, sync_playwright
from test_mastercard_valuation import check_worksheet_interactions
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


def check_directory(page, test, files):
    page.goto((ROOT / "dist" / "index.html").as_uri())
    expected_pages = {file.parent.name for file in files}
    for language in ("zh", "en"):
        page.locator(f'[data-language="{language}"]').click()
        links = page.locator("#cases a[data-case-link]:visible")
        targets = links.evaluate_all("""links => links.map(link => {
            const url = new URL(link.href);
            return [url.pathname.split('/').at(-2), url.searchParams.get('lang')];
        })""")
        test.assertEqual({slug for slug, _ in targets}, expected_pages)
        test.assertTrue(all(lang == ("en" if language == "en" else None) for _, lang in targets))
        for tab in page.locator('#demo [role="tab"]').all():
            tab.click()
            expect(page.locator("#" + tab.get_attribute("aria-controls"))).to_be_visible()
            test.assertLessEqual(page.evaluate("document.documentElement.scrollWidth - innerWidth"), 1)
        page.locator("#tab-risk").click()
        page.locator('[data-risk-target="10"]').click()
        expect(page.locator(f'[data-risk-lang="{language}"] [data-live-target]')).to_have_value("10")
    test.assertEqual(page.evaluate("window.cspViolations"), [])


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
    reverse = page.locator("#personal-reverse")
    original_reverse = reverse.inner_text()
    moved = False
    for field in page.locator(".workbench .fields input[type=number]").all():
        original = field.input_value()
        field.fill(field.get_attribute("max"))
        if marker.is_visible() and marker.inner_text() != reference:
            moved |= dot.evaluate("el => el.style.left") != start
        field.fill(original)
        test.assertEqual(reverse.inner_text(), original_reverse, field.get_attribute("data-control"))
        test.assertEqual(marker.inner_text(), reference)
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
    page.locator('[data-method="epv"]').click()
    upkeep = page.locator('[data-method-key="maintenance_capex"]')
    old_upkeep = upkeep.input_value()
    compare_rows = page.locator("#all-methods tbody tr")
    dcf_value = compare_rows.first.locator("td").first.text_content()
    old_epv = compare_rows.nth(1).locator("td").first.text_content()
    upkeep.fill("-1")
    expect(upkeep).to_have_attribute("aria-invalid", "true")
    test.assertEqual(compare_rows.first.locator("td").first.text_content(), dcf_value)
    expect(marker).to_be_visible()
    valid_input = field.input_value()
    field.fill("")
    expect(marker).to_be_hidden()
    field.fill(valid_input)
    expect(marker).to_be_visible()
    test.assertEqual(marker.inner_text(), reference)
    page.locator('[data-language="en"]').click()
    expect(upkeep).to_have_value("-1")
    expect(upkeep.locator("..")).to_contain_text("Maintenance capex")
    page.locator('[data-method="pe"]').click()
    expect(page.locator("#method-results")).to_contain_text("EPS")
    page.locator('[data-method="epv"]').click()
    expect(upkeep).to_have_value("-1")
    upkeep.fill(old_upkeep)
    test.assertEqual(compare_rows.nth(1).locator("td").first.text_content(), old_epv)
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
                    check_directory(page, test, files)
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
                            if slug == "mastercard":
                                check_worksheet_interactions(page)
                        except Exception as exc:
                            raise AssertionError(f"{slug} at {width}px: {exc}") from exc
                print(f"{width}px: {len(files)} case pages, {totals} valuations matched", flush=True)
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", help="use an installed Chromium or Chrome binary")
    check(parser.parse_args().executable)
