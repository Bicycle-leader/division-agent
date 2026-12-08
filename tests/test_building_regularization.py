import json
import unittest
from datetime import date
from unittest.mock import Mock, patch

from api.ask import handler as ask_handler
from building_regularization import ACT, TOPIC, building_reply, regularization_question
from law_registry import LawRegistry
from law_review import review_law
from law_topics import plan_laws
from test_hosted import request


class BuildingRegularizationTests(unittest.TestCase):
    def test_filing_dates_and_current_lookup_change_at_the_statutory_boundaries(self):
        question = "특정건축물정리법 신고기간이 언제인가요?"
        scheduled = building_reply(question, today=date(2026, 12, 8))
        first_day = building_reply(question, today=date(2026, 12, 17))
        expired = building_reply(question, today=date(2028, 6, 17))
        self.assertNotEqual(scheduled["answer"], first_day["answer"])
        self.assertNotEqual(first_day["answer"], expired["answer"])
        self.assertTrue(any(source.get("effective_on") == "2026-12-17" for source in scheduled["sources"]))
        self.assertFalse(plan_laws(question, today=date(2026, 12, 16)).statutes)
        self.assertTrue(plan_laws(question, today=date(2028, 6, 16)).statutes)
        self.assertFalse(plan_laws(question, today=date(2028, 6, 17)).statutes)

    def test_historical_filing_question_and_construction_year_are_different(self):
        today = date(2026, 12, 8)
        historical = building_reply("2014년 당시 특정건축물정리법 신고기간", today=today)
        self.assertTrue(any(source.get("effective_on") == "2014-01-17" for source in historical["sources"]))
        self.assertFalse(plan_laws("2014년 당시 특정건축물정리법", today=date(2026, 12, 20)).statutes)
        current = building_reply("2014년에 지은 다가구주택을 양성화할 수 있나요?", today=today)
        self.assertTrue(any(source.get("effective_on") == "2026-12-17" for source in current["sources"]))

    def test_scope_context_carries_forward_without_hijacking_a_land_question(self):
        history = [{"question": "위반건축물 양성화 신고 대상"}]
        self.assertTrue(regularization_question("그럼 어떤 서류를 준비해야 하나요?", history))
        self.assertTrue(regularization_question("근린생활시설 양성화"))
        for question in ("무허가 건축물 있는 토지 분할", "분할 구비서류", "등록전환 신청", "조상땅찾기 구비서류"):
            with self.subTest(question=question):
                self.assertFalse(regularization_question(question, history))

    def test_hosted_question_cites_promulgated_law_and_decree_without_an_api_key(self):
        payload = {"question": "부안군 위반건축물 양성화 신고에 필요한 서류", "jurisdiction": "부안군"}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with patch("law_review.LawRegistry", return_value=LawRegistry("", today=date(2026, 12, 8))):
            status, _, result = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, status)
        self.assertEqual(TOPIC, result["topic"])
        self.assertEqual("building-special-act", result["basis"])
        self.assertNotIn("ordinance", result)
        self.assertIn("설계도서", result["answer"] + "\n".join(result["review"]))
        self.assertTrue(all(source["doc"] == "building-official" for source in result["sources"]))
        self.assertTrue(any("286993" in source["url"] for source in result["sources"]))
        self.assertTrue(any("292483" in source["url"] and "joNo=000600" in source["url"] for source in result["sources"]))

    def test_live_lookup_does_not_report_a_2014_same_name_edition_as_current(self):
        registry = Mock(spec=LawRegistry, today=date(2026, 12, 17), configured=True)
        registry.statutes.return_value = [{"title": ACT, "article_number": "3", "effective_on": "2014-01-17"}]
        result = review_law("특정건축물정리법 제3조", registry=registry)
        registry.statutes.assert_called()
        self.assertEqual("unavailable", result["status"])
        self.assertEqual([], result["sources"])
