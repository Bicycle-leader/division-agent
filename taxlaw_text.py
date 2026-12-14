"""Read case details and original judgment text published by the National Tax Service."""

from datetime import date as calendar_date
from html import unescape
from html.parser import HTMLParser
import re
import unicodedata


_SEPARATORS = re.compile(r"[\s\-‐‑‒–—―−]+")
_COURT_ABBREVIATIONS = {"고법": "고등법원", "지법": "지방법원", "행법": "행정법원", "가법": "가정법원"}
_COURT_ABBREVIATION = re.compile(r"(고법|지법|행법|가법)(?=[0-9]|$)")
_HTML = re.compile(r"</?(?:a|b|body|br|div|h[1-6]|html|p|span|strong|table|td|tr)\b", re.I)
_BLOCKS = {
    "article", "blockquote", "dd", "div", "dl", "dt", "h1", "h2", "h3", "h4", "h5", "h6",
    "li", "ol", "p", "pre", "section", "table", "tbody", "tr", "ul",
}
_IGNORED = {"head", "iframe", "nav", "noscript", "script", "style", "template"}
_HEADINGS = {
    "주문": "주문",
    "청구취지": "청구취지",
    "항소취지": "항소취지",
    "상고취지": "상고취지",
    "청구취지및항소취지": "청구취지 및 항소취지",
    "청구취지및상고취지": "청구취지 및 상고취지",
    "이유": "이유",
    "판결이유": "판결이유",
    "결론": "결론",
    "별지": "별지",
    "별표": "별표",
    "관계법령": "관계 법령",
    "관련법령": "관련 법령",
}
_ATTACHMENT_NOTICE = re.compile(
    r"(?:판결|결정|상세|자세한)?\s*(?:내용(?:은|이)?\s*)?"
    r"(?:별첨|첨부(?:파일)?|붙임)(?:의 문서)?\s*(?:과|와|에|을|를)?\s*"
    r"(?:같습니다|같음|있습니다|참조(?:하십시오|하세요|바랍니다)?)[.!\s]*"
)


def _key(value):
    return _SEPARATORS.sub("", unicodedata.normalize("NFKC", value))


def case_key(value):
    """Normalize case-number separators and established names for the same court."""
    normalized = _COURT_ABBREVIATION.sub(lambda match: _COURT_ABBREVIATIONS[match[0]], _key(value))
    return re.sub(r"^대법원전원합의체(?=[0-9]|$)", "대법원", normalized)


def _published_date(value):
    if not isinstance(value, str):
        return ""
    normalized = re.sub(r"[\s./-]+", "", value)
    if not re.fullmatch(r"[0-9]{8}", normalized):
        return ""
    try:
        return calendar_date(int(normalized[:4]), int(normalized[4:6]), int(normalized[6:])).isoformat()
    except ValueError:
        return ""


class _JudgmentHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignored = []
        self.cell_depth = 0
        self.has_images = False

    def handle_starttag(self, tag, attrs):
        if tag in _IGNORED:
            self.ignored.append(tag)
        if self.ignored:
            return
        if tag in {"td", "th"}:
            self.cell_depth += 1
        elif tag in _BLOCKS or tag in {"br", "hr"}:
            self.parts.append(" " if self.cell_depth else "\n")
        elif tag == "img":
            self.has_images = True

    def handle_endtag(self, tag):
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
            return
        if tag in {"td", "th"}:
            self.cell_depth = max(0, self.cell_depth - 1)
            self.parts.append("\t")
        elif tag in _BLOCKS:
            self.parts.append(" " if self.cell_depth else "\n")

    def handle_data(self, value):
        if not self.ignored:
            self.parts.append(" " if not value.strip() else re.sub(r"\s+", " ", value))


def _content(value):
    if not isinstance(value, str):
        return "", False
    if _HTML.search(value):
        parser = _JudgmentHTML()
        parser.feed(value)
        parser.close()
        value = "".join(parser.parts)
        has_images = parser.has_images
    else:
        value = unescape(value)
        has_images = False
    lines = []
    for line in value.splitlines():
        cells = [" ".join(cell.split()) for cell in line.split("\t")]
        while cells and not cells[-1]:
            cells.pop()
        lines.append("\t".join(cells).strip())
    return "\n".join(line for line in lines if line), has_images


def _body_sections(body):
    sections = []
    title = "전문"
    paragraphs = []
    lines = body.splitlines()
    for index, line in enumerate(lines):
        heading = _HEADINGS.get(_key(line).strip("[]【】〈〉"))
        if heading and index < len(lines) - 1:
            if paragraphs:
                sections.append({"title": title, "text": "\n".join(paragraphs)})
            elif title != "전문":
                sections.append({"title": title, "text": title})
            title = heading
            paragraphs = []
        else:
            paragraphs.append(line)
    if paragraphs:
        sections.append({"title": title, "text": "\n".join(paragraphs)})
    return sections


def read_taxlaw_original(payload, *, number, agency, date):
    """Return a reader document when an official detail matches the requested court case."""
    if not isinstance(payload, dict):
        return None
    record = payload.get("dcmDVO")
    if not isinstance(record, dict) or not number or not agency:
        return None
    document_number = record.get("ntstDcmDscmCntn")
    if not isinstance(document_number, str) or case_key(document_number) != case_key(agency + number):
        return None
    issued = _published_date(record.get("ntstDcmRgtDt"))
    if date and (not issued or issued != _published_date(date)):
        return None
    title, _ = _content(record.get("ntstDcmTtl"))
    if not title:
        return None

    inline, inline_images = _content(record.get("ntstDcmCntn"))
    if _ATTACHMENT_NOTICE.fullmatch(inline) or inline in {"판결내용", "상세내용이 없습니다."}:
        inline = ""
    attachments = payload.get("dcmHwpEditorDVOList")
    documents = []
    has_images = inline_images
    for attachment in attachments if isinstance(attachments, list) else []:
        if not isinstance(attachment, dict) or attachment.get("dcmFleTy") != "html":
            continue
        text, images = _content(attachment.get("dcmFleByte"))
        has_images |= images
        if text and text != "상세내용이 없습니다." and text not in documents:
            documents.append(text)
    if not documents and not inline:
        return None

    metadata = [title, f"{agency} {number}", f"선고일 {issued}" if issued else "", "출처 국세법령정보시스템"]
    sections = [{"title": "공식 문서 정보", "text": "\n".join(filter(None, metadata))}]
    gist, _ = _content(record.get("ntstDcmGistCntn"))
    if gist:
        sections.append({"title": "판결요지", "text": gist})
    if inline and not any(_key(inline) in _key(text) for text in documents):
        sections.extend([{"title": "판결내용", "text": inline}] if documents else _body_sections(inline))
    for document in documents:
        sections.extend(_body_sections(document))

    result = {"kind": "text", "sections": sections}
    if has_images:
        result["message"] = "판결문에 포함된 이미지는 국세법령정보시스템의 공식 원문에서 확인할 수 있습니다."
    return result
