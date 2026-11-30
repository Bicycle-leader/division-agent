"""Build the Korean 2022 land-movement handbook index from its original PDF."""

import argparse
import ctypes
import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
import pypdfium2.raw as pdfraw


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PDF = Path(r"D:\수수료 사례 캡처\2022 토지이동업무편람.pdf")
SOURCE_SHA256 = "52955d214516a072befd1e88ae0d13afc5e6f7b202f6ac33d7376fe36c9f2e36"
HEADING = re.compile(r"^(\d{1,2}(?:\.\d+)+)\.?\s*(\D.+)$")
TOC_PAGES = (475, 609, 610, 773, 815)

# The body of these permit examples is a raster scan. The titles were read
# from the rendered originals; page ranges group a form with its continuation.
SCAN_FORMS = [
    (552, 552, "개발행위(토지분할)허가 통보"),
    (553, 553, "개발행위(토지분할)허가서"),
    (554, 554, "측량성과도"),
    (555, 555, "개발행위 준공 검사필증 교부"),
    (556, 556, "개발행위준공검사필증"),
    (557, 557, "개발행위 준공면적 내역"),
    (558, 559, "농지전용협의대장"),
    (560, 560, "준공평면도"),
    (561, 561, "개간사업 시행계획 승인 알림"),
    (562, 562, "개간사업 시행계획 승인 고시"),
    (563, 563, "개간사업 시행계획 승인서"),
    (564, 564, "개발행위협의서"),
    (565, 565, "개발행위협의 조건"),
    (566, 566, "개발행위협의 토지조서"),
    (567, 567, "실측평면도 및 구적도"),
    (568, 568, "농지전용 협의"),
    (569, 569, "농지전용 협의조건"),
    (570, 571, "출장 및 검토결과 보고(농지전용 협의)"),
    (572, 572, "농지전용심사의견서"),
    (573, 573, "농지보전부담금 부과 결정 알림"),
    (574, 575, "농지보전부담금 부과결정서"),
    (576, 576, "농지전용협의요청서"),
    (577, 580, "사업계획서"),
    (581, 581, "피해방지계획서"),
    (582, 582, "산지전용협의"),
    (583, 583, "산지전용협의조서"),
    (584, 584, "산지전용협의 이행조건"),
    (585, 589, "출장 및 검토결과보고서(산지전용허가)"),
    (590, 590, "산지전용 허가·변경허가 신청서"),
    (591, 591, "복구계획서"),
    (592, 596, "사업계획서"),
    (597, 597, "산지전용지·토석채취지 표고조사서"),
    (598, 598, "표고분석도"),
    (599, 599, "산지전용지 평균경사도 조사서"),
    (600, 600, "평균경사분석도"),
]


@dataclass
class Line:
    text: str
    font: str
    size: float
    x: float
    y: float


def lines_on(page):
    tp = page.get_textpage()
    try:
        count = tp.count_chars()
        if not count:
            return []
        raw = tp.get_text_range(0, count)
        if len(raw) != count:
            raise ValueError("PDF 문자 위치에 대응하지 않는 텍스트입니다.")
        lines = []
        pos = 0
        for line in raw.splitlines(keepends=True):
            i = pos + len(line) - len(line.lstrip())
            pos += len(line)
            text = line.strip().replace("\ufffe", "-").replace("\x9f", "•")
            text = re.sub(r"[\x00-\x1f\x7f-\x9f]", "", text).strip()
            if not text:
                continue
            font, flags = ctypes.create_string_buffer(180), ctypes.c_int()
            pdfraw.FPDFText_GetFontInfo(tp, i, font, len(font), ctypes.byref(flags))
            x, y = ctypes.c_double(), ctypes.c_double()
            pdfraw.FPDFText_GetCharOrigin(tp, i, ctypes.byref(x), ctypes.byref(y))
            size = pdfraw.FPDFText_GetFontSize(tp, i)
            face = font.value.decode("ascii", errors="replace").split("+")[-1]
            lines.append(Line(text, face, round(size, 1), x.value, y.value))
        return lines
    finally:
        tp.close()


