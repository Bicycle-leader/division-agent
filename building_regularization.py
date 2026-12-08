"""Answers anchored to the published editions of the building regularization law."""

from datetime import date, datetime, timedelta, timezone
import re
import unicodedata


TOPIC = "특정건축물 양성화"
ACT = "특정건축물 정리에 관한 특별조치법"
DECREE = ACT + " 시행령"
START = date(2026, 12, 17)
LAST_DAY = date(2028, 6, 16)
SEOUL_TIME = timezone(timedelta(hours=9))
ACT_URL = "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=286993&efYd=20261217"
DECREE_URL = "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=292483&efYd=20261217"
OLD_ACT_URL = "https://www.law.go.kr/lsInfoP.do?lsiSeq=142087"
OLD_DECREE_URL = "https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=150322"

_DIRECT = re.compile(r"특정건축물|건축물양성화(?:특별)?법|법률제?(?:21820|11930|12649|12248)호|대통령령제?(?:36922|25100)호")
_BUILDING = re.compile(r"건축|건물|주택|근생|근린생활시설|다가구|다세대|빌라|옥탑|대수선|증축|방쪼개기|용도변경|무허가|사용승인|준공")
_REGULARIZATION = re.compile(r"양성화|합법화|적법화|(?:불법|위반|무허가).{0,12}특별(?:조치)?법")
_POST_APPROVAL = re.compile(r"양성화(?:이후|후|뒤).{0,20}(?:지목변경|분할|합병|건축물대장|등기)")
_LAND_CHANGE = re.compile(
    r"토지(?:이동|분할|합병)|(?:필지|대지|농지|임야|맹지)(?:의|를|를두개로|를둘로)?(?:분할|합병)|"
    r"지목변경|등록전환|신규등록|등록사항정정|농지전용|산지전용|조상땅|경계복원|지적측량|근저당|신탁등기|연접지|경지정리|"
    r"(?:분할|합병)(?:신청|허가|절차|비용|수수료|구비서류|서류|준비물)"
)
_FOLLOWUP = re.compile(
    r"신고|접수|신청|서류|어디|언제|지금|현재|기한|기간|시행|마감|대상|사용승인|심의|다세대|다가구|단독(?:주택)?|"
    r"근생|주거|면적|제곱미터|\d+m2|평인|완공|준공|증축|대수선|\d{4}년|과태료|이행강제금|주차|피난|방화|"
    r"소방|조례|보전산지|개발제한|소유|정비구역|법조문|제\d+조|부칙|용도변경|건축물대장|지원센터"
)
_OLD = re.compile(
    r"11930호|12248호|12649호|25100호|구특정건축물|구법|종전법|과거법|2013년(?:제정|공포)|"
    r"201[45](?:년)?(?:의|과|와|에시행(?:된)?)?(?:당시|옛|예전|현행|양성화|특정건축물|정리법|특별법|신고기간|신청기간|면적기준|기준|2026)|"
    r"(?:특정건축물정리법|특별조치법|양성화제도|특정건축물양성화)(?:의)?201[45](?:년(?!에|완공|준공|지은|건축|증축)|$)"
)
_CURRENT = re.compile(r"2026년|21820호|36922호|지금|요즘|현재|재신청|다시|차이|비교|새법|신법|신설")


def _compact(text):
    return re.sub(r"[^0-9a-z가-힣]", "", unicodedata.normalize("NFKC", text).lower())


def _direct(value):
    return bool(_DIRECT.search(value) or _POST_APPROVAL.search(value) or (
        _REGULARIZATION.search(value) and (_BUILDING.search(value) or re.fullmatch(r"양성화(?:법|특별법)?", value))
    ))


def regularization_question(question, history=()):
    """Recognize explicit questions and elicited facts about the active building topic."""
    value = _compact(question)
    if _direct(value):
        return question
    if not value or _LAND_CHANGE.search(value) or not _FOLLOWUP.search(value):
        return ""
    for item in reversed(history):
        previous = _compact(item["question"])
        if _direct(previous):
            qualifier = "2014년 당시 " if _OLD.search(previous) and not _CURRENT.search(previous) else ""
            return qualifier + TOPIC + " " + question
        if _LAND_CHANGE.search(previous):
            break
    return ""


