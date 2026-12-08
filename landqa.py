"""Extractive Korean Q&A over the land administration references."""
import json
import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from ancestor_guidance import public_ancestor_guidance
from building_regularization import building_reply, regularization_question
from guidance import GUIDES, PROCEDURES, PROCESSING_TIMES

ROOT = Path(__file__).resolve().parent
DOCUMENTS = {
    "cases": ("2022 지적업무 사례집", 873),
    "handbook": ("2022 토지이동업무편람", 921),
}
ANCESTOR_DOC = "ancestor"
ANCESTOR_TOPIC = "조상땅찾기"
SOURCE_FIELDS = ("id", "title", "section", "page", "end_page", "printed", "kind")
ANCESTOR_SERVICE = r"조상(?:의)?땅(?:찾|조회|신청|서류)|안심상속|내(?:토지|땅)찾기|상속(?:받을)?토지찾기"
ANCESTOR_PERSON = (r"조상|선조|할아버지|할머니|조부모?|조모|아버지|어머니|아빠|엄마|부모님|고인|피상속인|"
                   r"상속인|사망(?:자|한|하신|신고|했|하였)|돌아가(?:신|셨)")
ANCESTOR_LOOKUP = r"찾|조회|검색|확인|알아|알고싶|어디.{0,5}있|있는지|있나요|있을까|소유현황"
ANCESTOR_DISCOVERY = (rf"(?:{ANCESTOR_PERSON}).{{0,36}}(?:토지|땅|임야).{{0,18}}(?:{ANCESTOR_LOOKUP})"
                      rf"|(?:{ANCESTOR_PERSON}).{{0,36}}(?:{ANCESTOR_LOOKUP}).{{0,12}}(?:토지|땅|임야)"
                      r"|(?:피상속인|고인|사망자)(?:의|명의)?(?:토지|땅|임야)$")
ANCESTOR_CUES = ANCESTOR_SERVICE + "|" + ANCESTOR_DISCOVERY
ANCESTOR_ALIASES = {
    "신청자격": ("신청대상", "누가신청", "신청할수있", "상속순위", "신청권", "조회자격", "대습상속"),
    "구비서류": ("첨부서류", "필요서류", "서류", "준비물", "제출서류", "지참", "챙겨", "가져가", "제적등본", "기본증명서", "가족관계증명서"),
    "신청방법": ("신청절차", "처리절차", "신청방법", "신청접수", "접수처", "어디에신청", "어디로가", "어디가야"),
    "온라인": ("인터넷", "비대면", "온라인", "kgeo", "정부24"),
    "대리신청": ("대리인", "위임", "대리접수"),
    "등록번호없음": ("주민등록번호가없", "주민번호가없", "주민번호없", "이름만", "성명만", "등록번호모르"),
    "신청기한": ("신청기간", "신청기한", "언제까지"),
    "처리기간": ("소요기간", "처리기간", "처리일수", "얼마나걸", "얼마걸", "며칠걸", "며칠정도", "몇일걸"),
    "수수료": ("신청비용", "돈이들", "얼마내", "무료"),
}
ANCESTOR_TIMING = r"처리기간|처리일수|소요기간|(?:며칠|몇일|얼마나?).{0,6}걸|언제.{0,6}(?:나오|받)"
ANCESTOR_ONLINE = r"온라인|인터넷|비대면|kgeo|정부24|공동인증서|금융인증서"
ANCESTOR_DOCUMENT_REQUEST = r"서류|준비물|챙겨|가져가|지참|(?:무엇을?|뭐를?|뭘)(?:준비|제출)"
ANCESTOR_DOCUMENTS = ANCESTOR_DOCUMENT_REQUEST + r"|제적등본|기본증명서|가족관계증명서"
ANCESTOR_RECEPTION = r"어디(?:에신청|로가|가야|에서|에가)|접수처|담당부서|어느(?:구청|시청|군청)"
ANCESTOR_FEE = r"수수료|비용|돈(?:이|을)?(?:드|내|들)|유료|무료|얼마(?:를)?내"
ANCESTOR_NATIONALITY = r"국적.{0,6}(?:상실|잃)|(?:외국국적|귀화).{0,8}(?:취득|바뀐)"

