"""Select official legal sources to check for a cadastral question."""

import re
from dataclasses import dataclass

from building_regularization import regularization_question, regularization_statutes
from landqa import ANCESTOR_TOPIC, ancestor_reference, contextualize, inferred_topics, keyword_view, topics


@dataclass(frozen=True)
class StatuteQuery:
    name: str
    article: str
    reason: str


@dataclass(frozen=True)
class OrdinanceQuery:
    title: str
    keywords: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class LawPlan:
    statutes: tuple[StatuteQuery, ...] = ()
    ordinances: tuple[OrdinanceQuery, ...] = ()
    notes: tuple[str, ...] = ()


CADASTRAL = "공간정보의 구축 및 관리 등에 관한 법률"
CADASTRAL_DECREE = CADASTRAL + " 시행령"
CADASTRAL_RULES = CADASTRAL + " 시행규칙"
SPATIAL_DATA_RULE = "국가공간정보센터 운영규정"
PLANNING = "국토의 계획 및 이용에 관한 법률"
PLANNING_DECREE = PLANNING + " 시행령"
FARM = "농지법"
FARM_DECREE = FARM + " 시행령"
FOREST = "산지관리법"
BUILDING = "건축법"
BUILDING_DECREE = BUILDING + " 시행령"
REGISTRATION = "부동산등기법"
RENEWABLE = "재생에너지 개발ㆍ이용ㆍ보급 촉진법"

CADASTRAL_ARTICLES = {
    "신규등록": ("77", "63", "신규등록 신청 요건"),
    "등록전환": ("78", "64", "등록전환을 신청할 수 있는 사유"),
    "분할": ("79", "65", "토지분할 신청과 인허가의 관계"),
    "합병": ("80", "66", "합병할 수 없는 등기·필지 상태와 예외"),
    "지목변경": ("81", "67", "지목변경 사유와 신청"),
    "등록사항정정": ("84", "82", "지적공부 정정 신청과 직권정정 요건"),
    "바다로된토지": ("82", "68", "바다로 된 토지의 등록말소"),
    "축척변경": ("83", "69", "축척변경 대상과 절차"),
    "도시개발사업": ("86", "83", "사업시행자의 토지이동 신청 특례"),
}
DOCUMENT_ARTICLES = {
    "신규등록": "81",
    "등록전환": "82",
    "분할": "83",
    "지목변경": "84",
    "등록사항정정": "93",
}

BUILDING_ORDINANCE = OrdinanceQuery(
    "건축 조례",
    ("건축물이 있는 대지의 분할제한", "대지의 분할제한", "대지분할제한", "대지의 분할", "분할제한면적"),
    "건축물이 있는 대지에 적용되는 지자체별 분할제한면적",
)
ROAD_ORDINANCE = OrdinanceQuery(
    "건축 조례",
    ("도로의 지정", "대지와 도로의 관계", "사실상의 통로", "도로의 위치 지정"),
    "사실상 통로 등을 도로로 지정하는 지역 기준",
)
PLANNING_ORDINANCE = OrdinanceQuery(
    "도시계획 조례",
    ("토지분할허가기준", "토지분할 제한", "토지의 분할", "토지분할", "개발행위허가의 기준", "개발행위허가의 일반적 기준"),
    "해당 지역의 토지분할과 개발행위허가 세부 기준",
)

AGRICULTURAL_LAND = r"농지|논|밭|과수원|경지정리|농업생산기반정비사업|전답"
FOREST_LAND = r"산지|임야|보전산지|산림"
ROAD_ISSUE = r"맹지|접도|도로접면|도로에?접|도로가?없|도로지정|통행로|진입로|사실상도로"
EXPLICIT_LAWS = {
    "공간정보의구축및관리등에관한법률": CADASTRAL,
    "공간정보관리법": CADASTRAL,
    "국가공간정보센터운영규정": SPATIAL_DATA_RULE,
    "국토의계획및이용에관한법률": PLANNING,
    "국토계획법": PLANNING,
    "농지법": FARM,
    "산지관리법": FOREST,
    "산지법": FOREST,
    "건축법": BUILDING,
    "부동산등기법": REGISTRATION,
}