DEFINITION = (
    "특정건축물은 건축허가·신고 없이 건축하거나 대수선한 건축물, 허가·신고 후 사용승인을 받지 못한 건축물, "
    "용도변경 허가·신고 없이 용도를 바꾼 건축물을 말합니다. 주거용 특정건축물은 연면적 중 주거용 비율이 50% 이상이어야 합니다."
)
SCOPE = (
    "2023년 12월 31일 당시 사실상 완공된 주거용 특정건축물이 대상입니다. "
    "다세대주택은 세대당 전용 85㎡ 이하, 다가구주택은 연면적 660㎡ 이하, 그 밖의 단독주택은 연면적 165㎡ 이하입니다. "
    "다가구가 아닌 단독주택의 연면적이 165㎡ 초과 330㎡ 이하이면 관할 조례에서 정한 범위를 확인합니다. "
    "면적 산정에는 사용승인을 받지 못한 증축·대수선 부분도 포함합니다."
)
COMMERCIAL = (
    "근린생활시설로 허가받은 건축물은 제3조제1항제1호 또는 제2호의 주택 유형과 면적을 충족하고, "
    "2023년 12월 31일 이전부터 사실상 주택으로 사용한 경우 대상이 될 수 있습니다. "
    "근생주택과 세대·가구·호수를 늘린 대수선은 피난·방화·마감재료와 소방시설 기준을 준수해야 합니다."
)
EXCLUSIONS = (
    "도시·군계획시설 부지, 접도구역, 보전산지, 지정된 상습재해구역·환경정비구역 등은 적용에서 제외됩니다. "
    "개발제한구역·군사시설 보호구역은 지정 전에 건축·대수선한 경우 등에 예외가 있으며, "
    "도시개발구역·정비구역은 해당 사업에 지장이 없는 경우에 예외가 있습니다. "
    "종전 특별법으로 사용승인서를 받은 뒤 소유권이 바뀌지 않은 건축물도 제외됩니다."
)
REPORT = "건축주 또는 소유자가 건축사가 작성한 설계도서와 현장조사서를 첨부해 관할 시·군·구 등 지자체에 신고합니다. 대통령령에서 정한 국가시책사업은 관할 기관의 현장조사서로 신고를 갈음할 수 있습니다."
DOCUMENTS = (
    "시행령 별지 제1호서식 신고서에 건축사가 작성한 설계도서(배치도·평면도·입면도·단면도)와 별지 제2호서식 현장조사서, "
    "대지 범위 및 그 대지의 소유권이나 사용권을 증명하는 서류를 첨부합니다. 건축법상 전자정보처리시스템으로도 제출할 수 있습니다."
)
APPROVAL = (
    "관할 기관은 대지 권리, 도로와 대지 기준, 구조안전·위생·방화 및 일조권 등 제6조의 요건을 확인합니다. "
    "요건에 맞으면 신고를 받은 날부터 30일 이내에 지방건축위원회 심의를 거쳐 사용승인서를 발급합니다. "
    "해당 법의 도로 최소 너비 기준은 3m이며, 시행령에 따라 소방에 지장이 없다고 인정되면 일부 도로·건축선 기준에 예외를 적용할 수 있습니다."
)
RIGHTS = (
    "자기 소유 대지, 사용승낙을 받은 타인 대지, 집합건물 공용부분 변경 결의를 증명한 경우, "
    "관계 법률에 따라 처분 등이 제한되지 않은 국유지·공유지가 제6조제1항제1호의 검토 대상입니다."
)
PARKING = (
    "사용승인으로 부설주차장 기준에 미달하면 추가 설치 의무가 원칙적으로 면제됩니다. "
    "세대·가구·호수를 늘린 대수선과 근생주택은 주차장을 설치하거나 설치비를 납부하는 것이 원칙입니다. "
    "전세사기피해자가 매수한 피해주택과 관할 조례로 정한 완화·면제에 관한 별도 규정이 있습니다."
)
FINES = (
    "이행강제금 부과 이력이 없거나 부과 후 추가 위반 내용이 있으면 원칙적으로 이행강제금 5회분에 해당하는 과태료를 부과합니다. "
    "종전 위반으로 이행강제금이 부과된 적이 있고 5회 미만이면 법 제9조제2항에 따라 5회분에서 이미 납부한 이행강제금을 뺍니다. "
    "기존 이행강제금이 5회 이상 부과됐고 추가 위반 내용이 없으면 이 특별법에 따른 추가 과태료 부과 대상에 해당하지 않습니다. "
    "전세사기피해자가 매수한 피해주택에 대해서는 제9조제1항의 예외를 확인합니다. "
    "과태료·이행강제금 체납이 있는 경우에도 1년 안에 모두 납부하는 조건으로 사용승인서를 발급할 수 있습니다."
)
FILING_WINDOW = "신고기간은 2026년 12월 17일부터 2028년 6월 16일까지입니다."
WINDOW = FILING_WINDOW + " 만료 전에 신고가 접수된 대상건축물에는 만료 후에도 이 법을 적용합니다."
HISTORY = "2014년 제도는 신고기간이 2014년 1월 17일부터 12월 16일까지였고, 유효기간은 2015년 1월 16일까지였습니다."

