from importlib import import_module
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import make_handler
from decision_original import OriginalUnavailable, decision_original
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

    def test_pdf_metadata_and_binary_share_the_same_origin(self):
        pdf = b"%PDF-1.7\nfixture"
        with patch("landqa_http.decision_original", return_value={"kind": "pdf", "body": pdf}):
            code, _, metadata = request(HOSTED, "GET", ENDPOINT + "?id=acrc-94985")
            self.assertEqual(200, code)
            self.assertEqual(ENDPOINT + "?id=acrc-94985&format=pdf", metadata["url"])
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

    def test_public_live_record_uses_only_the_canonical_official_path(self):
        sections = [{"title": "회답", "text": "공식 회답입니다."}]
        with patch("decision_original.read_law_original", side_effect=lambda *_: sections) as read:
            result = decision_original("public-molit-360862")
        self.assertEqual(sections, result["sections"])
        kind, url, _ = read.call_args.args
        self.assertEqual("molit", kind)
        self.assertEqual("https://www.law.go.kr/LSW/cgmExpcInfoP.do?cgmExpcDatSeq=360862&ofiClsCd=350102", url)
