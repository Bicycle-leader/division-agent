"""Exercise the Vercel entry points without listening on a socket."""
import json
import unittest
from http.client import HTTPResponse
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

from api.ask import handler as ask_handler
from api.status import handler as status_handler


ROOT = Path(__file__).resolve().parents[1]


def request(handler, method, path, body=None, *, host="division-agent.vercel.app", server=None):
    headers = [f"{method} {path} HTTP/1.0", f"Host: {host}"]
    if body is not None:
        scheme = "http" if host.startswith("127.0.0.1:") else "https"
        headers += [
            f"Origin: {scheme}://{host}",
            "Content-Type: application/json",
            f"Content-Length: {len(body)}",
        ]
    wire = ("\r\n".join(headers) + "\r\n\r\n").encode("ascii") + (body or b"")
    output = BytesIO()
    connection = Mock()
    connection.makefile.return_value = BytesIO(wire)
    connection.sendall.side_effect = output.write
    handler(connection, ("127.0.0.1", 0), server)

    response = HTTPResponse(Mock(makefile=Mock(return_value=BytesIO(output.getvalue()))))
    response.begin()
    content = response.read()
    payload = json.loads(content) if response.headers.get_content_type() == "application/json" and content else content
    return response.status, response.headers, payload


class HostedTests(unittest.TestCase):
    def test_only_web_assets_are_published_as_static_files(self):
        config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
        output = ROOT / config["outputDirectory"]
        self.assertEqual(ROOT / "web", output)
        for file in ("index.html", "style.css", "app.js"):
            self.assertTrue((output / file).is_file(), file)
        self.assertFalse((output / "data").exists())

    def test_hosted_status(self):
        code, headers, payload = request(status_handler, "GET", "/api/status")
        self.assertEqual(200, code)
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        self.assertEqual("hosted", payload["mode"])
        self.assertEqual({"cases", "handbook"}, {doc["id"] for doc in payload["documents"]})
        self.assertTrue(all(doc["records"] > 0 for doc in payload["documents"]))
        self.assertTrue(all(doc["available"] is False for doc in payload["documents"]))

    def test_hosted_ask_keeps_citations_without_local_pdf_links(self):
        body = json.dumps({"question": "지목변경 신청에 필요한 서류는 무엇인가요?"}, ensure_ascii=False).encode("utf-8")
        code, headers, payload = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, code)
        self.assertIn("no-store", headers.get("Cache-Control", ""))
        self.assertEqual("matched", payload["status"])
        source = payload["sources"][0]
        self.assertEqual(("handbook", 143), (source["doc"], source["page"]))
        self.assertTrue(source["excerpt"])
        self.assertFalse(source.get("url"))

    def test_hosted_ask_rejects_malformed_input(self):
        for bad_body in (b'{"question":', b'{"question":"  "}', b'{"question":123}', b'{"question":"ok","history":[null]}'):
            with self.subTest(body=bad_body):
                code, _, payload = request(ask_handler, "POST", "/api/ask", bad_body)
                self.assertEqual(400, code)
                self.assertTrue(payload["error"])

    def test_hosted_ask_understands_keywords(self):
        body = json.dumps({"question": "근저당 은행 동의"}, ensure_ascii=False).encode("utf-8")
        code, _, payload = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, code)
        self.assertIn("은행이 동의해도 합병할 수 없", payload["answer"])
        self.assertEqual("handbook-135-2", payload["sources"][0]["id"])

    def test_hosted_ancestor_question_has_public_guidance_without_private_entries(self):
        body = json.dumps({"question": "할아버지 명의 땅을 찾으려면 준비물이 있나요?"}, ensure_ascii=False).encode("utf-8")
        code, _, payload = request(ask_handler, "POST", "/api/ask", body)
        self.assertEqual(200, code)
        self.assertEqual(("matched", "public"), (payload["status"], payload["basis"]))
        self.assertIn("제적등본", payload["answer"])
        self.assertEqual({"ancestor-public"}, {source["doc"] for source in payload["sources"]})
        self.assertTrue(all(source["url"].startswith("https://") for source in payload["sources"]))
