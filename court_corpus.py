"""Collect official public court-list metadata for cadastral research."""

import argparse
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import sleep
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from decision_topics import COLLECTION_TERMS


ORIGIN = "https://www.law.go.kr"
ROOT = Path(__file__).resolve().parent
OUTPUT = ROOT / "data" / "decisions_court_expanded.json"
SOURCES = {"precedent": ("prec", "precSeq"), "constitutional": ("detc", "detcSeq")}
PAGE_SIZE = 100
MAX_BYTES = 2_000_000
SEOUL = timezone(timedelta(hours=9))
_TOTAL = re.compile(r'<p\s+class="total">\s*총\s*<span>\s*([0-9,]+)\s*</span>', re.I)
_VIEW = re.compile(r"\s*(prec|detc)View\(\s*'([0-9]{1,12})'\s*,\s*'Y'\s*\)")
_META = re.compile(r"(.+?)\s*\[([^\[\]]+)\]\s*$")
_DATE = re.compile(r"\b((?:18|19|20)\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})\.")
_DOCKET = re.compile(r"(?<!\d)\d{2,4}\s*[가-힣]{1,6}\s*\d{1,9}(?!\d)")


class PublicListError(ValueError):
    """The public listing could not be indexed with complete page coverage."""


class _PublicSearch(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.source = source
        self.fields = {}
        self.entries = {}
        self.key = ""
        self.fragments = []

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "input" and fields.get("id") in {"frm_pg", "frm_query", "frm_outmax"}:
            self.fields.setdefault(fields["id"], fields.get("value"))
        elif tag == "a" and (match := _VIEW.match(fields.get("onclick") or "")) and match[1] == self.source:
            self.key = match[2]
            self.fragments.clear()

    def handle_data(self, value):
        if self.key:
            self.fragments.append(value)

    def handle_endtag(self, tag):
        if tag == "a" and self.key:
            text = " ".join("".join(self.fragments).split())
            # The search site uses the same serial for both the metadata row and its snippet.
            self.entries.setdefault(self.key, text)
            self.key = ""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _read_html(url):
    request = Request(url, headers={"Accept": "text/html", "User-Agent": "LandQA/1.0"})
    with build_opener(_NoRedirect()).open(request, timeout=8) as response:
        if response.headers.get_content_type() not in {"text/html", "application/xhtml+xml"}:
            raise PublicListError("공개 검색 응답 형식이 변경되었습니다.")
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise PublicListError("공개 검색 응답이 허용 크기를 초과했습니다.")
        return body.decode(response.headers.get_content_charset() or "utf-8")


def _request_page(source, query, page):
    url = f"{ORIGIN}/{source}Sc.do?" + urlencode({"query": query, "pg": page, "outmax": PAGE_SIZE})
    for attempt in range(2):
        try:
            return _read_html(url)
        except HTTPError as error:
            if error.code not in {500, 502, 503, 504} or attempt:
                raise
        except OSError:
            if attempt:
                raise
        sleep(1)


def _page(html, source, query, page):
    parser = _PublicSearch(source)
    parser.feed(html)
    parser.close()
    counts = {int(match.replace(",", "")) for match in _TOTAL.findall(html)}
    if (len(counts) != 1 or parser.fields.get("frm_pg") != str(page)
            or parser.fields.get("frm_outmax") != str(PAGE_SIZE)
            or parser.fields.get("frm_query") != query):
        raise PublicListError("공개 검색 목록에서 요청한 검색어·쪽을 확인하지 못했습니다.")
    total = counts.pop()
    expected = min(PAGE_SIZE, max(0, total - PAGE_SIZE * (page - 1)))
    if len(parser.entries) != expected:
        raise PublicListError(f"공개 검색 목록의 자료 수가 다릅니다. 표시 {expected}건, 확인 {len(parser.entries)}건")
    return total, parser.entries


def _record(kind, serial, entry, checked_on):
    parsed = _META.fullmatch(entry)
    if not parsed:
        return None
    title, meta = parsed.groups()
    issued = _DATE.search(meta)
    docket = _DOCKET.search(meta)
    if not docket:
        return None
    day = None
    if issued:
        try:
            day = date(*map(int, issued.groups()))
        except ValueError:
            return None
    agency = meta[:issued.start() if issued else docket.start()].strip()
    if kind == "constitutional":
        agency = "헌법재판소"
    if not title or not agency or (day and day > checked_on):
        return None
    source, param = SOURCES[kind]
    return {
        "id": f"{kind}-{serial}", "type": kind, "title": title, "agency": agency,
        "date": day.isoformat() if day else "", "number": re.sub(r"\s+", "", docket[0]),
        "url": f"{ORIGIN}/LSW/{source}InfoP.do?" + urlencode({param: serial}),
        "summary_kind": "국가법령정보센터 공개 목록", "keywords": [],
    }


def _entries(source, query, fetch, delay):
    total, first = _page(fetch(source, query, 1), source, query, 1)
    yield total, first
    for page in range(2, (total + PAGE_SIZE - 1) // PAGE_SIZE + 1):
        sleep(delay)
        repeated_total, entries = _page(fetch(source, query, page), source, query, page)
        if repeated_total != total:
            raise PublicListError("수집 중 공개 검색 건수가 변경되었습니다.")
        yield total, entries


def _sorted_records(records):
    return sorted(records, key=lambda row: (row["type"], row["date"], row["id"]), reverse=True)


def collect_court(*, topics=COLLECTION_TERMS, kinds=tuple(SOURCES), fetch=_request_page, delay=0.25, checked_on=None):
    """Return a deduplicated metadata snapshot and page coverage for each exact search."""
    checked_on = checked_on or datetime.now(SEOUL).date()
    records = {}
    searches = []
    for kind in kinds:
        source, _ = SOURCES[kind]
        for topic, terms in topics.items():
            for term in terms:
                query = f'"{term}"'
                coverage = {"type": kind, "topic": topic, "query": query, "pages": 0, "indexed": 0, "unparsed": 0}
                searches.append(coverage)
                seen = set()
                try:
                    for count, entries in _entries(source, query, fetch, delay):
                        coverage["reported"] = count
                        if seen.intersection(entries):
                            raise PublicListError("검색 목록의 쪽 사이에 중복된 자료가 발견되었습니다.")
                        seen.update(entries)
                        coverage["pages"] += 1
                        for serial, entry in entries.items():
                            record = _record(kind, serial, entry, checked_on)
                            if not record:
                                coverage["unparsed"] += 1
                                continue
                            coverage["indexed"] += 1
                            stored = records.setdefault(record["id"], record)
                            for keyword in (topic, term):
                                if keyword not in stored["keywords"]:
                                    stored["keywords"].append(keyword)
                except (OSError, UnicodeError, PublicListError) as error:
                    coverage["error"] = str(error)
                    if isinstance(error, HTTPError) and error.code in {403, 429}:
                        raise PublicListError(f"공개 사이트가 요청을 제한했습니다. HTTP {error.code}") from error
                sleep(delay)
    ordered = _sorted_records(records.values())
    return ordered, {"checked_on": checked_on.isoformat(), "records": len(ordered), "searches": searches}


def _topic_tags(topics):
    return {tag for topic in topics for tag in (topic, *COLLECTION_TERMS[topic])}


def _merge_scoped(existing, refreshed, *, topics, kinds):
    retained = {}
    selected_topics = set(topics or ())
    selected_tags = _topic_tags(selected_topics)
    for row in existing:
        if row["type"] not in kinds:
            retained[row["id"]] = row
        elif topics is not None:
            other_topics = (COLLECTION_TERMS.keys() & row["keywords"]) - selected_topics
            remove_tags = selected_tags - _topic_tags(other_topics)
            keywords = [tag for tag in row["keywords"] if tag not in remove_tags]
            if keywords:
                retained[row["id"]] = {**row, "keywords": keywords}
    for row in refreshed:
        previous = retained.get(row["id"], {})
        keywords = list(dict.fromkeys([*previous.get("keywords", ()), *row["keywords"]]))
        retained[row["id"]] = {**previous, **row, "keywords": keywords}
    return _sorted_records(retained.values())


def _write_json(path, value):
    stream = NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                prefix=path.name + ".", suffix=".tmp", delete=False)
    temporary = Path(stream.name)
    try:
        with stream:
            json.dump(value, stream, ensure_ascii=False, separators=(",", ":"))
            stream.write("\n")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description="국가법령정보센터의 지적 관련 판례·헌재 공개 목록 수집")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--topic", action="append", choices=tuple(COLLECTION_TERMS))
    parser.add_argument("--type", action="append", choices=tuple(SOURCES), dest="kinds")
    args = parser.parse_args()
    if args.report and args.report.resolve() == args.output.resolve():
        parser.error("수집 보고서와 색인은 서로 다른 파일로 지정해 주세요.")
    selected = {key: COLLECTION_TERMS[key] for key in (args.topic or COLLECTION_TERMS)}
    kinds = tuple(dict.fromkeys(args.kinds or SOURCES))
    records, report = collect_court(topics=selected, kinds=kinds)
    if args.report:
        _write_json(args.report, report)
    errors = sum(bool(search.get("error")) for search in report["searches"])
    if errors:
        parser.exit(1, f"{errors}개 검색을 완료하지 못했습니다. 기존 색인은 유지했습니다.\n")
    if (args.topic or args.kinds) and args.output.exists():
        existing = json.loads(args.output.read_text(encoding="utf-8"))
        records = _merge_scoped(existing, records, topics=args.topic, kinds=kinds)
    _write_json(args.output, records)
    print(f"공개 목록 {len(records)}건 · 검색 {len(report['searches'])}개")


if __name__ == "__main__":
    main()
