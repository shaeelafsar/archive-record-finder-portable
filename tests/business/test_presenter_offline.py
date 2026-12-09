"""Browser scenarios with mocked Azure; no server, credentials or cloud calls."""

from pathlib import Path
import xml.etree.ElementTree as ET

import pytest
from pypdf import PdfReader

pytestmark = pytest.mark.browser


@pytest.mark.parametrize("query,theme", [("", "light"), ("?scoutTheme=light", "light"),
                                       ("?scoutTheme=dark", "dark")])
def test_demo_uses_light_theme_unless_dark_is_requested(offline_browser, query, theme):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.emulate_media(color_scheme="dark")
    page.goto(f"http://127.0.0.1:8765/{query}")
    expect(page.locator("html")).to_have_attribute("data-theme", theme)
    assert page.locator("html").evaluate("el => getComputedStyle(el).colorScheme") == theme


def test_normal_address_search_works_in_fresh_tabs_and_after_reload(offline_browser, mock_archive):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    for action in ("open", "reload", "new tab"):
        if action == "new tab":
            page = offline_browser.new_page()
        if action == "reload":
            page.reload()
        else:
            page.goto("http://127.0.0.1:8765")
        expect(page.get_by_role("heading", name="Archive Record Finder")).to_be_visible()
        assert page.url == "http://127.0.0.1:8765/"
        page.get_by_label("Invoice or order number").fill("INV-1001")
        page.get_by_role("button", name="Search records").click()
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1001")
        expect(page.locator(".result")).to_contain_text("Northstar Industrial Supply")
    assert len(mock_archive.queries) == 3
    assert all(query["filter"] == "invoiceNumber eq 'INV-1001'"
               for query in mock_archive.queries)


def test_modes_filters_downloads_and_clear(offline_browser, mock_archive):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    page.get_by_label("What are you looking for?").fill("leaking pump seal")
    page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(1)
    assert "vectorQueries" not in mock_archive.queries[-1]

    page.get_by_role("button", name="Clear", exact=True).click()
    expect(page.locator(".result")).to_have_count(0)
    expect(page.get_by_label("What are you looking for?")).to_have_value("")
    page.get_by_label("Vendor name").fill("Northstar Industrial Supply")
    page.get_by_label("Document type").select_option("Invoice")
    page.get_by_label("From date").fill("2019-01-01")
    page.get_by_label("Through date").fill("2019-12-31")
    page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(1)
    query = mock_archive.queries[-1]
    assert "vendorName eq 'Northstar Industrial Supply'" in query["filter"]
    assert "documentType eq 'Invoice'" in query["filter"]
    assert "recordDate ge 2019-01-01T00:00:00Z" in query["filter"]
    assert "recordDate lt 2020-01-01T00:00:00Z" in query["filter"]

    for label, content in (
        ("Download original", b"leaking centrifugal pump"),
        ("Download attachment", b"%PDF-"),
    ):
        expect(page.get_by_role("button", name=f"{label} for INV-1001", exact=True)).to_be_visible()
        with page.expect_download() as downloaded:
            page.get_by_role("button", name=label).click()
        downloaded_path = Path(downloaded.value.path())
        assert content in downloaded_path.read_bytes()
        if label == "Download attachment":
            assert downloaded.value.suggested_filename == "INV-1001.pdf"
            pdf_text = " ".join(PdfReader(downloaded_path).pages[0].extract_text().split())
            assert "A worn seal caused leakage" in pdf_text
    assert mock_archive.downloads == ["records/INV-1001.xml", "attachments/INV-1001.pdf"]

    page.get_by_role("button", name="Clear", exact=True).click()
    page.get_by_label("What are you looking for?").fill("leaking pump seal")
    page.get_by_label("Search mode").select_option("hybrid")
    mock_archive.results = [
        {**mock_archive.documents["INV-1001"], "@search.rerankerScore": 2.93},
        {**mock_archive.documents["PO-2001"], "@search.rerankerScore": 1.8},
    ]
    page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(1)
    expect(page.locator("#status")).to_have_text("1 result, ranked by relevance.")
    assert mock_archive.queries[-1]["queryType"] == "semantic"
    assert mock_archive.queries[-1]["vectorQueries"][0]["text"] == "leaking pump seal"

    mock_archive.results = []
    page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(0)
    expect(page.locator("#status")).to_have_text("No results to display.")


