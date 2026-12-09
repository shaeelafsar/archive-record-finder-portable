from pathlib import Path
from io import BytesIO
import xml.etree.ElementTree as ET

import pytest
from pypdf import PdfReader, PdfWriter

from demo.normalize_archive import normalize_archive

ROOT = Path(__file__).resolve().parents[2]


def test_synthetic_archive_has_typed_records_and_explicit_links():
    records = normalize_archive(ROOT / "data" / "synthetic-archive.xml")
    assert len(records) == 100
    assert {doc["documentType"] for doc, _, _ in records} == {"Invoice", "Purchase Order"}
    for doc, _, file_contents in records:
        record_id = doc["recordId"]
        assert doc["invoiceNumber"] == record_id
        assert doc["sourceReference"] == f"records/{record_id}.xml"
        suffix = "pdf" if record_id == "INV-1001" else "txt"
        assert doc["attachmentReference"] == f"attachments/{record_id}.{suffix}"
        assert file_contents
        assert "attachment" not in doc

    document, source, attachment = records[0]
    assert document["recordId"] == "INV-1001"
    assert document["recordDate"] == "2019-04-15T00:00:00Z"
    assert b"Mechanical seal renewal" in source
    assert attachment == (ROOT / "data" / "attachments" / "INV-1001.pdf").read_bytes()
    assert attachment.startswith(b"%PDF-")


def test_synthetic_archive_preserves_demo_examples():
    documents = [doc for doc, _, _ in normalize_archive(ROOT / "data" / "synthetic-archive.xml")]
    assert {"INV-1001", "INV-1002", "INV-1003", "INV-1004", "INV-1005", "INV-1006",
            "INV-1007", "PO-2001"} <= {doc["recordId"] for doc in documents}
    assert {doc["recordId"] for doc in documents
            if doc["vendorName"] == "Northstar Industrial Supply" and doc["documentType"] == "Invoice"
            and doc["recordDate"].startswith("2019-")} == {"INV-1001"}
    assert {doc["recordId"] for doc in documents
            if doc["vendorName"] == "Harbor Valve Works"
            and doc["recordDate"] <= "2019-10-11T00:00:00Z"} == {"INV-1003", "INV-1007"}


def test_all_records_index_attachment_text_and_preserve_original_fields_and_files():
    path = ROOT / "data" / "synthetic-archive.xml"
    originals = ET.parse(path).getroot().findall("record")
    records = normalize_archive(path)
    assert len(records) == len(originals) == 100
    for (document, source, attachment), original in zip(records, originals, strict=True):
        fields = {child.tag: (child.text or "").strip() for child in original}
        attachment_text = fields.pop("attachment")
        reference = original.find("attachment").get("file")
        if reference:
            expected_bytes = (path.parent / reference).read_bytes()
            attachment_text = " ".join(PdfReader(BytesIO(expected_bytes)).pages[0].extract_text().split())
        else:
            expected_bytes = attachment_text.encode("utf-8")
        original_content = fields["content"]
        fields["content"] = f"{original_content}\n\nAttachment text:\n{attachment_text}"
        fields["recordDate"] += "T00:00:00Z"
        record_id = original.get("id")
        assert document == {
            "recordId": record_id,
            **fields,
            "sourceReference": f"records/{record_id}.xml",
            "attachmentReference": reference or f"attachments/{record_id}.txt",
        }
        assert source == ET.tostring(original, encoding="utf-8", xml_declaration=True)
        assert ET.fromstring(source).findtext("content") == original_content
        assert attachment == expected_bytes


def test_pressure_hold_wording_is_attachment_only_and_indexes_inv_1001():
    path = ROOT / "data" / "synthetic-archive.xml"
    phrase = "fifteen-minute pressure hold"
    originals = ET.parse(path).getroot().findall("record")
    assert all(phrase not in record.findtext("content") for record in originals)
    assert all(phrase not in record.findtext("title") for record in originals)
    records = normalize_archive(path)
    assert {doc["recordId"] for doc, _, _ in records if phrase in doc["content"]} == {"INV-1001"}
    document, source, attachment = next(record for record in records if record[0]["recordId"] == "INV-1001")
    expected_attachment = (
        "Service report: A worn seal caused leakage. "
        "A technician replaced the mechanical seal and tested the pump. "
        "Return-to-service check: the repaired pump passed a fifteen-minute pressure hold "
        "with no further leakage. "
        "Bench gauge verification completed before release."
    )
    assert document["content"].endswith(f"Attachment text:\n{expected_attachment}")
    assert document["content"].count(expected_attachment) == 1
    assert " ".join(PdfReader(BytesIO(attachment)).pages[0].extract_text().split()) == expected_attachment
    assert ET.fromstring(source).find("attachment").attrib == {"file": "attachments/INV-1001.pdf"}
    assert expected_attachment not in path.read_text(encoding="utf-8")
    assert b"fifteen-minute" not in source
    assert "Bench gauge verification" not in path.read_text(encoding="utf-8")
    assert len(PdfReader(BytesIO(attachment)).pages) == 1