def page_text(doc, number):
    page = doc[number - 1]
    try:
        return lines_on(page)
    finally:
        page.close()


def chapters_from_toc(doc):
    chapters = {}
    for line in page_text(doc, 5):
        match = re.fullmatch(r"제(\d+)장 (.+?)\s*·{2,}\s*(\d+)", line.text)
        if match:
            number, title, start = match.groups()
            title = title.replace("분 할", "분할").replace("합 병", "합병")
            chapters[int(start) + 6] = (int(number), f"제{number}장 {title}")
    if len(chapters) != 16:
        raise ValueError("16개 장을 목차에서 확인할 수 없습니다.")
    return chapters


def appendix_titles(doc):
    """Map supplementary headings to their actual page, using the printed TOCs."""
    starts = {}
    for page in TOC_PAGES:
        pending = ""
        for line in page_text(doc, page):
            s = line.text
            if re.match(r"^\d+\.\s", s):
                pending = s
            elif pending:
                pending += " " + s
            if pending and (match := re.match(r"^(.+?)(?:\s*·{2,}\s*|\s+)(\d{3})$", pending)):
                title, printed = match.groups()
                starts[int(printed) + 6] = title
                pending = ""
    if len(starts) != 73:
        raise ValueError(f"부록 세부 목차에서 73개 항목 중 {len(starts)}개를 찾았습니다.")
    return starts


def printed_range(first, last):
    return str(first - 6) if first == last else f"{first - 6}–{last - 6}"


def kind_for(section, title, page):
    path = section + " " + title
    if 622 <= page <= 693:
        return "법령해석"
    if 694 <= page <= 753 or "판례" in path and page < 447:
        return "판례"
    if "등기선례" in path:
        return "등기선례"
    if "업무사례" in path or "질의회신" in path or title.startswith("6.7.") and title.split(" ", 1)[0].count(".") >= 3:
        return "업무사례"
    return "업무편람"


def paragraph_text(lines):
    """Keep lists and layout-dependent rows distinct, joining normal prose wraps."""
    paragraphs = []
    previous = None
    for line in lines:
        s = line.text
        starts_item = re.match(r"^(?:[○ㅇ□■※*•①-⑳◆▶【≪\[<「⦁]|[-․·]\s|[가-하\d]+[.)]\s|제\d+조\s*\()", s)
        separate = (previous is None or starts_item or len(previous.text) < 21
                    or previous.text.endswith(("다.", "함", "음", "됨", "≫", "】", ">"))
                    or abs(previous.size - line.size) > 0.6
                    or previous.y - line.y > max(line.size * 2.1, 26))
        if separate:
            paragraphs.append(s)
        else:
            paragraphs[-1] += " " + s
        previous = line
    return "\n".join(paragraphs)


def explicit_answer(body):
    # Capture only an explicitly marked reply, and require its closing marker
    # so a page/chunk ending mid-reply can never yield a partial disposition.
    match = re.search(
        r"(?:^|\n)(?:2\.\s*회\s*답|【회\s*답】)\s*\n(.+?)\n(?:3\.\s*이\s*유|【이\s*유】)",
        body, re.DOTALL,
    )
    return " ".join(match[1].split()) if match else ""


def build(source):
    if hashlib.sha256(source.read_bytes()).hexdigest() != SOURCE_SHA256:
        raise ValueError("원본 PDF와 판본이 달라 쪽수와 이미지 대조를 검증할 수 없습니다.")
    doc = pdfium.PdfDocument(source)
    try:
        return index_document(doc)
    finally:
        doc.close()


