"""Classify the bundled precedent identifiers using the official public source filter."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from court_corpus import ORIGIN, PAGE_SIZE, SEOUL, PublicListError, _page, _read_html, _write_json
from decision_original import _catalog_by_id


SOURCES = {
    "010145": "국세법령정보시스템",
    "010104": "대법원",
    "010146": "근로복지공단산재판례",
    "380125": "지방세 법령정보시스템",
}
_FILTER = re.compile(r'<input\b[^>]*\bid="frm_orgCls"\s+name="orgCls"\s+value="([0-9]*)"', re.I)


class PublicAudit:
    def __init__(self, gap=0.3):
        self.gap = gap
        self.next_request = 0
        self.lock = Lock()

    def page(self, source, query, page):
        url = ORIGIN + "/precSc.do?" + urlencode({"orgCls": source, "query": query, "pg": page, "outmax": PAGE_SIZE})
        for attempt in range(2):
            with self.lock:
                sleep(max(0, self.next_request - monotonic()))
                self.next_request = monotonic() + self.gap
            try:
                html = _read_html(url)
                echoed = _FILTER.findall(html)
                if echoed != [source]:
                    raise PublicListError("출처 선택 값이 공개 목록 응답과 다릅니다.")
                return _page(html, "prec", query, page)
            except HTTPError as error:
                if error.code not in {500, 502, 503, 504} or attempt:
                    raise
            except OSError:
                if attempt:
                    raise
            sleep(1)

    def query(self, source, query):
        serials = set()
        total, pages, error = None, 0, ""
        try:
            while total is None or pages * PAGE_SIZE < total:
                reported, rows = self.page(source, query, pages + 1)
                if (total is not None and total != reported) or serials.intersection(rows):
                    raise PublicListError("검색 도중 건수 또는 쪽이 달라졌습니다.")
                total = reported
                serials.update(rows)
                pages += 1
        except (OSError, ValueError) as exc:
            error = str(exc)
        return serials, dict(query=query, reported=total, pages=pages, seen=len(serials), error=error)


def collect_sources(*, output, source_codes, pace=0.3):
    provenance = json.loads((ROOT / "data" / "decisions_court_coverage.json").read_text(encoding="utf-8"))
    terms = list(dict.fromkeys(search["query"] for search in provenance["searches"] if search["type"] == "precedent"))
    catalog = {key.removeprefix("precedent-"): value for key, value in _catalog_by_id().items() if value["type"] == "precedent"}
    expanded = {value["id"].removeprefix("precedent-") for value in json.loads(
        (ROOT / "data" / "decisions_court_expanded.json").read_text(encoding="utf-8")) if value["type"] == "precedent"}
    terms.extend(f'"{catalog[serial]["number"]}"' for serial in sorted(catalog.keys() - expanded))
    collector = PublicAudit(pace)
    prior = json.loads(output.read_text(encoding="utf-8")) if output.is_file() else {}
    sources = prior.get("sources", {})

    def save():
        assignments = {}
        for code, result in sources.items():
            for serial in result["serials"]:
                assignments.setdefault(serial, []).append(code)
        unknown = sorted(catalog.keys() - assignments.keys(), key=int)
        conflicts = {serial: codes for serial, codes in assignments.items() if len(codes) > 1}
        report = {"checked_on": datetime.now(SEOUL).date().isoformat(), "catalog_count": len(catalog),
                  "sources": sources, "unclassified": unknown, "conflicts": conflicts}
        _write_json(output, report)

    with ThreadPoolExecutor(max_workers=3) as pool:
        for source in source_codes:
            def query(term):
                return collector.query(source, term)

            serials, coverage = set(), []
            for found, info in pool.map(query, terms):
                serials.update(found & catalog.keys())
                coverage.append(info)
                if info["error"]:
                    print(f"{source} {info['query']} · {info['error']}", flush=True)
            sources[source] = {"name": SOURCES[source], "serials": sorted(serials, key=int), "searches": coverage}
            save()
            print(f"{source} {len(serials)}건 · {sum(item['pages'] for item in coverage)}쪽 · 오류 {sum(bool(item['error']) for item in coverage)}건", flush=True)
    return sources


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "decisions_precedent_source_coverage.json")
    parser.add_argument("--source", action="append", choices=SOURCES)
    args = parser.parse_args()
    collect_sources(output=args.output, source_codes=args.source or SOURCES)
