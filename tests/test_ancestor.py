import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from urllib.parse import urlencode
import unittest
from unittest.mock import patch

from app import make_handler
from landqa import Library
from law_topics import plan_laws
from test_hosted import request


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
                    record("overview", "조상땅찾기 서비스 개요", 4, ["토지소유현황"]),
                    record("eligibility", "방문·온라인 신청 자격과 접수처", 5, ["접수처"]),
                    record("period", "방문·온라인 처리기간", 5, ["처리기간"]),
                    record("documents", "방문 구비서류", 6, ["구비서류"]),
                    record("proxy", "대리 신청 위임장", 6, ["위임장"]),
                    record("form-proxy", "위임장 서식", 46, ["서식"]),
                    record("name-search", "성명 조회", 17, ["등록번호없음"]),
                    {**record("faq-12", "상속포기 질의", 68, ["상속포기"]),
                     "body": "매뉴얼 질의회신 발췌", "review": ["법원의 상속포기 확인 서류를 확인합니다."]},
                    record("faq-22", "법원 선임 상속재산관리인 질의", 71, ["재산관리인"]),
                    record("faq-43", "제적등본 사망일 누락 질의", 76, ["사망일미기재"]),
                    record("faq-56", "성명 조회 관련 질의회신", 80, ["동명이인"]),
                    record("faq-18", "대습상속 안내", 69, ["대습상속"]),
                ],
            }), encoding="utf-8")
            cls.local = Library(ancestor_index=index)

    def local_request(self, method, url, body=None, library=None):
        handler = make_handler(library or self.local, {})
        return request(handler, method, url, body, host="127.0.0.1:8765",
                       server=SimpleNamespace(server_port=8765))

    def test_specific_variant_opens_a_manual_article(self):
        reply = self.local.ask("조상땅찾기 위임장 서식")
        self.assertEqual("matched", reply["status"])
        self.assertEqual("/#manual/ancestor-form-proxy", reply["sources"][0]["url"])

    def test_catalog_search_and_detail(self):
        browse = "/api/manual/ancestor"
        code, _, catalog = self.local_request("GET", browse)
        self.assertEqual(200, code)
        self.assertEqual(12, catalog["total"])
        self.assertEqual("조상땅찾기 테스트 매뉴얼", catalog["title"])
        self.assertNotIn("body", catalog["records"][0])

        code, _, found = self.local_request("GET", browse + "?" + urlencode({"q": "위임장 서식"}))
        self.assertEqual(200, code)
        self.assertEqual("ancestor-form-proxy", found["records"][0]["id"])
        code, _, article = self.local_request("GET", browse + "/" + found["records"][0]["id"])
        self.assertEqual(200, code)
        self.assertEqual("위임장 서식", article["body"])
        self.assertEqual("43", article["printed"])
        self.assertNotIn("source_path", article)
        self.assertNotIn("sha256", article)

        code, _, detail = self.local_request("GET", browse + "/ancestor-faq-12")
        self.assertEqual(200, code)
        self.assertEqual(["법원의 상속포기 확인 서류를 확인합니다."], detail["review"])

        _, _, empty = self.local_request("GET", browse + "?" + urlencode({"q": "검색어에해당하는자료없음"}))
        self.assertEqual([], empty["records"])

    def test_catalog_is_local_and_internal_links_survive_http(self):
        code, _, _ = self.local_request("GET", "/api/manual/ancestor", library=Library())
        self.assertEqual(404, code)
        code, _, _ = self.local_request("GET", "/api/manual/ancestor/case-3-86")
        self.assertEqual(404, code)
        code, _, _ = self.local_request("GET", "/pdf/ancestor")
        self.assertEqual(404, code)

        body = json.dumps({"question": "조상땅찾기 위임장 서식"}, ensure_ascii=False).encode("utf-8")
        with patch("landqa_http.review_law", return_value={"status": "not_applicable"}):
            code, _, result = self.local_request("POST", "/api/ask", body)
        self.assertEqual(200, code)
        self.assertEqual("/#manual/ancestor-form-proxy", result["sources"][0]["url"])

    def test_name_lookup_cites_both_the_procedure_and_faq(self):
        reply = self.local.ask("조상땅찾기 주민등록번호 없음")
        self.assertEqual([17, 80], [source["page"] for source in reply["sources"]])

    def test_followup_uses_earlier_ancestor_topic(self):
        history = [{"question": "조상땅찾기"}]
        reply = self.local.ask("대습상속", history)
        self.assertEqual("조상땅찾기", reply["topic"])
        self.assertEqual("ancestor-faq-18", reply["sources"][0]["id"])
        self.assertEqual("76", plan_laws("대습상속", history).statutes[0].article)

    def test_natural_questions_select_the_relevant_manual_entry(self):
        questions = {
            "조상땅찾기 구비서류가 무엇인가요?": "documents",
            "조상땅찾기 할 때 꼭 챙겨야 할 게 뭐가 있을까요?": "documents",
            "할아버지 명의로 된 땅을 찾아보려는데 준비물이 있나요?": "documents",
            "아버지가 돌아가셨는데 소유하신 토지를 알아보려면?": "eligibility",
            "조상땅찾기 얼마 걸리나요?": "period",
        }
        for question, entry in questions.items():
            with self.subTest(question=question):
                reply = self.local.ask(question)
                self.assertEqual("matched", reply["status"])
                self.assertEqual("ancestor-" + entry, reply["sources"][0]["id"])

    def test_followups_do_not_repeat_the_previous_form(self):
        history = [{"question": "조상땅찾기 위임장 서식"}]
        for question, entry in (("그럼 기본증명서도 가져가야 하나요?", "documents"),
                                ("며칠 정도 걸리나요?", "period"),
                                ("어디로 가야 돼요?", "eligibility")):
            with self.subTest(question=question):
                reply = self.local.ask(question, history)
                self.assertEqual("ancestor-" + entry, reply["sources"][0]["id"])

    def test_ordinary_land_questions_do_not_search_private_manual(self):
        for question in ("농지 분할", "아버지 땅 분할이 가능한지 확인하고 싶습니다"):
            reply = self.local.ask(question, [{"question": "조상땅찾기"}])
            self.assertNotEqual("조상땅찾기", reply.get("topic"))
            self.assertTrue(reply["sources"])
            self.assertNotIn("ancestor", {source["doc"] for source in reply["sources"]})
        hosted = Library()
        self.assertNotIn("ancestor", hosted.documents)
        self.assertIsNone(hosted.ancestor_record("ancestor-form-proxy"))

    def test_specific_manual_case_takes_precedence_over_general_words(self):
        questions = (
            ("법원이 지정한 상속재산관리인도 조상땅찾기를 신청할 수 있나요?", "faq-22"),
            ("조상땅찾기 제적등본에 사망 날짜가 적혀 있지 않아요", "faq-43"),
        )
        for question, record_id in questions:
            with self.subTest(question=question):
                reply = self.local.ask(question)
                self.assertEqual("ancestor-" + record_id, reply["sources"][0]["id"])

        history = [{"question": "조상땅찾기 구비서류"}]
        question = "상속포기 결정문이 있어요"
        reply = self.local.ask(question, history)
        self.assertEqual("ancestor-faq-12", reply["sources"][0]["id"])
        self.assertEqual("매뉴얼 질의회신 발췌", reply["sources"][0]["excerpt"])
        self.assertEqual(["법원의 상속포기 확인 서류를 확인합니다."], reply["review"])
        statutes = plan_laws(question, history).statutes
        self.assertIn(("민법", "1042"), {(item.name, item.article) for item in statutes})

    def test_compound_application_question_keeps_both_manual_references(self):
        reply = self.local.ask("조상땅찾기 준비 서류와 처리기간이 궁금합니다")
        self.assertEqual(["ancestor-period", "ancestor-documents"], [source["id"] for source in reply["sources"]])
        self.assertIn("방문 구비서류", reply["review"])

        reply = self.local.ask("조상땅찾기 상속포기한 경우 위임장 서식도 알려주세요")
        self.assertEqual(["ancestor-faq-12", "ancestor-form-proxy"], [source["id"] for source in reply["sources"]])
        self.assertIn("위임장 서식", reply["review"])