_SOURCES = {
    "purpose": (ACT, "1", "법률의 목적", "특정건축물을 선별해 사용을 승인하고 국민의 재산권을 보호하는 제도입니다."),
    "definition": (ACT, "2", "특정건축물과 주거용 비율", DEFINITION),
    "scope": (ACT, "3", "적용 대상·면적·제외 구역", SCOPE + " " + EXCLUSIONS),
    "report": (ACT, "4", "신고 주체와 관할 기관", REPORT),
    "center": (ACT, "5", "특정건축물 지원센터", "지자체는 특정건축물 지원센터를 설치·운영할 수 있으며 세부 사항은 해당 지자체 조례로 정합니다."),
    "approval": (ACT, "6", "사용승인 요건", APPROVAL + " " + RIGHTS),
    "parking": (ACT, "7", "부설주차장 특례", PARKING),
    "correction": (ACT, "8", "시정명령 등", "관할 기관은 대상건축물에 대해 시정을 명하거나 특별법에 따른 신고를 하게 하는 등 필요한 조치를 합니다."),
    "fines": (ACT, "9", "과태료 산정", FINES),
    "period": (ACT, "", "부칙 제1조부터 제4조", "2026년 12월 17일부터 18개월간 시행합니다. 만료 전에 접수된 대상건축물에는 유효기간 이후에도 적용합니다. 조례로 단독주택 면적을 정하지 않은 지역에는 기본 기준이 적용됩니다."),
    "decree-purpose": (DECREE, "1", "시행령의 목적", "특별법에서 위임한 사항과 시행에 필요한 사항을 규정합니다."),
    "exclusive-area": (DECREE, "2", "다세대주택의 전용면적", "다세대주택의 세대당 전용면적은 「주택법」 제2조제6호 후단에 따라 산정한 주거전용면적입니다."),
    "decree-zones": (DECREE, "3", "상습재해구역 또는 환경정비구역", "상습 침수 피해나 생활환경 정비 필요 등의 요건을 갖춘 지역은 지방의회의 동의를 받아 지정할 수 있습니다. 관계 법률에 따라 이미 지정된 지역에는 별도 간주 규정이 있습니다."),
    "filing": (DECREE, "4", "신고기간", FILING_WINDOW),
    "national-project": (DECREE, "5", "국가시책사업의 범위", "신고를 현장조사서로 갈음할 수 있는 사업은 농어촌정비법상 생활환경정비사업 또는 자연재해대책법상 재해복구계획에 의한 재해복구사업입니다."),
    "procedure": (DECREE, "6", "신고 등", DOCUMENTS),
    "fire-access": (DECREE, "7", "소방에 지장이 없다고 인정되는 대상건축물", "관할 소방본부장 또는 소방서장과 협의하는 기준입니다. 너비 4m 이상 도로 경계선에서 30m 이내, 다른 시설물 등에 설치된 소화전에서 20m 이내, 건축할 수 없는 공지와 접한 대지의 건축물 등은 조문 요건에 따라 검토합니다."),
    "conditional": (DECREE, "8", "조건부 사용승인", "과태료 또는 이행강제금 완납을 조건으로 사용승인서를 발급할 때에는 납부 조건과 이행기한을 해당 건축물대장에 기록합니다."),
}
_FOLLOWUPS = (
    "특정건축물 양성화 신청 기간과 구비서류는 무엇인가요?",
    "특정건축물 양성화 대상 건축물의 용도와 면적 기준은 무엇인가요?",
    "특정건축물 양성화 사용승인에 필요한 기준은 무엇인가요?",
    "특정건축물 양성화 과태료와 이행강제금은 어떻게 계산하나요?",
)