# A concrete case takes priority over general wording about application or evidence.
ANCESTOR_CASE_REFERENCES = (
    (r"(?:제적등본|호적).{0,20}(?:전쟁|멸실|소실|복원)|(?:전쟁|멸실|소실).{0,16}(?:제적등본|호적)", "ancestor-faq-40"),
    (r"(?=.*제적등본)(?=.*사망(?:일(?:자)?|날짜).{0,12}(?:미기재|누락|없|안(?:적|써|나)|적혀있지|기재(?:안|되지)))|제적등본정정", "ancestor-faq-43"),
    (r"실종|행방불명|사망기록.{0,6}누락|가족관계등록부.{0,12}사망.{0,6}누락", "ancestor-faq-42"),
    (r"(?:국적(?:을)?(?:상실한|잃은)|외국국적의?)(?:상속인|신청인)|(?:(?<!피)상속인|신청인)(?:의|이|가|은|는)?(?:국적(?:을)?(?:상실|잃)|외국국적)", "ancestor-overseas"),
    (rf"(?=.*(?:{ANCESTOR_NATIONALITY}))(?=.*(?:조회대상|피상속인|사망자|고인))", "ancestor-faq-41"),
    (r"(?:확정판결|판결문).{0,20}(?:자료제공|사실조회|토지자료)|판결주문", "ancestor-court-order"),
    (r"법원.{0,10}사실조회|사실조회(?:촉탁|회신|서)", "ancestor-faq-52"),
    (r"재산관리인", "ancestor-faq-22"),
    (r"상속인(?:이|을|가)?(?:없|부존재|찾을수없)", "ancestor-faq-11"),
    (r"상속(?:을)?포기|상속순위자.{0,6}포기", "ancestor-faq-12"),
    (r"(?:아버지|부친).{0,3}(?:할머니|조모)보다먼저(?:돌아가|사망)|(?:할머니|조모).{0,3}(?:돌아가시기|사망하기)전.{0,6}(?:아버지|부친).{0,8}(?:돌아가|사망)", "ancestor-faq-16"),
    (r"(?:아버지|부친).{0,3}(?:할아버지|조부)보다먼저(?:돌아가|사망)|(?:할아버지|조부).{0,3}(?:돌아가시기|사망하기)전.{0,6}(?:아버지|부친).{0,8}(?:돌아가|사망)", "ancestor-faq-17"),
    (r"대습상속", "ancestor-faq-18"),
    (r"미혼.{0,10}(?:형제|자매|동생|오빠|형이|누나)|(?:형제|자매|동생|오빠|누나).{0,12}미혼", "ancestor-faq-21"),
    (r"미성년후견", "ancestor-faq-44"),
    (r"성년후견|피후견인", "ancestor-faq-58"),
    (r"친권.{0,4}(?:미지정|지정전|미확정|지정안|지정이안|지정받지|없)", "ancestor-faq-24"),
    (r"(?=.*(?:이혼|전배우자))(?=.*친권)(?=.*(?:미성년|자녀|대리))", "ancestor-faq-23"),
    (r"(?=.*(?:조부모|할아버지|할머니|외조부모))(?=.*(?:미성년|어린손주|미성년인손자|미성년인손녀))(?=.*(?:대리|대신))", "ancestor-faq-27"),
    (r"(?=.*배우자)(?=.*(?:별거|이혼소송|이혼미확정))", "ancestor-faq-25"),
    (r"사실혼|동거(?:인|배우자)", "ancestor-faq-36"),
    (r"계부|계모|새아버지|새어머니", "ancestor-faq-28"),
    (r"(?=.*입양)(?=.*(?:사망|돌아가).{0,10}(?:이후|후에|뒤에))", "ancestor-faq-33"),
    (rf"입양관계증명서|(?=.*입양)(?=.*(?:{ANCESTOR_DOCUMENT_REQUEST}))", "ancestor-faq-34"),
    (r"일반양자|친양자|친생부모|입양", "ancestor-faq-26"),
    (r"(?=.*1960년?(?:이전|전))(?=.*(?:호적|제적).{0,6}말소)", "ancestor-faq-38"),
    (r"1960년?(?:이전|전).{0,16}(?:증조부|증조부모|호주승계)", "ancestor-faq-37"),
    (r"형제자매|방계혈족|4촌|(?:피상속인|고인|사망자)의?(?:형제|자매)|형제(?:도|가)(?:신청|땅|조회)", "ancestor-faq-08"),
    (r"동명이인|같은이름(?:만|이|의다른사람)", "ancestor-faq-56"),
    (r"(?:성명|이름).{0,7}(?:불일치|다르|달라)", "ancestor-faq-57"),
    (r"이전된토지|이미이전|타인명의|다른사람명의로|(?:판|팔았던|매도한)땅|생전.{0,12}(?:팔|판|매도)", "ancestor-faq-09"),
    (r"소유권(?:을)?증명|등기명의(?:도|를)?바꿀|과거(?:소유자|소유권|거래내역|변동내역)", "ancestor-faq-51"),
    (r"소유자.{0,6}(?:오기|오류)|조회결과.{0,12}(?:등록사항정정|소유자정정)", "ancestor-correction"),
    (r"종중.{0,16}(?:대표|토지|찾기|조회)|(?:내토지찾기|내땅찾기).{0,14}종중", "ancestor-faq-46"),
    (r"법인합병.{0,14}(?:승계|조회|소유|등기)", "ancestor-faq-48"),
    (r"법인명.{0,8}(?:조회|검색)|회사이름.{0,8}(?:조회|검색)", "ancestor-faq-50"),
)
ANCESTOR_FORM_REFERENCES = (
    (r"(?:위임장|대리인).{0,8}(?:서식|양식)|(?:서식|양식).{0,8}위임장", "ancestor-form-proxy"),
    (r"(?=.*(?:온라인|인터넷))(?=.*(?:서식|양식))", "ancestor-form-online"),
    (r"신청서.{0,8}(?:서식|양식)|(?:서식|양식).{0,8}신청서", "ancestor-form-application"),
)
ANCESTOR_REFERENCES = (
    (r"사망일(?:자)?(?:가|이)?(?:미기재|없)", "ancestor-faq-43"),
    (r"(?=.*내(?:토지|땅)찾기)(?=.*미성년)", "ancestor-faq-45"),
    (r"내(?:토지|땅)찾기", "ancestor-self-service"),
    (r"(?:토지|땅).{0,12}(?:예금|금융).{0,10}(?:같이|함께|일괄|한번에)|(?:한번에|일괄).{0,12}(?:토지|땅).{0,12}(?:예금|금융)", "ancestor-one-stop"),
    (rf"(?=.*안심상속)(?=.*(?:{ANCESTOR_TIMING}))", "ancestor-one-stop-period"),
    (r"(?=.*안심상속)(?=.*(?:결과수령|결과확인|결과통지|문자|우편))", "ancestor-one-stop-result"),
    (r"안심상속", "ancestor-one-stop"),
    (r"(?:주민등록번호|주민번호|등록번호)(?:가|를|는|이|도)?(?:없|모르|몰라|미상)|(?:성명|이름)(?:만|으로)", "ancestor-name-search"),
    (r"(?:주민등록번호|주민번호|등록번호)(?:가|를|는|이)?(?:있|알고)", "ancestor-registration-number"),
    (r"등기부.{0,9}(?:없|조회(?:가)?안|안나오)|토지대장지번.{0,9}등기부", "ancestor-faq-53"),
    (r"(?:조회결과|검색결과).{0,8}(?:없|누락|안나[오와])", "ancestor-result"),
    (r"친권자|법정대리인|미성년자대신", "ancestor-family-proxy"),
    (r"미성년자.{0,6}신청", "ancestor-rejection"),
    (rf"재외국민|외국(?:국적|인)|해외사망|{ANCESTOR_NATIONALITY}", "ancestor-overseas"),
    (r"사망진단서|사망신고전|사망미등록", "ancestor-death-record"),
    (r"사망신고.{0,5}(?:안|없|미)|사망정리.{0,4}(?:안|전)", "ancestor-death-record"),
    (r"반려|불승인", "ancestor-rejection"),
    (r"구관습법|호주상속|1960년|1991년|손자|손녀", "ancestor-old-inheritance"),
    (r"상속순위|상속순서|동순위|공동상속인", "ancestor-inheritance-rank"),
    (r"대리(?:로|인|신청|접수)|위임", "ancestor-proxy"),
    (ANCESTOR_TIMING, "ancestor-period"),
    (ANCESTOR_FEE, "ancestor-fee"),
    (rf"(?=.*(?:{ANCESTOR_ONLINE}))(?=.*(?:신청방법|어떻게신청|신청순서|접수방법))", "ancestor-online-submit"),
    (rf"(?=.*(?:{ANCESTOR_ONLINE}))(?=.*(?:결과확인|결과출력|신청내역))", "ancestor-online-result"),
    (ANCESTOR_ONLINE, "ancestor-online"),
    (rf"{ANCESTOR_DOCUMENTS}|2008년?(?:이전|전)", "ancestor-documents"),
    (rf"신청자격|신청대상|신청가능|신청할수|상속인|누가|{ANCESTOR_RECEPTION}|방문", "ancestor-eligibility"),
    (r"신청방법|신청절차|처리절차|접수방법|어떻게신청|어떻게(?:찾|조회)", "ancestor-process"),
    (r"^조상땅찾기(?:가|는|란|란건|라는게|라는건)?(?:뭐|뭘|무엇|뜻|정의|개요|설명|알려|궁금|관련)?(?:예요|에요|인가요|해주세요|주세요|요)?$", "ancestor-overview"),
)
ANCESTOR_APPLICATION_REFERENCES = (
    (ANCESTOR_DOCUMENT_REQUEST, "ancestor-documents"),
    (ANCESTOR_TIMING, "ancestor-period"),
    (ANCESTOR_FEE, "ancestor-fee"),
    (ANCESTOR_RECEPTION, "ancestor-eligibility"),
)
ANCESTOR_GENERAL_APPLICATION = {record_id for _, record_id in ANCESTOR_APPLICATION_REFERENCES} | {"ancestor-process"}
CHAPTERS = {
    "토지이동": 1, "신규등록": 2, "등록전환": 3, "분할": 4, "합병": 5,
    "지목변경": 6, "등록사항정정": 7, "도시개발사업": 8, "축척변경": 9,
    "지적복구": 10, "지번변경": 11, "행정구역명칭변경": 12,
    "바다로된토지": 13, "토지소유자정리": 14, "비법인등록번호": 15,
}
TOPIC_PATTERNS = {
    ANCESTOR_TOPIC: ANCESTOR_CUES,
    "합병": r"합병|합필|필지.{0,5}합치|땅.{0,4}합치|필지.{0,4}합칠|땅.{0,4}합칠",
    "분할": r"분할|분필|필지.{0,5}나[누눌눠]|땅.{0,7}나[누눌눠]|쪼[개갤갰]|(?:경지정리|농지).{0,18}나[누눌눠]",
    "지목변경": r"지목변경|지목을?.{0,7}(?:바[꾸꿀꿔]|변경)|농지.{0,3}대지로|(?:논을?밭|밭을?논)(?:으로)?바[꾸꿀꿔]",
    "등록사항정정": r"등록사항의?정정|경계정정|경계.{0,12}(?:정정|바로잡|틀렸)|면적을?정정|등록사항을?바로잡",
    "등록전환": r"등록전환|임야대장.{0,10}토지대장",
    "신규등록": r"신규등록|새로등록|미등록토지",
}
# These cues are specific enough to propose a topic when the user leaves it out.
# Terms such as "연접지" are kept separate because they occur in multiple workflows.
KEYWORD_TOPICS = {
    "분할": r"맹지|(?:최소분할면적|분할제한면적)|(?=.*(?:경지정리|농업생산기반정비사업))(?=.*(?:2천|2000))",
    "합병": r"근저당|신탁등기|(?=.*(?:은행|금융기관))(?=.*(?:동의|승낙))",
    "지목변경": r"논에서밭|밭에서논|전에서답|답에서전|전답과수원상호간|"
                r"(?=.*농지전용)(?=.*(?:없음|없이|미허가|미신고|받지않))(?=.*준공)",
    "등록전환": r"(?=.*임야대장)(?=.*토지대장)",
    "신규등록": r"(?=.*(?:공유수면|미등록))(?=.*매립)",
    "등록사항정정": r"(?=.*경계)(?=.*(?:인접|이웃))(?=.*(?:승낙서?|동의서?))",
}
SHARED_KEYWORDS = (
    (r"^(?:연접지?|토지연접|필지연접|연접지적용|토지연접여부|고저차)$", ("합병 연접", "지적측량 연접지 수수료")),
    (r"^(?:무허가|위반|불법)(?:건축물|건물|주택)(?:시정)?$", ("무허가 건축물 분할", "무허가 건축물 합병")),
    (r"^(?:경지정리|농업생산기반정비사업)(?:농지)?$", ("경지정리 농지 분할", "경지정리 토지 합병", "경지정리 지목변경")),
    (r"^(?:산지전용|농지전용)(?:허가|신고)?(?:준공전|준공)?$", ("등록전환 산지전용", "지목변경 준공", "농지 분할 허가")),
    (r"^(?:소유자)?주소(?:다름|상이|불일치)$", ("합병 주소 다름", "등록사항정정 소유자 주소")),
)
INTENTS = {
    "첨부서류": r"첨부서류|구비서류|제출서류|서류|준비물",
    "신청기한": r"신청기한|신청기간|신청.{0,5}언제|언제까지|며칠이내|몇일이내|기한$",
    "수수료": r"수수료|비용|측량비",
    "처리기간": r"처리기간|처리일수|소요기간|며칠걸|얼마나걸|몇일걸",
    "처리절차": r"처리절차|신청절차|절차|진행순서|처리순서|신청방법|어디에신청",
    "의의": r"뜻|정의|(?:이란|란)?(?:무엇인가요|뭐예요|뭔가요|의미인가요)$",
}
FEES = {
    "신규등록": "신규등록하는 1필지당 1,400원", "등록전환": "등록전환하는 1필지당 1,400원",
    "분할": "분할 후의 1필지당 1,400원", "합병": "합병 전의 1필지당 1,000원",
    "지목변경": "지목변경하는 1필지당 1,000원", "등록사항정정": "등록사항정정 무료",
    "축척변경": "축척변경하는 1필지당 1,400원", "바다로된토지": "바다로 된 토지 등록말소 무료",
}
ALIASES = {
    "지목변경": ("지목바꾸기",), "근저당": ("담보대출", "근저당권"),
    "맹지": ("도로에접하지", "길이없는"), "소유자": ("명의자", "땅주인"),
    "건축물": ("건물",), "준공": ("공사완료",), "공유": ("공동명의",),
    "농업생산기반정비사업": ("경지정리",), "지번": ("번지",),
    "등기사항증명서": ("등기부등본",), "신청기한": ("언제까지",),
    "첨부서류": ("구비서류", "준비물", "필요서류"),
}
STOP = set("이 그 이때 그럼 그러면 그렇다면 여기 해당 해당하는 관련 관련된 경우 경우에는 경우에도 가능 가능할 가능한 가능한가 불가능 여부 여부를 판단 문의 질문 설명 기준 상황 사실 대상 대상인 토지 필지 신청 어떻게 무엇 어떤 어떤가요 어떻게되나요 궁금합니다 알려주세요 알려줘 해주세요 가능한가요 가능한지 있나요 있는 없는 있습니다 하나요 되나요 되나 되는지 있으면 있으면요 있어요 있습니다 있을 때 때의 하나 둘 두 한 때에는 대한 대해 대하여 하는 하는지 해야 할수 있습니까 수있는 바랍니다 좀 또는 그리고 아니라 있어도 인데요 이것 경우는".split())
ENDINGS = sorted("으로부터 에서부터 에게서 으로서는 에서는 이라도 이라면 이면 이고 인데요 인데 라면 에게는 에서 로서 으로 부터 까지 에게 이나 이라도 인가요 하나요 인지도 일까요 인지 하는지 은 는 이 가 을 를 의 에 와 과 도 만 로".split(), key=len, reverse=True)


