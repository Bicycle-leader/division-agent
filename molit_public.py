"""Read recent Land Ministry replies from the official public search pages."""

from datetime import date
from html.parser import HTMLParser
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


ORIGIN = "https://www.law.go.kr"
AGENCY = "국토교통부"
AGENCY_CODE = "350102"
FIRST_DAY = date(2023, 1, 1)
BYTE_LIMIT = 1_000_000
PAGE_BUDGET = 3.8
RECORD_LIMIT = 3

_LIST_LINK = re.compile(
    r"<a\b[^>]*\bonclick\s*=\s*\"\s*cgmExpcView\(\s*'([0-9]{1,12})'\s*,\s*'350102'\s*,\s*'Y'\s*\)[^\"]*\"[^>]*>(.*?)</a\s*>",
    re.IGNORECASE | re.DOTALL,
)
_ISSUER_DATE = re.compile(r"\[국토교통부[^\[\]]{0,64}?,\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*\]")
_REPLY = re.compile(r'<h4\b[^>]*\bid\s*=\s*["\']rpl["\'][^>]*>.*?</h4\s*>', re.IGNORECASE | re.DOTALL)
_HEADING = re.compile(r"<h[234]\b", re.IGNORECASE)
_PARAGRAPH = re.compile(r"<p\b[^>]*>(.*?)</p\s*>", re.IGNORECASE | re.DOTALL)
_IDENTIFIERS = re.compile(
    r"(?<!\d)\d{6}[- ]?\d{7}(?!\d)|(?<!\d)0\d{1,2}[- .]\d{3,4}[- .]\d{4}(?!\d)|"
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
    r"(?:[가-힣0-9·]+(?:시|군|구|읍|면|동|리|로|길)\s+){1,5}(?:산\s*)?\d+(?:-\d+)?(?:번지|호)?|"
    r"\b(?:산\s*)?\d+(?:-\d+)?\s*번지|[가-힣]{2,4}\s*(?:씨|님)(?=\s|은|이|께|의|[.,])"
)


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _Page(HTMLParser):
    def __init__(self, fragment):
        super().__init__()
        self.fields = {}
        self.parts = []
        self.feed(fragment)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag == "input":
            fields = dict(attrs)
            name = fields.get("name")
            if name and fields.get("type") == "hidden":
                self.fields.setdefault(name, fields.get("value") or "")
        elif tag in {"br", "p", "div", "li"}:
            self.parts.append(" ")

    def handle_data(self, data):
        self.parts.append(data)

    def text(self):
        return " ".join("".join(self.parts).split())


def _fetch(url, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    request = Request(url, headers={"Accept": "text/html", "User-Agent": "LandQA/1.0"})
    with build_opener(_NoRedirects()).open(request, timeout=min(1.8, remaining)) as response:
        if response.headers.get_content_type() not in {"text/html", "application/xhtml+xml"}:
            raise ValueError("Unexpected reply format")
        body = response.read(BYTE_LIMIT + 1)
        if len(body) > BYTE_LIMIT or monotonic() > deadline:
            raise ValueError("Reply exceeded the lookup budget")
        return body.decode(response.headers.get_content_charset() or "utf-8")


def _listed(html):
    matches = {}
    for number, fragment in _LIST_LINK.findall(html):
        match = _ISSUER_DATE.search(_Page(fragment).text())
        if match:
            try:
                matches.setdefault(number, date(*map(int, match.groups())))
            except ValueError:
                continue
    if not matches and "검색결과가 없습니다" not in html:
        raise ValueError("Unrecognized public search response")
    return matches


def _excerpt(reply):
    text = _IDENTIFIERS.sub("[가림]", reply)
    text = re.split(r"기타\s*궁금|기타\s*문의|※\s*본\s*회신", text, maxsplit=1)[0]
    text = re.sub(r"^\s*(?:[가-힣]\.|[0-9]+\.)?\s*(?:안녕하십니까|안녕하세요)[.!?]?\s*", "", text).strip()
    words = text.split()
    excerpt = " ".join(words[:24])
    if len(excerpt) > 180:
        excerpt = excerpt[:181].rsplit(" ", 1)[0][:180].rstrip()
    return excerpt + (" …" if excerpt and len(text) > len(excerpt) else "")


def _detail(html, serial, listed_day, url, queries):
    fields = _Page(html).fields
    if (fields.get("cgmExpcDatSeq") != serial or fields.get("ofiClsCd") != AGENCY_CODE or
            fields.get("cgmExpcYd") != listed_day.strftime("%Y%m%d")):
        raise ValueError("Public reply did not match its listing")
    header = re.search(r"<h2\b[^>]*>(.*?)</h2\s*>", html, re.IGNORECASE | re.DOTALL)
    reply_header = _REPLY.search(html)
    if not (header and reply_header):
        raise ValueError("Public reply sections are missing")
    title = _Page(header[1]).text()
    agency_date = _ISSUER_DATE.search(_Page(html[header.end():reply_header.start()]).text())
    if not title or not agency_date or date(*map(int, agency_date.groups())) != listed_day:
        raise ValueError("Unverified public reply identity")
    end = _HEADING.search(html, reply_header.end())
    reply = " ".join(_Page(part).text() for part in _PARAGRAPH.findall(html[reply_header.end():end.start() if end else None]))
    source_number = fields.get("cgmExpcNo", "").strip()
    public_number = source_number if re.fullmatch(r"[가-힣A-Za-z0-9 .·()-]{1,60}", source_number) else f"자료번호 {serial}"
    relevant_text = re.sub(r"\s+", "", title + reply)
    summary = _excerpt(reply)
    if not summary or not any(query in relevant_text for query in queries):
        return None
    return {"id": f"public-molit-{serial}", "type": "molit", "title": _IDENTIFIERS.sub("[가림]", title),
            "agency": AGENCY, "date": listed_day.isoformat(), "number": public_number,
            "summary": summary, "summary_kind": "공식 회답 발췌", "url": url}


def search_molit(queries, today):
    """Return bounded, title/body-checked results from the 2023+ public collection."""
    terms = tuple(dict.fromkeys(query for query in queries if re.fullmatch(r"[가-힣]{2,30}", query)))[:2]
    if not terms:
        return [], True
    deadline = monotonic() + PAGE_BUDGET
    complete = True
    listings = {}
    for term in terms:
        params = {"menuId": "11", "subMenuId": "729", "tabMenuId": "741", "query": term,
                  "ofiCls1": "부", "ofiCls2": AGENCY_CODE, "selSort1": "2", "selSort2": "DESC"}
        try:
            listings.update(_listed(_fetch(ORIGIN + "/cgmExpcSc.do?" + urlencode(params), deadline)))
        except (OSError, ValueError):
            complete = False
    results = []
    candidates = ((serial, issued) for serial, issued in listings.items() if FIRST_DAY <= issued <= today)
    for serial, issued in sorted(candidates, key=lambda item: (item[1], int(item[0])), reverse=True)[:RECORD_LIMIT]:
        url = ORIGIN + "/LSW/cgmExpcInfoP.do?" + urlencode({"cgmExpcDatSeq": serial, "ofiClsCd": AGENCY_CODE})
        try:
            record = _detail(_fetch(url, deadline), serial, issued, url, terms)
        except (OSError, ValueError):
            complete = False
        else:
            if record:
                results.append(record)
    return results, complete