def test_search_failure_is_visible_and_can_be_retried(offline_browser, mock_archive):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    mock_archive.status_code = 503
    page.get_by_role("button", name="Search records").click()
    expect(page.locator("#status")).to_have_class("error")
    expect(page.locator("#status")).to_contain_text("Search service returned HTTP 503")
    expect(page.get_by_role("button", name="Search records")).to_be_enabled()
    expect(page.get_by_role("button", name="Clear", exact=True)).to_be_enabled()
    mock_archive.status_code = 200
    page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(1)
    expect(page.locator("#status")).not_to_have_class("error")


def test_sample_searches_populate_editable_criteria_without_searching(offline_browser, mock_archive):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    samples = page.get_by_role("combobox", name="Sample searches")
    expect(samples).to_be_visible()
    expect(samples).to_have_value("")
    fields = (
        page.get_by_label("What are you looking for?"),
        page.get_by_role("combobox", name="Search mode"),
        page.get_by_label("Invoice or order number"),
        page.get_by_label("Vendor name"),
        page.get_by_role("combobox", name="Document type"),
        page.get_by_label("From date"),
        page.get_by_label("Through date"),
    )
    search_requests = []
    page.on("request", lambda request: search_requests.append(request)
            if request.url.endswith("/api/search") else None)

    for label, criteria in (
        ("PDF pressure hold (Keyword)", ('"fifteen-minute pressure hold"',
                                                "keyword", "", "", "", "", "")),
        ("Describe the PDF (Hybrid)",
         ("Find the report for the pump that passed a pressure-hold test and returned to service.",
          "hybrid", "", "", "", "", "")),
        ("Casing repair, not a seal (Hybrid)", ("Find the invoice for repairing a cracked pump housing instead of replacing a seal.",
                                                "hybrid", "", "", "", "", "")),
        ("Spare parts, not a repair (Hybrid)", ("Find the purchase order for spare seals bought for warehouse stock.",
                                                "hybrid", "", "", "", "", "")),
        ("Describe the repair (Hybrid)", ("Find the invoice for a worn pump seal repair.",
                                           "hybrid", "", "", "", "", "")),
        ("Northstar 2019 invoice", ("", "keyword", "", "Northstar Industrial Supply",
                                    "Invoice", "2019-01-01", "2019-12-31")),
        ("Known invoice: INV-1001", ("", "keyword", "INV-1001", "", "", "", "")),
        ("Describe the repair (Keyword)", ("Find the invoice for a worn pump seal repair.",
                                            "keyword", "", "", "", "", "")),
    ):
        samples.select_option(label=label)
        for field, value in zip(fields, criteria, strict=True):
            expect(field).to_have_value(value)
    expect(page.locator("#status")).to_have_text("Run a search to see results.")
    assert not search_requests

    samples.select_option(label="Manual search")
    expect(fields[0]).to_have_value("Find the invoice for a worn pump seal repair.")
    samples.select_option(label="Known invoice: INV-1001")
    fields[2].fill("INV-1002")
    expect(samples).to_have_value("")
    with page.expect_request("**/api/search") as submitted:
        page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(1)
    assert submitted.value.post_data_json == {
        "text": "", "mode": "keyword", "invoiceNumber": "INV-1002",
        "vendorName": "", "documentType": "", "fromDate": "", "toDate": "",
    }

    samples.select_option(label="Northstar 2019 invoice")
    page.get_by_role("button", name="Clear", exact=True).click()
    expect(samples).to_have_value("")
    for field, value in zip(fields, ("", "keyword", "", "", "", "", ""), strict=True):
        expect(field).to_have_value(value)
    expect(page.locator(".result")).to_have_count(0)
    expect(page.locator("#status")).to_have_text("Run a search to see results.")
    assert len(search_requests) == 1


