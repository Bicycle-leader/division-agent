"""Read the published body of a decision from the National Law Information Center."""

from html.parser import HTMLParser
import re


_BODY_ID = "conScroll02"
_HEADINGS = {
    "precedent": {"전문", "판결요지", "판시사항"},
    "constitutional": {"전문", "결정요지", "판시사항"},
    "molit": {"회답"},
    "acrc": {"결정요지", "주문", "이유"},
}
_BLOCKS = {"blockquote", "dd", "div", "dl", "dt", "h2", "h3", "h5", "h6", "li", "ol", "p", "pre", "table", "tr", "ul"}
_IGNORED = {"nav", "noscript", "script", "style", "template"}
_SPACE = re.compile(r"\s+")


def _readable_text(parts):
    lines = []
    for line in "".join(parts).splitlines():
        line = _SPACE.sub(" ", line).strip()
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines).strip()


class _OfficialBody(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sections = []
        self.depth = 0
        self.done = False
        self.ignored = []
        self.heading = None
        self.title = "전문"
        self.parts = []

    def _finish_section(self):
        text = _readable_text(self.parts)
        if text:
            self.sections.append({"title": self.title, "text": text})
        self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if not self.depth:
            if not self.done and tag == "div" and dict(attrs).get("id") == _BODY_ID:
                self.depth = 1
            return

        if tag in _IGNORED:
            self.ignored.append(tag)
            return
        if self.ignored:
            return
        if tag == "div":
            self.depth += 1
        if tag == "h4":
            self._finish_section()
            self.heading = []
        elif tag in _BLOCKS or tag in {"br", "hr"}:
            self.parts.append("\n")
        elif tag in {"td", "th"}:
            self.parts.append("\t")

    def handle_endtag(self, tag):
        if not self.depth:
            return
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if tag == "h4" and self.heading is not None:
            self.title = _readable_text(self.heading).strip("【】〖〗[] ") or "전문"
            self.heading = None
        elif tag in _BLOCKS:
            self.parts.append("\n")
        if tag == "div":
            self.depth -= 1
            if not self.depth:
                self._finish_section()
                self.done = True

    def handle_data(self, data):
        if self.depth and not self.ignored:
            parts = self.heading if self.heading is not None else self.parts
            if data.strip() or (parts and parts[-1].strip()):
                parts.append(_SPACE.sub(" ", data))


def read_law_original(kind, source_url, fetch):
    """Read only the recognized official text from a validated source URL."""
    titles = _HEADINGS.get(kind)
    if not titles:
        return []
    try:
        raw, content_type = fetch(source_url)
        if content_type.partition(";")[0].strip().lower() not in {"text/html", "application/xhtml+xml"}:
            return []
        charset = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type, re.I)
        html = raw.decode(charset[1] if charset else "utf-8-sig")
    except (OSError, ValueError, LookupError):
        return []

    body = _OfficialBody()
    body.feed(html)
    body.close()
    if body.done and any(section["title"] in titles for section in body.sections):
        return body.sections
    return []
