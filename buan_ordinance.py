"""Find evidence in the supplied edition of Buan's planning ordinance."""

from functools import lru_cache
import json
import re

from landqa import ROOT, clip, compact, contextualize, terms_for


BUAN = "전북특별자치도 부안군"
BUAN_PLACE = (r"(?:(?:전북특별자치도|전라북도|전북)\s*)?부안(?:읍|군(?:\s+(?:부안읍|주산면|동진면|행안면|계화면|보안면|"
              r"변산면|진서면|백산면|상서면|하서면|줄포면|위도면))?)?")
BUAN_IN_QUESTION = re.compile(
    r"(?<![가-힣])부안(?:군|읍)(?=$|[^가-힣0-9]|의|은|는|에|내|군계획|토지|분할|조례|개발행위|계획관리|자연녹지|경사도|건폐율|태양광)"
)
LOCAL_ORDINANCE = r"(?:부안(?:군|읍)?(?:군계획)?조례|군계획조례)"
NAMED_PLANNING = r"(?<![가-힣])([가-힣]{2,9}[군시])\s*(?:군|도시)\s*계획\s*조례"
EXPLICIT_ARTICLE = r"제(\d{1,3})조(?:의(\d{1,2}))?(?![0-9의])"
EXPLICIT_ANNEX = r"별표(\d{1,2})(?![0-9의])"
OTHER_LAW = (r"국계법|국토계획법|국토의계획및이용에관한법률|건축법|농지법|산지(?:법|관리법)|민법|부동산등기법|"
             r"공간정보(?:법|관리법|의구축및관리등에관한법률)|시행령|시행규칙|법제\d+조")
OTHER_ORDINANCE = r"(?:건축|경관|군세(?:감면)?|공유재산(?:관리)?|농지|산지|공동주택)조례"

SPLIT = r"분할(?!상속)|분필|쪼개|1650(?:m2|제곱미터)|바둑판식|택지식"
BUILD = r"건축|신축|증축|공장|창고|주택|펜션|숙박|음식점|근린생활시설"
SITE = r"형질변경|토석채취|경사도|입목축적|표고|성토|절토"
FACILITY = r"태양광|풍력|발전시설|폐차장|고물상|폐기물(?:재활용|처분)|공장이격"
LOCAL_STANDARD = r"분할허가기준|분할제한면적|분할면적|경사도|건폐율|용적률|이격거리"

SUBDIVISION = (
    "제24조는 녹지지역에서 관계 법령에 따른 허가·인가 없이 분할할 때 200㎡ 이상을 기준으로 합니다. "
    "제24조의2는 녹지·관리·농림·자연환경보전지역에서 관련 인허가를 받지 않았거나 기반시설이 없어 개발이 불가능한 "
    "토지를 대상으로 합니다. 이 조문이 적용될 때 도시외지역의 공유지분·매매에 의한 분할은 1,650㎡ 이상, "
    "이미 분할된 필지의 재분할은 소유권 이전일부터 1년 이상 경과가 기준입니다. "
    "제3호는 관계 인허가 없는 택지식·바둑판식 분할을 제한합니다."
)
ARTICLE_ANNEXES = {"19-3": "25", "20-2": "26", "56": "24"}
BUILDING_ZONES = (
    "제1종전용주거", "제2종전용주거", "제1종일반주거", "제2종일반주거", "제3종일반주거", "준주거",
    "중심상업", "일반상업", "근린상업", "유통상업", "전용공업", "일반공업", "준공업", "보전녹지", "생산녹지",
    "자연녹지", "보전관리", "생산관리", "계획관리", "농림", "자연환경보전", "자연취락",
)


@lru_cache(maxsize=1)
def _edition():
    data = json.loads((ROOT / "data" / "buan_ordinance.json").read_text(encoding="utf-8"))
    articles = {row["key"]: row for row in data["articles"]}
    annexes = {row["key"]: row for row in data["annexes"]}
    return data, articles, annexes


def _number(number, subnumber):
    return f"{int(number)}-{int(subnumber)}" if subnumber else str(int(number))


def _article_source(row, edition):
    main, _, sub = row["key"].partition("-")
    label = f"제{main}조" + (f"의{sub}" if sub else "")
    if row["heading"]:
        label += f"({row['heading']})"
    return _source(row, edition, label, row["key"])


def _source(row, edition, label, number="", *, kind="ordinance-attachment"):
    return {"kind": kind, "title": edition["title"], "jurisdiction": BUAN,
            "article": label, "article_number": number, "effective_on": edition["effective_on"],
            "effective_basis": "첨부본 시행일", "excerpt": clip(row.get("text", ""), (), 2600),
            "url": row.get("url", edition["url"])}


