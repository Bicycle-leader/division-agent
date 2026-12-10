import json
import unittest
from datetime import date
from unittest.mock import patch
from urllib.parse import urlsplit

from api.ask import handler as ask_handler
from decision_review import review_decisions
from law_registry import LawRegistry
from test_hosted import request


TODAY = date(2026, 12, 10)


class DecisionReviewTests(unittest.TestCase):
    def test_bundled_docket_and_topic_are_relevant(self):
        offline = LawRegistry("", today=TODAY)
        result = review_decisions("대법원 2023두50349의 요지", registry=offline, today=TODAY)
        self.assertEqual("offline", result["status"])
        self.assertEqual(["2023두50349"], [row["number"] for row in result["records"]])
        result = review_decisions("헌재 판례도 확인해줘", [{"question": "지적재조사 조정금"}], registry=offline, today=TODAY)
        self.assertTrue(result["records"])
        self.assertEqual({"constitutional"}, {row["type"] for row in result["records"]})
        self.assertIsNone(review_decisions("회사합병", registry=offline, today=TODAY))

    def test_official_molit_queries_are_scoped_and_reject_other_agencies(self):
        calls = []

        def transport(action, params):
            calls.append((action, params))
            if action == "lawSearch.do":
                return ("<Search><totalCnt>3</totalCnt>"
                        "<item><법령해석일련번호>99</법령해석일련번호><안건명>토지분할 질의</안건명><안건번호>지적-999</안건번호>"
                        "<해석기관명>법제처</해석기관명><해석일자>20251210</해석일자></item>"
                        "<item><법령해석일련번호>10</법령해석일련번호><안건명>토지분할 질의</안건명><안건번호>지적-100</안건번호>"
                        "<해석기관명>국토교통부</해석기관명><해석일자>20221210</해석일자></item>"
                        "<item><법령해석일련번호>12</법령해석일련번호><안건명>토지분할 질의</안건명><안건번호>지적-120</안건번호>"
                        "<해석기관명>국토교통부</해석기관명><해석일자>20261201</해석일자></item></Search>").encode()
            return "<해석><안건번호>지적-120</안건번호><회답>분할 신청의 요건을 살핍니다.</회답></해석>".encode()

        registry = LawRegistry("fixture", today=TODAY, transport=transport)
        result = review_decisions("국토부 최신 토지분할 회신 (예시 상세주소 123-4)", registry=registry, today=TODAY)
        self.assertEqual("verified", result["status"])
        self.assertEqual("지적-120", result["records"][0]["number"])
        self.assertTrue(all(row["date"] >= "2023-01-01" for row in result["records"]))
        self.assertEqual("토지분할", calls[0][1]["query"])
        self.assertEqual("20230101~20261210", calls[0][1]["explYd"])
        self.assertEqual(["12"], [params["ID"] for action, params in calls if action == "lawService.do"])
        self.assertNotIn("OC", urlsplit(result["records"][0]["url"]).query)

    def test_http_answer_retains_manual_references_ahead_of_decision_evidence(self):
        body = json.dumps({"question": "건축물이 있는 대지의 토지분할 제한"}, ensure_ascii=False).encode()
        offline = LawRegistry("", today=TODAY)
        with patch("decision_review._registry", return_value=offline), patch("law_review.LawRegistry", return_value=offline):
            status, _, result = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, status)
        self.assertTrue({"cases", "handbook"}.intersection(source["doc"] for source in result["sources"]))
        self.assertIn("2023두50349", {row["number"] for row in result["decisions"]["records"]})

    def test_all_matched_records_are_available_to_expand(self):
        records = tuple({"id": f"precedent-{index}", "type": "precedent", "title": "토지분할 판례",
                         "date": "2025-01-01", "number": f"2025두{index}", "keywords": ["토지분할"]}
                        for index in range(1, 6))
        with patch("decision_review._bundled", return_value=records):
            result = review_decisions("토지분할", registry=LawRegistry("", today=TODAY), today=TODAY)
        self.assertEqual([row["id"] for row in records], [row["id"] for row in result["records"]])
