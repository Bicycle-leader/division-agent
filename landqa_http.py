"""HTTP helpers shared by the local server and hosted functions."""
import json
from functools import lru_cache
from http.server import BaseHTTPRequestHandler

from building_regularization import TOPIC as BUILDING_REGULARIZATION_TOPIC
from buan_ordinance import buan_evidence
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
