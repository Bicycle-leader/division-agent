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
_DOCKET = re.compile(r"[0-9]{2,4}[가-힣]{1,5}[0-9]{1,9}")
_DOCUMENT_ID = re.compile(r"[0-9]{18}")
_RESULTS_PER_PAGE = 10
_MAX_BYTES = 4_000_000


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


def find_taxlaw_original(number, agency, date):
    """Look up a cited judgment without accepting an approximate docket match."""
    if not isinstance(number, str) or not isinstance(agency, str):
        return None
    number = _key(number)
    agency = agency.strip()
    issued = _published_date(date)
    if not _DOCKET.fullmatch(number) or not agency or (date and not issued):
        return None
    parameters = {
        "startCount": 1,
        "viewCount": _RESULTS_PER_PAGE,
        "schDtBase": "DCM_RGT_DTM",
        "bltnStrtDt": "",
        "bltnEndDt": "",
        "collectionName": "precedent,precedent_gr",
        "dcmClCdCtl": ["001_09"],
        "icldVcbCtl": [number],
        "exclVcbCtl": [],
        "ntstTlawClCdList": [],
        "sortField": "DCM_RGT_DTM/DESC",
    }
    deadline = monotonic() + 8
    try:
        results = _action(_SEARCH_ACTION, parameters, _SEARCH_PAGE, deadline)
    except (OSError, ValueError, HTTPException, RecursionError):
        return None
    candidates = _candidates(results, number, agency, issued)
    if len(set(candidates.values())) > 1:
        return None
    for document_id, candidate_date in list(candidates.items())[:2]:
        official_url = _ORIGIN + "/pd/USEPDA002P.do?" + urlencode({"ntstDcmId": document_id})
        try:
            payload = _action(_DETAIL_ACTION, {"dcmDVO": {"ntstDcmId": document_id}}, official_url, deadline)
            metadata = payload.get("dcmDVO")
            if not isinstance(metadata, dict) or metadata.get("ntstDcmId") != document_id or metadata.get("ntstDcmClCd") != "09":
                continue
            document = read_taxlaw_original(payload, number=number, agency=agency, date=candidate_date)
        except (OSError, ValueError, HTTPException, RecursionError):
            continue
        if document:
            return dict(document, official_url=official_url)
    return None
