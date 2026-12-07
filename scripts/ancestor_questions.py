"""Index reviewed passages from the manual's 2022 Q&A appendix.

The published answers are read from the local PDF at build time. The
selection excludes sample personal data and illustrates specific procedures
without converting individual inheritance scenarios into general answers.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Question:
    number: int
    page: int
    end_page: int
    title: str
    first: str
    stop: str
    keywords: tuple[str, ...]


QUESTIONS = (
    Question(1, 66, 66, "조상땅찾기 서비스의 대상과 목적",
             r"본 서비스는 토지소유자가", r'\s2\s+[“"]',
             ("서비스", "사망자명의", "토지소재", "정의")),
    Question(5, 66, 66, "직접 방문이 어려운 경우 대리 신청",
             r"방문이 어려우신 분들은", r"\s6\s+조상땅찾기",
             ("방문어려움", "장애인", "노약자", "대리신청", "위임장")),
    Question(7, 67, 67, "부동산과 예금을 함께 확인하는 안심상속 신청",
             r"시군구, 읍면동 또는 정부24에서", r"\s+\*\s+제도담당",
             ("안심상속", "정부24", "부동산예금", "통합재산조회")),
    Question(8, 67, 67, "형제자매와 4촌 이내 방계혈족의 신청 자격",
             r"아닙니다\.\s+직계존비속이", r"\s9\s+타인에게",
             ("형제자매", "형제", "자매", "방계혈족", "4촌", "상속순위")),
    Question(9, 67, 67, "다른 사람에게 이미 이전된 토지와 조회 범위",
             r"본 서비스는 현재 조상님 명의로", r"\s따라서 보다 자세한 사항은",
             ("타인명의", "소유권이전됨", "이미이전", "증조부명의")),
    Question(10, 67, 67, "증여받은 제3자의 재산과 개인정보",
             r"「개인정보 보호법」제18조", r"\s11\s+상속인이",
             ("증여", "제3자", "외삼촌", "개인정보")),
    Question(11, 67, 67, "상속인을 찾을 수 없는 토지",
             r"재산관리인을 선임하고", r"\s+\*\s+참조조문",
             ("상속인부존재", "상속인없음", "국가귀속")),
    Question(12, 68, 68, "앞선 순위 상속인의 상속포기를 확인하는 서류",
             r"1순위가 상속을 포기했는지", r"\s13\s+세 형제",
             ("상속포기", "상속포기결정문", "상속포기확인")),
    Question(18, 69, 70, "상속개시 전에 직계비속이 사망한 상황과 대습상속",
             r'[“"]대습상속인[”"]이란', r"\s+\*\s+참조조문",
             ("대습상속", "대습상속인", "조부사망", "아버지먼저사망", "손자")),
    Question(22, 71, 71, "법원이 선임한 상속재산관리인의 조회 신청",
             r"재산관리인은 상속인이 없는 경우", r"\s재산관리인은 위임장",
             ("재산관리인", "재산관리인심판문", "변호사", "선임")),
    Question(24, 71, 71, "친권 지정 전 부모가 미성년자를 대리할 수 있는지",
             r"모가 친권자 지정을 받거나", r"\s+\*\s*「민법」928조",
             ("친권지정", "친권미지정", "친권자사망", "미성년후견")),
    Question(26, 72, 72, "재혼 후 일반양자와 친양자 입양에 따른 조회 자격",
             r"부모가 사망하면 자녀는", r"\s+\*\s+양자는",
             ("재혼", "일반양자", "친양자", "친생부모", "전혼자녀", "입양")),
    Question(39, 75, 75, "방문 신청 시 신분증과 상속관계 서류",
             r"기본적으로 신청자의 신분증", r"$",
             ("방문준비서류", "운전면허증", "여권")),
    Question(40, 76, 76, "제적등본이나 호적 기록이 멸실된 경우",
             r"1933년부터 전쟁이나", r"\s41\s+외국 국적",
             ("제적등본멸실", "제적등본소실", "호적복원", "6.25")),
    Question(41, 76, 76, "대한민국 국적을 상실한 사망자의 토지 조회 서류",
             r"피상속인이 외국인", r"\s+\*\s*「국제사법」",
             ("국적상실", "외국국적", "외국인등록번호", "재외공관", "공증")),
    Question(42, 76, 76, "사망 기록이 누락되거나 조상이 행방불명된 경우",
             r"- 가족관계등록부의 기록이 누락된 경우", r"\s+\*\s*「가족관계의 등록",
             ("사망기록누락", "행방불명", "실종선고", "가족관계등록부정정", "월북")),
    Question(43, 76, 76, "2008년 이전 사망자의 제적등본에 사망일이 없는 경우",
             r"원칙적으로는 제적등본 정정 후", r"\s44\s+미성년후견인",
             ("사망일미기재", "사망일자없음", "제적등본정정", "주민등록말소초본")),
    Question(44, 76, 76, "미성년후견인이 사망자 토지 조회 시 확인하는 서류",
             r"피상속인의 기본증명서,\s*가족관계증명서,\s*후견인 등기사항", r"\s45\s+미성년자의",
             ("미성년후견인", "후견인등기사항증명서", "후견인서류")),
    Question(45, 77, 77, "미성년자 본인 토지를 친권자가 조회하는 경우",
             r"미성년자의 친권자는 법정대리인의 지위", r"\s46\s+법인이 아닌",
             ("친권자", "내토지찾기", "미성년자본인토지", "위임장없이")),
    Question(46, 77, 77, "종중 등 비법인 사단의 자기 토지 조회",
             r"「공공기관의 정보공개에 관한 법률」 제3조", r"\s-\s+법원등기소로 문의",
             ("종중", "비법인", "법인아닌사단", "대표자", "내토지찾기")),
    Question(47, 77, 77, "해산·청산 절차 중 법인의 토지 조회",
             r"해산 또는 청산의 절차를 밟고", r"\s만약,\s*청산 종결된",
             ("해산법인", "대표청산인", "청산인", "청산법인등기")),
    Question(49, 78, 78, "법인·비법인 대표자와 대리인의 구비서류",
             r"- 법인 조회 시", r"\s+※\s*법 령",
             ("법인조회", "비법인조회", "대표자대리인", "법인등기전부증명서")),
    Question(51, 79, 79, "조회 결과의 소유권 증명과 과거 변동 내역",
             r"조상땅찾기는 토지의 현재", r"\s52\s+토지조회",
             ("소유권증명", "과거변동", "과거소유자", "등기부등본", "거래내역")),
    Question(53, 79, 80, "토지대장의 지번으로 등기부를 조회할 수 없는 경우",
             r"토지이동사항\(지번 분할", r"\s54\s+조상땅",
             ("등기부조회안됨", "토지대장지번", "변동연혁", "지번분할", "지번합병")),
    Question(54, 80, 80, "등기부에 국가 소유로 표시된 토지의 문의처",
             r"- 등기부등본에 해당 토지의", r"\s\(국유재산정책과",
             ("국유지", "국유재산", "소유기관", "조달청")),
    Question(55, 80, 80, "일제강점기 토지조사부와 농지개혁자료의 열람",
             r"일제 강점기때 작성된", r"\s56\s+성명조회",
             ("토지조사부", "농지개혁자료", "국가기록원", "일제강점기")),
    Question(56, 80, 80, "성명만 일치하는 동명이인 조회 결과의 제공",
             r"조회자의 성명만으로 조회된 전국", r"\s주민번호가 없는 정보소유자",
             ("동명이인", "성명조회", "이름만", "전국토지정보")),
    Question(57, 80, 80, "주민등록번호 검색 결과에서 성명이 불일치할 때",
             r"지적공무원은 등기부를 확인할 수 있으니", r"\s+\*\s*미등기",
             ("성명불일치", "이름불일치", "소유자정보일치")),
    Question(58, 80, 81, "성년후견인의 조상땅찾기와 피후견인 토지 조회 서류",
             r"- 후견인이 상속인의 조상땅 찾기를 할 때", r"$",
             ("성년후견", "성년후견인", "피후견인", "치매", "후견인서류")),
)

CASE_EXCERPTS = {11, 12, 18, 24, 26, 42, 43, 47, 56}


def _without_contact_details(text):
    return re.sub(r"\(?\b(?:0[0-9]{1,3}-)?\d{3,4}-\d{4}\b\)?", "", text).strip()


def extract_questions(pages):
    records = []
    for question in QUESTIONS:
        period = pages[question.page - 1:question.end_page]
        region = " ".join(
            line.strip()
            for page in period
            for line in page.splitlines()
            if not re.fullmatch(r"\s*-\s*\d+\s*-\s*", line)
        )
        match = re.search(r"(" + question.first + r".*?)" + question.stop, region)
        if not match:
            raise ValueError(f"매뉴얼 PDF {question.page}쪽, Q&A {question.number}번을 찾지 못했습니다.")
        excerpt = _without_contact_details(match[1])
        if re.search(r"(?<!\d)\d{6}[- ]?\d{7}(?!\d)", excerpt):
            raise ValueError(f"Q&A {question.number}번 발췌에 주민등록번호 형식이 포함되어 있습니다.")
        first, last = question.page - 3, question.end_page - 3
        attributed = "2022년 매뉴얼의 해당 질의회신 발췌입니다.\n\n" + excerpt
        record = {
            "id": f"ancestor-faq-{question.number:02d}",
            "title": question.title,
            "page": question.page,
            "end_page": question.end_page,
            "printed": str(first) if first == last else f"{first}–{last}",
            "section": f"붙임 5 조상땅찾기 Q&A {question.number}번",
            "kind": "2022년 매뉴얼 질의회신",
            "keywords": list(question.keywords),
            "body": attributed,
        }
        if question.number not in CASE_EXCERPTS:
            record["answer"] = attributed
        records.append(record)
    return records
