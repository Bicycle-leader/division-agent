"""Build a historical index through the approved National Law Information API."""

import argparse
from collections import Counter
import json
from math import isfinite
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from time import sleep

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from decision_review import FEEDS, _official_excerpt, _public_link
from decision_topics import COLLECTION_TERMS
from landqa import compact
from law_registry import LawRegistry, LawRegistryError, _official_date, _valid_id, _value
from molit_public import _IDENTIFIERS, _excerpt as molit_excerpt


def _metadata(row, kind, today):
    feed = FEEDS[kind]
    serial = _value(row, feed.serial)
    if not _valid_id(serial):
        return None
    title = _value(row, feed.title)
    number = _value(row, feed.number)
    issued = _official_date(_value(row, *feed.issued))
    agency = _value(row, feed.agency) if kind in {"precedent", "molit"} else feed.agency
    if not title or not agency or (issued and issued > today):
        return None
    if kind == "molit" and not compact(agency).startswith(("국토교통부", "국토해양부", "건설교통부")):
        return None
    return {"id": f"online-{kind}-{serial}", "type": kind, "title": _IDENTIFIERS.sub("[가림]", title),
            "number": number or f"자료번호 {serial}", "agency": agency, "date": issued.isoformat() if issued else "",
            "summary": "", "summary_kind": "국가법령정보센터 공개 목록",
            "url": _public_link(kind, serial), "keywords": []}


def _listing(registry, kind, query, call, max_pages):
    feed = FEEDS[kind]
    rows = {}
    total, pages = None, 0
    problem = ""
    page_size = 100
    while total is None or pages * page_size < total:
        if max_pages is not None and pages >= max_pages:
            problem = "페이지 제한"
            break
        try:
            listing = call(registry.decision_listing, feed.target, search=2, display=page_size, page=pages + 1, query=query)
            reported = int(listing.findtext("totalCnt", "-1"))
            reported_page = int(listing.findtext("page", str(pages + 1)))
        except (LawRegistryError, ValueError):
            problem = "공식 목록 조회 실패"
            break
        if reported < 0 or (total is not None and reported != total) or reported_page != pages + 1:
            problem = "페이지 정보 불일치"
            break
        total = reported
        serials = {_value(item, feed.serial): item for item in listing if item.find(feed.serial) is not None}
        if len(serials) != min(page_size, max(0, total - pages * page_size)) or rows.keys() & serials.keys():
            problem = "목록 건수 불일치"
        rows.update(serials)
        pages += 1
        if problem:
            break
    return rows, {"reported": total, "pages": pages, "seen": len(rows), "complete": not problem, "problem": problem}


def _verify_detail(record, kind, serial, detail):
    feed = FEEDS[kind]
    detail_serial = _value(detail, feed.serial, ".//" + feed.serial)
    number = _value(detail, feed.number, ".//" + feed.number)
    if detail_serial and detail_serial != serial:
        return False
    if not record["number"].startswith("자료번호 "):
        if compact(number) != compact(record["number"]):
            return False
    elif detail_serial != serial:
        return False
    fields = feed.issued
    issued = _official_date(_value(detail, *fields, *(".//" + field for field in fields)))
    if issued and record["date"] and issued.isoformat() != record["date"]:
        return False
    if issued and not record["date"]:
        record["date"] = issued.isoformat()
    raw = _value(detail, *feed.excerpt, *(".//" + field for field in feed.excerpt))
    summary = molit_excerpt(raw) if kind == "molit" else _official_excerpt(_IDENTIFIERS.sub("[가림]", raw))
    if summary:
        record.update(summary=summary, summary_kind="공식 자료 발췌")
    return True


def collect(registry, kinds, subjects, *, delay, max_pages=None):
    records, coverage = {}, []

    def call(function, *args, **kwargs):
        sleep(delay)
        return function(*args, **kwargs)

    for kind in kinds:
        for subject in subjects:
            for query in COLLECTION_TERMS[subject]:
                rows, report = _listing(registry, kind, query, call, max_pages)
                coverage.append(dict(report, kind=kind, subject=subject, query=query))
                print(f"{kind} {query} · {report['seen']}건 · {report['problem'] or '완료'}", file=sys.stderr)
                for serial, row in rows.items():
                    key = (kind, serial)
                    record = records.get(key) or _metadata(row, kind, registry.today)
                    if not record:
                        continue
                    records[key] = record
                    record["keywords"] = list(dict.fromkeys([*record["keywords"], subject, query]))
    verified = Counter()
    failed_details = []
    for (kind, serial), record in records.items():
        try:
            detail = call(registry.decision_detail, FEEDS[kind].target, serial)
            valid = _verify_detail(record, kind, serial, detail)
        except LawRegistryError:
            valid = False
        if valid:
            verified[kind] += 1
        else:
            failed_details.append(record["id"])
    return list(records.values()), {
        "source": "국가법령정보 공동활용 API", "checked_on": registry.today.isoformat(), "queries": coverage,
        "detail_verified": dict(verified), "detail_failures": failed_details,
    }


def _write(path, value):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="공식 API에서 지적·토지이동 관련 자료를 검색하고 페이지별로 수집합니다.")
    parser.add_argument("--kind", action="append", choices=FEEDS)
    parser.add_argument("--subject", action="append", choices=COLLECTION_TERMS)
    parser.add_argument("--max-pages", type=int, help="시험 수집 시 각 검색어의 조회 페이지 수")
    parser.add_argument("--delay", type=float, default=0.3, help="요청 사이 대기 시간(초)")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "decisions_api_expanded.json")
    parser.add_argument("--report", type=Path, default=ROOT / "data" / "decisions_api_coverage.json")
    args = parser.parse_args()
    if not isfinite(args.delay) or args.delay < 0.2 or (args.max_pages is not None and args.max_pages < 1):
        parser.error("요청 간격은 0.2초 이상, 페이지 수는 1 이상이어야 합니다.")
    if args.output.resolve() == args.report.resolve():
        parser.error("색인과 보고서의 저장 경로는 서로 달라야 합니다.")
    registry = LawRegistry()
    if not registry.configured:
        parser.error("실행 환경에 승인된 LAW_GO_KR_OC를 설정해 주세요.")
    kinds = tuple(dict.fromkeys(args.kind or FEEDS))
    subjects = tuple(dict.fromkeys(args.subject or COLLECTION_TERMS))
    for kind in kinds:
        try:
            registry.decision_listing(FEEDS[kind].target, display=1)
        except LawRegistryError as error:
            parser.error(f"{kind} 조회 준비 실패 · {error}")
    fresh, report = collect(registry, kinds, subjects, delay=args.delay, max_pages=args.max_pages)
    prior = json.loads(args.output.read_text(encoding="utf-8")) if args.output.is_file() else []
    indexed = {record["id"]: record for record in prior}
    for record in fresh:
        previous = indexed.get(record["id"], {})
        record["keywords"] = list(dict.fromkeys([*previous.get("keywords", []), *record["keywords"]]))
        if not record["summary"] and previous.get("summary"):
            record.update(summary=previous["summary"], summary_kind=previous["summary_kind"])
        indexed[record["id"]] = record
    report["new_run_counts"] = dict(Counter(row["type"] for row in fresh))
    report["index_counts"] = dict(Counter(row["type"] for row in indexed.values()))
    if fresh:
        _write(args.output, sorted(indexed.values(), key=lambda record: (record["type"], record["date"], record["id"])))
    _write(args.report, report)
    incomplete = any(not query["complete"] for query in report["queries"]) or report["detail_failures"]
    return int(bool(incomplete))


if __name__ == "__main__":
    sys.exit(main())
