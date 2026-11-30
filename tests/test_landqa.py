import unittest

from guidance import GUIDES, PROCEDURES, PROCESSING_TIMES
from landqa import Library


class LandQuestionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.library = Library()

    def test_all_summaries_point_to_source_records(self):
        locations = [loc for guide in GUIDES for loc in guide.references]
        locations += [loc for table in (PROCEDURES, PROCESSING_TIMES) for _, loc in table.values()]
        for location in locations:
            with self.subTest(location=location):
                self.assertIsNotNone(self.library.reference(location))

    def test_topics_keep_their_own_conditions(self):
        cases = (
            ("맹지가 생겨도 토지분할할 수 있나요?", "case-3-86", "개발행위허가"),
            ("건축물에 위반 사항이 있어도 대지를 분할할 수 있나요?", "handbook-97-1", "시정조치"),
            ("땅이 붙어 있고 신탁등기가 있으면 합필할 수 있나요?", "handbook-127-2", "등기사항까지 동일"),
            ("농지전용허가는 없이 개발행위 준공만 받았는데 지목변경을 할 수 있나요?", "case-5-45", "농지를 도로"),
            ("경지정리 농지를 정확히 2천㎡가 되도록 나눠도 되나요?", "handbook-70-1", "2천㎡를 넘어야"),
            ("한 필지 일부를 분할하고 지목변경하려면 필요한 서류는?", "handbook-69-1", "함께 제출"),
        )
        for question, source, phrase in cases:
            with self.subTest(question=question):
                reply = self.library.ask(question)
                self.assertEqual("matched", reply["status"])
                self.assertIn(source, [item["id"] for item in reply["sources"]])
                self.assertIn(phrase, reply["answer"])

    def test_followup_preserves_transaction(self):
        history = [{"question": "한 필지에만 근저당권이 있으면 합병할 수 있나요?"}]
        reply = self.library.ask("은행이 동의하면요?", history)
        self.assertIn("은행이 동의해도 합병할 수 없", reply["answer"])
        self.assertIn("handbook-135-2", [item["id"] for item in reply["sources"]])

    def test_short_keywords_return_grounded_answers(self):
        cases = (
            ("맹지 분할", "case-3-86"),
            ("금융기관 승낙, 근저당", "handbook-135-2"),
            ("지목변경 서류", "handbook-143-1"),
            ("논에서 밭", "handbook-145-1"),
            ("전 · 답", "handbook-145-1"),
            ("인접경계 소유자 승낙", "handbook-323-2"),
            ("농지전용허가 없음 준공", "case-5-45"),
            ("경지정리 2천㎡", "handbook-70-1"),
            ("공유물분할판결 원고", "case-3-124"),
            ("연접지 수수료", "case-3-53"),
            ("공유수면 매립 미등록", "handbook-28-1"),
        )
        for question, expected in cases:
            with self.subTest(question=question):
                reply = self.library.ask(question)
                self.assertEqual("matched", reply["status"])
                self.assertIn(expected, [source["id"] for source in reply["sources"]])

    def test_short_followup_reuses_inferred_topic(self):
        reply = self.library.ask("서류", [{"question": "근저당 은행 동의"}])
        self.assertEqual("handbook-131-1", reply["sources"][0]["id"])
        self.assertIn("합병", reply["notes"][0])

    def test_ambiguous_keywords_offer_specific_choices(self):
        for question, expected in (
            ("무허가 건축물", ["무허가 건축물 분할", "무허가 건축물 합병"]),
            ("연접지", ["합병 연접", "지적측량 연접지 수수료"]),
            ("합병 기간", ["합병 신청기한", "합병 처리기간"]),
        ):
            with self.subTest(question=question):
                reply = self.library.ask(question)
                self.assertEqual("insufficient", reply["status"])
                self.assertEqual([], reply["sources"])
                self.assertEqual(expected, reply["followups"])
                for followup in expected:
                    self.assertTrue(self.library.ask(followup)["sources"], followup)

    def test_standalone_year_does_not_treat_old_fees_as_current(self):
        reply = self.library.ask("2026 합병 비용")
        self.assertEqual("insufficient", reply["status"])
        self.assertIn("2022년 자료", reply["answer"])

    def test_corrected_reply_and_historical_scope(self):
        reply = self.library.ask("사례 5-267")
        self.assertEqual("case-5-268", reply["sources"][0]["id"])
        reply = self.library.ask("현행 기준에서 맹지 분할이 가능한가요?")
        self.assertEqual("insufficient", reply["status"])
        self.assertTrue(reply["sources"])
        self.assertEqual("insufficient", self.library.ask("회사를 합병하려면 어떻게 하나요?")["status"])