def _topic(value, articles):
    subdivision = re.search(SPLIT, value) or ("맹지" in value and not re.search(BUILD, value))
    fee_only = re.search(r"수수료|측량비", value) and not re.search(r"허가|분할기준|분할제한", value)
    if subdivision and not fee_only:
        keys = ("24-2", "24") if re.search(r"재분할|공유지분|1650|택지식|바둑판식", value) else ("24", "24-2")
        return keys, (), SUBDIVISION, (
            "해당 필지의 용도지역, 도시지역 여부, 인허가 및 기반시설 유무를 구분해 확인합니다.",
            "공유지분이나 매매에 따른 분할인지, 재분할이라면 소유권 이전일이 언제인지 확인합니다.",
        )
    if re.search(FACILITY + r"|특정건축물|(?:공장|창고).{0,9}이격거리", value):
        return ("20-2",), ("26",), (
            "제20조의2는 발전시설·공장 등 특정 시설의 이격거리, 높이와 배치 기준을 별표 26에 둡니다. "
            "자가소비용 등 예외와 기존 건축물 위에 설치할 때의 조건은 제3항에서 확인할 수 있습니다."
        ), ("시설 종류, 지상 설치인지 기존 건축물 위 설치인지, 해당 용도와 기준 거리의 산정 지점을 확인합니다.",)
    if "용적률" in value or "건폐율" in value:
        keys = tuple(key for term, key in (("건폐율", "57"), ("용적률", "62")) if term in value)
        return keys, (), "용도지역별 기본 건폐율·용적률은 아래 조문에서 확인할 수 있습니다. 별도 완화·강화 요건이 있는지는 해당 지구와 신청 조건을 함께 확인해야 합니다.", ()
    if re.search(r"경미한행위|허가(?:가)?(?:필요없|면제)|허가없이(?:성토|절토)", value):
        return ("17",), (), "제17조는 허가를 받지 않아도 되는 경미한 행위를 유형별로 정합니다. 면적과 규모, 지목변경 수반 여부 등 해당 항목의 조건을 함께 확인해야 합니다.", ()
    if re.search(r"(?:형질변경|개발행위).{0,8}규모|규모.{0,8}(?:형질변경|개발행위)", value):
        return ("19", "20"), (), "제19조는 관리지역과 농림지역의 토지 형질변경에 대해 개발행위허가 규모를 각각 3만㎡ 미만으로 규정합니다. 제20조의 허가기준도 함께 확인해야 합니다.", ()
    if re.search(SITE, value):
        return ("20",), (), (
            "제20조는 형질변경·토석채취에 대해 입목축적과 경사도, 표고 요건을 함께 적용합니다. "
            "일반 평균 경사도는 21도 미만, 조문에 해당하는 공장은 25도 미만이며, 표고는 해발 150m 미만입니다. "
            "대상 토지 입목축적은 군의 헥타르당 평균 대비 도시지역 100% 이하, 비도시지역 150% 이하가 기준입니다."
        ), ()
    if re.search(r"도로.{0,10}(?:없|미설치)|맹지건축|상수도|하수도|관습도로", value) and re.search(BUILD, value):
        return ("21",), (), "제21조는 도로·상하수도가 없는 곳에서 건축 등을 허가할 수 있는 조건과 심의가 필요한 예외를 규정합니다. 기존 도로의 법적 성격과 설치 조건을 확인해야 합니다.", ()
    if re.search(r"군계획위원회|개발행위심의|심의대상", value):
        return ("27", "19-2"), (), "제27조에서 개발행위 심의 대상을, 제19조의2에서 심의를 거치지 않는 건축물 등의 조건을 확인할 수 있습니다.", ()
    if "집단화" in value:
        return ("19-3",), ("25",), "건축물 집단화 유도 기준은 제19조의3과 별표 25에서 확인할 수 있습니다.", ()
    if "계획관리" in value and re.search(r"음식점|카페|숙박|펜션", value):
        return ("56", "30"), ("24", "19"), "계획관리지역의 건축 제한에는 제30조와 별표 19가 적용되며, 음식점·숙박시설 등의 설치 제한 지역은 제56조와 별표 24에서 따로 확인해야 합니다.", ()
    if re.search(BUILD, value) and any(zone in value for zone in BUILDING_ZONES):
        relevant = tuple(str(i) for i, zone in enumerate(BUILDING_ZONES, 1) if zone in value)
        return ("30",), relevant, "용도지역별로 건축할 수 있거나 건축이 제한되는 시설은 제30조가 인용하는 해당 별표에서 확인할 수 있습니다.", ()
    if "개발행위" in value:
        return ("17", "19", "20"), (), "개발행위 유형에 따라 허가 예외, 규모, 허가기준을 확인해야 합니다. 관련 조문을 아래에 표시했습니다.", ()
    title_matches = [key for key, row in articles.items() if len(heading := compact(row["heading"])) >= 4 and heading in value]
    return tuple(title_matches[:3]), (), "관련 조문의 본문을 아래에 표시했습니다.", ()


