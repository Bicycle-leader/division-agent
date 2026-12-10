"""Find relevant official decisions alongside the reference-based answer."""

from concurrent.futures import ThreadPoolExecutor, wait
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from itertools import chain
import json
import re
from time import monotonic
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from landqa import ROOT, compact, contextualize, topics
from law_registry import LawRegistry, LawRegistryError, _clean_text, _official_date, _valid_id, _value


ORIGIN = "https://www.law.go.kr"
SEOUL = timezone(timedelta(hours=9))
MIN_MOLIT_DATE = "2023-01-01"
LOOKUPS = ThreadPoolExecutor(max_workers=6, thread_name_prefix="landqa-decisions")


@dataclass(frozen=True)
class Feed:
    target: str
    serial: str
    title: str
    number: str
    issued: tuple[str, ...]
    agency: str
    excerpt: tuple[str, ...]


FEEDS = {
    "precedent": Feed("prec", "판례일련번호", "사건명", "사건번호", ("선고일자",), "법원명", ("판결요지", "판시사항")),
    "constitutional": Feed("detc", "헌재결정례일련번호", "사건명", "사건번호", ("종국일자", "선고일자"), "헌법재판소", ("결정요지", "판시사항")),
    "molit": Feed("molitCgmExpc", "법령해석일련번호", "안건명", "안건번호", ("해석일자",), "해석기관명", ("회답",)),
    "acrc": Feed("acr", "결정문일련번호", "민원표시", "의안번호", ("의결일", "의결일자"), "국민권익위원회", ("결정요지", "주문")),
}

SEARCH_TOPICS = (
    ("특정건축물", r"특정건축물|(?:위반|무허가|불법).{0,10}(?:건축물|건축|증축).{0,10}(?:양성화|합법화|적법화)"),
    ("조상땅찾기", r"조상땅|안심상속|상속인.{0,12}(?:토지|지적전산자료).{0,8}(?:조회|공개)"),
    ("지목변경", r"지목(?:변경|정정)|지목을?.{0,7}(?:바꾸|바꿀|변경)|농지.{0,5}대지로"),
    ("등록사항정정", r"등록사항.{0,3}정정|토지대장.{0,8}(?:오기|정정|오류)|지적공부.{0,8}정정"),
    ("지적재조사", r"지적재조사|경계조정금|조정금"),
    ("지적측량", r"지적측량|분할측량|경계복원|경계측량|지적도.{0,7}경계"),
    ("토지합병", r"합병|합필|필지.{0,5}합치|근저당.{0,5}동의|연접지"),
    ("토지분할", r"분할|분필|맹지|필지.{0,5}나누|쪼개"),
    ("등록전환", r"등록전환|임야대장.{0,10}토지대장"),
    ("토지신규등록", r"신규등록|미등록토지|공유수면.{0,8}매립"),
    ("개발행위허가", r"개발행위|형질변경|토석채취"),
    ("농지전용", r"농지전용|농지법|농업생산기반정비사업|경지정리"),
    ("산지전용", r"산지전용|산지관리법|보전산지"),
    ("건축허가", r"건축허가|접도|건축신고|건축조례"),
    ("토지이동", r"토지이동|지적공부|지번변경|지번정정|토지소유자정리"),
)
DOCKET = re.compile(r"(?<![0-9])(?:19[5-9][0-9]|20[0-9]{2}|[6-9][0-9])(?:헌[가나다라마바사아]|두|누|다|나|구합|구단|라|므)\d{1,7}(?![0-9])")
REQUEST_TYPES = {
    "constitutional": r"헌재|헌법재판소|헌법소원|위헌결정",
    "precedent": r"(?:대법원|고등법원|지방법원).{0,8}판례|대법원판결",
    "molit": r"(?=.*국토(?:교통)?부)(?=.*(?:회신|질의|해석))",
    "acrc": r"권익위|고충민원의결",
}
CHANGE_OF_TOPIC = re.compile(r"회사합병|기업합병|파일분할|주식분할|재산분할|보험회사|\d{2,4}번출구")


@lru_cache(maxsize=1)
def _bundled():
    return tuple(row for name in ("decisions_court.json", "decisions_agency.json")
                 for row in json.loads((ROOT / "data" / name).read_text(encoding="utf-8")))