def index_document(doc):
    chapters = chapters_from_toc(doc)
    appendix = appendix_titles(doc)
    records = []
    hierarchy = {}
    chapter_num, chapter, title, section = 0, "", "", ""
    parts = []
    scans = {first: (last, name) for first, last, name in SCAN_FORMS}

    def flush():
        if not parts:
            return
        first, last = parts[0][0], parts[-1][0]
        body = "\n".join(part for _, part in parts)
        row = dict(title=title, section=section, kind=kind_for(section, title, first),
                   page=first, end_page=last, printed=printed_range(first, last), body=body)
        # Several broad how-to sections reproduce individual replies as
        # examples. Only promote a reply when the heading identifies its case.
        answer = explicit_answer(body) if row["kind"] == "법령해석" else ""
        if answer:
            row["answer"] = answer
        if (re.search(r"처리기간|절차도|환산표|표고분석도|산식|계산식|신청서$|\[별지", title)
                or re.search(r"[\uE000-\uF8FF]|구\s*분\s+(?:측\s*량|제\s*한\s*내\s*용)|흐름도", body)
                or 549 <= first <= 551):
            row["layout_sensitive"] = True
        records.append(row)
        parts.clear()

    def append_part(page, lines):
        if not lines:
            return
        body = paragraph_text(lines)
        # Most case replies fit on one or two pages. Keep them complete across
        # a page break. Split longer laws/judgments only at a PDF page boundary.
        if parts and page > parts[-1][0] and sum(len(s) for _, s in parts) + len(body) > 2900:
            flush()
        parts.append((page, body))

    for page in range(7, len(doc)):
        if page in chapters:
            flush()
            chapter_num, chapter = chapters[page]
            hierarchy.clear()
            title, section = chapter, chapter
            continue
        lines = page_text(doc, page)
        if not lines:
            continue
        footer = f"- {page - 6} -"
        if not any(line.text == footer for line in lines):
            raise ValueError(f"PDF {page}쪽의 인쇄 쪽수가 예상과 다릅니다.")
        # The source's text-object order places some preceding law boxes after
        # the next question. Sort by physical baseline, then left-to-right.
        lines = sorted((line for line in lines if line.text != footer and line.y < 660),
                       key=lambda line: (-round(line.y / 2), line.x))
        if page == 449 or page in TOC_PAGES:
            continue
        if 552 <= page <= 600:
            flush()
            if page in scans:
                end, name = scans[page]
                records.append(dict(title=name, section=chapter + " › 16.3 인·허가 예시자료",
                                    kind="서식 원문", page=page, end_page=end,
                                    printed=printed_range(page, end), image_only=True,
                                    body=f"인·허가 예시자료에 수록된 {name}. 세부 기재 내용과 도면은 해당 쪽의 원문 이미지에서 확인할 수 있습니다."))
            continue
        if chapter_num == 16 and lines and re.fullmatch(r"16\.\d+", lines[0].text):
            flush()
            title = " ".join(line.text for line in lines)
            hierarchy = {2: title}
            section = chapter
            continue
        if page in appendix or page in (919, 920):
            flush()
            title = appendix.get(page) or ("연도 환산표" if page == 919 else "참고 책자")
            section = chapter + (" › " + hierarchy[2] if page < 919 and 2 in hierarchy else "")

        pending = []
        i = 0
        while i < len(lines):
            line = lines[i]
            i += 1
            if line.text.startswith(f"제{chapter_num}장 ") and "NanumSquare" in line.font:
                continue
            heading = HEADING.match(line.text)
            if not (heading and heading[1].split(".")[0] == str(chapter_num)
                    and line.font.startswith("KoPubDotum") and page not in appendix):
                pending.append(line)
                continue
            append_part(page, pending)
            pending = []
            flush()
            title = line.text
            # Same typeface, size and hanging indent identify wrapped titles.
            while (i < len(lines) and lines[i].font == line.font and lines[i].size == line.size
                   and lines[i].x > line.x + 8 and not HEADING.match(lines[i].text)):
                title += " " + lines[i].text
                i += 1
            level = heading[1].count(".") + 1
            hierarchy = {depth: value for depth, value in hierarchy.items() if depth < level}
            section = " › ".join([chapter, *hierarchy.values()])
            hierarchy[level] = title
        append_part(page, pending)
    flush()
    seq = Counter()
    for row in records:
        seq[row["page"]] += 1
        row["id"] = f"handbook-{row['page']}-{seq[row['page']]}"
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path, nargs="?", default=DEFAULT_PDF)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "handbook.json")
    args = parser.parse_args()
    records = build(args.pdf)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(records, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(records)}개 근거 항목: {args.output}")
