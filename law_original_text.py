"""Read the published body of a decision from the National Law Information Center."""

from html.parser import HTMLParser
import re


_BODY_ID = "conScroll02"
_HEADER_ID = "conTop"
_HEADINGS = {
    "precedent": {"전문", "판결요지", "판시사항"},
    "constitutional": {"전문", "결정요지", "판시사항"},
    "molit": {"회답"},
    "acrc": {"결정요지", "주문", "이유"},
}
_BLOCKS = {"blockquote", "dd", "div", "dl", "dt", "h2", "h3", "h5", "h6", "li", "ol", "p", "pre", "table", "tr", "ul"}
_IGNORED = {"nav", "noscript", "script", "style", "template"}
_SPACE = re.compile(r"\s+")


class LinkedTaxOriginal(ValueError):
    """The official index delegates the original to the National Tax Service."""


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
        self.header = ""
        self.container = ""
        self.depth = 0
        self.done = False
        self.ignored = []
        self.heading = None
        self.title = "전문"
        self.subheading = ""
        self.subsections = []
        self.parts = []

    def _finish_subsection(self):
        text = _readable_text(self.parts)
        if text or self.subheading:
            self.subsections.append({"title": self.subheading, "text": text})
        self.parts.clear()
        self.subheading = ""

    def _finish_section(self):
        self._finish_subsection()
        if not self.subsections:
            return
        text = "\n\n".join("\n".join(part for part in (item["title"], item["text"]) if part)
                           for item in self.subsections)
        section = {"title": self.title, "text": text}
        if any(item["title"] for item in self.subsections):
            section["subsections"] = self.subsections
        self.sections.append(section)
        self.subsections = []

    def handle_starttag(self, tag, attrs):
        if not self.depth:
            container = dict(attrs).get("id")
            if tag == "div" and ((container == _HEADER_ID and not self.header)
                                  or (container == _BODY_ID and not self.done)):
                self.container = container
                self.depth = 1
            return

        if tag in _IGNORED:
            self.ignored.append(tag)
            return
        if self.ignored:
            return
        if tag == "div":
            self.depth += 1
        if self.container == _BODY_ID and tag == "h4":
            self._finish_section()
            self.heading = []
        elif self.container == _BODY_ID and tag in {"h5", "h6"}:
            self._finish_subsection()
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
        if tag in {"h4", "h5", "h6"} and self.heading is not None:
            heading = _readable_text(self.heading).strip("【】〖〗[] ")
            if tag == "h4":
                self.title = heading or "전문"
            else:
                self.subheading = heading
            self.heading = None
        elif tag in _BLOCKS:
            self.parts.append("\n")
        if tag == "div":
            self.depth -= 1
            if not self.depth:
                if self.container == _HEADER_ID:
                    self.header = _readable_text(self.parts)
                    self.parts.clear()
                else:
                    self._finish_section()
                    self.done = True
                self.container = ""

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
    except LinkedTaxOriginal:
        raise
    except (OSError, ValueError, LookupError):
        return []

    body = _OfficialBody()
    body.feed(html)
    body.close()
    if body.done and any(section["title"] in titles for section in body.sections):
        sections = []
        if body.header:
            sections.append({"title": "공식 문서 정보", "text": body.header})
        return sections + body.sections
    if kind == "precedent" and "/nts_prec_link_error.png" in html:
        raise LinkedTaxOriginal
    return []
