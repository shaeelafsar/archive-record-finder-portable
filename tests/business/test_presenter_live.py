"""Opt-in live business walkthrough; shared fixtures own browser/startup details."""

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from pypdf import PdfReader

pytestmark = [pytest.mark.browser, pytest.mark.live_azure]


def test_presenter_relevance_filters_and_downloads(live_presenter):
    from playwright.sync_api import expect

    archive_path = Path(__file__).resolve().parents[2] / "data" / "synthetic-archive.xml"
    archive = ET.parse(archive_path).getroot()
    descriptions = {
        record_id: archive.findtext(f"./record[@id='{record_id}']/content", default="")
        for record_id in ("INV-1001", "PO-2001", "INV-1005")
    }
    assert all(descriptions.values()), "Missing a demo record description in the source XML"

    with live_presenter() as (page, scenarios):
        def search(*, preset=None, **fields):
            if preset:
                page.get_by_role("combobox", name="Sample searches").select_option(preset)
            else:
                for name in ("text", "invoiceNumber", "vendorName", "fromDate", "toDate"):
                    page.locator(f'[name="{name}"]').fill(fields.get(name, ""))
                for name in ("documentType", "mode"):
                    page.locator(f'[name="{name}"]').select_option(fields.get(name, "keyword" if name == "mode" else ""))
            page.get_by_role("button", name="Search records").click()
            expect(page.locator("#status")).not_to_have_text("Searching...", timeout=120000)
            assert "error" not in page.locator("#status").get_attribute("class")

        search(preset="known-invoice")
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1001")
        expect(page.locator(".record-content")).to_contain_text(descriptions["INV-1001"])
        for button, expected in [
            ("Download original", b"leaking centrifugal pump"),
            ("Download attachment", b"%PDF-"),
        ]:
            with page.expect_download() as downloaded:
                page.get_by_role("button", name=button).click()
            download = downloaded.value
            downloaded_path = Path(download.path())
            assert expected in downloaded_path.read_bytes()
            if button == "Download attachment":
                assert download.suggested_filename == "INV-1001.pdf"
                pdf_text = " ".join(PdfReader(downloaded_path).pages[0].extract_text().split())
                assert "A worn seal caused leakage" in pdf_text
            else:
                assert ET.parse(downloaded_path).getroot().findtext("content") == descriptions["INV-1001"]
        scenarios.append("known invoice shows the current description and downloads matching XML and the PDF")
        search(preset="northstar-2019")
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1001")
        scenarios.append("Northstar 2019 preset filters invoices by vendor, type and date")
        search(preset="pump-seal-keyword")
        description = page.get_by_label("What are you looking for?").input_value()
        assert description == "Find the invoice for a worn pump seal repair."
        keyword_ids = page.locator(".result").evaluate_all(
            "(cards) => cards.map(card => card.querySelector('.muted').textContent.split(' | ')[0])"
        )
        assert "INV-1001" in keyword_ids
        scenarios.append(f"repair keyword preset retrieves INV-1001; observed order: {keyword_ids}")
        search(preset="pump-seal-hybrid")
        expect(page.get_by_label("What are you looking for?")).to_have_value(description)
        expect(page.locator(".result").first).to_contain_text("INV-1001")
        expect(page.locator("#status")).to_have_text(re.compile(r"ranked by relevance\.$"))
        hybrid_ids = page.locator(".result").evaluate_all(
            "(cards) => cards.map(card => card.querySelector('.muted').textContent.split(' | ')[0])"
        )
        scenarios.append(f"same repair description: hybrid ranks INV-1001 first; observed order: {hybrid_ids}")
        for preset, record in [
            ("seal-stock", "PO-2001"),
            ("casing-repair", "INV-1005"),
        ]:
            search(preset=preset)
            expect(page.locator(".result").first).to_contain_text(record)
            expect(page.locator(".result").first.locator(".record-content")).to_contain_text(descriptions[record])
            observed_ids = page.locator(".result").evaluate_all(
                "(cards) => cards.map(card => card.querySelector('.muted').textContent.split(' | ')[0])"
            )
            scenarios.append(f"{preset} ranks {record} first; observed order: {observed_ids}")
        search(text="annual lubrication and vibration checks for a pump", mode="hybrid")
        expect(page.locator(".result").first).to_contain_text("INV-1006")
        scenarios.append("held-out maintenance query")
        search(text="astronaut chocolate dessert Mars", mode="hybrid")
        expect(page.locator(".result")).to_have_count(0)
        expect(page.locator("#status")).to_have_text("No results to display.")
        scenarios.append("unrelated hybrid query displays no results")
        search(text="leaking pump seal", vendorName="Harbor Valve Works", mode="hybrid")
        expect(page.locator(".result")).to_have_count(0)
        scenarios.append("exact vendor prefilter cannot leak other vendors")
        search(text="leaking pump seal", vendorName="Northstar Industrial Supply",
               documentType="Invoice", fromDate="2019-01-01", toDate="2019-12-31", mode="hybrid")
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1001")
        scenarios.append("hybrid vendor/type/date constraints")
        search(vendorName="Harbor Valve Works", toDate="2019-10-11")
        expect(page.locator(".result")).to_have_count(2)
        search(vendorName="Harbor Valve Works", toDate="2019-10-10")
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1007")
        scenarios.append("inclusive through-date boundary")
        search(text='"bench gauge verification"', mode="keyword")
        expect(page.locator(".result")).to_have_count(1)
        expect(page.locator(".result")).to_contain_text("INV-1001")
        expect(page.locator(".record-content")).to_contain_text(
            "Bench gauge verification completed before release."
        )
        scenarios.append("new wording read from PDF, not XML, finds INV-1001")
        for preset, text, mode in [
            ("attachment-pressure-keyword", '"fifteen-minute pressure hold"', "keyword"),
            ("attachment-pressure-hybrid",
             "Find the report for the pump that passed a pressure-hold test and returned to service.",
             "hybrid"),
        ]:
            page.get_by_role("combobox", name="Sample searches").select_option(preset)
            expect(page.get_by_label("What are you looking for?")).to_have_value(text)
            expect(page.get_by_label("Search mode")).to_have_value(mode)
            page.get_by_role("button", name="Search records").click()
            expect(page.locator("#status")).not_to_have_text("Searching...", timeout=120000)
            expect(page.locator("#status")).not_to_have_class("error")
            anchor = page.locator(".result").filter(
                has=page.get_by_role("button", name="Download attachment for INV-1001", exact=True)
            )
            expect(anchor).to_have_count(1)
            expect(page.locator(".result").first).to_contain_text("INV-1001")
            expect(anchor.locator(".record-content")).to_contain_text("fifteen-minute pressure hold")
            if mode == "keyword":
                expect(page.locator(".result")).to_have_count(1)
            else:
                expect(page.locator("#status")).to_have_text(re.compile(r"ranked by relevance\.$"))
            for label in ("Download attachment", "Download original"):
                with page.expect_download() as downloaded:
                    anchor.get_by_role("button", name=f"{label} for INV-1001", exact=True).click()
                content = Path(downloaded.value.path()).read_bytes()
                if label == "Download attachment":
                    assert downloaded.value.suggested_filename == "INV-1001.pdf"
                    assert content.startswith(b"%PDF-")
                    pdf_text = " ".join(
                        PdfReader(Path(downloaded.value.path())).pages[0].extract_text().split()
                    )
                    assert "fifteen-minute pressure hold" in pdf_text
                    assert "Bench gauge verification completed before release." in pdf_text
                else:
                    original = ET.fromstring(content)
                    assert "fifteen-minute pressure hold" not in original.findtext("content", "")
                    assert original.find("attachment").get("file") == "attachments/INV-1001.pdf"
                    assert b"fifteen-minute pressure hold" not in content
                    assert b"Bench gauge verification" not in content
            observed_ids = page.locator(".result").evaluate_all(
                "(cards) => cards.map(card => card.querySelector('.muted').textContent.split(' | ')[0])"
            )
            scenarios.append(
                f"{preset} retrieves INV-1001 using PDF text; the downloaded PDF contains "
                f"the phrase while original XML contains only its file reference; "
                f"observed order: {observed_ids}"
            )
            page.get_by_label("Vendor name").fill("Harbor Valve Works")
            expect(page.get_by_role("combobox", name="Sample searches")).to_have_value("")
            expect(page.locator("#sample-caption")).to_be_empty()
            page.get_by_role("button", name="Search records").click()
            expect(page.locator("#status")).not_to_have_text("Searching...", timeout=120000)
            expect(page.locator(".result")).to_have_count(0)
            expect(page.locator("#status")).to_have_text("No results to display.")
            scenarios.append(f"{preset} with mismatched vendor returns no results; edit clears caption")
