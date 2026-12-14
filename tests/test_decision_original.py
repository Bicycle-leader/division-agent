from importlib import import_module
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import make_handler
from decision_original import OriginalUnavailable, decision_original
from law_original_text import read_law_original
from test_hosted import request


HOSTED = import_module("api.decision-original").handler
ENDPOINT = "/api/decision-original"


class DecisionOriginalTests(unittest.TestCase):
    def test_invalid_inputs_never_fetch(self):
        with patch("decision_original._fetch") as fetch:
            for query in ("id=https%3A%2F%2Fexample.com", "id=prec-1", "id=precedent-1"):
                code, _, result = request(HOSTED, "GET", ENDPOINT + "?" + query)
                self.assertEqual(404, code)
                self.assertEqual("unavailable", result["kind"])
            code, _, _ = request(HOSTED, "GET", ENDPOINT + "?id=precedent-239925&url=https%3A%2F%2Fexample.com")
            self.assertEqual(400, code)
            fetch.assert_not_called()

    def test_local_and_hosted_readers_return_same_text_schema(self):
        sections = [{"title": "전문", "text": "주문\n\n이유"}]
        with patch("landqa_http.decision_original", return_value={"kind": "text", "sections": sections}):
            hosted = request(HOSTED, "GET", ENDPOINT + "?id=precedent-239925")
            local = request(make_handler(None, {}), "GET", ENDPOINT + "?id=precedent-239925",
                            host="127.0.0.1:8765", server=SimpleNamespace(server_port=8765))
        for code, headers, result in (hosted, local):
            self.assertEqual(200, code)
            self.assertEqual("application/json", headers.get_content_type())
            self.assertEqual({"kind": "text", "sections": sections}, result)

    def test_law_reader_retains_official_header_and_nested_headings(self):
        html = """
            <div id="conTop"><h2>토지분할</h2><p>대법원 2023. 1. 1. 선고</p></div>
            <div id="conScroll02">
              <h4>전문</h4><p>사건 정보</p>
              <h5>【주문】</h5><p>상고를 기각한다.</p>
              <h6>【이유】</h6><p>첫 문단.</p><p>마지막 문단.</p>
            </div>
            <div><p>사이트 도구</p></div>
        """
        sections = read_law_original("precedent", "official", lambda _: (html.encode(), "text/html"))
        self.assertEqual({"title": "공식 문서 정보", "text": "토지분할\n\n대법원 2023. 1. 1. 선고"}, sections[0])
        self.assertEqual([
            {"title": "", "text": "사건 정보"},
            {"title": "주문", "text": "상고를 기각한다."},
            {"title": "이유", "text": "첫 문단.\n\n마지막 문단."},
        ], sections[1]["subsections"])
        self.assertEqual("사건 정보\n\n주문\n상고를 기각한다.\n\n이유\n첫 문단.\n\n마지막 문단.", sections[1]["text"])

    def test_pdf_metadata_and_binary_share_the_same_origin(self):
        pdf = b"%PDF-1.7\nfixture"
        sections = [{"title": "1쪽", "text": "주문"}, {"title": "2쪽", "text": "결론"}]
        with patch("landqa_http.decision_original", return_value={"kind": "pdf", "body": pdf, "sections": sections}):
            code, _, metadata = request(HOSTED, "GET", ENDPOINT + "?id=acrc-94985")
            self.assertEqual(200, code)
            self.assertEqual(ENDPOINT + "?id=acrc-94985&format=pdf", metadata["url"])
            self.assertEqual(sections, metadata["sections"])
            code, headers, body = request(HOSTED, "GET", metadata["url"])
        self.assertEqual(200, code)
        self.assertEqual("application/pdf", headers.get_content_type())
        self.assertEqual("inline", headers["Content-Disposition"])
        self.assertEqual("SAMEORIGIN", headers["X-Frame-Options"])
        self.assertEqual(pdf, body)

    def test_unavailable_source_returns_readable_error(self):
        with patch("landqa_http.decision_original", side_effect=OriginalUnavailable("공식 사이트에서 확인하세요.")):
            code, _, result = request(HOSTED, "GET", ENDPOINT + "?id=precedent-239925")
        self.assertEqual(502, code)
        self.assertEqual("unavailable", result["kind"])
        self.assertIn("공식 사이트", result["message"])

    def test_tax_source_error_offers_official_search(self):
        html = b'<img src="/LSW/assets/images/common/nts_prec_link_error.png" alt="">'
        with patch("decision_original._fetch", return_value=(html, "text/html")), \
                patch("decision_original._tax_case", return_value=None):
            code, _, result = request(HOSTED, "GET", ENDPOINT + "?id=online-precedent-123456")
        self.assertEqual(502, code)
        self.assertEqual("unavailable", result["kind"])
        self.assertEqual("https://taxlaw.nts.go.kr/pd/USEPDA001M.do?ntstDcmClCd=09", result["alternate_url"])

    def test_missing_law_precedent_uses_catalog_identity_for_tax_original(self):
        document = {
            "kind": "text",
            "sections": [{"title": "판결내용", "text": "주문과 이유가 포함된 공식 원문"}],
            "official_url": "https://taxlaw.nts.go.kr/pd/USEPDA002P.do?ntstDcmId=200000000000022820",
        }
        with patch("decision_original._tax_original_ids", return_value={}), \
                patch("decision_original.read_law_original", return_value=[]), \
                patch("taxlaw_search.find_taxlaw_original", return_value=document) as lookup:
            code, _, result = request(HOSTED, "GET", ENDPOINT + "?id=precedent-623801")
        lookup.assert_called_once_with("2025누8260", "서울고등법원", "2026-07-24")
        self.assertEqual(200, code)
        self.assertEqual(document, result)

    def test_audited_tax_precedent_loads_the_verified_document_id_directly(self):
        tax_id = "000000000000138938"
        document = {"kind": "text", "sections": [{"title": "전문", "text": "같은 사건의 공식 판결문"}]}
        with patch("decision_original._tax_original_ids", return_value={"precedent-306594": tax_id}), \
                patch("decision_original.read_law_original") as primary, \
                patch("taxlaw_search.read_taxlaw_document", return_value=document) as lookup:
            result = decision_original("precedent-306594")
        primary.assert_not_called()
        lookup.assert_called_once_with(tax_id, "2010구단8686", "서울행정법원", "2010-11-09")
        self.assertEqual(document, result)

    def test_available_primary_precedent_skips_tax_lookup(self):
        sections = [{"title": "전문", "text": "국가법령정보센터 공식 원문"}]
        with patch("decision_original.read_law_original", return_value=sections), \
                patch("taxlaw_search.find_taxlaw_original") as lookup:
            result = decision_original("precedent-239925")
        lookup.assert_not_called()
        self.assertEqual({"kind": "text", "sections": sections}, result)

    def test_public_live_record_uses_only_the_canonical_official_path(self):
        sections = [{"title": "회답", "text": "공식 회답입니다."}]
        with patch("decision_original.read_law_original", side_effect=lambda *_: sections) as read:
            result = decision_original("public-molit-360862")
        self.assertEqual(sections, result["sections"])
        kind, url, _ = read.call_args.args
        self.assertEqual("molit", kind)
        self.assertEqual("https://www.law.go.kr/LSW/cgmExpcInfoP.do?cgmExpcDatSeq=360862&ofiClsCd=350102", url)
