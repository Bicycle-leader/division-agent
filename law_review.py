"""Attach official, date-stamped legal evidence to the historical analysis."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
import re
import unicodedata
from urllib.parse import quote

from building_regularization import ACT as REGULARIZATION_ACT, DECREE as REGULARIZATION_DECREE, START as REGULARIZATION_START
from buan_ordinance import BUAN, BUAN_IN_QUESTION, BUAN_PLACE
from law_registry import LawRegistry, LawRegistryError
from law_topics import PLANNING_ORDINANCE, plan_laws

REGISTRY_URL = "https://www.law.go.kr/"
KOREA = timezone(timedelta(hours=9))
LOOKUPS = ThreadPoolExecutor(max_workers=6, thread_name_prefix="landqa-law")
REGION = (
    r"서울특별시|서울시|서울|부산광역시|부산|대구광역시|대구|인천광역시|인천|광주광역시|광주|"
    r"대전광역시|대전|울산광역시|울산|세종특별자치시|세종시|세종|경기도|경기|"
    r"강원특별자치도|강원도|강원|충청북도|충북|충청남도|충남|전북특별자치도|전라북도|전북|"
    r"전라남도|전남|경상북도|경북|경상남도|경남|제주특별자치도|제주도|제주"
)
LOCALITY = r"[가-힣]{1,10}[시군구]"
PLACE = rf"(?:{REGION})(?: {LOCALITY}){{0,2}}|{LOCALITY}(?: {LOCALITY})?"


def select_jurisdiction(question, jurisdiction):
    provided = " ".join(unicodedata.normalize("NFKC", jurisdiction).split())
    if provided:
        if re.fullmatch(PLACE, provided):
            return provided
        return BUAN if re.fullmatch(BUAN_PLACE, provided) else ""
    # A detached province+district is safe to use as a place hint. A parcel
    # address or free-form question never goes to the registry.
    normalized = unicodedata.normalize("NFKC", question)
    candidates = set(re.findall(rf"(?<![가-힣])((?:{REGION}) {LOCALITY}(?: {LOCALITY})?)(?![가-힣0-9])", normalized))
    if candidates:
        return candidates.pop() if len(candidates) == 1 else ""
    return BUAN if BUAN_IN_QUESTION.search(normalized) else ""


def article_link(name, number):
    base, _, sub = str(number).partition("-")
    article = f"제{base}조" + (f"의{sub}" if sub else "")
    path = quote("".join(name.split()), safe="")
    return {"label": f"{name} {article}",
            "url": REGISTRY_URL + quote("법령") + f"/{path}/" + quote(article)}


def review_law(question, history=(), jurisdiction="", *, registry=None, attachment=None):
    checked_on = registry.today if registry is not None else datetime.now(KOREA).date()
    plan = plan_laws(question, history, today=checked_on)
    ordinances = plan.ordinances
    exact_articles = ()
    if attachment:
        if PLANNING_ORDINANCE not in ordinances:
            ordinances += (PLANNING_ORDINANCE,)
        if attachment["direct"] or PLANNING_ORDINANCE not in plan.ordinances:
            exact_articles = tuple(source["article_number"] for source in attachment["sources"] if source["article_number"])
    result = {"status": "not_applicable", "sources": [], "notes": list(plan.notes),
              "registry_url": REGISTRY_URL}
    if not (plan.statutes or ordinances):
        return result

    place = select_jurisdiction(question, jurisdiction)
    if place:
        result["jurisdiction"] = place
    if ordinances and not place:
        result["notes"].append("관할 조례 확인에는 소재 시·군·구가 필요합니다. 예) 전북특별자치도 부안군")

    if registry is None:
        registry = LawRegistry(today=checked_on)
    if not registry.configured:
        result["status"] = "unavailable"
        result["notes"].insert(0, "국가법령정보센터 API 인증키가 설정되지 않아 현행 조문과 시행일을 조회할 수 없습니다.")
        result["candidates"] = [article_link(q.name, q.article) for q in plan.statutes]
        return result

    statutes = defaultdict(dict)
    for item in plan.statutes:
        statutes[item.name][str(item.article)] = item.reason

    jobs = []
    for name, articles in statutes.items():
        jobs.append((LOOKUPS.submit(registry.statutes, name, tuple(articles)), name, articles))
    if place:
        for item in ordinances:
            options = {"article_numbers": exact_articles} if exact_articles and item == PLANNING_ORDINANCE else {}
            jobs.append((LOOKUPS.submit(registry.ordinance, item.title, place, item.keywords, **options),
                         f"{place} {item.title}", item.reason))

    done, pending = wait([future for future, _, _ in jobs], timeout=9)
    for future in pending:
        future.cancel()

    sources, missing, candidates = [], [], []
    api_failed = False
    for future, name, selection in jobs:
        try:
            found = future.result() if future in done else []
        except LawRegistryError:
            api_failed = True
            found = []
        if isinstance(selection, dict):
            if name in {REGULARIZATION_ACT, REGULARIZATION_DECREE}:
                found = [source for source in found if source.get("effective_on", "") >= REGULARIZATION_START.isoformat()]
            matched = {str(source["article_number"]): source for source in found}
            for number, reason in selection.items():
                if number in matched:
                    sources.append({**matched[number], "relevance": reason})
                else:
                    candidate = article_link(name, number)
                    missing.append(candidate["label"])
                    candidates.append(candidate)
        elif found:
            sources.extend({**source, "relevance": selection} for source in found)
            if exact_articles and name == f"{place} {PLANNING_ORDINANCE.title}":
                returned = {source["article_number"] for source in found}
                missing.extend(article_link(name, number)["label"] for number in exact_articles if number not in returned)
        else:
            missing.append(name)

    if api_failed:
        result["notes"].append("공식 API 응답을 확인하지 못했습니다. 인증키의 승인 범위와 호출 환경을 확인하세요.")
    if pending:
        result["notes"].append("일부 공식 조회가 제한 시간 안에 완료되지 않았습니다.")
    if missing:
        result["notes"].append("이번 조회에서 확인하지 못한 근거 · " + ", ".join(dict.fromkeys(missing)))
    if candidates:
        result["candidates"] = candidates
    result["sources"] = list({(s["title"], s["article"]): s for s in sources}.values())
    if sources:
        result["checked_on"] = checked_on.isoformat()
        if missing:
            result["status"] = "partial"
        elif ordinances and not place:
            result["status"] = "needs_scope"
        else:
            result["status"] = "verified"
    else:
        result["status"] = "unavailable" if jobs else "needs_scope"
    return result