@lru_cache(maxsize=1)
def _registry(today):
    return LawRegistry(today=today)


def _search_scope(question, history):
    effective = contextualize(question, history)
    value = compact(effective)
    if CHANGE_OF_TOPIC.search(value) and not re.search(r"토지|필지|지적|지목", value):
        return None
    request = compact(question)
    wanted = tuple(kind for kind, pattern in REQUEST_TYPES.items() if re.search(pattern, request))
    docket = DOCKET.search(request)
    if docket:
        kind = "constitutional" if "헌" in docket[0] else "precedent"
        return value, (docket[0],), (kind,), docket[0]
    phrases = tuple(label for label, pattern in SEARCH_TOPICS if re.search(pattern, value))
    if not phrases and history and re.search(r"판례|결정례|질의회신|의결", request):
        for item in reversed(history[-6:]):
            previous = compact(item["question"])
            phrases = tuple(label for label, pattern in SEARCH_TOPICS if re.search(pattern, previous))
            if phrases:
                value = previous + request
                break
    if not phrases and "조상땅찾기" in topics(value):
        phrases = ("조상땅찾기",)
    if not phrases and wanted == ("molit",) and re.search(r"최근|최신", request):
        phrases = ("지목변경", "토지분할")
    if not phrases:
        return None
    return value, phrases[:2], wanted or tuple(FEEDS), ""


def _public_link(kind, serial, title, number):
    if kind == "precedent":
        return ORIGIN + "/LSW/precInfoP.do?" + urlencode({"precSeq": serial})
    if kind == "constitutional":
        return ORIGIN + "/LSW/detcInfoP.do?" + urlencode({"detcSeq": serial})
    if kind == "molit":
        return ORIGIN + "/LSW/cgmExpcInfoP.do?" + urlencode({"cgmExpcDatSeq": serial, "ofiClsCd": "350102"})
    return ORIGIN + "/" + quote("국민권익위원회", safe="") + "/" + quote(title, safe="") + "/" + quote(f"({number})", safe="()")


def _official_excerpt(value):
    # Only display the published issue/holding/reply/order field, not the case narrative.
    text = re.sub(r"<[^>]{1,180}>", "", _clean_text(value)).strip()
    text = re.sub(r"(?<!\d)\d{6}[- ]?\d{7}(?!\d)|(?<!\d)0\d{1,2}-\d{3,4}-\d{4}(?!\d)", "[가림]", text)
    return text[:240].rstrip() + (" …" if len(text) > 240 else "")


def _fetch_feed(registry, kind, queries, docket, today, deadline):
    feed = FEEDS[kind]
    found, seen = [], set()
    degraded = False
    for query in queries:
        if monotonic() >= deadline:
            return found, False
        options = {"nb": docket} if docket else {"query": query}
        if kind == "molit":
            options["explYd"] = "20230101~" + today.strftime("%Y%m%d")
        try:
            listing = registry.decision_listing(feed.target, **options)
        except LawRegistryError:
            degraded = True
            continue
        if listing.findtext("totalCnt") is None:
            degraded = True
            continue
        rows = [row for row in listing if _valid_id(_value(row, feed.serial))]
        if not rows and listing.findtext("totalCnt", "0").strip() != "0":
            degraded = True
        for row in rows:
            if monotonic() >= deadline:
                return found, False
            serial = _value(row, feed.serial)
            title = _value(row, feed.title)
            listed_number = _value(row, feed.number)
            number = listed_number or (f"자료번호 {serial}" if kind == "molit" else "")
            issued = _official_date(_value(row, *feed.issued))
            if not title or not number or not issued or issued > today or serial in seen:
                continue
            if docket and compact(number) != docket:
                continue
            if kind == "molit" and (issued.isoformat() < MIN_MOLIT_DATE or not compact(_value(row, feed.agency)).startswith("국토교통부")):
                continue
            seen.add(serial)
            try:
                detail = registry.decision_detail(feed.target, serial)
            except LawRegistryError:
                degraded = True
                continue
            detail_number = _value(detail, feed.number, ".//" + feed.number)
            if listed_number and compact(detail_number) != compact(listed_number):
                degraded = True
                continue
            if not listed_number and _value(detail, feed.serial, ".//" + feed.serial) != serial:
                degraded = True
                continue
            summary = _official_excerpt(_value(detail, *feed.excerpt, *(".//" + field for field in feed.excerpt)))
            if not summary:
                degraded = True
                continue
            agency = _value(row, feed.agency) if kind in {"precedent", "molit"} else feed.agency
            found.append({"id": f"online-{kind}-{serial}", "type": kind, "title": title, "number": number,
                          "agency": agency, "date": issued.isoformat(), "summary": summary,
                          "summary_kind": "공식 자료 발췌", "url": _public_link(kind, serial, title, number)})
            if len(found) == 3:
                return found, not degraded
    return found, not degraded