def compact(text):
    return re.sub(r"[^0-9a-z가-힣]", "", unicodedata.normalize("NFKC", text).lower())


def ancestor_reference(value):
    preferred = next((record_id for pattern, record_id in (*ANCESTOR_CASE_REFERENCES, *ANCESTOR_FORM_REFERENCES, *ANCESTOR_REFERENCES)
                      if re.search(pattern, value)), None)
    if preferred is None and re.search(ANCESTOR_DISCOVERY, value.replace(ANCESTOR_TOPIC, "")):
        return "ancestor-eligibility"
    return preferred


def topics(text):
    matches = [(match.start(), topic) for topic in (*CHAPTERS, ANCESTOR_TOPIC)
               if (match := re.search(TOPIC_PATTERNS.get(topic, topic), text))]
    result = [topic for _, topic in sorted(matches)]
    if len(result) > 1 and "토지이동" in result:
        result.remove("토지이동")
    if len(result) > 1 and ANCESTOR_TOPIC in result and not re.search(ANCESTOR_SERVICE, text):
        result.remove(ANCESTOR_TOPIC)
    return result


def keyword_view(question):
    text = compact(question)
    words = set(re.findall(r"[가-힣]+", unicodedata.normalize("NFKC", question)))
    if {"전", "답"} <= words <= {"전", "답", "지목변경", "서류", "첨부서류", "가능", "가능여부"}:
        return text + "전답과수원상호간"
    return text