def plan_laws(question: str, history=(), *, today=None) -> LawPlan:
    """Choose candidate articles, leaving applicability to the retrieved text and facts."""
    regularization = regularization_question(question, history)
    if regularization:
        return LawPlan(tuple(StatuteQuery(*item) for item in regularization_statutes(regularization, today=today)))
    value = keyword_view(contextualize(question, history))
    if re.search(r"파일분할|압축분할|주식분할|재산분할|기업합병|회사합병|법인합병|흡수합병", value):
        if not re.search(r"토지|필지|지목|지번|등기원인", value):
            return LawPlan()

    explicit_topics = topics(value)
    selected = explicit_topics or inferred_topics(value)
    if len(selected) > 1 and not explicit_topics:
        return LawPlan()

    checks = []
    ordinances = []
    statutes = []
    details = []

    def include(name, article, reason, *, priority=False):
        supplement = name.endswith((" 시행령", " 시행규칙")) and not priority
        (details if supplement else statutes).append(StatuteQuery(name, article, reason))

    for alias, name in EXPLICIT_LAWS.items():
        for match in re.finditer(alias + r"(시행령|시행규칙)?제?(\d{1,3})조(?:의(\d{1,2}))?", value):
            suffix, number, sub = match.groups()
            article = f"{number}-{sub}" if sub else number
            include(name + (" " + suffix if suffix else ""), article, "질문에 입력한 조문", priority=True)

    if ANCESTOR_TOPIC in selected:
        include(CADASTRAL, "76", "상속인의 피상속인 토지 관련 지적전산자료 신청 및 사전 심사 예외")
        include(CADASTRAL_DECREE, "62", "지적전산자료 이용·활용 신청 및 자료 제공 절차")
        include(SPATIAL_DATA_RULE, "13", "상속인 또는 대리인의 민원용 지적전산자료 신청과 제출 서류")
        reference = ancestor_reference(value)
        substitution = {"ancestor-faq-16", "ancestor-faq-17", "ancestor-faq-18"}
        if reference in substitution | {"ancestor-old-inheritance", "ancestor-inheritance-rank",
                                        "ancestor-faq-08", "ancestor-faq-12", "ancestor-faq-21"}:
            include("민법", "1000", "법정상속인의 순위")
        if reference in substitution:
            include("민법", "1001", "대습상속인의 지위와 요건")
        if reference in {"ancestor-inheritance-rank", "ancestor-faq-25", "ancestor-faq-36"}:
            include("민법", "1003", "배우자의 상속순위")
        if reference == "ancestor-faq-12":
            include("민법", "1042", "상속포기의 소급효")

    cadastral = [topic for topic in selected if topic in CADASTRAL_ARTICLES]
    survey_fee = re.search(r"(?:측량|연접지).*(?:수수료|비용|감면)|(?:수수료|비용).*(?:측량|연접지)", value)
    fee_requested = re.search(r"수수료|신청비용|비용", value)
    if fee_requested and not (survey_fee or explicit_topics) and re.search(r"근저당|은행|대출", value):
        return LawPlan(tuple(statutes))
    fee = survey_fee or (cadastral and fee_requested)
    if fee:
        rule = "116" if survey_fee else "115"
        subject = "지적측량수수료 산정기준" if survey_fee else "지적공부 정리 신청 수수료와 별표 12"
        return LawPlan((
            StatuteQuery(CADASTRAL, "106", "지적 관련 수수료의 법적 근거"),
            StatuteQuery(CADASTRAL_RULES, rule, subject),
        ))

    for topic in cadastral:
        law, decree, reason = CADASTRAL_ARTICLES[topic]
        include(CADASTRAL, law, reason)
        include(CADASTRAL_DECREE, decree, reason)
    if "분할" in selected and re.search(r"분할선|분할경계|경계선|관통", value):
        include(CADASTRAL_DECREE, "55", "분할할 때 지상 경계를 정하는 기준과 건축물 관련 예외")
    if re.search(r"서류|준비물|첨부|제출", value):
        for topic in cadastral:
            if topic in DOCUMENT_ARTICLES:
                include(CADASTRAL_RULES, DOCUMENT_ARTICLES[topic], f"{topic} 신청 시 첨부하는 서류")

    split = "분할" in selected
    land_use = "지목변경" in selected
    farmland = bool(re.search(AGRICULTURAL_LAND, value)) or (
        land_use and bool(re.search(r"(?:^|[\s,·])(?:전|답)\s*(?:→|->|에서|을|를)?\s*(?:대|공장용지|도로)(?:[\s,·]|$)", question))
    )
    forestland = bool(re.search(FOREST_LAND, value))
    road = bool(re.search(ROAD_ISSUE, value))
    conversion = re.search(r"전용|형질변경|성토|절토|포장|택지조성|부지조성", value)
    housing = re.search(r"신축|재축|건축허가|건축신고|주택건축|집짓|집지으|집지을", value)
    development = housing or re.search(r"개발행위|형질변경|성토|절토|택지조성|부지조성", value)
    existing_building = re.search(r"건축물|건물|기존주택|대지|최소분할면적|분할제한면적", value)
    building_division = split and (existing_building or road or not (farmland or forestland or housing))
    land_use_location = split or land_use or bool(development)

    if farmland and (split or value == "농지법"):
        include(FARM, "22", "농업생산기반정비사업을 시행한 농지의 분할 제한과 예외")
        include(FARM_DECREE, "23", "농지의 개량·교환·분합 등 추가 분할 사유")
        checks.append("농업생산기반정비사업 시행 여부 및 분할 후 각 필지 면적을 확인하세요.")
    if farmland and (land_use or conversion or development or value == "농지법"):
        if re.search(r"전답과수원상호간|논에서밭|밭에서논|논을밭|밭을논|전에서답|답에서전", value):
            include(CADASTRAL_RULES, "84", "전·답·과수원 상호 간 지목변경 서류")
        else:
            include(FARM, "34", "농지전용 허가·협의 및 예외")
            if "농지전용신고" in value:
                include(FARM, "35", "농지전용신고로 처리할 수 있는 시설과 사유")
            if land_use or re.search(r"지목|대지로|농지를대지", value) or value == "농지법":
                include(FARM, "41", "농지를 전·답·과수원 외 지목으로 변경하는 경우의 제한")
            checks.append("농지전용 허가·신고 또는 관계 기관 협의 여부와 실제 이용 현황을 확인하세요.")

    if forestland and (conversion or development or land_use or value in ("산지관리법", "산지법")):
        if "일시사용" in value:
            include(FOREST, "15-2", "산지일시사용의 허가·신고 요건")
        else:
            include(FOREST, "14", "산지전용 허가 또는 변경허가 요건")
            include(FOREST, "15", "산지전용신고로 처리할 수 있는 범위")
        if land_use or value in ("산지관리법", "산지법"):
            include(FOREST, "21-3", "산지를 임야 외 지목으로 변경하는 경우의 제한")
        checks.append("산지 구분과 산지전용 또는 일시사용 허가·신고 내역을 확인하세요.")

    if building_division or value == "건축법" or "건축조례" in value:
        include(BUILDING, "57", "건축물이 있는 대지의 분할 제한")
        include(BUILDING_DECREE, "80", "지자체 조례로 정하는 대지 분할 규모의 범위")
        ordinances.append(BUILDING_ORDINANCE)
    if housing:
        article = "14" if "건축신고" in value else "11"
        include(BUILDING, article, "신축 등의 건축 인허가와 관련 인허가 의제")
    if road or housing:
        include(BUILDING, "44", "대지와 도로의 관계 및 접도 예외")
        if re.search(r"도로지정|사실상도로|통행로", value):
            include(BUILDING, "45", "건축법상 도로의 지정·폐지 또는 변경")
            ordinances.append(ROAD_ORDINANCE)
        checks.append("건축물 유무, 분할 후 대지와 건축법상 도로의 접면 길이를 확인하세요.")

    if split or development or "도시계획조례" in value or "군계획조례" in value:
        include(PLANNING, "56", "토지의 분할 또는 형질변경이 개발행위허가 대상인지 확인")
        include(PLANNING_DECREE, "51", "개발행위허가 대상의 구체적 범위")
        include(PLANNING_DECREE, "56", "개발행위허가 기준과 별표 1의2")
        ordinances.append(PLANNING_ORDINANCE)
    if re.search(r"태양광|풍력|재생에너지|발전시설", value) and re.search(r"이격거리|거리제한|주거이격", value):
        include(RENEWABLE, "27-3", "재생에너지 발전설비 이격거리 설정 기준")
        include(RENEWABLE + " 시행령", "27-3", "발전설비 유형·대상 및 이격거리 기준")
    if land_use_location:
        checks.append("적용 여부를 판단할 때는 용도지역, 지목과 실제 이용 현황을 확인하세요.")

    if "합병" in selected and re.search(r"등기|합필|근저당|저당권|신탁", value):
        include(REGISTRATION, "37", "합필등기를 제한하는 권리")
        if re.search(r"동의|승낙|합병절차완료|합필특례", value):
            include(REGISTRATION, "38", "합병절차 후 새 권리 등기가 있는 경우의 합필 특례")
    if split and re.search(r"공유물분할|공유지분|공유자|공유토지", value):
        include("민법", "269", "공유물분할을 협의하거나 법원에 청구하는 절차")

    statutory = []
    names = set()
    seen = set()
    for spec in statutes + details:
        key = (spec.name, spec.article)
        if key in seen or (spec.name not in names and len(names) == 6):
            continue
        statutory.append(spec)
        names.add(spec.name)
        seen.add(key)
        if len(statutory) == 10:
            break
    return LawPlan(tuple(statutory), tuple(ordinances), tuple(checks))
