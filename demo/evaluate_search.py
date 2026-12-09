"""Evaluate labeled synthetic queries against the explicitly configured live Search service."""

# Input: sample searches, expected answers, and evaluation options.
# Output: a JSON report and a pass/fail summary.

import argparse
import datetime
import json
import sys
from pathlib import Path

import requests

from app.query import build_query, prepare_results
from support.azure_context import AzureContext, AzureContextError
from support.azure_http import SEARCH_API_VERSION, send

ROOT = Path(__file__).resolve().parents[1]


def check_case(case: dict, records: list) -> bool:
    """Check a labeled case's expected first record and/or exact result IDs.

    Input: one test case and its search results.
    Output: True if the results meet the expected answer; otherwise False.
    Passing a first-result check does not prove all lower-ranked results are
    relevant or that no relevant records were missed.
    """
    ids = [record["recordId"] for record in records]
    return (("expectedFirst" not in case or bool(ids) and ids[0] == case["expectedFirst"])
            and ("expectedIds" not in case or sorted(ids) == sorted(case["expectedIds"])))


def evaluate(context: AzureContext, *, baseline=False, suite="all") -> dict:
    """Compare labeled queries on live Search and record candidates and results.

    Input: Azure connection, test suite, and whether to use the baseline.
    Output: a results report; the command prints JSON unless --output is supplied.
    Baseline removes semantic reranking and the demo floor for comparison.
    These small synthetic cases measure the specified expectations, not
    production-scale relevance; live calls can consume service usage.
    """
    cases = json.loads((ROOT / "data" / "relevance-cases.json").read_text(encoding="utf-8"))
    search_url, _, _, _ = context.endpoints()
    token = context.token("https://search.azure.com/")
    results = []
    for case in cases:
        if suite != "all" and case["suite"] != suite:
            continue
        for mode in case.get("modes", ["keyword", "hybrid"]):
            query = build_query({**case["query"], "mode": mode})
            if baseline:
                for key in ("queryType", "semanticConfiguration", "captions"):
                    query.pop(key, None)
                if mode == "hybrid":
                    query["vectorQueries"][0]["k"] = 20
            response = send("POST", f"{search_url}/indexes/archive-records/docs/search",
                            params={"api-version": SEARCH_API_VERSION}, json=query,
                            token=token, expected=(200,)).json()
            presented = response if baseline else prepare_results(response, mode)
            records = presented["value"]
            result = {
                "case": case["id"], "suite": case["suite"], "mode": mode,
                "query": case["query"], "passed": check_case(case, records),
                "expected": {key: value for key, value in case.items() if key.startswith("expected")},
                "displayedIds": [record["recordId"] for record in records],
                "presentation": presented.get("_demo"),
                "candidates": [{"id": record["recordId"], "score": record.get("@search.score"),
                                "rerankerScore": record.get("@search.rerankerScore")}
                               for record in response["value"]],
            }
            results.append(result)
            print(f"{case['id']} / {mode}: {'PASS' if result['passed'] else 'FAIL'} "
                  f"{result['displayedIds']}", flush=True, file=sys.stderr)
    summary = {}
    for mode in ("keyword", "hybrid"):
        matching = [result for result in results if result["mode"] == mode]
        summary[mode] = {"passed": sum(result["passed"] for result in matching), "total": len(matching)}
    return {"timestampUtc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "baseline": baseline, "suite": suite, "summary": summary, "results": results}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", action="store_true")
    parser.add_argument("--suite", choices=("all", "development", "validation"), default="all")
    parser.add_argument("--output", type=Path, help="Write JSON only to this explicit path; default is stdout")
    args = parser.parse_args(argv)
    try:
        report = evaluate(AzureContext(), baseline=args.baseline, suite=args.suite)
        serialized = json.dumps(report, indent=2) + "\n"
        if args.output is None:
            print(serialized, end="")
        else:
            args.output.write_text(serialized, encoding="utf-8")
            print(f"Report: {args.output}", file=sys.stderr)
        print(f"Summary: {json.dumps(report['summary'])}", file=sys.stderr)
        acceptance = [result for result in report["results"]
                      if result["mode"] == "hybrid" or result["query"].get("text", "") == ""]
        return 0 if all(result["passed"] for result in acceptance) else 1
    except (AzureContextError, ValueError, RuntimeError, OSError, requests.RequestException) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
