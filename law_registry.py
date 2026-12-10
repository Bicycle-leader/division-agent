"""Read current Korean statutes and ordinances from the official DRF API."""

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from html import unescape
import os
import re
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET


ORIGIN = "https://www.law.go.kr"
API_ROOT = ORIGIN + "/DRF/"
MAX_RESPONSE_BYTES = 4_000_000
REQUEST_TIMEOUT_SECONDS = 2.5
SEOUL_TIME = timezone(timedelta(hours=9))
DECISION_TARGETS = {"prec", "detc", "molitCgmExpc", "acr"}


class LawRegistryError(Exception):
    """A connection or an unusable official response, without credentials."""


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The OC is in the query string. Keep requests on the fixed API host.
        return None


def _transport(action, params):
    request = Request(API_ROOT + action + "?" + urlencode(params), headers={"Accept": "application/xml"})
    with build_opener(_NoRedirects()).open(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
        return response.read(MAX_RESPONSE_BYTES + 1)


def _value(node, *names):
    for name in names:
        text = node.findtext(name, "").strip()
        if text:
            return text
    return ""


def _compact(value):
    return re.sub(r"\s+", "", value)


def _official_date(value):
    digits = re.sub(r"[\s.\-/]", "", value)
    if not re.fullmatch(r"[0-9]{8}", digits):
        return None
    try:
        return date(int(digits[:4]), int(digits[4:6]), int(digits[6:]))
    except ValueError:
        return None


def _valid_id(value):
    return bool(re.fullmatch(r"[0-9]{1,12}", value))


def _article_number(value):
    match = re.fullmatch(r"(?:제\s*)?([0-9]{1,4})(?:\s*조)?(?:\s*[의-]\s*([0-9]{1,2}))?", str(value).strip())
    if not match:
        return None
    number = int(match[1])
    subnumber = int(match[2] or 0)
    return (number, subnumber) if number else None


def _article_key(node):
    number = _article_number(_value(node, "조문번호", "조번호"))
    if not number:
        return None
    subnumber = _value(node, "조문가지번호", "조가지번호")
    if subnumber:
        if not re.fullmatch(r"[0-9]{1,2}", subnumber):
            return None
        return number[0], int(subnumber)
    return number


def _article_label(key, node):
    number, subnumber = key
    label = f"제{number}조" + (f"의{subnumber}" if subnumber else "")
    heading = _value(node, "조문제목", "조제목")
    return f"{label}({heading})" if heading else label


def _source_number(key):
    number, subnumber = key
    return f"{number}-{subnumber}" if subnumber else str(number)


def _clean_text(text):
    text = unescape(text or "")
    text = re.sub(r"<(?:br\b[^>]*|/p)>", "\n", text, flags=re.I)
    text = re.sub(r"</?(?:p|span|em|strong|b)\b[^>]*>", "", text, flags=re.I)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


_TEXT_TAGS = {"조문내용", "조내용", "항내용", "호내용", "목내용"}


def _article_body(node):
    lines = []
    for element in node.iter():
        if element.tag in _TEXT_TAGS:
            value = _clean_text("".join(element.itertext()))
            if value and not any(_compact(value) in _compact(line) for line in lines):
                lines.append(value)
    return "\n".join(lines)


def _article_nodes(detail):
    return detail.findall(".//조문단위") or [
        node for node in detail.iter() if _value(node, "조문번호", "조번호")
        and _value(node, "조문내용", "조내용")
    ]


def _excerpt(body, limit=2400):
    return body if len(body) <= limit else body[:limit].rstrip() + "\n… 이어지는 내용은 원문에서 확인하세요."


# The official issuing body may use an old or abbreviated name for the first
# administrative level. A district by itself cannot distinguish e.g. two 중구.
_REGION_NAMES = (
    ("서울특별시", "서울", "서울시"),
    ("부산광역시", "부산", "부산시"),
    ("대구광역시", "대구", "대구시"),
    ("인천광역시", "인천", "인천시"),
    ("광주광역시", "광주"),
    ("대전광역시", "대전", "대전시"),
    ("울산광역시", "울산", "울산시"),
    ("세종특별자치시", "세종", "세종시"),
    ("경기도", "경기"),
    ("강원특별자치도", "강원", "강원도"),
    ("충청북도", "충북"),
    ("충청남도", "충남"),
    ("전북특별자치도", "전북", "전라북도"),
    ("전라남도", "전남"),
    ("경상북도", "경북"),
    ("경상남도", "경남"),
    ("제주특별자치도", "제주", "제주도"),
)
_REGIONS = {alias: names[0] for names in _REGION_NAMES for alias in names}
# https://www.seoul.go.kr/seoul/autonomy.do
_SEOUL_DISTRICTS = frozenset(
    "종로구 중구 용산구 성동구 광진구 동대문구 중랑구 성북구 강북구 도봉구 노원구 은평구 "
    "서대문구 마포구 양천구 강서구 구로구 금천구 영등포구 동작구 관악구 서초구 강남구 송파구 강동구".split()
)
_PLANNING_ORDINANCES = ("도시계획 조례", "군계획 조례", "시계획 조례", "도시·군계획 조례", "계획 조례")


def _jurisdiction_parts(jurisdiction):
    parts = jurisdiction.strip().split()
    if not parts or len(parts) > 2:
        return None
    if len(parts) == 2 and parts[0] in _REGIONS and re.fullmatch(r"[가-힣]{1,12}[시군구]", parts[1]):
        return (_REGIONS[parts[0]], parts[1])
    if len(parts) == 1 and parts[0] in _REGIONS:
        return (_REGIONS[parts[0]],)
    if len(parts) == 1 and re.fullmatch(r"[가-힣]{1,12}[시군구]", parts[0]):
        return (parts[0],)
    return None


def _ordinance_title(value):
    return re.sub(r"[\s·ㆍ・∙]", "", value)


def _matches_body(issued_by, jurisdiction, full_title=""):
    actual = _jurisdiction_parts(issued_by)
    if not actual:
        return False
    if jurisdiction == actual:
        return True
    if len(jurisdiction) == 1:
        return jurisdiction[0].endswith(("시", "군")) and actual[-1] == jurisdiction[0]
    # Some listings supply only a district label. Accept it only when the
    # exact ordinance name also identifies the full administrative authority.
    return actual == jurisdiction[1:] and _ordinance_title(full_title).startswith("".join(jurisdiction))


def _ordinance_queries(title, parts):
    if _ordinance_title(title) != "도시계획조례":
        return (title,), (f"{parts[-1]} {title}",)
    preferred = "군계획 조례" if parts[-1].endswith("군") else "도시계획 조례"
    other = "도시계획 조례" if preferred == "군계획 조례" else "시계획 조례"
    return _PLANNING_ORDINANCES, (f"{parts[-1]} {preferred}", f"{parts[-1]} {other}", f"{parts[-1]} 계획 조례")


def _current(rows, today):
    usable = []
    for row in rows:
        status = _value(row, "현행연혁코드")
        revision = _value(row, "제개정구분명")
        effective = _official_date(_value(row, "시행일자"))
        if status in {"연혁", "시행예정", "예정", "1", "2"} or revision in {"폐지", "일괄폐지", "타법폐지"}:
            continue
        if effective and effective <= today:
            usable.append((row, effective))
    usable.sort(key=lambda item: item[1], reverse=True)
    return usable


class LawRegistry:
    """Lookup versioned sources. A missing match is distinct from a failed API call."""

    def __init__(self, oc=None, *, transport=None, today=None):
        self._oc = (os.environ.get("LAW_GO_KR_OC", "") if oc is None else oc).strip()
        self._transport = transport or _transport
        self._fixed_date = today

    @property
    def configured(self):
        return bool(self._oc)

    @property
    def today(self):
        return self._fixed_date or datetime.now(SEOUL_TIME).date()

    def _request(self, action, **params):
        return self._cached_request(action, tuple(params.items()), self.today, int(time.monotonic() // 300))

    @lru_cache(maxsize=48)
    def _cached_request(self, action, pairs, checked_date, interval):
        if not self.configured:
            raise LawRegistryError("국가법령정보센터 API 인증값이 설정되어 있지 않습니다.")
        try:
            response = self._transport(action, {"OC": self._oc, "type": "XML", **dict(pairs)})
            if len(response) > MAX_RESPONSE_BYTES or b"<!DOCTYPE" in response or b"<!ENTITY" in response:
                raise LawRegistryError("국가법령정보센터 응답을 확인할 수 없습니다.")
            root = ET.fromstring(response)
        except (URLError, OSError, ET.ParseError, ValueError):
            raise LawRegistryError("국가법령정보센터 응답을 확인할 수 없습니다.") from None
        if root.tag.lower() == "response":
            raise LawRegistryError("국가법령정보센터 API 응답이 거절되었습니다. 인증값과 호출 환경을 확인해 주세요.")
        return root

    def statute(self, title, article):
        return next(iter(self.statutes(title, (article,))), None)

    def decision_listing(self, target, *, search=1, display=5, page=None, **options):
        if target not in DECISION_TARGETS:
            raise ValueError("지원하지 않는 공식 결정 자료입니다.")
        if search not in {1, 2} or not 1 <= display <= 100 or (page is not None and page < 1):
            raise ValueError("공식 자료 검색 범위나 페이지를 확인해 주세요.")
        sort = "efdes" if target == "detc" else "ddes"
        if page is not None:
            options["page"] = str(page)
        return self._request("lawSearch.do", target=target, search=str(search), display=str(display), sort=sort, **options)

    def decision_detail(self, target, serial):
        if target not in DECISION_TARGETS or not _valid_id(serial):
            raise ValueError("공식 결정 자료 번호를 확인해 주세요.")
        return self._request("lawService.do", target=target, ID=serial)

    def statutes(self, title, articles):
        requested = dict.fromkeys(key for article in articles if (key := _article_number(article)))
        if not requested:
            return []
        listing = self._request("lawSearch.do", target="eflaw", nw="3", query=title, display="20")
        if listing.tag.lower() != "lawsearch":
            raise LawRegistryError("국가법령정보센터 법령 목록을 확인할 수 없습니다.")
        candidates = [
            (row, day) for row, day in _current(listing.findall(".//law"), self.today)
            if _compact(_value(row, "법령명한글")) == _compact(title)
            and _valid_id(_value(row, "법령일련번호"))
        ]
        if not candidates:
            return []
        row, revision_date = candidates[0]
        serial = _value(row, "법령일련번호")
        if any(day == revision_date and _value(other, "법령일련번호") != serial for other, day in candidates[1:]):
            return []
        effective = revision_date.strftime("%Y%m%d")
        detail = self._request("lawService.do", target="eflaw", MST=serial, efYd=effective)
        official_title = _value(detail, ".//법령명_한글", ".//법령명한글")
        body_date = _official_date(_value(detail, ".//기본정보/시행일자", "./시행일자"))
        if _compact(official_title) != _compact(title) or body_date != revision_date:
            return []

        sources = {}
        for node in _article_nodes(detail):
            key = _article_key(node)
            if key not in requested or _value(node, "조문여부") in {"전문", "N"}:
                continue
            body = _article_body(node)
            clause_date = _official_date(_value(node, "조문시행일자"))
            if not body or (clause_date and clause_date > self.today) or "삭제" == re.sub(
                r"^제[0-9]+조(?:의[0-9]+)?\s*", "", body
            ).split("<", 1)[0].strip():
                continue
            number, subnumber = key
            link = ORIGIN + "/LSW/lsInfoP.do?" + urlencode({
                "lsiSeq": serial, "efYd": effective, "joNo": f"{number:04d}{subnumber:02d}",
                "docType": "JO",
            })
            sources[key] = {
                "kind": "statute", "title": official_title,
                "article": _article_label(key, node),
                "article_number": _source_number(key),
                "effective_on": (clause_date or revision_date).isoformat(),
                "effective_basis": "조문 시행일" if clause_date else "법령 시행일",
                "excerpt": _excerpt(body), "url": link,
            }
        return [sources[key] for key in requested if key in sources]

    def ordinance(self, title, jurisdiction, issue_terms, *, article_numbers=()):
        """Return clauses whose official issue body, rule title and terms match."""
        parts = _jurisdiction_parts(jurisdiction)
        if not parts or (len(parts) == 1 and (parts[0].endswith("구") or parts[0] == "고성군")):
            return []
        terms = tuple(dict.fromkeys(_compact(term) for term in issue_terms if term.strip()))
        wanted = tuple(dict.fromkeys(key for number in article_numbers if (key := _article_number(number))))
        if not (terms or wanted):
            return []

        sources = self._ordinance_for_authority(title, parts, terms, wanted)
        # The Seoul Building Ordinance applies across its wards, and the
        # metropolitan title can be verified against its actual issuer.
        if (not sources and len(parts) == 2 and parts[0] == "서울특별시"
                and parts[1] in _SEOUL_DISTRICTS and _ordinance_title(title) == "건축조례"):
            return self._ordinance_for_authority(title, parts[:1], terms, wanted)
        return sources

    def _ordinance_for_authority(self, title, parts, terms, wanted):
        names, queries = _ordinance_queries(title, parts)
        allowed_titles = {_ordinance_title(prefix + " " + name)
                          for prefix in (parts[-1], " ".join(parts)) for name in names}
        candidates = []
        for query in queries:
            listing = self._request("lawSearch.do", target="ordin", nw="1", query=query, display="30", knd="30001")
            if listing.tag.lower() not in {"ordinsearch", "lawsearch"}:
                raise LawRegistryError("국가법령정보센터 자치법규 목록을 확인할 수 없습니다.")
            candidates = [
                (row, day) for row, day in _current(listing.findall(".//law") + listing.findall(".//ordin"), self.today)
                if _ordinance_title(_value(row, "자치법규명")) in allowed_titles
                and _matches_body(_value(row, "지자체기관명"), parts, _value(row, "자치법규명"))
                and _value(row, "자치법규종류") in {"조례", "C0001", "30001"}
                and _valid_id(_value(row, "자치법규일련번호"))
            ]
            if candidates:
                break
        if not candidates:
            return []
        if len({(_jurisdiction_parts(_value(row, "지자체기관명")), _ordinance_title(_value(row, "자치법규명")))
                for row, _ in candidates}) > 1:
            return []
        row, revision_date = candidates[0]
        serial = _value(row, "자치법규일련번호")
        if any(day == revision_date and _value(other, "자치법규일련번호") != serial for other, day in candidates[1:]):
            return []
        detail = self._request("lawService.do", target="ordin", MST=serial)
        official_title = _value(detail, ".//자치법규명")
        official_body = _value(detail, ".//지자체기관명")
        body_date = _official_date(_value(detail, ".//시행일자"))
        list_scope = _jurisdiction_parts(_value(row, "지자체기관명"))
        detail_scope = _jurisdiction_parts(official_body)
        if (_ordinance_title(official_title) != _ordinance_title(_value(row, "자치법규명"))
                or not _matches_body(official_body, parts, official_title)
                or (len(parts) == 1 and detail_scope != list_scope)
                or body_date != revision_date):
            return []

        relevant = []
        for node in _article_nodes(detail):
            key = _article_key(node)
            if not key or _value(node, "조문여부") in {"N", "전문"}:
                continue
            heading = _compact(_value(node, "조제목", "조문제목"))
            body = _article_body(node)
            compact_body = _compact(body)
            if wanted:
                score = len(wanted) - wanted.index(key) if key in wanted else 0
            else:
                score = sum(3 if term in heading else 1 for term in terms if term in heading or term in compact_body)
            clause_date = _official_date(_value(node, "조문시행일자"))
            if not body or not score or (clause_date and clause_date > self.today):
                continue
            link = ORIGIN + "/LSW/ordinInfoP.do?" + urlencode({"ordinSeq": serial})
            relevant.append((score, key, {
                "kind": "ordinance", "title": official_title,
                "jurisdiction": official_body,
                "article": _article_label(key, node),
                "article_number": _source_number(key),
                "effective_on": (clause_date or revision_date).isoformat(),
                "effective_basis": "조문 시행일" if clause_date else "조례 시행일",
                "excerpt": _excerpt(body), "url": link,
            }))
        relevant.sort(key=lambda item: (-item[0], item[1]))
        return [source for _, _, source in relevant[:max(2, len(wanted))]]
