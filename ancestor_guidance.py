"""Public sources for basic land inheritance inquiries."""

_SOURCES = {
    "kgeo": (
        "K-GeoP 토지찾기 이용안내",
        "https://kgeop.go.kr/myland/laf/getLadFindHelp.do",
    ),
    "kgeo-apply": (
        "K-GeoP 조상 땅 찾기 신청",
        "https://kgeop.go.kr/myland/laf/getAncLadFind.do",
    ),
    "gov24": (
        "정부24 조상 땅 찾기",
        "https://www.gov.kr/mw/AA020InfoCappView.do?CappBizCD=13100000294",
    ),
    "law": (
        "국가공간정보센터 운영규정 제13조 (2026. 12. 3. 시행)",
        "https://www.law.go.kr/LSW/lsInfoP.do?efYd=20261203&lsiSeq=291991",
    ),
    "one-stop": (
        "정부24 안심상속 원스톱 서비스",
        "https://www.gov.kr/mw/AA020InfoCappView.do?CappBizCD=17400000001",
    ),
}

_ANSWERS = {
    "overview": (
        "조상땅찾기는 상속인이 사망한 토지소유자 명의의 토지 현황을 확인하는 서비스입니다. "
        "시·도 또는 시·군·구청의 담당 부서에 방문할 수 있고, 요건을 충족하면 상속인 본인이 K-GeoP에서 온라인으로 신청할 수 있습니다. "
        "방문 전에 신청인 신분증과 사망 및 상속관계를 확인할 증명서를 준비하세요.",
        ("kgeo", "gov24", "law"),
    ),
    "eligibility": (
        "사망한 토지소유자의 상속인이 신청할 수 있습니다. 상속인은 사망 사실과 본인의 상속관계를 증명해야 합니다. "
        "방문 신청은 시·도 또는 시·군·구청의 담당 부서에서 접수하며, 상속인에게 위임받은 대리인도 신청할 수 있습니다. "
        "가족관계와 사망 시점에 따라 상속인 확인에 필요한 서류가 달라질 수 있습니다.",
        ("law", "kgeo"),
    ),
    "documents": (
        "방문 신청에는 민원용 지적전산자료 이용신청서와 신청인의 신분증명서, 사망 및 상속관계를 확인할 증명서가 필요합니다. "
        "K-GeoP는 2008년 1월 1일 이전 사망이면 사망 사실과 관계가 나오는 제적등본을, 그날부터는 기본증명서와 가족관계증명서를 안내합니다. "
        "대리인이 신청하는 경우 위임장과 위임자 및 대리인의 신분증명서 사본을 각 1부 준비하세요.",
        ("law", "kgeo"),
    ),
    "application": (
        "가까운 시·도 또는 시·군·구청의 조상땅찾기 담당 부서에서 방문 신청할 수 있습니다. "
        "민원용 지적전산자료 이용신청서, 신분증명서, 사망 및 상속관계 증명서를 준비하세요. "
        "온라인 요건을 충족하면 상속인 본인이 K-GeoP에서 본인인증 후 신청할 수 있습니다.",
        ("kgeo", "gov24", "law"),
    ),
    "proxy": (
        "상속인의 위임을 받아 대리인이 방문 신청할 수 있습니다. "
        "상속관계와 사망을 확인할 서류, 현행 규정 별지 제3호 위임장 및 위임자와 대리인의 신분증명서 사본 각 1부를 준비하세요. "
        "K-GeoP 조상땅찾기 온라인 안내는 상속인 본인이 신청하는 절차를 안내합니다.",
        ("law", "kgeo"),
    ),
    "form-proxy": (
        "위임장은 국가공간정보센터 운영규정의 별지 제3호 서식입니다. 아래 법령 페이지의 서식 목록에서 확인할 수 있습니다. "
        "대리 신청에는 위임자와 대리인의 신분증명서 사본을 각 1부 첨부합니다.",
        ("law",),
    ),
    "form-application": (
        "방문용 민원용 지적전산자료 이용신청서는 국가공간정보센터 운영규정의 별지 제2호 서식입니다. "
        "아래 법령 페이지의 서식 목록에서 확인할 수 있습니다. 상속인이 신청할 때는 신분증명서와 사망 및 상속관계를 확인할 증명서를 함께 준비하세요.",
        ("law",),
    ),
    "form-online": (
        "온라인 신청은 K-GeoP 조상 땅 찾기 화면에서 시작합니다. "
        "상속인 본인이 인증한 뒤 조회 대상 정보를 입력하고, 화면의 안내에 따라 증빙서류를 제출합니다.",
        ("kgeo-apply", "kgeo"),
    ),
    "online": (
        "K-GeoP 온라인 조상땅찾기는 2008년 1월 1일부터 사망한 사람의 상속인 본인이 이용할 수 있습니다. "
        "사망자의 주민등록번호와 기본증명서·가족관계증명서로 상속관계를 확인할 수 있어야 합니다. "
        "본인인증 후 조회 대상 정보를 입력하고 증빙을 제출하면 담당 기관에서 확인합니다. "
        "온라인 요건에 해당하지 않으면 방문 접수처에서 신청 방법을 확인하세요.",
        ("kgeo", "kgeo-apply"),
    ),
    "name-search": (
        "사망자의 주민등록번호를 모르고 이름만 알면 토지가 있었을 것으로 추정되는 지역을 지정해 방문 조회를 신청할 수 있습니다. "
        "방문할 때에는 신청인의 신분증명서와 사망·상속관계를 확인할 서류를 준비하세요. "
        "지정할 지역의 범위는 접수기관에 확인하세요.",
        ("kgeo", "gov24"),
    ),
    "registration-number": (
        "K-GeoP 안내에 따르면 사망자의 주민등록번호가 있으면 방문 접수에서 전국 토지 조회를 신청할 수 있습니다. "
        "상속관계와 사망을 입증할 서류도 필요하며, 온라인 신청에는 별도의 자격 요건이 적용됩니다.",
        ("kgeo",),
    ),
    "fee": (
        "정부24에 따르면 조상땅찾기 신청 수수료는 무료입니다.",
        ("gov24",),
    ),
    "period": (
        "정부24는 조상땅찾기 처리기간을 방문 접수의 경우 근무시간 내 3시간, 온라인 신청의 경우 총 3일로 안내합니다.",
        ("gov24",),
    ),
    "self-service": (
        "본인 명의 토지는 K-GeoP의 내 토지 찾기에서 본인인증 후 확인할 수 있습니다. "
        "사망자 명의의 토지는 상속인이 조상땅찾기로 신청합니다.",
        ("kgeo",),
    ),
    "one-stop": (
        "안심상속은 상속인이 토지와 금융내역 등 사망자의 여러 재산 정보를 한 번에 신청하는 서비스입니다. "
        "신청 기간은 사망신고와 동시에 또는 사망일이 속한 달의 말일부터 1년 이내입니다. "
        "방문과 온라인의 신청 자격은 정부24에서 확인할 수 있습니다.",
        ("one-stop",),
    ),
    "one-stop-period": (
        "정부24는 안심상속 원스톱 서비스의 토지·지방세 조회 처리기간을 총 7일로 안내합니다.",
        ("one-stop",),
    ),
    "result": (
        "조상땅찾기 결과는 지적전산자료를 바탕으로 하며 누락이나 입력오류가 있을 수 있습니다. "
        "확인할 필지가 있으면 등기사항증명서의 소유자를 대조하고, 예상하던 토지가 조회되지 않으면 접수기관에 조회 조건을 확인하세요.",
        ("kgeo",),
    ),
}

_ALIASES = {
    "process": "application",
    "online-submit": "form-online",
}


def public_ancestor_guidance(reference):
    """Return an answer and public citations for a known ancestor question."""
    key = (reference or "overview").removeprefix("ancestor-")
    guidance = _ANSWERS.get(_ALIASES.get(key, key))
    if guidance is None:
        return None
    answer, source_ids = guidance
    sources = [
        {"id": "ancestor-public-" + source_id, "doc": "ancestor-public",
         "title": _SOURCES[source_id][0], "kind": "공식 민원 안내", "url": _SOURCES[source_id][1]}
        for source_id in source_ids
    ]
    return answer, sources