def buan_evidence(question, history, place):
    if not re.fullmatch(BUAN_PLACE, place):
        return None
    edition, articles, annexes = _edition()
    effective = contextualize(question, history)
    value = compact(effective)
    named = bool(re.search(LOCAL_ORDINANCE, value))
    if any(not re.fullmatch(BUAN_PLACE, authority) for authority in re.findall(NAMED_PLANNING, effective)) or (not named and re.search(OTHER_ORDINANCE, value)):
        return None
    if (named or not re.search(OTHER_LAW, value)) and ("부칙" in value or "개발행위허가에관한적용례" in value):
        addenda = edition.get("addenda", [])
        if addenda:
            requested = re.search(r"제(\d{3,4})호", value)
            row = next((item for item in addenda if requested and f"제{requested[1]}호" in item["heading"]), addenda[-1])
            source = _source(row, edition, row["heading"])
            return {"title": edition["title"], "number": edition["number"], "effective_on": edition["effective_on"],
                    "summary": source["excerpt"], "checks": [], "sources": [source], "direct": True}
    number_query = value
    if named:
        number_query = re.split(LOCAL_ORDINANCE, value, maxsplit=1)[1]
        number_query = re.split(OTHER_LAW, number_query, maxsplit=1)[0]
    elif re.search(OTHER_LAW, value):
        number_query = ""
    explicit_articles = tuple(_number(*match.groups()) for match in re.finditer(EXPLICIT_ARTICLE, number_query))
    explicit_annexes = tuple(str(int(number)) for number in re.findall(EXPLICIT_ANNEX, number_query))
    direct = bool(explicit_articles or explicit_annexes)

    if direct:
        keys, annex_keys = explicit_articles, explicit_annexes
        summary = "질문하신 조문과 별표의 근거를 아래에 표시했습니다."
        if set(keys) == {"24", "24-2"}:
            summary = SUBDIVISION
        checks = ()
    else:
        keys, annex_keys, summary, checks = _topic(value, articles)
        if not keys and named:
            terms = [term for term in terms_for(question) if len(term) >= 3 and term not in {"부안군", "군계획조례"}]
            scored = [(sum(3 if term in compact(row["heading"]) else 1 if term in compact(row["text"]) else 0
                           for term in terms), key) for key, row in articles.items() if row["heading"] != "삭제"]
            keys = tuple(key for score, key in sorted(scored, key=lambda item: -item[0])[:3] if score >= 2)
        if not keys and re.fullmatch(r"(?:전북특별자치도|전라북도|전북)?" + LOCAL_ORDINANCE + r"(?:내용|알려줘|알려주세요|찾기)?", value):
            keys = ("17", "20", "24-2")
            summary = "첨부 조례에서 개발행위 허가 예외, 허가기준, 토지분할 기준을 확인할 수 있습니다. 조문 번호나 해당 조건을 적으면 해당 근거를 찾아 볼 수 있습니다."

    sources = [_article_source(articles[key], edition) for key in dict.fromkeys(keys) if key in articles][:3]
    annex_keys = (*annex_keys, *(ARTICLE_ANNEXES[key] for key in keys if key in ARTICLE_ANNEXES))
    if direct and len(sources) == 1 and sources[0]["excerpt"] and not explicit_annexes:
        summary = clip(sources[0]["excerpt"], terms_for(question), 590)
    for key in tuple(dict.fromkeys(annex_keys))[:3]:
        if key in annexes:
            row = annexes[key]
            sources.append(_source(row, edition, f"별표 {key} {row['heading']}".strip(), kind="ordinance-annex"))
    if not sources:
        return None
    if explicit_annexes and not keys:
        summary = next((source["excerpt"] for source in sources if source["excerpt"]),
                       "요청하신 별표는 아래 국가법령정보센터 원문 링크에서 확인할 수 있습니다.")
    return {"title": edition["title"], "number": edition["number"], "effective_on": edition["effective_on"],
            "summary": summary, "checks": list(checks), "sources": sources,
            "direct": direct or named or bool(re.search(LOCAL_STANDARD, value))}