def test_preset_captions_follow_selection_and_edits(offline_browser):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    samples = page.get_by_role("combobox", name="Sample searches")
    caption = page.locator("#sample-caption")
    expect(samples).to_have_attribute("aria-describedby", "sample-caption")
    expect(caption).to_be_empty()
    for preset, text in (
        ("known-invoice", "Exact invoice number; expect INV-1001."),
        ("northstar-2019", "Vendor, type and date; expect INV-1001."),
        ("pump-seal-keyword", "Word matches; INV-1001 may appear lower."),
        ("pump-seal-hybrid", "Words and meaning; expect INV-1001 first."),
        ("seal-stock", "Inventory request; expect PO-2001 first."),
        ("casing-repair", "Casing repair; expect INV-1005 first."),
        ("attachment-pressure-keyword", "Phrase inside the PDF; expect INV-1001."),
        ("attachment-pressure-hybrid", "Describe the PDF report; expect INV-1001 first."),
    ):
        samples.select_option(preset)
        expect(caption).to_have_text(text)
        expect(caption).to_be_visible()
    samples.select_option("")
    expect(caption).to_be_empty()
    samples.select_option("known-invoice")
    page.get_by_label("Invoice or order number").fill("INV-1002")
    expect(samples).to_have_value("")
    expect(caption).to_be_empty()
    samples.select_option("northstar-2019")
    page.get_by_role("button", name="Clear", exact=True).click()
    expect(caption).to_be_empty()
    samples.select_option("attachment-pressure-hybrid")
    page.get_by_label("Search mode").select_option("keyword")
    expect(samples).to_have_value("")
    expect(caption).to_be_empty()
    samples.select_option("attachment-pressure-keyword")
    page.get_by_label("What are you looking for?").fill("manual phrase")
    expect(samples).to_have_value("")
    expect(caption).to_be_empty()


@pytest.mark.parametrize("preset", [
    "pump-seal-hybrid", "attachment-pressure-keyword", "attachment-pressure-hybrid",
])
def test_preset_caption_fits_desktop_and_mobile(offline_browser, preset):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    page.get_by_role("combobox", name="Sample searches").select_option(preset)
    caption = page.locator("#sample-caption")
    dropdown = page.get_by_role("combobox", name="Sample searches")
    for width in (375, 768, 1280):
        page.set_viewport_size({"width": width, "height": 1000})
        expect(caption).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        caption_box = caption.bounding_box()
        dropdown_box = dropdown.bounding_box()
        if width == 1280:
            assert caption_box["x"] >= dropdown_box["x"] + dropdown_box["width"]
        if width == 375:
            assert caption_box["y"] >= dropdown_box["y"] + dropdown_box["height"]


def test_repair_presets_submit_the_same_words_in_both_modes(offline_browser, mock_archive):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    for preset in ("pump-seal-keyword", "pump-seal-hybrid"):
        page.get_by_role("combobox", name="Sample searches").select_option(preset)
        mock_archive.results = [
            {**mock_archive.documents["INV-1001"], "@search.rerankerScore": 2.6},
        ]
        page.get_by_role("button", name="Search records").click()
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1001")
    keyword, hybrid = mock_archive.queries
    assert keyword["search"] == hybrid["search"] == "Find the invoice for a worn pump seal repair."
    assert "filter" not in keyword and "filter" not in hybrid
    assert "vectorQueries" not in keyword
    assert hybrid["vectorQueries"][0]["text"] == keyword["search"]
    assert hybrid["queryType"] == "semantic"


