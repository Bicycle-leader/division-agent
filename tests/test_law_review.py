import json
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from unittest.mock import patch

from api.ask import handler as ask_handler
from law_registry import LawRegistry, LawRegistryError
from law_review import review_law, select_jurisdiction
from law_topics import FARM, FOREST, plan_laws
from test_hosted import request


def xml(name, rows):
    root = ET.Element(name)
    for tag, fields in rows:
        row = ET.SubElement(root, tag)
        for field, value in fields.items():
            ET.SubElement(row, field).text = value
    return ET.tostring(root, encoding="utf-8")


class OfficialFixture:
    """Small synthetic responses with the documented DRF XML fields."""

    def __init__(self):
        self.calls = []

    def __call__(self, action, params):
        self.calls.append((action, {k: v for k, v in params.items() if k != "OC"}))
        if params["target"] == "eflaw":
            if action == "lawSearch.do":
                if params["query"] != FARM:
                    return b"<LawSearch><totalCnt>0</totalCnt></LawSearch>"
                return xml("LawSearch", [
                    ("law", {"법령명한글": FARM + " 시행령", "법령일련번호": "502", "시행일자": "20260201"}),
                    ("law", {"법령명한글": FARM, "법령일련번호": "501", "시행일자": "20270101"}),
                    ("law", {"법령명한글": FARM, "법령일련번호": "500", "시행일자": "20260918"}),
                ])
            assert params["MST"] == "500" and params["efYd"] == "20260918"
            return xml("법령", [
                ("기본정보", {"법령명_한글": FARM, "시행일자": "20260918"}),
                ("조문단위", {
                    "조문번호": "22", "조문여부": "조문", "조문제목": "농지 소유의 세분화 방지",
                    "조문시행일자": "20240817", "조문내용": "분할 기준과 예외를 확인한다.",
                    "항내용": "추가 요건",
                }),
                ("조문단위", {"조문번호": "34", "조문제목": "농지의 전용허가",
                            "조문내용": "농지전용 허가 여부를 확인한다."}),
                ("조문단위", {"조문번호": "90", "조문시행일자": "20270101", "조문내용": "시행 예정"}),
            ])
        assert params["target"] == "ordin"
        if action == "lawSearch.do":
            return xml("OrdinSearch", [
                ("ordin", {"자치법규명": "부안군 군계획 조례", "지자체기관명": "전북특별자치도 부안군",
                           "자치법규종류": "조례", "자치법규일련번호": "601", "시행일자": "20240601"}),
                ("ordin", {"자치법규명": "부안군 군계획 조례", "지자체기관명": "전라남도 부안군",
                           "자치법규종류": "조례", "자치법규일련번호": "602", "시행일자": "20260201"}),
            ])
        assert params["MST"] == "601"
        return xml("자치법규", [
            ("자치법규기본정보", {"자치법규명": "부안군 군계획 조례", "시행일자": "20240601",
                              "지자체기관명": "전북특별자치도 부안군"}),
            ("조문단위", {"조문번호": "20", "조문여부": "Y", "조제목": "토지분할 제한",
                         "조내용": "토지분할의 세부 기준을 적용한다."}),
            ("조문단위", {"조문번호": "21", "조문여부": "Y", "조제목": "위원회",
                         "조내용": "위원회를 구성한다."}),
        ])


