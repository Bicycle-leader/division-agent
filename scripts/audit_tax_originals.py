"""Check every catalogued NTS precedent and record verified original links."""

import argparse
from collections import Counter, defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from itertools import islice
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from decision_original import _catalog_by_id
from taxlaw_search import inspect_taxlaw_original, read_taxlaw_document
from taxlaw_text import _key, case_key


DATA = ROOT / "data"
SOURCE = DATA / "decisions_precedent_source_coverage.json"
LINKS = DATA / "decisions_tax_originals.json"
COVERAGE = DATA / "decisions_tax_originals_coverage.json"
SEOUL = timezone(timedelta(hours=9))
TRANSIENT = {"search_unavailable", "detail_unavailable"}
METADATA = {"공식 문서 정보", "판결요지"}
DOCUMENT_ID = re.compile(r"[0-9]{18}")


class RequestPace:
    def __init__(self, delay):
        self.delay = delay
        self.next_time = 0
        self.lock = Lock()

    def wait(self):
        with self.lock:
            started = max(monotonic(), self.next_time)
            self.next_time = started + self.delay
        sleep(max(0, started - monotonic()))


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, value):
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=path.name + ".", suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def display_identity(row):
    return {key: row[key] for key in ("number", "agency", "date")}


def original_details(document):
    if not isinstance(document, dict) or document.get("kind") != "text":
        return {"status": "no_verified_body"}
    url = urlsplit(document.get("official_url", ""))
    query = parse_qs(url.query)
    identifiers = query.get("ntstDcmId", [])
    if (url.scheme != "https" or url.netloc != "taxlaw.nts.go.kr"
            or url.path != "/pd/USEPDA002P.do" or url.fragment
            or set(query) != {"ntstDcmId"} or len(identifiers) != 1
            or not DOCUMENT_ID.fullmatch(identifiers[0])):
        return {"status": "invalid_official_link"}
    sections = [
        section for section in document.get("sections", ())
        if section.get("title") not in METADATA and section.get("text", "").strip()
        and _key(section["text"]) != _key(section.get("title", ""))
    ]
    if not sections:
        return {"status": "no_verified_body"}
    return {
        "status": "verified",
        "document_id": identifiers[0],
        "body_characters": sum(len(section["text"]) for section in sections),
        "sections": [section["title"] for section in sections],
        "has_original_media_notice": bool(document.get("message")),
    }


def inspect_case(identity, pace, document_id=None):
    for attempt in range(2):
        pace.wait()
        if document_id:
            document = read_taxlaw_document(document_id, **identity)
            status = "ok" if document else "detail_unavailable"
        else:
            document, status = inspect_taxlaw_original(**identity)
        if status not in TRANSIENT or attempt:
            break
        sleep(1)
    return original_details(document) if document else {"status": status}


def valid_previous(previous, identity):
    return (previous.get("status") == "verified"
            and isinstance(previous.get("document_id"), str)
            and DOCUMENT_ID.fullmatch(previous["document_id"])
            and previous.get("body_characters", 0) > 0
            and all(previous.get(key) == value for key, value in identity.items()))


def write_audits(links_path, coverage_path, source, unique_cases, results):
    checked_on = datetime.now(SEOUL).date().isoformat()
    ordered = dict(sorted(results.items(), key=lambda item: int(item[0].rsplit("-", 1)[1])))
    documents = {key: row["document_id"] for key, row in ordered.items() if row["status"] == "verified"}
    counts = dict(sorted(Counter(row["status"] for row in ordered.values()).items()))
    save_json(coverage_path, {
        "checked_on": checked_on,
        "source_checked_on": source.get("checked_on"),
        "source": "국세법령정보시스템",
        "source_count": len(ordered),
        "unique_cases": unique_cases,
        "complete": "pending" not in counts,
        "status_counts": counts,
        "records": ordered,
    })
    save_json(links_path, {"checked_on": checked_on, "documents": documents})
    print(f"Checked {len(ordered) - counts.get('pending', 0)}/{len(ordered)}: {counts}", flush=True)