@pytest.mark.parametrize(("preset", "text", "mode"), [
    ("attachment-pressure-keyword", '"fifteen-minute pressure hold"', "keyword"),
    ("attachment-pressure-hybrid",
     "Find the report for the pump that passed a pressure-hold test and returned to service.",
     "hybrid"),
])
def test_attachment_presets_submit_clean_criteria_and_display_linked_text(
        offline_browser, mock_archive, preset, text, mode):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    page.get_by_role("combobox", name="Sample searches").select_option("northstar-2019")
    page.get_by_label("Invoice or order number").fill("INV-9999")
    page.get_by_role("combobox", name="Sample searches").select_option(preset)
    mock_archive.results = [
        {**mock_archive.documents["INV-1001"], "@search.rerankerScore": 3.0},
    ]
    with page.expect_request("**/api/search") as submitted:
        page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(1)
    assert submitted.value.post_data_json == {
        "text": text, "mode": mode, "invoiceNumber": "", "vendorName": "",
        "documentType": "", "fromDate": "", "toDate": "",
    }
    query = mock_archive.queries[-1]
    assert query["search"] == text
    assert "filter" not in query
    if mode == "hybrid":
        assert query["vectorQueries"][0]["text"] == text
        assert query["queryType"] == "semantic"
    else:
        assert "vectorQueries" not in query
    content = page.locator(".result .record-content")
    expect(content).to_contain_text("fifteen-minute pressure hold")
    expect(content).to_have_text(mock_archive.documents["INV-1001"]["content"])
    assert "\n" in content.text_content()
    assert content.evaluate("node => getComputedStyle(node).whiteSpace") == "pre-wrap"
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Download attachment for INV-1001", exact=True).click()
    downloaded_path = Path(downloaded.value.path())
    assert downloaded.value.suggested_filename == "INV-1001.pdf"
    assert downloaded_path.read_bytes().startswith(b"%PDF-")
    pdf_text = " ".join(PdfReader(downloaded_path).pages[0].extract_text().split())
    assert "fifteen-minute pressure hold" in pdf_text
    assert "Bench gauge verification completed before release." in pdf_text
    expect(content).to_contain_text("Bench gauge verification completed before release.")
    with page.expect_download() as downloaded:
        page.get_by_role("button", name="Download original for INV-1001", exact=True).click()
    original = ET.fromstring(Path(downloaded.value.path()).read_bytes())
    assert "fifteen-minute pressure hold" not in original.findtext("content", "")
    assert original.find("attachment").get("file") == "attachments/INV-1001.pdf"
    assert "fifteen-minute pressure hold" not in ET.tostring(original, encoding="unicode")
    assert "Bench gauge verification" not in ET.tostring(original, encoding="unicode")
    assert mock_archive.downloads == ["attachments/INV-1001.pdf", "records/INV-1001.xml"]
    page.get_by_label("Vendor name").fill("Harbor Valve Works")
    expect(page.get_by_role("combobox", name="Sample searches")).to_have_value("")
    expect(page.locator("#sample-caption")).to_be_empty()
    mock_archive.results = []
    page.get_by_role("button", name="Search records").click()
    expect(page.locator(".result")).to_have_count(0)
    expect(page.locator("#status")).to_have_text("No results to display.")
    assert mock_archive.queries[-1]["search"] == text
    assert mock_archive.queries[-1]["filter"] == "vendorName eq 'Harbor Valve Works'"


def test_search_criteria_are_fixed_while_request_is_pending(offline_browser):
    from playwright.sync_api import expect

    page = offline_browser.new_page()
    page.goto("http://127.0.0.1:8765")
    page.evaluate("""() => {
      const originalFetch = window.fetch;
      window.fetch = (...args) => args[0] === "/api/search"
        ? new Promise(resolve => { window.completeSearch = resolve; })
        : originalFetch(...args);
    }""")
    samples = page.get_by_role("combobox", name="Sample searches")
    samples.select_option(label="Known invoice: INV-1001")
    page.get_by_role("button", name="Search records").click()
    expect(samples).to_be_disabled()
    expect(page.get_by_label("Invoice or order number")).to_be_disabled()
    expect(page.get_by_role("button", name="Clear", exact=True)).to_be_disabled()
    page.locator("#search-form").evaluate("(form) => form.reset()")
    expect(samples).to_have_value("known-invoice")
    expect(page.get_by_label("Invoice or order number")).to_have_value("INV-1001")
    expect(page.locator("#sample-caption")).to_have_text("Exact invoice number; expect INV-1001.")
    expect(page.locator("#status")).to_have_text("Searching...")
    page.evaluate("""() => window.completeSearch(new Response(
      JSON.stringify({value: []}), {status: 200, headers: {"Content-Type": "application/json"}}
    ))""")
    expect(page.locator("#status")).to_have_text("No results to display.")
    expect(samples).to_be_enabled()
    expect(page.get_by_label("Invoice or order number")).to_be_enabled()
    expect(page.get_by_role("button", name="Clear", exact=True)).to_be_enabled()
