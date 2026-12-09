"""Convert the demo's synthetic XML export into typed, linked records."""

# Input: the fictional archive XML and its referenced PDF.
# Output: prepared records and files; this module does not upload them.

import datetime
from io import BytesIO
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from pypdf import PdfReader
from pypdf.errors import PyPdfError


IDENTIFIER = re.compile(r"^[A-Za-z0-9-][A-Za-z0-9_-]*$")
MAX_RECORD_ID_LENGTH = 1024 - len("attachments/") - len(".txt")
REQUIRED_FIELDS = ("invoiceNumber", "vendorName", "recordDate", "documentType", "title", "content", "attachment")


def read_attachment(element: ET.Element, record_id: str, data_root: Path) -> tuple[str, bytes, str]:
    """Extract referenced PDF text while retaining the exact linked file bytes."""
    reference = element.get("file")
    if reference is None:
        text = (element.text or "").strip()
        return text, text.encode("utf-8"), f"attachments/{record_id}.txt"
    expected = f"attachments/{record_id}.pdf"
    if reference != expected or (element.text or "").strip() or len(element):
        raise ValueError(f"{record_id}: PDF attachment must reference only {expected}")
    try:
        root = data_root.resolve(strict=True)
        path = (root / reference).resolve(strict=True)
        if not path.is_relative_to(root):
            raise ValueError(f"{record_id}: PDF attachment resolves outside data root")
        raw = path.read_bytes()
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"{record_id}: unable to read PDF attachment: {exc}") from exc
    try:
        reader = PdfReader(BytesIO(raw))
        if reader.is_encrypted:
            raise ValueError(f"{record_id}: encrypted PDF attachment is not supported")
        text = " ".join(" ".join(page.extract_text() or "" for page in reader.pages).split())
    except (PyPdfError, ValueError, NotImplementedError) as exc:
        raise ValueError(f"{record_id}: invalid PDF attachment: {exc}") from exc
    if not text:
        raise ValueError(f"{record_id}: PDF attachment has no extractable text (empty or image-only)")
    return text, raw, expected


def normalize_archive(path: Path) -> list[tuple[dict, bytes, bytes]]:
    """Prepare each fictional XML record for indexing and file retrieval.

    Input: the path to the archive XML.
    Output: each record's search fields, original XML, and attachment.
    Indexed content includes labeled attachment text; linked files stay separate.
    This loads the small file into memory; it is not a general archive-export
    parser or a production-scale migration process. Invalid input raises
    ValueError.
    """
    try:
        root = ET.parse(path).getroot()
    except (ET.ParseError, OSError) as exc:
        raise ValueError(f"Unable to read XML archive {path}: {exc}") from exc
    if root.tag != "archive":
        raise ValueError("Expected an archive root element")
    results = []
    seen = set()
    for element in root.findall("record"):
        # A unique, stable ID ties the search result to its generated files.
        record_id = element.get("id", "")
        if not IDENTIFIER.fullmatch(record_id) or len(record_id) > MAX_RECORD_ID_LENGTH:
            raise ValueError(f"Invalid record identifier: {record_id!r}")
        if record_id in seen:
            raise ValueError(f"Duplicate record identifier: {record_id}")
        seen.add(record_id)
        values = {key: (element.findtext(key) or "").strip() for key in REQUIRED_FIELDS}
        attachment_element = element.find("attachment")
        missing = [key for key, value in values.items() if not value
                   and not (key == "attachment" and attachment_element is not None
                            and attachment_element.get("file") is not None)]
        if missing:
            raise ValueError(f"{record_id}: missing fields: {', '.join(missing)}")
        try:
            record_date = datetime.date.fromisoformat(values["recordDate"])
        except ValueError as exc:
            raise ValueError(f"{record_id}: invalid recordDate") from exc
        if record_date.isoformat() != values["recordDate"]:
            raise ValueError(f"{record_id}: recordDate must use YYYY-MM-DD")
        # Preserve the source record before merging attachment text for search.
        original = ET.tostring(element, encoding="utf-8", xml_declaration=True)
        values.pop("attachment")
        attachment_text, attachment, attachment_reference = read_attachment(
            attachment_element, record_id, path.parent
        )
        values["content"] = f"{values['content']}\n\nAttachment text:\n{attachment_text}"
        values["recordDate"] = f"{record_date.isoformat()}T00:00:00Z"
        document = {
            "recordId": record_id,
            **values,
            "sourceReference": f"records/{record_id}.xml",
            "attachmentReference": attachment_reference,
        }
        results.append((document, original, attachment))
    if not results:
        raise ValueError("Archive contains no records")
    return results
