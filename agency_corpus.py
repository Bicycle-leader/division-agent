"""Refresh an index of public Land Ministry replies and ACRC decisions."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from html import unescape
from io import BytesIO
import json
from pathlib import Path
import re
from time import sleep
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from acrc_original import _ACRCDecision
from decision_topics import COLLECTION_TERMS
from law_original_text import read_law_original
from molit_public import _IDENTIFIERS, _LIST_LINK, _Page


LAW = "https://www.law.go.kr"
ACRC = "https://www.acrc.go.kr"
DESTINATION = Path(__file__).parent / "data" / "decisions_agency_expanded.json"
COVERAGE = DESTINATION.with_name("decisions_agency_coverage.json")
BOARDS = ("1010", "1011")
_BUNDLE = Path(__file__).parent / "data" / "decisions_agency.json"
_MOLIT_ISSUED = re.compile(r"\[(국토교통부|국토해양부|건설교통부)[^\[\]]{0,65}?,\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*\]")
_MOLIT_LAST = re.compile(r'<button\b[^>]*class="btnLast"[^>]*>\s*(\d+)\s*</button>', re.I)
_ACRC_COUNT = re.compile(r'class="total"[^>]*>\s*전체\s*<b>([\d,]+)</b>건.*?class="current"[^>]*>\s*페이지\s*<strong>(\d+)</strong>\s*/\s*<b>(\d+)</b>', re.S)
_ACRC_ROW = re.compile(r'<tr\b[^>]*>(.*?)</tr\s*>', re.S | re.I)
_ACRC_LINK = re.compile(r'<a\b[^>]*href="([^\"]+)"[^>]*onclick="goView\(\'(\d+)\'\)[^\"]*"[^>]*>(.*?)</a\s*>', re.S | re.I)
_ACRC_POSTED = re.compile(r'<td\b[^>]*aria-label="등록일"[^>]*>(.*?)</td\s*>', re.S | re.I)
_DOWNLOAD = re.compile(r'<a\b[^>]*href="([^\"]+)"[^>]*aria-label="([^\"]+\.pdf\s+다운로드)"', re.I)
_DAY = re.compile(r'(?<!\d)(\d{2}|\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})(?!\d)')
_PDF_DAY = re.compile(r'의\s*결\s*일\s*[자시]?\s*[:：]?\s*(\d{2,4}\.\s*\d{1,2}\.\s*\d{1,2})')
_PDF_NUMBER = re.compile(r'제\s*\d{4}\s*-\s*\d\s*소위\s*\d+\s*-\s*[가-힣]+\s*\d+\s*호|2[A-Z]{2}-\d{4}-\d{6,8}')


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _fetch(url):
    request = Request(url, headers={"User-Agent": "LandQA/1.0", "Accept": "text/html, application/pdf"})
    for attempt in range(2):
        try:
            with build_opener(_NoRedirects()).open(request, timeout=10) as response:
                content_type = response.headers.get("Content-Type", "")
                body = response.read(4_000_001)
                if len(body) > 4_000_000:
                    raise ValueError("원문 크기 한도 초과")
                return body, content_type
        except OSError:
            if attempt:
                raise
            sleep(0.5)


def _html(url):
    body, content_type = _fetch(url)
    if "html" not in content_type.lower():
        raise ValueError("기관 사이트의 HTML 응답이 아닙니다.")
    charset = re.search(r"charset\s*=\s*([\w-]+)", content_type, re.I)
    return body.decode(charset[1] if charset else "utf-8-sig")


def _date(text):
    match = _DAY.search(text)
    if match:
        year, month, mday = map(int, match.groups())
        if year < 100:
            year += 2000 if year < 50 else 1900
        try:
            return date(year, month, mday)
        except ValueError:
            pass
    return None


def _brief(text):
    value = _IDENTIFIERS.sub("[가림]", " ".join(text.split()))
    cut = " ".join(value.split()[:18])[:150].rstrip()
    return cut + (" …" if cut and cut != value else "")


def _molit_listing(term):
    params = {"menuId": "11", "subMenuId": "729", "tabMenuId": "741", "query": term,
              "ofiCls1": "부", "ofiCls2": "350102", "selSort1": "2", "selSort2": "DESC", "outmax": 60}
    found = {}
    last = 1
    page = 1
    visited = set()
    while page <= last:
        html = _html(LAW + "/cgmExpcSc.do?" + urlencode({**params, "pg": page}))
        fields = _Page(html).fields
        page_matches = _LIST_LINK.findall(html)
        fingerprint = tuple(serial for serial, _ in page_matches)
        if fields.get("pg") != str(page) or (fingerprint and fingerprint in visited):
            raise ValueError("국토교통부 검색 쪽 확인 실패")
        if not page_matches and "검색결과가 없습니다" not in html and "검색 결과가 없습니다" not in html:
            raise ValueError("국토교통부 검색 결과 구조를 확인하지 못했습니다.")
        if page == 1:
            end = _MOLIT_LAST.search(html)
            last = int(end[1]) if end else 1
        visited.add(fingerprint)
        for serial, fragment in page_matches:
            issuer = _MOLIT_ISSUED.search(_Page(fragment).text())
            if issuer:
                try:
                    found[serial] = (issuer[1], date(*map(int, issuer.groups()[1:])))
                except ValueError:
                    pass
        page += 1
    return found, last


def _acrc_listing(board, term):
    # The legacy board's content search does not index the separate decision text fields.
    field = "T" if board == "1011" else "C"
    params = {"mid": "a10504010000", "bid": board, "keyField": field, "keyWord": term}
    found = {}
    last = 1
    page = 1
    expected = None
    while page <= last:
        html = _html(ACRC + "/board.es?" + urlencode({**params, "nPage": page}))
        count = _ACRC_COUNT.search(html)
        if not count or int(count[2]) != page:
            raise ValueError("권익위 게시판 검색 쪽 확인 실패")
        if page == 1:
            expected = int(count[1].replace(",", ""))
            last = max(1, int(count[3]))
        for row in _ACRC_ROW.findall(html):
            link = _ACRC_LINK.search(row)
            posted = _ACRC_POSTED.search(row)
            if link and posted:
                fields = parse_qs(urlsplit(unescape(link[1])).query)
                day = _date(_Page(posted[1]).text())
                if fields.get("list_no") == [link[2]] and fields.get("bid") == [board] and day:
                    found[link[2]] = (_Page(link[3]).text(), day)
        page += 1
    if len(found) != expected:
        raise ValueError(f"권익위 검색 {expected}건 중 {len(found)}건의 게시번호를 확인했습니다.")
    return found, last


def _molit_record(serial, metadata, terms):
    agency, issued = metadata
    url = LAW + "/LSW/cgmExpcInfoP.do?" + urlencode({"cgmExpcDatSeq": serial, "ofiClsCd": "350102"})
    body = _html(url)
    fields = _Page(body).fields
    if fields.get("cgmExpcDatSeq") != serial or fields.get("cgmExpcYd") != issued.strftime("%Y%m%d"):
        raise ValueError("국토교통부 회신 공식 식별자 또는 날짜가 목록과 다릅니다.")
    sections = read_law_original("molit", url, lambda _: (body.encode(), "text/html"))
    if not sections or sections[0]["title"] != "공식 문서 정보":
        raise ValueError("국토교통부 회신 원문을 찾지 못했습니다.")
    title = sections[0]["text"].splitlines()[0].strip()
    reply = next((section["text"] for section in sections if section["title"] == "회답"), "")
    source_number = fields.get("cgmExpcNo", "").strip()
    number = source_number if re.fullmatch(r"[가-힣A-Za-z0-9 .·()-]{1,60}", source_number) else f"자료번호 {serial}"
    record = _record(f"public-molit-{serial}", "molit", title, agency, issued, number, terms,
                     url, _brief(reply), "공식 회답 발췌")
    normalized = " ".join(reply.split())
    if normalized:
        record["_verified_reply_hash"] = sha256(normalized.encode()).hexdigest()
    return record


def _pdf_first_page(raw):
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        return ""
    try:
        reader = PdfReader(BytesIO(raw))
        return reader.pages[0].extract_text() or ""
    except (PdfReadError, OSError, ValueError, IndexError, RecursionError):
        return ""


def _acrc_record(board, serial, metadata, terms):
    title, posted = metadata
    fields = {"mid": "a10504010000", "bid": board, "act": "view", "list_no": serial}
    url = ACRC + "/board.es?" + urlencode(fields)
    parser = _ACRCDecision()
    html = _html(url)
    parser.feed(html)
    parser.close()
    if not parser.done:
        raise ValueError("권익위 의결문 게시 본문을 찾지 못했습니다.")
    number = next((item.removeprefix("의결번호 ") for item in parser.post_info if item.startswith("의결번호 ")), "")
    issued = next((_date(item) for item in parser.post_info if item.startswith("의결일자 ")), None)
    ruling = next((item["text"] for item in parser.sections if item["title"] in {"주문", "결정요지", "의결결과"}), "")
    if not parser.sections:
        for link, _ in _DOWNLOAD.findall(html):
            parsed = urlsplit(unescape(link))
            query = parse_qs(parsed.query)
            if (parsed.path != "/boardDownload.es" or query.get("list_no") != [serial]
                    or query.get("bid") != [board] or not re.fullmatch(r"\d+", query.get("seq", [""])[0])):
                continue
            download = ACRC + parsed.path + "?" + parsed.query
            pdf, _ = _fetch(download)
            if pdf.startswith(b"%PDF-"):
                url = download
                cover = _pdf_first_page(pdf)
                when = _PDF_DAY.search(cover)
                docket = _PDF_NUMBER.search(cover)
                issued = issued or (_date(when[1]) if when else None)
                number = number or (re.sub(r"\s+", "", docket[0]) if docket else "")
                break
        if urlsplit(url).path != "/boardDownload.es":
            raise ValueError("인앱에서 읽을 수 있는 권익위 HTML 또는 PDF 원문이 없습니다.")
    record = _record(f"acrc-{serial}", "acrc", title, "국민권익위원회", issued or posted,
                     number or f"게시번호 {serial}", terms, url, _brief(ruling), "공식 의결 발췌")
    if not issued:
        record["date_basis"] = "게시일"
    return record


def _record(identifier, kind, title, agency, issued, number, terms, url, summary, summary_kind):
    return {"id": identifier, "type": kind, "title": _IDENTIFIERS.sub("[가림]", title), "agency": agency,
            "date": issued.isoformat(), "number": number, "summary": summary or "공식 원문에서 세부 내용을 확인할 수 있습니다.",
            "summary_kind": summary_kind if summary else "공식 원문", "keywords": sorted(terms), "url": url}


def collect(subjects, kinds, boards=BOARDS):
    work = {}
    for subject in subjects:
        # The first form handles the official wording. The compact form handles older entries.
        for term in COLLECTION_TERMS[subject]:
            for query in {term, term.replace(" ", "")}:
                work.setdefault(query, set()).add(subject)
    sources = (["molit"] if "molit" in kinds else []) + (list(boards) if "acrc" in kinds else [])
    cached = json.loads(_BUNDLE.read_text(encoding="utf-8"))
    existing = {(row["type"], row["id"].rsplit("-", 1)[-1]) for row in cached}
    candidates = {}
    pages = {key: 0 for key in sources}
    coverage = {key: {} for key in sources}
    errors = []
    records = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        list_jobs = {}
        for source in sources:
            for term in sorted(work):
                task = (pool.submit(_molit_listing, term) if source == "molit"
                        else pool.submit(_acrc_listing, source, term))
                list_jobs[task] = (source, term)
        for task in as_completed(list_jobs):
            source, term = list_jobs[task]
            try:
                matches, inspected = task.result()
            except (OSError, ValueError, LookupError, RecursionError) as error:
                errors.append(f"{source} 목록 [{term}]: {error}")
                continue
            pages[source] += inspected
            coverage[source][term] = {"pages": inspected, "listed_candidates": len(matches)}
            kind = "molit" if source == "molit" else "acrc"
            for serial, metadata in matches.items():
                if (kind, serial) not in existing:
                    entry = candidates.setdefault((source, serial), (metadata, set()))
                    entry[1].update(work[term] | {term})
        print(json.dumps({"목록 페이지": pages, "중복 제거 후보": len(candidates), "목록 오류": len(errors)}, ensure_ascii=False), flush=True)
        detail_jobs = {}
        for (source, serial), (metadata, terms) in candidates.items():
            task = (pool.submit(_molit_record, serial, metadata, terms) if source == "molit"
                    else pool.submit(_acrc_record, source, serial, metadata, terms))
            detail_jobs[task] = (source, serial)
        today = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
        for task in as_completed(detail_jobs):
            source, serial = detail_jobs[task]
            try:
                record = task.result()
            except (OSError, ValueError, LookupError, RecursionError) as error:
                errors.append(f"{source} 원문 [{serial}]: {error}")
                continue
            if record["date"] <= today:
                records.append(record)
    return records, pages, coverage, errors


def _write_json(path, value):
    stage = path.with_suffix(".json.tmp")
    stage.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stage.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subject", choices=COLLECTION_TERMS, action="append")
    parser.add_argument("--kind", choices=("molit", "acrc"), action="append")
    parser.add_argument("--board", choices=BOARDS, action="append", help="권익위 게시판 번호")
    parser.add_argument("--output", type=Path, default=DESTINATION)
    parser.add_argument("--report", type=Path, default=COVERAGE)
    options = parser.parse_args()
    subjects = sorted(options.subject or COLLECTION_TERMS)
    kinds = sorted(options.kind or ("molit", "acrc"))
    boards = tuple(dict.fromkeys(options.board or BOARDS))
    records, pages, coverage, errors = collect(subjects, kinds, boards)
    # Preserve last verified records during a limited run or when an official site is temporarily unavailable.
    previous = json.loads(options.output.read_text(encoding="utf-8")) if options.output.is_file() else []
    merged = {item["id"]: item for item in previous}
    for item in records:
        if item["id"] in merged:
            item["keywords"] = sorted(set(item["keywords"]) | set(merged[item["id"]]["keywords"]))
        merged[item["id"]] = item
    ordered = sorted(merged.values(), key=lambda item: (item["type"], item["date"], item["id"]), reverse=True)
    unique = {}
    for item in ordered:
        digest = item.pop("_verified_reply_hash", "")
        case_number = item["number"] if not item["number"].startswith(("자료번호 ", "게시번호 ")) else ""
        same_case = (item["type"], item["agency"], item["date"], re.sub(r"\s+", "", case_number) or item["title"],
                     digest or item["id"])
        prior = unique.setdefault(same_case, item)
        if prior is not item:
            prior["keywords"] = sorted(set(prior["keywords"]) | set(item["keywords"]))
    ordered = list(unique.values())
    _write_json(options.output, ordered)
    _write_json(options.report, {"checked_on": datetime.now(timezone(timedelta(hours=9))).date().isoformat(),
                                 "subjects": subjects, "sources": {"molit": LAW + "/cgmExpcSc.do",
                                      **{board: f"{ACRC}/board.es?bid={board}&mid=a10504010000" for board in boards}},
                                 "search_mode": {"molit": "국토교통부", "1010": "내용", "1011": "제목"},
                                 "list_pages": pages, "list_queries": coverage, "verified_originals": len(records),
                                 "indexed_by_type": {kind: sum(item["type"] == kind for item in ordered) for kind in ("acrc", "molit")},
                                 "errors": errors})
    print(json.dumps({"목록 페이지": pages, "검증 원문": len(records), "누적 원문": len(ordered), "오류": errors}, ensure_ascii=False))


if __name__ == "__main__":
    main()
