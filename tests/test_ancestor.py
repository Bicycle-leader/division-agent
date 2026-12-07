import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from landqa import Library
from law_topics import plan_laws


def record(id, title, page, keywords):
    return {"id": "ancestor-" + id, "title": title, "page": page, "end_page": page,
            "printed": str(page - 3), "section": "업무 매뉴얼", "kind": "업무 매뉴얼",
            "body": title, "answer": title, "keywords": keywords}


class AncestorQuestions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with TemporaryDirectory() as folder:
            index = Path(folder) / "ancestor.json"
            index.write_text(json.dumps({
                "title": "조상땅찾기 테스트 매뉴얼", "pages": 81, "sha256": "0" * 64,
                "records": [
                    record("documents", "방문 구비서류", 6, ["구비서류"]),
                    record("proxy", "대리 신청 위임장", 6, ["위임장"]),
                    record("form-proxy", "위임장 서식", 46, ["서식"]),
                    record("name-search", "성명 조회", 17, ["등록번호없음"]),
                    record("faq-56", "성명 조회 관련 질의회신", 80, ["동명이인"]),
                    record("faq-18", "대습상속 안내", 69, ["대습상속"]),
                ],
            }), encoding="utf-8")
            cls.local = Library(ancestor_index=index)

    def test_specific_variant_points_to_correct_pdf(self):
        reply = self.local.ask("조상땅찾기 위임장 서식")
        self.assertEqual("matched", reply["status"])
        self.assertEqual("/pdf/ancestor#page=46", reply["sources"][0]["url"])

    def test_name_lookup_cites_both_the_procedure_and_faq(self):
        reply = self.local.ask("조상땅찾기 주민등록번호 없음")
        self.assertEqual([17, 80], [source["page"] for source in reply["sources"]])

    def test_followup_uses_earlier_ancestor_topic(self):
        history = [{"question": "조상땅찾기"}]
        reply = self.local.ask("대습상속", history)
        self.assertEqual("조상땅찾기", reply["topic"])
        self.assertEqual("ancestor-faq-18", reply["sources"][0]["id"])
        self.assertEqual("76", plan_laws("대습상속", history).statutes[0].article)

    def test_ordinary_land_questions_do_not_search_private_manual(self):
        self.assertNotIn("ancestor", {source["doc"] for source in self.local.ask("농지 분할")["sources"]})
        hosted = Library()
        self.assertNotIn("ancestor", hosted.documents)
        self.assertFalse(hosted.ask("조상땅찾기 서류")["sources"])