class LawReviewTests(unittest.TestCase):
    def setUp(self):
        self.fixture = OfficialFixture()
        self.registry = LawRegistry("fixture", transport=self.fixture, today=date(2026, 11, 30))

    def test_exact_effective_version_and_clause_dates(self):
        data = self.registry.statutes(FARM, ("22", "34", "90"))
        self.assertEqual(["22", "34"], [source["article_number"] for source in data])
        self.assertEqual(("2024-08-17", "조문 시행일"),
                         (data[0]["effective_on"], data[0]["effective_basis"]))
        self.assertIn("추가 요건", data[0]["excerpt"])
        self.assertEqual(("2026-09-18", "법령 시행일"),
                         (data[1]["effective_on"], data[1]["effective_basis"]))
        self.assertNotIn("OC=", json.dumps(data))
        self.assertEqual(2, len(self.fixture.calls))

    def test_ordinance_checks_issuing_body_and_variant_titles(self):
        sources = self.registry.ordinance("도시계획 조례", "전북 부안군", ("토지분할",))
        self.assertEqual(["20"], [source["article_number"] for source in sources])
        self.assertEqual("2024-06-01", sources[0]["effective_on"])
        self.assertEqual("전북특별자치도 부안군", sources[0]["jurisdiction"])
        self.assertEqual([], self.registry.ordinance("도시계획 조례", "경기도 부안군", ("토지분할",)))
        exact = self.registry.ordinance("도시계획 조례", "전북 부안군", ("토지분할",), article_numbers=("21",))
        self.assertEqual(["21"], [source["article_number"] for source in exact])

    def test_official_errors_do_not_expose_the_credential(self):
        def unavailable(*_):
            raise OSError("fixture credential")
        registry = LawRegistry("fixture", transport=unavailable)
        with self.assertRaises(LawRegistryError) as error:
            registry.statute(FARM, "22")
        self.assertNotIn("fixture", str(error.exception))

    def test_missing_key_shows_links_and_preserves_scope(self):
        result = review_law("전북 부안군, 농지 분할", registry=LawRegistry(""))
        self.assertEqual("unavailable", result["status"])
        self.assertEqual("전북 부안군", result["jurisdiction"])
        self.assertFalse(result["sources"])
        self.assertFalse(result.get("checked_on"))
        self.assertTrue(any(x["label"] == "농지법 제22조" for x in result["candidates"]))

    def test_combined_http_answer_preserves_historical_and_live_sources(self):
        body = json.dumps({
            "question": "경지정리 농지 분할 2천㎡", "jurisdiction": "전북특별자치도 부안군",
        }, ensure_ascii=False).encode("utf-8")
        with patch("law_review.LawRegistry", return_value=self.registry):
            status, _, result = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, status)
        self.assertTrue(result["sources"][0]["id"].startswith("handbook-"))
        self.assertEqual("partial", result["legal"]["status"])
        self.assertTrue(result["legal"]["checked_on"])
        self.assertEqual({"statute", "ordinance"}, {s["kind"] for s in result["legal"]["sources"]})
        self.assertTrue(all(s["effective_on"] and s["url"] for s in result["legal"]["sources"]))

    def test_plan_scopes_national_law_and_separates_place_names_from_addresses(self):
        statute_numbers = {(item.name, item.article) for item in plan_laws("임야 산지전용 지목변경").statutes}
        self.assertIn((FOREST, "14"), statute_numbers)
        self.assertIn((FOREST, "21-3"), statute_numbers)
        self.assertFalse(plan_laws("회사 합병").statutes)
        self.assertEqual("", select_jurisdiction("농지 분할", "전북 부안군 123-4"))
        self.assertEqual("경기도 용인시", select_jurisdiction("경기도 용인시, 맹지 분할", ""))

    def test_buan_attachment_provides_two_distinct_subdivision_clauses_without_a_key(self):
        body = json.dumps({"question": "부안군 녹지지역 토지분할 허가기준"}, ensure_ascii=False).encode("utf-8")
        with patch("law_review.LawRegistry", return_value=LawRegistry("")):
            code, _, answer = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, code)
        self.assertEqual("unavailable", answer["legal"]["status"])
        self.assertEqual("전북특별자치도 부안군", answer["legal"]["jurisdiction"])
        ordinance = answer["ordinance"]
        self.assertEqual(("제2956호", "2025-07-18"), (ordinance["number"], ordinance["effective_on"]))
        self.assertEqual(["24", "24-2"], [source["article_number"] for source in ordinance["sources"]])
        self.assertIn("200제곱미터 이상", ordinance["sources"][0]["excerpt"])
        self.assertIn("1,650㎡이상", ordinance["sources"][1]["excerpt"])

    def test_buan_attachment_exact_reference_and_jurisdiction(self):
        questions = (
            ({"question": "부안군 군계획 조례 제24조의2"}, "제24조의2"),
            ({"question": "별표 24", "jurisdiction": "부안군"}, "별표 24"),
            ({"question": "부안군 군계획 조례 부칙 제2조"}, "부칙"),
            ({"question": "전북 고창군 부안면 토지분할 허가기준"}, None),
            ({"question": "부안군 분할", "jurisdiction": "전북 고창군"}, None),
            ({"question": "부안군 건축 조례 제20조", "jurisdiction": "부안군"}, None),
        )
        for payload, expected in questions:
            with self.subTest(question=payload["question"]):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                with patch("law_review.LawRegistry", return_value=LawRegistry("")):
                    code, _, answer = request(ask_handler, "POST", "/api/ask", body)
                self.assertEqual(200, code)
                if expected is None:
                    self.assertNotIn("ordinance", answer)
                else:
                    self.assertEqual("ordinance-attachment", answer["basis"])
                    self.assertTrue(answer["ordinance"]["sources"][0]["article"].startswith(expected))