def audit(source_path, links_path, coverage_path, *, workers, delay, refresh, document_ids=None):
    source = read_json(source_path)
    serials = {str(serial) for serial in source["sources"]["010145"]["serials"]}
    if not serials or any(not re.fullmatch(r"[0-9]{1,12}", serial) for serial in serials):
        raise ValueError("The official NTS source audit must provide catalogued precedent serials.")
    document_ids = document_ids or {}
    if set(document_ids) - {f"precedent-{serial}" for serial in serials}:
        raise ValueError("Document overrides must refer to precedents in the NTS source audit.")
    previous = read_json(coverage_path).get("records", {}) if coverage_path.is_file() and not refresh else {}
    catalog = _catalog_by_id()
    cases = defaultdict(list)
    results = {}
    for serial in sorted(serials, key=int):
        record_id = f"precedent-{serial}"
        row = catalog.get(record_id)
        if not row:
            results[record_id] = {"status": "catalog_record_missing"}
            continue
        identity = display_identity(row)
        cases[(case_key(identity["agency"] + identity["number"]), identity["date"])].append(record_id)
        existing = previous.get(record_id, {})
        reuse = record_id not in document_ids and valid_previous(existing, identity)
        results[record_id] = existing if reuse else {**identity, "status": "pending"}

    pace = RequestPace(delay)
    remaining = []
    for record_ids in cases.values():
        verified = {results[key]["document_id"]: results[key] for key in record_ids
                    if results[key]["status"] == "verified"}
        unresolved = []
        for key in record_ids:
            if key in document_ids:
                remaining.append(([key], document_ids[key]))
            elif results[key]["status"] != "verified":
                unresolved.append(key)
        has_override = any(key in document_ids for key in record_ids)
        if unresolved and len(verified) == 1 and not has_override:
            existing = next(iter(verified.values()))
            for key in unresolved:
                results[key] = {**existing, **display_identity(catalog[key])}
        elif unresolved:
            remaining.append((unresolved, None))

    write_audits(links_path, coverage_path, source, len(cases), results)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        todo = iter(remaining)
        jobs = {}

        def enqueue(case):
            record_ids, document_id = case
            job = pool.submit(inspect_case, display_identity(catalog[record_ids[0]]), pace, document_id)
            jobs[job] = record_ids

        for case in islice(todo, workers):
            enqueue(case)
        finished = 0
        try:
            while jobs:
                done, _ = wait(jobs, return_when=FIRST_COMPLETED)
                for job in done:
                    checked = job.result()
                    for key in jobs.pop(job):
                        results[key].update(checked)
                    finished += 1
                    if finished % 25 == 0:
                        write_audits(links_path, coverage_path, source, len(cases), results)
                    if next_case := next(todo, None):
                        enqueue(next_case)
        except KeyboardInterrupt:
            if finished:
                write_audits(links_path, coverage_path, source, len(cases), results)
            raise
    write_audits(links_path, coverage_path, source, len(cases), results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE, help="precedent source audit JSON")
    parser.add_argument("--links", type=Path, default=LINKS, help="verified NTS document IDs JSON")
    parser.add_argument("--coverage", type=Path, default=COVERAGE, help="per-record status JSON")
    parser.add_argument("--workers", type=int, choices=(1, 2, 3), default=3)
    parser.add_argument("--delay", type=float, default=0.4, help="minimum seconds between lookup starts")
    parser.add_argument("--refresh", action="store_true", help="recheck verified results from the previous run")
    parser.add_argument("--document", action="append", default=[], metavar="PRECEDENT=NTS_ID",
                        help="verify a specific official document ID for a known precedent")
    args = parser.parse_args()
    if not 0.25 <= args.delay <= 60:
        parser.error("--delay must be between 0.25 and 60")
    if len({path.resolve() for path in (args.source, args.links, args.coverage)}) != 3:
        parser.error("source and output paths must be distinct")
    document_ids = {}
    for override in args.document:
        match = re.fullmatch(r"(precedent-[0-9]{1,12})=([0-9]{18})", override)
        if not match or match[1] in document_ids:
            parser.error("--document requires one unique precedent serial and a matching 18-digit NTS ID")
        document_ids[match[1]] = match[2]
    audit(args.source, args.links, args.coverage, workers=args.workers, delay=args.delay,
          refresh=args.refresh, document_ids=document_ids)


if __name__ == "__main__":
    main()
