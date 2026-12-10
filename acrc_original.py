"""Read the original decision from the public ACRC board or its PDF attachment."""

from html.parser import HTMLParser
import re
from urllib.parse import urlsplit


_ACRC_HOSTS = {"acrc.go.kr", "www.acrc.go.kr"}
_ACRC_PATHS = {"/board.es", "/boardDownload.es"}
_BREAKS = {"br", "div", "p", "ul", "ol", "li", "tr", "td", "th"}
_IGNORED = {"script", "style", "iframe", "noscript", "template"}


def _normalized(lines):
    text = re.sub(r"[^\S\n]+", " ", "".join(lines))
    text = "\n".join(line.strip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


class _ACRCDecision(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sections = []
        self.depth = 0
        self.done = False
        self.heading = None
        self.title = ""
        self.body = []
        self.ignored = []

    def _save(self):
        text = _normalized(self.body)
        if text:
            self.sections.append({"title": self.title or "의결문 본문", "text": text})
        self.body.clear()

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        if not self.depth:
            if tag == "div" and "dcd_vew" in (dict(attrs).get("class") or "").split():
                self.depth = 1
            return
        if self.ignored or tag in _IGNORED:
            if tag in _IGNORED:
                self.ignored.append(tag)
            return
        if tag == "div":
            self.depth += 1
        if tag == "h4":
            self._save()
            self.heading = []
        elif tag in _BREAKS:
            self.body.append("\n")

    def handle_endtag(self, tag):
        if not self.depth or self.done:
            return
        if self.ignored:
            if self.ignored[-1] == tag:
                self.ignored.pop()
            return
        if tag == "h4" and self.heading is not None:
            self.title = _normalized(self.heading)
            self.heading = None
        elif tag in _BREAKS:
            self.body.append("\n")
        if tag == "div":
            self.depth -= 1
            if not self.depth:
                self._save()
                self.done = True

    def handle_data(self, data):
        if self.depth and not self.done and not self.ignored:
            target = self.heading if self.heading is not None else self.body
            target.append(re.sub(r"\s+", " ", data))


def _decode(body, content_type):
    declared = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type, re.IGNORECASE)
    for encoding in (declared[1] if declared else "utf-8-sig", "cp949"):
        try:
            return body.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return body.decode("utf-8", errors="replace")


def read_acrc_original(source_url, fetch):
    parsed = urlsplit(source_url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in _ACRC_HOSTS or parsed.path not in _ACRC_PATHS:
        return {"kind": "unavailable", "message": "이 주소의 권익위 원문은 페이지에서 표시할 수 없습니다."}
    body, content_type = fetch(source_url)
    if body.startswith(b"%PDF-"):
        return {"kind": "pdf", "body": body}
    if parsed.path == "/board.es" and "html" in content_type.lower():
        decision = _ACRCDecision()
        decision.feed(_decode(body, content_type))
        decision.close()
        if decision.sections:
            return {"kind": "text", "sections": decision.sections}
    return {"kind": "unavailable", "message": "이 의결문은 공식 원문 링크에서 확인할 수 있습니다."}