def _rank_bundled(value, queries, kinds, docket, today):
    search = tuple(compact(term) for term in queries)
    rows = []
    for row in _bundled():
        if row["type"] not in kinds or row["date"] > today.isoformat():
            continue
        if row["type"] == "molit" and row["date"] < MIN_MOLIT_DATE:
            continue
        if docket:
            if compact(row["number"]) == docket:
                rows.append((1, row))
            continue
        title = compact(row["title"])
        tags = tuple(compact(term) for term in row["keywords"])
        strong = sum(3 for term in search if term in title or any(term in tag for tag in tags))
        direct = sum(min(len(tag), 8) for tag in tags if len(tag) >= 2 and tag in value)
        if strong or direct >= 3:
            rows.append((strong + direct, row))
    return rows


def _identity(row):
    if row["type"] == "molit":
        serial = parse_qs(urlsplit(row["url"]).query).get("cgmExpcDatSeq", ())
        if serial:
            return "molit:" + serial[0]
    return compact(row["number"])


def review_decisions(question, history=(), *, registry=None, today=None):
    scope = _search_scope(question, history)
    if not scope:
        return None
    value, queries, kinds, docket = scope
    today = today or datetime.now(SEOUL).date()
    registry = registry or _registry(today)
    ranked = _rank_bundled(value, queries, kinds, docket, today)
    records = []
    checked = 0
    public = not registry.configured and "molit" in kinds and not docket and (
        kinds == ("molit",) or bool(re.search(r"최신|최근|올해", compact(question)))
    )
    if registry.configured:
        deadline = monotonic() + 4.5
        tasks = [LOOKUPS.submit(_fetch_feed, registry, kind, queries, docket, today, deadline) for kind in kinds]
        done, pending = wait(tasks, timeout=4.5)
        for task in pending:
            task.cancel()
        for task in done:
            live, complete = task.result()
            checked += complete
            records.extend(live)
    elif public:
        from molit_public import search_molit

        task = LOOKUPS.submit(search_molit, queries, today)
        done, _ = wait((task,), timeout=4.5)
        if done:
            records, complete = task.result()
            checked = int(complete)
        else:
            task.cancel()

    by_kind = []
    for kind in kinds:
        matches = [(score, row) for score, row in ranked if row["type"] == kind]
        matches.sort(key=lambda pair: (pair[1]["date"], pair[0]) if kind == "molit" else (pair[0], pair[1]["date"]), reverse=True)
        live = sorted((row for row in records if row["type"] == kind), key=lambda row: row["date"], reverse=True)
        unique = {}
        for row in chain((item for _, item in matches), live):
            unique.setdefault(_identity(row), {key: val for key, val in row.items() if key != "keywords"})
        selected = list(unique.values())
        if kind == "molit":
            selected.sort(key=lambda row: row["date"], reverse=True)
        by_kind.extend(selected[:3])

    if not (registry.configured or public):
        return {"records": by_kind, "status": "offline", "message": "수록한 공식 자료를 검색했습니다. 실시간 조회에는 국가법령정보센터 API 권한이 필요합니다."}
    if checked == len(kinds):
        return {"records": by_kind, "status": "verified", "checked_on": today.isoformat()}
    message = ("국토부 공개 자료와 수록 자료를 확인했습니다." if public and checked else
               "공식 자료 일부를 조회하지 못했습니다. 확인한 결과와 수록 자료를 표시합니다.")
    return {"records": by_kind, "status": "partial" if checked or records else "unavailable",
            **({"checked_on": today.isoformat()} if checked or records else {}),
            "message": message}
