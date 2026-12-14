"""Resolve supported public decision documents and serve them in the reader."""

from functools import lru_cache
from io import BytesIO
import json
from pathlib import Path
import re
from time import monotonic
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from acrc_original import read_acrc_original
from decision_review import _bundled, _public_link
from law_original_text import LinkedTaxOriginal, read_law_original
from law_registry import LawRegistry, LawRegistryError, _official_date, _value


ORIGINAL_PATH = "/api/decision-original"
MAX_BYTES = 4_000_000
_LAW_HOSTS = {"law.go.kr", "www.law.go.kr"}
_ACRC_HOSTS = {"acrc.go.kr", "www.acrc.go.kr"}
_LAW_PATHS = {
    "/precInfoP.do", "/LSW/precInfoP.do", "/detcInfoP.do", "/LSW/detcInfoP.do",
    "/cgmExpcInfoP.do", "/LSW/cgmExpcInfoP.do", "/cmtInfoP.do", "/LSW/cmtInfoP.do",
    "/acrInfoP.do", "/LSW/acrInfoP.do",
}
_ACRC_PATHS = {"/board.es", "/boardDownload.es"}
_TAX_SEARCH = "https://taxlaw.nts.go.kr/pd/USEPDA001M.do?ntstDcmClCd=09"
_TAX_INDEX = Path(__file__).resolve().parent / "data" / "decisions_tax_originals.json"
_ID = re.compile(r"(?:online-)?(precedent|constitutional|molit|acrc)-([0-9]{1,12})|public-(molit)-([0-9]{1,12})")


class OriginalUnavailable(ValueError):
    """A recognized document is unavailable in the embedded reader."""

    def __init__(self, message, *, alternate_url=""):
        super().__init__(message)
        self.alternate_url = alternate_url


def _allowed(url):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.port not in {443, None}:
            return False
    except ValueError:
        return False
    path = unquote(parts.path)
    return (parts.hostname in _LAW_HOSTS and (path in _LAW_PATHS or path.startswith("/국민권익위원회/"))
            or parts.hostname in _ACRC_HOSTS and path in _ACRC_PATHS)


class _OfficialRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(req.full_url).path.endswith("/precInfoP.do") and urlsplit(newurl).hostname == "taxlaw.nts.go.kr":
            raise LinkedTaxOriginal
        if not _allowed(newurl):
            raise OriginalUnavailable("공식 원문 주소가 변경되었습니다. 공식 사이트에서 확인해 주세요.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch(url):
    if not _allowed(url):
        raise OriginalUnavailable("페이지 안에서 열 수 없는 원문 주소입니다.")
    request = Request(url, headers={"Accept": "text/html, application/pdf", "User-Agent": "LandQA/1.0"})
    with build_opener(_OfficialRedirects()).open(request, timeout=5) as response:
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise OriginalUnavailable("페이지 안에서 열람할 수 있는 크기를 초과했습니다. 공식 사이트에서 열 수 있습니다.")
        return body, response.headers.get("Content-Type", "")


@lru_cache(maxsize=1)
def _catalog_by_id():
    return {item["id"]: item for item in reversed(_bundled())}


@lru_cache(maxsize=1)
def _tax_original_ids():
    if not _TAX_INDEX.is_file():
        return {}
    return json.loads(_TAX_INDEX.read_text(encoding="utf-8"))["documents"]


def _resolve(record_id):
    match = _ID.fullmatch(record_id)
    if not match:
        return None
    bundled = _catalog_by_id().get(record_id)
    if bundled:
        return bundled["type"], bundled["url"]
    if not record_id.startswith(("online-", "public-")):
        return None
    kind = match[1] or match[3]
    serial = match[2] or match[4]
    return kind, _public_link(kind, serial)


def _tax_case(record_id):
    catalog = _catalog_by_id()
    record = catalog.get(record_id) or catalog.get(record_id.removeprefix("online-"))
    if record:
        return record["number"], record["agency"], record["date"]
    registry = LawRegistry()
    if not registry.configured:
        return None
    serial = record_id.rsplit("-", 1)[-1]
    try:
        detail = registry.decision_detail("prec", serial)
    except LawRegistryError:
        return None
    if _value(detail, "판례정보일련번호", "판례일련번호") != serial:
        return None
    issued = _official_date(_value(detail, "선고일자"))
    return _value(detail, "사건번호"), _value(detail, "법원명"), issued.isoformat() if issued else ""


def _pdf_sections(body):
    """Keep the complete PDF and offer its page text in browsers without a PDF viewer."""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        return []

    try:
        reader = PdfReader(BytesIO(body))
        if reader.is_encrypted or len(reader.pages) > 100:
            return []
        sections = []
        for number, page in enumerate(reader.pages, 1):
            text = (page.extract_text() or "").replace("\x00", "").strip()
            if not text:
                text = "이 쪽의 이미지와 표는 아래 PDF에서 확인할 수 있습니다."
            sections.append({"title": f"{number}쪽", "text": text})
        return sections
    except (PdfReadError, ValueError, RecursionError):
        return []


@lru_cache(maxsize=8)
def _read_record(record_id, interval):
    source = _resolve(record_id)
    if not source:
        return None
    kind, url = source
    if kind == "acrc" and urlsplit(url).hostname in _ACRC_HOSTS:
        document = read_acrc_original(url, _fetch)
        if document.get("kind") == "unavailable":
            raise OriginalUnavailable(document.get("message") or "공식 사이트에서 원문을 확인해 주세요.")
        if document["kind"] == "pdf":
            sections = _pdf_sections(document["body"])
            if sections:
                document["sections"] = sections
        return document
    tax_id = _tax_original_ids().get(record_id.removeprefix("online-")) if kind == "precedent" else None
    linked_tax = bool(tax_id)
    case = _tax_case(record_id) if linked_tax else None
    if tax_id and case and all(case[:2]):
        from taxlaw_search import read_taxlaw_document

        if document := read_taxlaw_document(tax_id, *case):
            return document
    try:
        sections = read_law_original(kind, url, _fetch)
    except LinkedTaxOriginal:
        linked_tax, sections = True, []
    if sections:
        return {"kind": "text", "sections": sections}
    if kind == "precedent" and (case := case or _tax_case(record_id)) and all(case[:2]):
        from taxlaw_search import find_taxlaw_original

        if document := find_taxlaw_original(*case):
            return document
    if linked_tax:
        raise OriginalUnavailable(
            "같은 판결의 원문을 불러오지 못했습니다. 국세법령정보시스템에서 사건번호로 확인할 수 있습니다.",
            alternate_url=_TAX_SEARCH,
        )
    raise OriginalUnavailable("공식 사이트에서 원문 본문을 가져오지 못했습니다. 공식 원문 링크로 확인할 수 있습니다.")


def decision_original(record_id):
    if len(record_id) > 64:
        return None
    return _read_record(record_id, int(monotonic() // 300))