def inferred_topics(text):
    return [topic for topic, cues in KEYWORD_TOPICS.items() if re.search(cues, text)]


def terms_for(question):
    value = compact(question)
    terms = dict.fromkeys(topics(value))
    for key, alternatives in ALIASES.items():
        if key in value or any(a in value for a in alternatives):
            terms[key] = None
    if ANCESTOR_TOPIC in terms:
        for key, alternatives in ANCESTOR_ALIASES.items():
            if key in value or any(alias in value for alias in alternatives):
                terms[key] = None
    for word in re.findall(r"[가-힣A-Za-z0-9]+", question.lower()):
        if word in STOP:
            continue
        for ending in ENDINGS:
            if word.endswith(ending) and len(word) - len(ending) >= 2:
                word = word[:-len(ending)]
                break
        if len(word) > 1 and word not in STOP and not re.search(r"(나요|까요|주세요|습니다|할수|되는데)$", word):
            terms[word] = None
    for name, pattern in INTENTS.items():
        if re.search(pattern, value):
            terms[name] = None
    return list(terms)[:36]


def contextualize(question, history):
    """Carry a prior topic into elliptical follow-ups, stop at a topic change."""
    value = compact(question)
    explicit = topics(value)
    implied = inferred_topics(keyword_view(question))
    correction = re.search(r"^(내용정정|정정합|정정할|아까|사실은|말씀드린)", value)
    continuation = re.search(r"^(그럼|그러면|그경우|이경우|위사례|그렇다면|그때|이때|거기서)|[은는]요$|[인한됐]데요$|으면요$|라면요$|같으면|다르면|그서류|(?:금융기관|은행).{0,7}동의", value)
    intent_only = any(re.search(pattern, value) for pattern in INTENTS.values())
    if explicit or not history:
        return question
    for previous in reversed(history[-6:]):
        prior = previous["question"]
        previous_topics = topics(compact(prior)) or inferred_topics(keyword_view(prior))
        if not previous_topics:
            continue
        if implied and not (continuation and set(implied) == set(previous_topics)):
            return question
        known_condition = any(guide.topic in previous_topics and re.search(guide.cues, value) for guide in GUIDES)
        ancestor_context = ANCESTOR_TOPIC in previous_topics
        if ancestor_context:
            known_condition = known_condition or any(
                key in value or any(alias in value for alias in aliases)
                for key, aliases in ANCESTOR_ALIASES.items()) or ancestor_reference(value) is not None
        if not (continuation or correction or intent_only or known_condition or value == "기간"):
            return question
        if ancestor_context:
            service = re.search(r"안심상속|내(?:토지|땅)찾기", compact(prior))
            return f"{service[0] if service else ANCESTOR_TOPIC} {question}"
        keep_previous_facts = continuation and not (intent_only or correction) and re.search(
            r"^(그럼|그러면|그경우|이경우|위사례|그렇다면|그때|이때|거기서)|원고|피고|단독|(?:금융기관|은행)", value)
        context = previous_topics + ([prior] if keep_previous_facts else [])
        return " ".join(context + [question])
    return question


@dataclass
class Entry:
    data: dict
    doc: str
    title: str
    context: str
    full: str
    keywords: tuple = ()


def load_ancestor_index(path):
    index = json.loads(path.read_text(encoding="utf-8-sig"))
    if (not isinstance(index, dict) or not isinstance(index.get("title"), str)
            or not index["title"].strip() or type(index.get("pages")) is not int or index["pages"] < 1
            or not isinstance(index.get("sha256"), str) or not re.fullmatch(r"[a-f0-9]{64}", index["sha256"], re.I)
            or not isinstance(index.get("source_path", ""), str)
            or not isinstance(index.get("records"), list) or not index["records"]):
        raise ValueError("조상땅찾기 매뉴얼 색인 형식")
    ids = set()
    for row in index["records"]:
        if (not isinstance(row, dict)
                or not isinstance(row.get("id"), str) or not row["id"].startswith("ancestor-") or row["id"] in ids
                or not isinstance(row.get("title"), str) or not row["title"].strip()
                or not isinstance(row.get("body"), str)
                or not isinstance(row.get("answer", ""), str)
                or not isinstance(row.get("review", []), list)
                or not all(isinstance(point, str) and point.strip() for point in row.get("review", []))
                or not isinstance(row.get("section", ""), str)
                or not isinstance(row.get("kind", ""), str)
                or not isinstance(row.get("printed", ""), str)
                or type(row.get("page")) is not int or type(row.get("end_page")) is not int
                or not 1 <= row["page"] <= row["end_page"] <= index["pages"]
                or not isinstance(row.get("keywords", []), list)
                or not all(isinstance(keyword, str) for keyword in row.get("keywords", []))):
            raise ValueError("조상땅찾기 매뉴얼 항목 형식")
        ids.add(row["id"])
    return index


