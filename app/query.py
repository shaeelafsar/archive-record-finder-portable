"""Build safe Azure AI Search queries for the presenter interface."""

# Input: search form values, search results, or a file path.
# Output: a search request, display results, or a file-path check.

import datetime
import math
import re

# Calibrated on the labeled development cases; not a confidence threshold.
SEMANTIC_RELEVANCE_FLOOR = 2.0
MAX_RESULTS = 20


def quote_filter(value: str) -> str:
    """Turn input text into an escaped OData literal for exact filters."""
    return "'" + value.replace("'", "''") + "'"


def build_query(request: dict) -> dict:
    """Turn form values into a Search request with shared exact/date filters.

    Input: search text, mode, and optional filters from the form.
    Output: a search request; this function does not send it.
    Keyword mode also supports filters without text. Hybrid combines keyword
    and vector candidates, then asks Search to rerank them semantically.
    """
    mode = request.get("mode", "keyword")
    if mode not in ("keyword", "hybrid"):
        raise ValueError("Search mode must be keyword or hybrid")
    text = str(request.get("text", "")).strip()
    if len(text) > 500:
        raise ValueError("Search text must be 500 characters or fewer")
    filters = []
    for field in ("invoiceNumber", "vendorName", "documentType"):
        value = str(request.get(field, "")).strip()
        if len(value) > 200:
            raise ValueError(f"{field} must be 200 characters or fewer")
        if value:
            filters.append(f"{field} eq {quote_filter(value)}")
    dates = {}
    for param in ("fromDate", "toDate"):
        value = str(request.get(param, "")).strip()
        if value:
            try:
                date = datetime.date.fromisoformat(value)
            except ValueError as exc:
                raise ValueError(f"{param} must be a valid YYYY-MM-DD date") from exc
            if date.isoformat() != value:
                raise ValueError(f"{param} must use YYYY-MM-DD")
            dates[param] = date
            if param == "fromDate":
                filters.append(f"recordDate ge {value}T00:00:00Z")
            elif date == datetime.date.max:
                filters.append("recordDate le 9999-12-31T23:59:59.9999999Z")
            else:
                # The start of the next day is exclusive, so the selected
                # through-date includes all times on that date.
                next_day = (date + datetime.timedelta(days=1)).isoformat()
                filters.append(f"recordDate lt {next_day}T00:00:00Z")
    if len(dates) == 2 and dates["fromDate"] > dates["toDate"]:
        raise ValueError("Start date must not be after end date")
    if mode == "hybrid" and not text:
        raise ValueError("Hybrid search requires search text")
    # Request a larger candidate set for hybrid ranking before the app applies
    # its demo floor and display limit.
    result = {
        "search": text or "*",
        "searchFields": "title,content,vendorName,invoiceNumber",
        "select": "recordId,invoiceNumber,vendorName,recordDate,documentType,title,content,sourceReference,attachmentReference",
        "top": 50 if mode == "hybrid" else MAX_RESULTS,
        "count": True,
    }
    if filters:
        result["filter"] = " and ".join(filters)
    if mode == "hybrid":
        result["vectorQueries"] = [{"kind": "text", "text": text, "fields": "contentVector", "k": 50}]
        # Apply the explicit filters during vector retrieval; a date mentioned
        # in free text is not automatically converted to a date filter.
        result["vectorFilterMode"] = "preFilter"
        result["queryType"] = "semantic"
        result["semanticConfiguration"] = "archive-records-semantic"
        result["captions"] = "extractive|highlight-false"
    return result


def prepare_results(payload: dict, mode: str) -> dict:
    """Apply the demo-only floor to hybrid results while preserving Search's order.

    Input: search results and the selected search mode.
    Output: results ready to display, with demo ranking details.
    Reject partial or invalid semantic scores instead of silently presenting a
    different ranking. Counts cover returned candidates, not the whole index.
    The floor can hide relevant records and is not a confidence percentage.
    """
    records = payload["value"]
    if not isinstance(records, list):
        raise ValueError("Search returned an invalid result list")
    if mode != "hybrid":
        return {**payload, "_demo": {"retrieval": "keyword"}}
    if payload.get("@search.semanticPartialResponseReason"):
        raise ValueError("Semantic reranking returned a partial response")
    for record in records:
        score = record.get("@search.rerankerScore")
        if (isinstance(score, bool) or not isinstance(score, (int, float))
                or not math.isfinite(score) or not 0 <= score <= 4):
            raise ValueError("Semantic reranking did not return valid scores")
    eligible = [record for record in records
                if record["@search.rerankerScore"] >= SEMANTIC_RELEVANCE_FLOOR]
    return {
        **payload, "value": eligible[:MAX_RESULTS],
        "_demo": {
            "retrieval": "hybrid-semantic", "relevanceFloor": SEMANTIC_RELEVANCE_FLOOR,
            "candidateCount": len(records), "eligibleCount": len(eligible),
            "omittedLowRelevance": len(records) - len(eligible),
        },
    }


def allowed_blob_path(path: str) -> bool:
    """Return whether an input path is an allowed synthetic record or attachment."""
    return bool(re.fullmatch(r"(?:records/[A-Za-z0-9_-]+\.xml|attachments/[A-Za-z0-9_-]+\.(?:txt|pdf))", path))