def _today(today):
    return today if today is not None else datetime.now(SEOUL_TIME).date()


def _selected(value):
    """Select summaries in priority order and include multiple explicit intents."""
    rules = (
        (r"과태료|이행강제금|체납|벌금|분납|얼마내", "fines"),
        (r"주차|차고|전세사기", "parking"),
        (r"제외|개발제한구역|그린벨트|군사기지|군사시설|접도구역|보전산지|상습재해|환경정비|도시개발구역|정비구역|재개발구역|도시계획시설|군계획시설|소유권변동|종전승인", "exclusion"),
        (r"근생|근린생활시설|상가주택|무단용도변경|방쪼개기|세대수증가|호수증가|가구수증가", "commercial"),
        (r"건축물대장|지목변경|토지분할|대지분할|토지합병|등기", "records"),
        (r"법률|법령|유효기간|시행일|시행시기|언제부터|언제까지|신고기한|신청기한|신고기간|신청기간|접수기간|마감|지금.{0,10}(?:신고|신청|접수)|접수중|부칙", "period"),
        (r"신고서|신고절차|신청절차|접수절차|신고방법|신청방법|어디.{0,8}(?:신고|신청|접수)|구비서류|제출서류|필요서류|뭘내|준비물|서류|현장조사서|설계도서|세움터|전자접수", "report"),
        (r"국가시책|재해복구사업|생활환경정비사업", "national-project"),
        (r"소화전|소방에지장|소방예외|도로너비", "fire-access"),
        (r"조건부", "conditional"),
        (r"사용승인|승인요건|승인기준|심의|위원회|피난|방화|소방|접도|일조|도로|조건부|처리기간|며칠", "approval"),
        (r"대지권|사용승낙|공용부분|대지소유|타인소유|국유지|공유지", "rights"),
        (r"지원센터", "center"),
        (r"시정명령|철거명령", "correction"),
        (r"대상|면적|\d+m2|세대당|단독주택|다가구|다세대|주거용|완공|준공|조례|증축|아파트|오피스텔", "scope"),
        (r"정의|뜻|의미|무엇(?:이|인가)|뭐(?:예요|야)", "definition"),
    )
    explicit = {"1": "purpose", "2": "definition", "3": "scope", "4": "report", "5": "center",
                "6": "approval", "7": "parking", "8": "correction", "9": "fines"}
    decree = {"1": "decree-purpose", "2": "exclusive-area", "3": "decree-zones", "4": "filing", "5": "national-project",
              "6": "procedure", "7": "fire-access", "8": "conditional"}
    # Section numbers refer to their named edition when the prompt explicitly names it.
    articles = () if "부칙" in value else re.findall(r"(?:(시행령))?제([1-9])조(?!의\d)", value)
    selected = [mapping[number] for intent, number in articles
                if number in (mapping := decree if intent else explicit)]
    if "시행령" in value and not selected:
        selected.extend(("filing", "procedure"))
    selected.extend(key for pattern, key in rules if re.search(pattern, value))
    return tuple(dict.fromkeys(selected)) or ("scope", "report")


def _source_keys(selected):
    references = {
        "scope": ("scope", "definition"), "exclusion": ("scope",),
        "commercial": ("scope", "approval", "parking"), "records": ("approval",),
        "rights": ("approval",), "fines": ("fines", "approval"),
        "report": ("report", "procedure"), "period": ("period", "filing", "report"),
    }
    keys = [key for intent in selected for key in references.get(intent, (intent,))]
    return tuple(dict.fromkeys((*keys, "period")))


def regularization_statutes(effective, *, today=None):
    """Plan registry queries only when the corresponding laws are effective."""
    value = _compact(effective)
    if not START <= _today(today) <= LAST_DAY or (_OLD.search(value) and not _CURRENT.search(value)):
        return ()
    return tuple((law, number, reason) for key in _source_keys(_selected(value))
                 for law, number, reason, _ in (_SOURCES[key],) if number)