def clip(text, terms, limit):
    """Quote a contiguous window; use ellipses wherever text was omitted."""
    text = text.strip()
    if len(text) <= limit:
        return text
    starts = [0] + [m.end() for m in re.finditer(r"\n+|(?<=[.。])\s+", text)]
    def weight(start):
        block = compact(text[start:start + limit])
        return sum(min(len(t), 6) for t in terms if t in block)
    viable = [s for s in starts if s < len(text) - limit // 2]
    start = max(viable, key=weight)
    end = start + limit
    if end < len(text):
        boundaries = [x for x in starts if start + limit * .55 < x <= end]
        end = max(boundaries) if boundaries else end
    return ("… " if start else "") + text[start:end].strip() + (" …" if end < len(text) else "")


class Library:
    def __init__(self, directory=ROOT / "data", *, ancestor_index=None):
        self.entries = []
        self.by_id = {}
        self.by_page = {}
        self.documents = DOCUMENTS.copy()
        self.ancestor_manifest = None
        self.ancestor_index_invalid = False
        for doc in DOCUMENTS:
            rows = json.loads((directory / (doc + ".json")).read_text(encoding="utf-8-sig"))
            self.add_entries(doc, rows)
        if ancestor_index is not None:
            try:
                self.ancestor_manifest = load_ancestor_index(ancestor_index)
            except FileNotFoundError:
                pass
            except (OSError, ValueError):
                self.ancestor_index_invalid = True
            if self.ancestor_manifest:
                item = self.ancestor_manifest
                self.documents[ANCESTOR_DOC] = (item["title"], item["pages"])
                self.add_entries(ANCESTOR_DOC, item["records"])

    def add_entries(self, doc, rows):
        for row in rows:
            keywords = tuple(compact(value) for value in row.get("keywords", []) if compact(value))
            entry = Entry(row, doc, compact(row["title"]), compact(row.get("section", "")),
                          compact(row["body"] + " " + row.get("answer", "")), keywords)
            self.entries.append(entry)
            self.by_id[row["id"]] = entry
            if doc == "handbook":
                for page in range(row["page"], row["end_page"] + 1):
                    self.by_page.setdefault(page, []).append(entry)

    def status(self):
        counts = Counter(e.doc for e in self.entries)
        return {"records": len(self.entries), "documents": [
            {"id": k, "title": v[0], "pages": v[1], "records": counts[k]} for k, v in self.documents.items()]}

    def ancestor_catalog(self, query):
        document = self.documents.get(ANCESTOR_DOC)
        if document is None:
            return None
        entries = sorted((entry for entry in self.entries if entry.doc == ANCESTOR_DOC),
                         key=lambda entry: entry.data["page"])
        phrase = compact(query).removeprefix(ANCESTOR_TOPIC)
        if phrase:
            matches = {entry.data["id"]: entry for score, _, entry in
                       self.search(f"{ANCESTOR_TOPIC} {query}", limit=len(entries)) if score}
            for entry in entries:
                if any(phrase in field for field in (entry.title, entry.context, entry.full, *entry.keywords)):
                    matches.setdefault(entry.data["id"], entry)
            entries = list(matches.values())
        records = [{field: entry.data.get(field, "") for field in SOURCE_FIELDS} for entry in entries]
        return {"title": document[0], "records": records, "total": len(records)}

    def ancestor_record(self, record_id):
        entry = self.by_id.get(record_id)
        if entry is None or entry.doc != ANCESTOR_DOC:
            return None
        row = entry.data
        result = {field: row.get(field, "") for field in SOURCE_FIELDS}
        result["body"] = row["body"]
        if "answer" in row:
            result["answer"] = row["answer"]
        if row.get("review"):
            result["review"] = row["review"]
        return result

    def reference(self, locator):
        if isinstance(locator, str):
            return self.by_id.get(locator)
        page, section = locator
        items = self.by_page.get(page, ())
        pattern = r"(?<![\d.])" + re.escape(section) + r"(?![\d.])"
        return next((e for e in items if re.search(pattern, e.data["title"])), None) or next(
            (e for e in items if re.search(pattern, e.data.get("section", ""))), None)

    def search(self, question, limit=6):
        terms = terms_for(question)
        q = compact(question)
        focus = topics(q)
        ancestor = ANCESTOR_TOPIC in focus
        entries = [entry for entry in self.entries if (entry.doc == ANCESTOR_DOC) == ancestor]
        preferred = ancestor_reference(q) if ancestor else None
        if ancestor:
            terms = [term for term in terms if term != ANCESTOR_TOPIC]
            if not terms and preferred not in self.by_id:
                return [(0, 0, entry) for entry in entries[:limit]]
        scores = [0.0] * len(entries)
        hits = [set() for _ in scores]
        for term in terms:
            found = []
            for i, e in enumerate(entries):
                coefficient = (6 if term in e.title else 0) + (1.7 if term in e.context else 0)
                if term in e.keywords:
                    coefficient += 5
                if term in e.full:
                    coefficient += 1
                if coefficient:
                    found.append((i, coefficient))
            idf = math.log(1 + len(scores) / (len(found) + 1))
            for i, coefficient in found:
                scores[i] += coefficient * idf
                hits[i].add(term)
        ranked = []
        for i, e in enumerate(entries):
            if e.data["id"] == preferred:
                ranked.append((float("inf"), 1, e))
                continue
            if not hits[i] or e.data.get("superseded_by"):
                continue
            if focus:
                section_focus = any(t in e.context for t in focus)
                title_focus = any(t in e.title for t in focus)
                scores[i] *= 1.65 if section_focus else 1.2 if title_focus else .7
            if len(e.title) >= 7 and (e.title in q or (len(q) >= 7 and q in e.title)):
                scores[i] += 25
            if e.data.get("kind") == "서식 원문" and "서식" not in q:
                scores[i] *= .3
            coverage = len(hits[i]) / max(1, len(terms))
            ranked.append((scores[i] * (.4 + coverage), coverage, e))
        ranked.sort(key=lambda item: item[0], reverse=True)
        return ranked[:limit]

    def ask_ancestor(self, question, notes):
        value = compact(question)
        reference = ancestor_reference(value)
        form = next((record_id for pattern, record_id in ANCESTOR_FORM_REFERENCES if re.search(pattern, value)), None)
        additional = [form] if form and form != reference else []
        if reference in ANCESTOR_GENERAL_APPLICATION:
            additional.extend(record_id for pattern, record_id in ANCESTOR_APPLICATION_REFERENCES
                              if record_id != reference and re.search(pattern, value))
        additional = additional[:2]
        followups = [f"{ANCESTOR_TOPIC} {detail}" for detail in ("신청 자격", "구비서류", "온라인 신청", "접수 방법")]
        result = {"topic": ANCESTOR_TOPIC, "status": "insufficient", "notes": notes,
                  "basis": "manual", "sources": [], "review": [],
                  "followups": [item for item in followups if ancestor_reference(compact(item)) != reference]}
        if not self.ancestor_manifest:
            guidance = public_ancestor_guidance(reference) if reference else None
            if guidance is None:
                answer, sources = public_ancestor_guidance(None)
                answer = "공개 안내에서 질문하신 세부 조건의 적용 여부는 확인하기 어렵습니다.\n\n" + answer
                status = "related"
            else:
                answer, sources = guidance
                status = "matched"
            for record_id in additional:
                extra = public_ancestor_guidance(record_id)
                if extra is not None and extra[0] != answer:
                    result["review"].append(extra[0])
                    sources.extend(source for source in extra[1] if source not in sources)
            result.update(basis="public", status=status, answer=answer, sources=sources)
            if self.ancestor_index_invalid:
                notes.append("등록된 매뉴얼 색인을 읽을 수 없어 공식 민원 안내를 참고했습니다.")
            return result
        notes.append("2022년 11월 매뉴얼 기준입니다. 실제 신청에 적용할 때는 현행 법령과 접수기관 안내를 확인하세요.")
        terms = [term for term in terms_for(question) if term != ANCESTOR_TOPIC]
        ranked = self.search(question, limit=4)
        if not ranked or ranked[0][1] < .34:
            overview = self.by_id.get("ancestor-overview")
            result["answer"] = "매뉴얼에서 질문과 일치하는 세부 조건을 찾기 어렵습니다. 신청 자격, 구비서류, 접수 방법 중 확인할 내용을 선택해 주세요."
            if overview:
                result["answer"] = (overview.data.get("answer") or overview.data["body"]) + "\n\n" + result["answer"]
                result["status"] = "related"
                result["sources"] = [self.source(overview, ())]
            return result
        top, _, first = ranked[0]
        matches = [entry for score, _, entry in ranked if score >= top * .65][:3]
        if first.data["id"] == "ancestor-name-search" and "ancestor-faq-56" in self.by_id:
            matches = [first, self.by_id["ancestor-faq-56"]]
        row = first.data
        result["review"].extend(row.get("review", []))
        for record_id in additional:
            entry = self.by_id.get(record_id)
            if entry and entry.data.get("answer") and entry != first:
                result["review"].append(entry.data["answer"])
                if entry not in matches:
                    matches.append(entry)
        result["sources"] = [self.source(entry, terms) for entry in matches]
        answer = row.get("answer")
        result["status"] = "matched" if answer else "related"
        text = answer or row["body"]
        result["answer"] = f"{row['title']}\n\n{clip(text, terms, 1600)}" if text.strip() else (
            "관련 항목에 수록된 표 또는 이미지의 제목과 쪽수는 아래 매뉴얼 항목에서 확인할 수 있습니다.")
        return result

    @staticmethod
    def source(entry, terms):
        row = entry.data
        text = row["body"] if entry.doc == ANCESTOR_DOC else row.get("answer") or row["body"]
        excerpt = clip(text, terms, 1000)
        if row.get("answer") and row["body"] and entry.doc == "cases" and row["kind"] == "질의회신":
            excerpt = "질의 요지\n" + clip(row["body"], terms, 400) + "\n\n회신 발췌\n" + excerpt
        if entry.doc != ANCESTOR_DOC and row.get("layout_sensitive"):
            excerpt = "표·도식은 PDF 원문의 배치로 확인하세요.\n\n" + excerpt
        url = (f"/#manual/{quote(row['id'], safe='')}" if entry.doc == ANCESTOR_DOC
               else f"/pdf/{entry.doc}#page={row['page']}")
        return {**{f: row.get(f, "") for f in SOURCE_FIELDS}, "doc": entry.doc, "excerpt": excerpt, "url": url}

    def ask(self, question, history=()):
        regularization = regularization_question(question, history)
        if regularization:
            answer = building_reply(regularization)
            if regularization != question:
                answer["notes"].insert(0, "앞선 질문에서 이어서 검토한 주제 · " + answer["topic"])
            return answer
        submitted = keyword_view(question)
        effective = contextualize(question, history)
        q = keyword_view(effective)
        explicit = topics(q)
        if ANCESTOR_TOPIC in explicit:
            notes = ["앞선 질문에서 이어서 검토한 주제 · 조상땅찾기"] if effective != question else []
            return self.ask_ancestor(effective, notes)
        inferred = inferred_topics(q) if not explicit else []
        focus = explicit or inferred
        search_question = " ".join(inferred + [effective])
        tokens = terms_for(search_question)
        intent = next((i for i, p in INTENTS.items() if re.search(p, submitted)), "")
        current_law = re.search(r"현행|최신|개정후|지금도|현재법|오늘기준|지금기준|현재기준|올해|요즘|(?:202[3-9]|20[3-9]\d)년", q)
        current_law = current_law or re.search(
            r"^\s*(?:202[3-9]|20[3-9]\d)\s+(?!㎡|제곱|번지|번\b|필지|평\b)[가-힣]|"
            r"(?:수수료|비용|기준)\s+(?:202[3-9]|20[3-9]\d)\s*$", unicodedata.normalize("NFKC", question))

        def result(status, answer, refs=(), checks=(), followups=None):
            refs = list({e.data["id"]: e for e in refs if e is not None}.values())
            notes = [n for n in checks if n]
            if current_law:
                status = "insufficient"
                answer = "질문하신 시점에 적용되는 법령과 조례는 이 두 자료만으로 확인할 수 없습니다." + (
                    "\n\n2022년 자료에서 확인한 내용입니다.\n" + answer if refs else "")
            if effective != question:
                notes.insert(0, "앞선 질문에서 이어서 검토한 주제 · " + ", ".join(focus))
            elif len(inferred) == 1:
                notes.insert(0, f"입력한 키워드를 토지 {inferred[0]} 질문으로 해석했습니다.")
            suggestions = []
            if followups is not None:
                suggestions = followups
            elif len(focus) == 1 and focus[0] in ("분할", "합병", "등록전환", "지목변경", "신규등록"):
                suggestions = [f"{focus[0]} 신청에 필요한 서류는 무엇인가요?", f"{focus[0]}의 처리절차는 어떻게 되나요?"]
                suggestions = [s for s in suggestions if not (intent and re.search(INTENTS[intent], compact(s)))]
            return {"status": status, "answer": answer, "notes": notes, "followups": suggestions,
                    "sources": [self.source(e, tokens) for e in refs]}

        case_id = re.search(r"(?:사례(?:집)?\s*(?:번호)?\s*|case-)(\d{1,2}-\d{1,3})(?!\d)", question, re.I)
        case_id = case_id or re.fullmatch(r"\s*(\d{1,2}-\d{1,3})\s*", question)
        if case_id:
            item = self.by_id.get("case-" + case_id[1])
            if not item:
                return result("insufficient", "해당 번호의 사례를 찾지 못했습니다. 사례집의 장 번호와 사례 번호를 확인해 주세요.")
            correction = item.data.get("superseded_by")
            if correction:
                item = self.by_id[correction]
            excerpt = item.data.get("answer")
            notes = ["이 사례 이후 편람 제3장의 관련 규정에 2020년 개정 내용이 반영되었습니다. 두 시점의 내용을 비교하세요."] if item.data["id"] == "case-2-27" else []
            refs = [item, self.reference((47, "3.2"))] if notes else [item]
            return result("matched" if excerpt else "related",
                          ("정정된 후속 회신을 적용했습니다.\n\n" if correction else "") +
                          ("사례집의 회신입니다.\n\n" + clip(excerpt, tokens, 2200) if excerpt else
                           "이 항목의 질의 및 처리 맥락은 아래 원문에서 확인할 수 있습니다."), refs, notes)

        if re.search(r"(?:회사|법인|기업|주식회사).{0,5}합병|(?:회사|법인|기업)간합병|흡수합병", q) and not re.search(r"토지|필지|지목|지번|등기원인", q):
            return result("insufficient", "두 자료의 합병은 토지의 필지를 합하는 업무를 다룹니다. 회사 합병 절차는 이 자료의 범위를 벗어납니다.")

        if len(inferred) > 1:
            return result("insufficient", "입력한 조건이 여러 토지이동 업무에 걸쳐 있습니다. 먼저 확인할 업무를 골라 주세요.",
                          followups=[f"{topic} {question}" for topic in inferred])
        if not focus:
            for cues, options in SHARED_KEYWORDS:
                if re.search(cues, submitted):
                    return result("insufficient", "같은 조건이라도 업무에 따라 기준이 달라집니다. 검토할 업무를 골라 주세요.",
                                  followups=list(options))
        if not intent and re.fullmatch(r"(?:토지)?(?:" + "|".join(CHAPTERS) + r")?기간", submitted):
            return result("insufficient", "신청해야 하는 기한과 접수 후 처리에 걸리는 기간 중 어느 쪽이 궁금하신가요?",
                          followups=[f"{topic} {name}" for topic in (focus or ["분할", "합병"])
                                     for name in ("신청기한", "처리기간")])
        survey_fee = re.search(r"측량.{0,5}(?:수수료|비용)|지적측량|한국국토정보공사", q)
        survey_fee = survey_fee or (not focus and intent == "수수료" and "연접" in q)
        if not focus and intent and not survey_fee:
            subjects = ["분할", "합병", "지목변경"] + (["지적측량"] if intent == "수수료" else [])
            return result("insufficient", f"어떤 업무의 {intent}를 확인할까요? 관련 업무를 골라 주세요.",
                          followups=[f"{topic} {intent}" for topic in subjects])

        # Standard headings answer ordinary administrative questions. Specific
        # case facts are ranked separately to avoid applying a generic deadline.
        guide_matches = [g for g in GUIDES if g.topic in focus and re.search(g.cues, q)]
        if "분할" in focus and "지목변경" in focus and re.search(r"일부|부분", q):
            refs = [self.reference((66, "4.3.2")), self.reference((69, "4.4.3"))]
            if not intent or intent == "첨부서류":
                answer = ("한 필지의 일부가 형질변경 등으로 용도가 달라져 분할이 필요한 경우, "
                          "편람은 분할을 신청할 때 지목변경 신청서를 함께 제출하도록 안내합니다. "
                          "분할 허가 대상이면 허가서 사본도 필요합니다.")
                if intent == "첨부서류":
                    extras, item = self.procedure("지목변경", intent, tokens)
                    refs.append(item)
                    answer += "\n\n지목변경 첨부서류\n" + extras
                return result("matched", answer, refs,
                              ["용도 변경된 범위, 인허가 및 준공 여부, 주된 용도에 포함되는 부분인지 확인하세요."])
        if intent == "수수료":
            if survey_fee:
                if "연접" in q:
                    return result("matched",
                                  "사례 3-53의 2020년 회신은 같은 지번 또는 연접 필지에 두 종목 이상의 지적측량을 신청해 "
                                  "한 번의 측량으로 마치는 경우, 당시 기준으로 추가 종목 기본단가의 30%를 감면한다고 설명합니다.",
                                  [self.reference("case-3-53")],
                                  ["측량 종목, 대상 필지, 한 번의 측량으로 완료하는지와 신청 시점의 수수료 기준을 확인하세요."])
                ranked = self.search(search_question + " 지적측량수수료")
                return result("related" if ranked else "insufficient",
                              "지적측량 수수료는 작업 종류와 대상 필지 등 산정 조건이 필요합니다. "
                              "관련 사례에서 산정 방식을 확인하고, 실제 금액은 신청 시점의 수수료 기준으로 계산해야 합니다.",
                              [e for _, _, e in ranked[:3]],
                              ["의뢰할 측량 종목과 소재지, 필지 수, 면적을 확인하세요."])
            fees = [FEES[t] for t in focus if t in FEES]
            if fees:
                return result("matched", "2022년 편람에 실린 지적공부정리 신청 수수료입니다.\n\n" +
                              "\n".join(f"• {fee}" for fee in fees) +
                              "\n\n분할·등록전환 등에 필요한 지적측량 수수료는 별도입니다.", [self.reference((16, "1.7"))],
                              ["감면·면제 사유와 현재 적용 금액은 신청 전에 확인하세요."])
        if focus and intent and intent != "수수료" and not (intent == "의의" and guide_matches):
            procedural = [self.procedure(t, intent, tokens) for t in focus]
            procedural = [(t, response) for t, response in zip(focus, procedural) if response is not None]
            if procedural:
                refs = [response[1] for _, response in procedural]
                answers = [f"{t} · {intent}\n{response[0]}" for t, response in procedural]
                if intent == "첨부서류":
                    for guide in guide_matches:
                        guide_sources = [self.reference(loc) for loc in guide.references]
                        if all(guide_sources):
                            answers.append(guide.answer)
                            refs.extend(guide_sources)
                return result("matched", "\n\n".join(answers), refs, [g.check for g in guide_matches[:1]])

        if guide_matches:
            refs, answers, checks = [], [], []
            for guide in guide_matches:
                source = [self.reference(loc) for loc in guide.references]
                if not all(source):
                    continue
                refs.extend(source)
                answers.append(guide.answer)
                checks.append(guide.check)
            if answers:
                return result("matched", "\n\n".join(answers), refs, checks)

        broad = len(focus) == 1 and (
            not (set(tokens) - {focus[0], "토지" + focus[0], "토지이동", "토지이동업무"}) or
            re.fullmatch(r"(?:토지)?"+re.escape(focus[0])+r"(?:가능여부|가능한가요|할수있나요|가능할까요|조건|요건|가능조건|이가능한가요|신청가능한가요|할수있는지|이가능할까요)(?:이?뭐(?:야|예요)|은무엇인가요)?", q) or
            (focus[0] == "합병" and re.search(r"뭐.?가?같아야|무엇이같아야|어떤조건", q)) or
            (focus[0] == "분할" and re.fullmatch(r"(?:땅을?)?(?:둘로|두개로)?쪼[개갤].{0,8}", q)))
        if broad and focus[0] == "분할":
            return result("related", "분할 목적과 대상 토지의 조건이 필요합니다. 편람은 매매 등 소유자의 필요, 불합리한 지상경계의 시정, 일부 용도 변경에 따른 분할 등을 구분합니다. 용도지역, 건축물 유무, 분할 후 면적에 따라 허가와 분할 제한을 함께 검토합니다.",
                          [self.reference(x) for x in [(66, "4.3.1"), (67, "4.3.4"), (71, "4.6")]],
                          ["분할 목적, 용도지역, 건축물 유무, 분할 전후 면적을 알려주세요."])
        if broad and focus[0] == "합병":
            return result("related", "두 필지의 조건을 대조해야 합니다. 편람은 지번부여지역·지목·소유자, 연접 여부, 축척, 공유지분, 등기된 권리 등을 합병 제한의 판단 기준으로 제시합니다.",
                          [self.reference((129, "5.4")), self.reference((128, "5.2"))],
                          ["두 필지의 지목·소유자·공유지분이 같은지, 경계를 맞대는지, 각 필지에 어떤 등기가 있는지 알려주세요."])
        if broad:
            definition = self.procedure(focus[0], "의의", tokens)
            if definition:
                overview, item = definition
                return result("matched", overview, [item])

        ranked = self.search(search_question)
        if not ranked or ranked[0][0] < 10 or ranked[0][1] < .27:
            return result("insufficient", "두 자료에서 질문에 대응하는 근거를 찾지 못했습니다. 검토하려는 토지이동 종류와 판단이 필요한 사실을 함께 적어 주세요.")
        score, coverage, best = ranked[0]
        selected = [best] + [e for s, _, e in ranked[1:] if s >= score * .55][:2]
        row = best.data
        if not broad and row.get("answer") and score >= 24 and coverage >= .55:
            label = "관련 " + row["kind"]
            reply = clip(row["answer"], tokens, 650)
            return result("related", f"{label} · {row['title']}\n\n회신 발췌\n{reply}", selected,
                          ["아래 근거에서 사례의 질의 내용과 입력한 조건이 일치하는지 확인하세요."])
        if row["kind"] == "서식 원문" or row.get("image_only"):
            return result("related", "관련 서식은 이미지로 수록돼 있습니다. 아래 PDF 원문에서 항목과 작성 방법을 확인하세요.", selected)
        if best.doc == "handbook" and coverage >= .5 and row["kind"] == "업무편람" and not row.get("layout_sensitive"):
            return result("related", "질문과 관련된 편람 본문입니다.\n\n" + clip(row["body"], tokens, 1000), selected,
                          ["구체적인 토지의 조건에 적용하려면 해당 절의 요건과 예외를 함께 확인하세요."])
        return result("related", "관련 항목을 찾았지만 질문의 조건에 그대로 적용할 수 있는 결론은 확인되지 않았습니다. 아래 자료에서 대상 토지와 신청 사유가 일치하는지 살펴보세요.", selected)

    def procedure(self, topic, intent, tokens):
        if intent == "처리절차" and topic in PROCEDURES:
            text, locator = PROCEDURES[topic]
            return text, self.reference(locator)
        if intent == "처리기간" and topic in PROCESSING_TIMES:
            text, locator = PROCESSING_TIMES[topic]
            return (text + "로 안내합니다. 토지표시변경등기가 필요한 경우에는 지체 없이 등기를 촉탁하며, "
                    "등기완료 통지서를 접수한 날부터 15일 이내에 지적정리를 통지합니다. "
                    "등기가 필요 없는 경우 지적공부 등록일부터 7일 이내에 통지합니다."), self.reference(locator)
        chapter = str(CHAPTERS[topic]) + "."
        needle = "신청방법" if topic == "합병" and intent == "첨부서류" else intent
        rows = [e for e in self.entries if e.doc == "handbook" and
                e.data["title"].startswith(chapter) and e.title.endswith(needle)]
        if not rows:
            return None
        item = min(rows, key=lambda e: (not bool(re.search(r"\d+\.\d+\.\d+", e.data["title"])), e.data["page"]))
        if item.data.get("layout_sensitive"):
            return "편람의 처리기간 표는 아래 원문을 열면 업무 단계별로 확인할 수 있습니다.", item
        return clip(item.data["body"], tokens, 1500), item
