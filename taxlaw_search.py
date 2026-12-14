"""Resolve public National Tax Service judgments against a known court citation."""

from http.client import HTTPException
import json
import re
from time import monotonic
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from taxlaw_text import _key, _published_date, case_key, read_taxlaw_original


_ORIGIN = "https://taxlaw.nts.go.kr"
_SEARCH_PAGE = _ORIGIN + "/pd/USEPDA001M.do?ntstDcmClCd=09"
_SEARCH_ACTION = "ASIPDI002PR01"
_DETAIL_ACTION = "ASIQTB002PR01"
_DOCKET = re.compile(r"([0-9]{2,4})([가-힣]{1,5})([0-9]{1,9})")
_DOCUMENT_ID = re.compile(r"[0-9]{18}")
_RESULTS_PER_PAGE = 10
_MAX_SEARCH_PAGES = 4
_MAX_BYTES = 4_000_000
_SOURCE_ERRORS = (OSError, ValueError, HTTPException, RecursionError)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _action(action, parameters, referer, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    body = urlencode({"actionId": action, "paramData": json.dumps(parameters, ensure_ascii=False)}).encode()
    request = Request(
        _ORIGIN + "/action.do",
        data=body,
        headers={
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": _ORIGIN,
            "Referer": referer,
            "User-Agent": "LandQA/1.0",
            "X-Requested-With": "XMLHttpRequest",
        },
    )
    with build_opener(_NoRedirect()).open(request, timeout=min(4, remaining)) as response:
        if response.headers.get_content_type() != "application/json":
            raise ValueError("Unexpected tax law response type")
        data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError("Tax law response is too large")
    envelope = json.loads(data)
    contents = envelope.get("data") if isinstance(envelope, dict) and envelope.get("status") == "SUCCESS" else None
    result = contents.get(action) if isinstance(contents, dict) else None
    if not isinstance(result, dict):
        raise ValueError("Missing tax law response")
    return result


def _candidates(results, number, agency, date):
    rows = results.get("body")
    if not isinstance(rows, list):
        return {}
    expected = case_key(agency + number)
    candidates = {}
    for row in rows[:_RESULTS_PER_PAGE]:
        document = row.get("dcm") if isinstance(row, dict) else None
        if not isinstance(document, dict) or document.get("NTST_DCM_CL_CD") != "09":
            continue
        document_id = document.get("DOC_ID")
        citation = document.get("NTST_DCM_DSCM_CNTN")
        issued = _published_date(document.get("DCM_RGT_DTM_S"))
        if not isinstance(document_id, str) or not _DOCUMENT_ID.fullmatch(document_id):
            continue
        if not isinstance(citation, str) or case_key(citation.replace("<!HS>", "").replace("<!HE>", "")) != expected:
            continue
        if issued and (not date or issued == date):
            candidates[document_id] = issued
    return candidates


def _case_identity(number, agency, date):
    if not isinstance(number, str) or not isinstance(agency, str):
        return None
    number = _key(number)
    agency = agency.strip()
    issued = _published_date(date)
    if not _DOCKET.fullmatch(number) or not agency or (date and not issued):
        return None
    return number, agency, issued


def _read_document(document_id, number, agency, date, deadline):
    official_url = _ORIGIN + "/pd/USEPDA002P.do?" + urlencode({"ntstDcmId": document_id})
    payload = _action(_DETAIL_ACTION, {"dcmDVO": {"ntstDcmId": document_id}}, official_url, deadline)
    metadata = payload.get("dcmDVO")
    if not isinstance(metadata, dict) or metadata.get("ntstDcmId") != document_id or metadata.get("ntstDcmClCd") != "09":
        return None
    document = read_taxlaw_original(payload, number=number, agency=agency, date=date)
    return dict(document, official_url=official_url) if document else None


def read_taxlaw_document(document_id, number, agency, date):
    """Read a known official document and still verify its court citation."""
    identity = _case_identity(number, agency, date)
    if not identity or not isinstance(document_id, str) or not _DOCUMENT_ID.fullmatch(document_id):
        return None
    try:
        return _read_document(document_id, *identity, monotonic() + 4)
    except _SOURCE_ERRORS:
        return None


def _search_candidates(parameters, identity, deadline):
    number, agency, issued = identity
    candidates = {}
    for page in range(1, _MAX_SEARCH_PAGES + 1):
        try:
            results = _action(_SEARCH_ACTION, dict(parameters, startCount=page), _SEARCH_PAGE, deadline)
        except _SOURCE_ERRORS:
            return {}, "search_unavailable"
        candidates.update(_candidates(results, number, agency, issued))
        rows = results.get("body")
        if not isinstance(rows, list):
            return {}, "search_unavailable"
        if len(rows) < _RESULTS_PER_PAGE or (issued and candidates):
            return candidates, "ok" if candidates else "no_exact_match"
    return {}, "search_limit"


def inspect_taxlaw_original(number, agency, date):
    """Return an exact original and an audit status, including source failures."""
    identity = _case_identity(number, agency, date)
    if not identity:
        return None, "invalid_identity"
    number, agency, issued = identity
    date_filter = issued.replace("-", "")
    parameters = {
        "viewCount": _RESULTS_PER_PAGE,
        "schDtBase": "DCM_RGT_DTM",
        "bltnStrtDt": date_filter,
        "bltnEndDt": date_filter,
        "collectionName": "precedent,precedent_gr",
        "dcmClCdCtl": ["001_09"],
        "exclVcbCtl": [],
        "ntstTlawClCdList": [],
        "sortField": "DCM_RGT_DTM/DESC",
    }
    deadline = monotonic() + 8
    candidates, status = _search_candidates(dict(parameters, icldVcbCtl=[number]), identity, deadline)
    if status in {"no_exact_match", "search_limit"}:
        formatted = "-".join(_DOCKET.fullmatch(number).groups())
        candidates, fallback_status = _search_candidates(dict(parameters, icldVcbCtl=[formatted]), identity, deadline)
        if fallback_status != "no_exact_match":
            status = fallback_status
    if not candidates:
        return None, status
    if len(set(candidates.values())) > 1:
        return None, "ambiguous_match"
    failed = False
    for document_id, candidate_date in candidates.items():
        try:
            document = _read_document(document_id, number, agency, candidate_date, deadline)
        except _SOURCE_ERRORS:
            failed = True
            continue
        if document:
            return document, "ok"
    return None, "detail_unavailable" if failed else "no_verified_body"


def find_taxlaw_original(number, agency, date):
    """Look up a cited judgment without accepting an approximate docket match."""
    document, _status = inspect_taxlaw_original(number, agency, date)
    return document
