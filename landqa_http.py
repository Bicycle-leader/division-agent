"""HTTP helpers shared by the local server and hosted functions."""
import json
from functools import lru_cache
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlencode, urlsplit

from building_regularization import TOPIC as BUILDING_REGULARIZATION_TOPIC
from buan_ordinance import buan_evidence
from decision_original import MAX_BYTES, ORIGINAL_PATH, OriginalUnavailable, decision_original
from decision_review import review_decisions
from landqa import ANCESTOR_TOPIC, Library
from law_review import review_law, select_jurisdiction

BAD_QUESTION = "질문은 1~2,000자로 입력해 주세요."


def read_question(headers, stream):
    length = int(headers.get("Content-Length", "0"))
    if not 0 < length <= 120_000 or headers.get_content_type() != "application/json":
        raise ValueError
    obj = json.loads(stream.read(length))
    if not isinstance(obj, dict) or not isinstance(obj.get("question"), str):
        raise ValueError
    question = obj["question"].strip()
    history = obj.get("history", [])
    jurisdiction = obj.get("jurisdiction", "")
    if not 0 < len(question) <= 2000 or not isinstance(history, list) or len(history) > 6:
        raise ValueError
    if any(not isinstance(h, dict) or not isinstance(h.get("question"), str)
           or len(h["question"]) > 2000 for h in history):
        raise ValueError
    if not isinstance(jurisdiction, str) or len(jurisdiction) > 60:
        raise ValueError
    return question, history, jurisdiction.strip()


def answer_question(library, question, history=(), jurisdiction=""):
    answer = library.ask(question, history)
    decisions = review_decisions(question, history)
    if decisions is not None:
        answer["decisions"] = decisions
    place = select_jurisdiction(question, jurisdiction)
    attachment = None
    if answer.get("topic") not in {ANCESTOR_TOPIC, BUILDING_REGULARIZATION_TOPIC}:
        attachment = buan_evidence(question, history, place)
    if attachment is None:
        answer["legal"] = review_law(question, history, jurisdiction)
        return answer

    answer["legal"] = review_law(question, history, jurisdiction, attachment=attachment)
    answer["ordinance"] = attachment
    edition = f"첨부 {attachment['title']} {attachment['number']} · {attachment['effective_on']} 시행본"
    if attachment["direct"] or answer["status"] == "insufficient":
        if answer["sources"] and answer["status"] != "insufficient":
            answer.setdefault("review", []).append("2022년 사례집·편람 검토 · " + answer["answer"])
        status = "matched" if any(source["excerpt"] for source in attachment["sources"]) else "related"
        answer.update(answer=attachment["summary"], basis="ordinance-attachment", status=status)
    else:
        answer.setdefault("review", []).append(edition + "\n" + attachment["summary"])
    answer.setdefault("review", []).extend(attachment["checks"])
    return answer


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_data(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(content)

    def send_json(self, obj, status=200):
        self.send_data(status, json.dumps(obj, ensure_ascii=False).encode(), "application/json")

    def send_decision_original(self):
        try:
            query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, max_num_fields=2)
            record_id, = query.get("id", [])
            kind, = query.get("format", [""])
            if kind not in {"", "pdf"} or set(query) - {"id", "format"}:
                raise ValueError
        except ValueError:
            return self.send_json({"kind": "unavailable", "message": "열람할 자료 번호를 확인해 주세요."}, 400)

        try:
            document = decision_original(record_id)
        except OriginalUnavailable as error:
            problem = {"kind": "unavailable", "message": str(error)}
            if error.alternate_url:
                problem["alternate_url"] = error.alternate_url
            return self.send_json(problem, 502)
        except (OSError, ValueError):
            return self.send_json({"kind": "unavailable", "message": "공식 사이트에 연결하지 못했습니다. 잠시 후 다시 시도해 주세요."}, 502)
        if not document:
            return self.send_json({"kind": "unavailable", "message": "열람할 자료를 찾을 수 없습니다."}, 404)
        if document["kind"] == "pdf":
            if kind != "pdf":
                url = ORIGINAL_PATH + "?" + urlencode({"id": record_id, "format": "pdf"})
                preview = {"kind": "pdf", "url": url}
                if document.get("sections"):
                    preview["sections"] = document["sections"]
                if len(raw := json.dumps(preview, ensure_ascii=False).encode()) <= MAX_BYTES:
                    return self.send_data(200, raw, "application/json")
                return self.send_json({"kind": "pdf", "url": url})
            body = document["body"]
            if not body.startswith(b"%PDF-") or len(body) > MAX_BYTES:
                return self.send_json({"kind": "unavailable", "message": "PDF 원문을 화면에서 열 수 없습니다."}, 502)
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Disposition", "inline")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Cache-Control", "private, max-age=300")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
            return
        if kind == "pdf":
            return self.send_json({"kind": "unavailable", "message": "PDF 형식의 원문이 아닙니다."}, 404)
        raw = json.dumps(document, ensure_ascii=False).encode()
        if len(raw) > MAX_BYTES:
            return self.send_json({"kind": "unavailable", "message": "원문은 공식 사이트에서 열 수 있습니다."}, 502)
        return self.send_data(200, raw, "application/json")

    def send_answer(self, library, originals):
        try:
            question, history, jurisdiction = read_question(self.headers, self.rfile)
        except (ValueError, RecursionError):
            return self.send_json({"error": BAD_QUESTION}, 400)
        answer = answer_question(library, question, history, jurisdiction)
        for source in answer["sources"]:
            if source.get("url", "").startswith("/pdf/") and source["doc"] not in originals:
                source["url"] = ""
        self.send_json(answer)


@lru_cache(maxsize=1)
def hosted_library():
    return Library()