def _source(key, when):
    law, number, heading, excerpt = _SOURCES[key]
    url = DECREE_URL if law == DECREE else ACT_URL
    if number:
        url += f"&joNo={int(number):04d}00&docType=JO"
    kind = "대통령령 제36922호" if law == DECREE else "법률 제21820호"
    if when > LAST_DAY:
        kind += " · 신고기간 종료"
    return {"doc": "building-official", "id": "building-2026-" + key,
            "title": law, "article": f"제{number}조 · {heading}" if number else heading,
            "kind": kind,
            "effective_on": START.isoformat(), "effective_basis": "시행 예정일" if when < START else "시행일",
            "excerpt": excerpt, "url": url}


def _historical_sources():
    return [
        {"doc": "building-official", "id": "building-2014-act", "title": ACT,
         "article": "제3조 및 부칙", "kind": "법률 제11930호 · 기간 만료", "effective_on": "2014-01-17",
         "excerpt": "2012년 12월 31일 당시 사실상 완공된 주거용 특정건축물을 대상으로 시행된 당시의 법률입니다.", "url": OLD_ACT_URL},
        {"doc": "building-official", "id": "building-2014-decree", "title": DECREE,
         "article": "제4조 및 부칙", "kind": "대통령령 제25100호 · 기간 만료", "effective_on": "2014-01-17",
         "excerpt": HISTORY, "url": OLD_DECREE_URL},
    ]


def _historical_reply():
    return {"topic": TOPIC, "basis": "building-special-act", "status": "matched", "answer": HISTORY,
            "review": ["2014년 시행 법률의 대상은 2012년 12월 31일 당시 사실상 완공된 일정 규모의 주거용 특정건축물이었습니다.",
                       "2026년 제정된 법률 제21820호는 2026년 12월 17일부터 별도 기준과 기간을 두고 시행됩니다."],
            "notes": [], "followups": list(_FOLLOWUPS), "sources": _historical_sources()}


def building_reply(effective, *, today=None):
    """Return dated, source-linked guidance without assuming an individual approval."""
    when = _today(today)
    value = _compact(effective)
    old = bool(_OLD.search(value))
    if old and not _CURRENT.search(value):
        return _historical_reply()

    if when < START:
        timing = "법률 제21820호는 2026년 12월 17일 시행 예정입니다. 신고는 시행일부터 2028년 6월 16일까지 할 수 있습니다."
    elif when > LAST_DAY:
        timing = "법률 제21820호의 신고기간은 2028년 6월 16일에 종료되었습니다. 만료 전에 신고가 접수된 대상건축물에는 계속 적용됩니다."
    else:
        timing = WINDOW

    selected = _selected(value)
    summaries = {key: source[3] for key, source in _SOURCES.items()}
    summaries.update(report="건축주 또는 소유자는 소재지 관할 지자체에 신고합니다. " + DOCUMENTS,
                     exclusion=EXCLUSIONS, commercial=COMMERCIAL, rights=RIGHTS,
                     records="특별법은 건축물 사용승인 절차를 정합니다. 사용승인 뒤 건축물대장의 정리 여부는 건축 담당부서에, "
                             "토지 지목변경이나 분할 요건은 지적 담당부서에 각각 확인합니다.")
    details = [summaries[key] for key in selected if key not in {"period", "filing"}]
    answer = timing + ("\n\n" + details.pop(0) if details else "")
    if old:
        details.insert(0, HISTORY)

    notes = []
    if {"scope", "commercial", "exclusion", "approval"}.intersection(selected):
        notes.append("개별 적용 여부는 소재지, 실제 완공·주거 사용 시점, 건축물 종류와 면적, 위반 내용으로 검토합니다.")
    if "scope" in selected or "parking" in selected or "조례" in value:
        notes.append("단독주택 면적 완화와 부설주차장 특례는 소재지 조례의 적용 여부를 확인해야 합니다.")
    sources = [_source(key, when) for key in _source_keys(selected)]
    if old:
        sources.extend(_historical_sources())
    return {"topic": TOPIC, "basis": "building-special-act", "status": "matched", "answer": answer,
            "review": details, "notes": notes, "followups": list(_FOLLOWUPS), "sources": sources}