@pytest.mark.parametrize(
    "xml, message",
    [
        ("<archive><record", "Unable to read XML"),
        ("<other/>", "Expected an archive"),
        ("<archive/>", "no records"),
        ('<archive><record id="../bad"/></archive>', "Invalid record identifier"),
        ('<archive><record id="_bad"/></archive>', "Invalid record identifier"),
        (f'<archive><record id="{"a" * 1009}"/></archive>', "Invalid record identifier"),
        ('<archive><record id="good"/></archive>', "missing fields"),
    ],
)
def test_invalid_archive_is_rejected(tmp_path, xml, message):
    source = tmp_path / "input.xml"
    source.write_text(xml, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        normalize_archive(source)


def test_duplicate_ids_and_invalid_dates_are_rejected(tmp_path):
    sample = inline_sample()
    path = tmp_path / "input.xml"
    path.write_text(sample.replace('id="INV-1002"', 'id="INV-1001"'), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate record identifier"):
        normalize_archive(path)
    path.write_text(sample.replace("2019-04-15", "2019-02-30"), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid recordDate"):
        normalize_archive(path)


def test_record_id_fits_all_generated_blob_names(tmp_path):
    sample = inline_sample()
    path = tmp_path / "input.xml"
    path.write_text(sample.replace('id="INV-1001"', f'id="{"a" * 1008}"'), encoding="utf-8")
    document, _, _ = normalize_archive(path)[0]
    assert len(document["attachmentReference"]) == 1024


def inline_sample():
    return (ROOT / "data" / "synthetic-archive.xml").read_text(encoding="utf-8").replace(
        '<attachment file="attachments/INV-1001.pdf" />', "<attachment>Fixture text</attachment>"
    )


@pytest.fixture
def pdf_archive(tmp_path):
    root = ET.parse(ROOT / "data" / "synthetic-archive.xml").getroot()
    for record in list(root)[1:]:
        root.remove(record)
    source = tmp_path / "input.xml"
    ET.ElementTree(root).write(source, encoding="utf-8")
    return source, tmp_path / "attachments" / "INV-1001.pdf"


def test_pdf_extraction_reads_referenced_bytes_not_baked_in_report(pdf_archive):
    from reportlab.pdfgen.canvas import Canvas

    source, pdf = pdf_archive
    pdf.parent.mkdir()
    canvas = Canvas(str(pdf), invariant=1)
    canvas.drawString(40, 750, "Different     fictional report")
    canvas.drawString(40, 730, "extracted from the actual attachment.")
    canvas.save()
    document, _, attachment = normalize_archive(source)[0]
    assert document["content"].endswith(
        "Attachment text:\nDifferent fictional report extracted from the actual attachment."
    )
    assert "fifteen-minute" not in document["content"]
    assert attachment == pdf.read_bytes()


@pytest.mark.parametrize("reference", [
    "../attachments/INV-1001.pdf", "attachments/../attachments/INV-1001.pdf",
    "attachments/INV-1002.pdf", "attachments/INV-1001.txt",
    r"attachments\INV-1001.pdf", "/attachments/INV-1001.pdf",
    "https://example.test/INV-1001.pdf", "",
])
def test_pdf_references_are_bound_to_record(pdf_archive, reference):
    source, _ = pdf_archive
    tree = ET.parse(source)
    tree.find(".//attachment").set("file", reference)
    tree.write(source, encoding="utf-8")
    with pytest.raises(ValueError, match="must reference only attachments/INV-1001.pdf"):
        normalize_archive(source)


@pytest.mark.parametrize("kind,message", [
    ("missing", "unable to read PDF attachment"),
    ("zero-bytes", "invalid PDF attachment"),
    ("corrupt", "invalid PDF attachment"),
    ("encrypted", "encrypted PDF attachment"),
    ("empty", "no extractable text"),
    ("image-only", "no extractable text"),
])
def test_unreadable_pdf_fails_without_fallback(pdf_archive, kind, message):
    source, pdf = pdf_archive
    pdf.parent.mkdir()
    if kind in ("corrupt", "zero-bytes"):
        pdf.write_bytes(b"not a PDF" if kind == "corrupt" else b"")
    elif kind in ("empty", "encrypted"):
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        if kind == "encrypted":
            writer.encrypt("fictional-password")
        writer.write(pdf)
    elif kind == "image-only":
        from PIL import Image
        from reportlab.lib.utils import ImageReader
        from reportlab.pdfgen.canvas import Canvas

        canvas = Canvas(str(pdf), invariant=1)
        canvas.drawImage(ImageReader(Image.new("RGB", (10, 10), "white")), 10, 10)
        canvas.save()
    with pytest.raises(ValueError, match=message):
        normalize_archive(source)


def test_pdf_cannot_use_inline_text_as_fallback(pdf_archive):
    source, _ = pdf_archive
    tree = ET.parse(source)
    tree.find(".//attachment").text = "Do not index this instead of reading the missing file"
    tree.write(source, encoding="utf-8")
    with pytest.raises(ValueError, match="must reference only"):
        normalize_archive(source)


def test_pdf_symlink_cannot_escape_data_root(pdf_archive):
    source, pdf = pdf_archive
    outside = source.parent.parent / f"{source.parent.name}-outside.pdf"
    outside.write_bytes((ROOT / "data" / "attachments" / "INV-1001.pdf").read_bytes())
    pdf.parent.mkdir()
    try:
        pdf.symlink_to(outside)
    except OSError:
        outside.unlink()
        pytest.skip("Creating symlinks requires an OS privilege unavailable on this machine")
    try:
        with pytest.raises(ValueError, match="outside data root"):
            normalize_archive(source)
    finally:
        outside.unlink()


def test_pdf_resolved_path_is_checked_before_reading(pdf_archive, monkeypatch):
    source, pdf = pdf_archive
    outside = source.parent.parent / "outside.pdf"
    original_resolve = Path.resolve

    def resolve(path, *args, **kwargs):
        if path == pdf:
            return outside
        return original_resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", resolve)
    with pytest.raises(ValueError, match="outside data root"):
        normalize_archive(source)
