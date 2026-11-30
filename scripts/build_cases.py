"""Build the local casebook index from the National Ministry's December 2022 PDF.

Requires pypdfium2 only at build time. The numbered contents and every case
heading are compared before replacing the index. A different edition needs
its own collation of printed page numbers and the scanned insert.
"""

import argparse
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

import pypdfium2 as pdfium


SOURCE = Path("D:/수수료 사례 캡처/2022 지적업무 사례집.pdf")
OUTPUT = Path(__file__).resolve().parents[1] / "data" / "cases.json"
SOURCE_SHA256 = "b0f103b78ae9228497fe43ffcb55f228bb429c2b295b94f96e0d6a075f90e299"
FRONT_PAGES = 40
LAST_BODY_PAGE = 871
NUMBER = re.compile(r"^(\d+-\d+)\.\s*(.*)$")
TOC_ENTRY = re.compile(r"^(\d+-\d+)\.\s*(.*?)[\s·]+·{2,}\s*(\d+)(?=\s|$)", re.M | re.S)
ANSWER = re.compile(r"【(?:회신\s*내용|답변내용|질의회신 정정)】")
SUBHEADINGS = set(
    "도시계획 개발행위허가 건물 도로 소유권 판결 기타 공통 전 답 과수원 목장용지 임야 "
    "광천지 염전 대 공장용지 학교 주차장 주유소용지 창고용지 철도용지 하천 구거 유지 양어장 "
    "수도용지 체육용지 유원지 종교용지 사적지 묘지 잡종지".split()
)


def compact(text):
    return "".join(text.split())


def contents(pages):
    chapters = {}
    dividers = set()
    for m in re.finditer(r"^제(\d+)장\s+(.+?)\s+·+\s+(\d+)\s*$", pages[2], re.M):
        chapters[int(m[1])] = m[2].strip()
        dividers.add(int(m[3]) + FRONT_PAGES)
    entries = {}
    for page in pages[3:FRONT_PAGES]:
        for m in TOC_ENTRY.finditer(page):
            if m[1] in entries:
                raise ValueError(f"목차 사례번호 중복: {m[1]}")
            entries[m[1]] = (" ".join(m[2].split()), int(m[3]))
    if len(chapters) != 20 or len(entries) != 1295:
        raise ValueError("2022년판의 목차 구조를 확인할 수 없습니다.")
    return chapters, dividers, entries


def case_lines(pages, dividers):
    lines = []
    for no in range(FRONT_PAGES + 1, LAST_BODY_PAGE + 1):
        raw = pages[no - 1]
        if not raw or no in dividers or 117 <= no <= 122:
            # 117–122 contain an illustrated extract, between cases 3-58 and 3-59.
            continue
        parts = raw.splitlines()
        book_page = str(no - FRONT_PAGES)
        if len(parts) >= 2 and re.fullmatch(r"제\d+장 .+", parts[0]) and parts[1] == book_page:
            parts = parts[2:]
        elif parts[0] == f"{book_page} 2022 지적업무사례집":
            parts = parts[1:]
        else:
            raise ValueError(f"PDF {no}쪽과 인쇄면 머리말·쪽수가 일치하지 않습니다.")
        lines.extend((no, line.strip()) for line in parts if line.strip())
    for i, (no, line) in enumerate(lines):
        if compact(line) in SUBHEADINGS and i + 1 < len(lines) and NUMBER.match(lines[i + 1][1]):
            continue
        yield no, line


def split_response(number, content):
    # This printed entry explicitly redirects readers to the corrected reply.
    if number == "5-267":
        return {"body": content, "superseded_by": "case-5-268"}
    if number == "3-146":
        # Two questions, two different replies, with the second debate between them.
        first, rest = content.split("【회신내용】", 1)
        reply_a, further = rest.split("(질의 나에 대한 갑설)", 1)
        debate, reply_b = further.split("【회신내용】", 1)
        return {
            "body": first.strip() + "\n(질의 나에 대한 갑설)" + debate.rstrip(),
            "answer": "질의 가에 대한 회신\n" + reply_a.strip() + "\n\n질의 나에 대한 회신\n" + reply_b.strip(),
        }
    match = ANSWER.search(content)
    if number == "20-82":
        match = re.search(r"\(회신 내용\)", content)
    if match:
        return {"body": content[:match.start()].strip(), "answer": content[match.end():].strip()}
    # The book also has integrated Q&A sections and a question with no reply.
    # Keep these as source context, without presenting the petition as a ruling.
    return {"body": content}


def numbered_cases(pages):
    chapters, dividers, toc = contents(pages)
    grouped = {}
    current = None
    for page, line in case_lines(pages, dividers):
        heading = NUMBER.match(line)
        if heading:
            current, line = heading.groups()
            if current not in toc or current in grouped or toc[current][1] != page - FRONT_PAGES:
                raise ValueError(f"목차와 본문 사례번호 또는 쪽수가 다릅니다: {current}, PDF {page}쪽")
            grouped[current] = []
        if current is None:
            raise ValueError(f"사례번호에 대응하지 않는 본문: {page}, {line}")
        grouped[current].append((page, line))
    if list(toc) != list(grouped):
        raise ValueError("목차와 본문의 사례 목록이 일치하지 않습니다.")

    records = []
    for number, parts in grouped.items():
        title, first_printed = toc[number]
        title_length = len(compact(title))
        heading = ""
        for last_title_line, (_, line) in enumerate(parts):
            heading += compact(line)
            if len(heading) >= title_length:
                break
        if heading != compact(title):
            raise ValueError(f"목차와 본문의 제목이 다릅니다: {number}")
        content = "\n".join(line for _, line in parts[last_title_line + 1:])
        first_pdf, last_pdf = parts[0][0], parts[-1][0]
        last_printed = last_pdf - FRONT_PAGES
        records.append({
            "id": f"case-{number}",
            "section": chapters[int(number.split("-")[0])],
            "kind": "질의회신",
            "title": title,
            "page": first_pdf,
            "end_page": last_pdf,
            "printed": str(first_printed) if first_pdf == last_pdf else f"{first_printed}–{last_printed}",
            **split_response(number, content),
        })
    return records


# The source embeds a January 2021 Ministry guide as images at PDF pages 117–122.
# These selected passages were transcribed from the page images. The page numbers
# used here refer to the enclosing 2022 book, not the insert's own pagination.
EXCERPTS = [
    (78, 78, "토지의 분할에 개발행위허가가 필요한 경우와 건축물이 있는 대지",
     "국토계획법 시행령제51조제1항제5호에 따라 아래의 경우에는 토지분할에 대한 개발행위허가를 받아야만 한다.\n"
     "① 녹지지역·관리지역·농림지역 및 자연환경보전지역 안에서 관계법령에 따른 허가·인가 등을 받지 않고 행하는 토지의 분할\n"
     "② 건축법 제57조제1항에 따른 분할제한면적 미만으로의 토지분할\n"
     "③ 관계법령에 따른 허가·인가를 받지 아니하고 행하는 너비 5미터 이하로의 토지 분할\n"
     "다만, 위의 어느 하나에 해당하는 경우라 할지라도 건축법 제57조에 따른 건축물이 있는 대지를 분할하고자 하는 경우라면 이는 국토계획법에 따른 개발행위허가를 받는 것이 아니라 건축법에 따라야 한다. "
     "여기서 불법 건축물이 있는 대지의 경우가 문제가 될 수 있는 바, 무허가 건축물이 있는 대지 또한 적법한 건축물이 있는 대지와 마찬가지로 건축법에 따라야 할 것이며, 이 경우 건축법 위반사항을 해소한 후 처리할 수 있을 것이다.\n"
     "한편, 건축허가, 개발행위허가 등을 받을 때 허가신청 내용에 토지분할계획(예컨대 가분할선을 넣어서 건축허가를 받는 경우, 건축물 건축 및 토지형질변경 등에 개발계획에 분할제한면적 이상으로서 토지분할이 포함된 경우 등)이 수반되어 있고 이에 대한 허가를 받은 경우라면 토지분할에 대한 개발행위허가를 별도로 받을 필요는 없으며 해당 인허가 문서를 가지고 지적부서에 토지분할을 신청하여야 한다. 단, 분할제한면적 이상일 경우이며, 분할제한면적 미만인 경우에는 토지분할에 대한 개발행위허가를 별도로 받아야만 한다."),
    (79, 79, "토지분할허가 신청시 공유물분할의 확정판결을 제출한 경우 거부처분을 할 수 있는지(2012두28582)",
     "국토계획법상 개발행위허가 대상인 토지에 대하여 분할을 신청하려면 반드시 그 허가서 사본을 제출하여야 하고, 공유물분할의 확정판결이 있다고 하여 달리 볼 것은 아니다.\n"
     "위와 같은 국토계획법상 토지분할 허가제도의 취지·목적, 개발행위허가권자의 재량권의 범위, 지적에 관한 법률 규정의 취지 등에 비추어 볼 때, 개발행위허가권자는 신청인이 토지분할 허가신청을 하면서 공유물분할의 확정판결을 제출하더라도 국토계획법에서 정한 개발행위 허가 기준 등을 고려하여 거부처분을 할 수 있으며, 이러한 처분이 공유물분할 판결의 효력에 반하는 것은 아니다."),
    (79, 79, "토지분할 조건부 건축허가를 거부할 수 있는지(대법원 2015두47737)",
     "행정청이 객관적으로 처분상대방이 이행할 가능성이 없는 조건을 붙여 행정처분을 하는 것은 법치행정의 원칙상 허용될 수 없으므로, 건축행정청은 신청인의 건축계획상 하나의 대지로 삼으려고 하는 ‘하나 이상의 필지의 일부’가 관계 법령상 토지분할이 가능한 경우인지를 심사하여 토지분할이 관계 법령상 제한에 해당되어 명백히 불가능하다고 판단되는 경우에는 토지분할 조건부 건축허가를 거부하여야 한다. "
     "다만 예외적으로 토지분할이 재량행위인 개발행위허가의 대상이 되는 경우, 개발행위에 해당하는 토지분할을 허가할지에 관한 처분권한은 개발행위허가 행정청에 있고, 토지분할 허가 가능성에 관한 건축행정청의 판단이 개발행위허가 행정청의 판단과 다를 여지도 있으므로, 건축행정청은 자신의 심사 결과 토지분할에 대한 개발행위허가를 받기 어렵다고 판단되는 경우에는 개발행위허가 행정청의 전문적인 판단을 먼저 받아보라는 의미에서 건축허가 신청인이 먼저 토지분할 절차를 거쳐야 한다는 이유로 토지분할 조건부 건축허가를 거부할 수는 있다. 그러나 이러한 사유가 아니라면 건축행정청은 건축허가신청이 건축법 등 관계 법령에서 정하는 어떠한 제한에 해당되지 않는 이상 같은 법령에서 정하는 건축허가를 하여야 하고, 중대한 공익상의 필요가 없음에도 요건을 갖춘 자에 대한 허가를 관계 법령에서 정하는 제한사유 이외의 사유를 들어 거부할 수는 없다."),
    (80, 80, "법원확정판결에 따라 토지를 분할하고자 할 경우 개발행위허가를 받아야 하는 지?",
     "토지분할(건축물이 있는 대지의 분할은 제외)의 경우는 국토계획법 시행령 제51조제1항제5호 각 목의 어느 하나에 해당하는 경우 개발행위허가를 받아야 합니다.\n"
     "따라서 녹지지역·관리지역·농림지역 및 자연환경보전지역 안에서 관계법령에 따른 허가·인가 등을 받지 아니하고 토지분할을 하고자 하는 경우, 「건축법」제57조제1항에 따른 분할제한면적 미만으로 토지분할을 하고자 하는 경우 등에 해당되면 토지분할에 대한 개발행위허가를 받아야 하며, 이 경우 국토계획법 시행령 별표 1의2 제2호라목에서 정한 요건을 모두 갖추어야 허가가 가능합니다.\n"
     "이는 토지분할에 대한 법원의 확정판결이 있는 경우에도 동일한 사항(대법원 판례 2013두1621 참조)이고, 개발행위허가 외에 「공간정보의 구축 및 관리 등에 관한 법률」에 따라 분할 신청을 하여야 하며, 다른 법령의 적용도 받는 경우에는 그 법령에도 적합하여야 할 것입니다."),
    (80, 80, "무허가건축물이 있는 토지의 분할이 개발행위허가 대상인지?",
     "「국토의 계획 및 이용에 관한 법률시행령」 제51조제1항제5호 각 목의 어느 하나에 해당하는 토지의 분할은 개발행위허가를 받아야 하는 행위이나, 「건축법」제57조에 따른 건축물이 있는 대지의 분할은 개발행위허가의 대상에서 제외되며, 무허가건축물이 있는 대지도 여기에 해당됩니다.\n"
     "따라서 건축물이 있는 대지의 분할에 관한 사항은 「건축법」 및 「공간정보의 구축 및 관리 등에 관한 법률」 등 관련 법령에 따라야 할 것으로 판단됩니다."),
    (80, 80, "건축허가에 대한 개발행위허가를 받고 행하는 토지분할 시 잔여면적이 분할제한면적 미만일 경우 토지분할에 대한 개발행위허가 기준을 충족하여야 토지분할이 가능한 지?",
     "「국토의 계획 및 이용에 관한 법률(이하 국토계획법)」 제56조제1항제4호 및 같은 법 시행령 제51조제1항제5호가목에 따라 관계법령(건축법 등)에 따른 허가·인가 등을 받은 경우에는 개발행위허가 대상이 아니라 할 것이나, 같은 호 나목에 따르면 「건축법」제57조제1항에 따른 분할제한면적 미만으로 토지분할(건축물이 있는 대지의 분할은 제외)을 하는 경우에는 건축허가 등 관계법령에 따른 인·허가를 받고 행하는 토지분할일 경우에도 개발행위허가를 받도록 하고 있습니다.\n"
     "따라서, 이에 해당되는 경우에는 사설도로를 개설하기 위한 분할 등 국토계획법 시행령 별표 1의2 제2호라목(2)(가)~(마)의 어느 하나에 해당해야 허가를 받을 수 있습니다."),
    (81, 82, "개발행위허가 없이 토지를 분할할 수 있는 경미한 행위와 공공용지의 기부채납",
     "국토계획법 시행령 제53조제5호 각목에 따른 행위는 개발행위허가 없이 토지를 분할할 수 있다.\n"
     "가. 「사도법」에 의한 사도개설허가를 받은 토지의 분할\n"
     "나. 토지의 일부를 공공용지 또는 공용지로 하기 위한 토지의 분할\n"
     "다. 행정재산중 용도폐지되는 부분의 분할 또는 일반재산을 매각·교환 또는 양여하기 위한 분할\n"
     "라. 토지의 일부가 도시·군계획시설로 지형도면고시가 된 당해 토지의 분할\n"
     "마. 너비 5미터 이하로 이미 분할된 토지의 「건축법」제57조제1항에 따른 분할제한면적 이상으로의 분할\n"
     "위의 어느 하나에 해당한다면 토지분할제한면적 이하로도 개발행위허가 없이 토지분할을 할 수 있다. 특히, 나목은 토지 일부를 공공용지 또는 공용지로하기 위한 토지분할로서 무상귀속 및 기부채납의 경우에도 적용된다."),
    (82, 82, "도시계획시설로 결정된 토지를 분할할 경우 최소분할제한면적이 적용되는지?",
     "토지분할(건축물이 있는 대지의 분할은 제외)의 경우는 국토계획법 시행령 제51조제1항제5호 각 목의 어느 하나에 해당하는 경우 개발행위허가를 받아야 합니다.\n"
     "다만, 국토계획법 시행령 제53조제5호라목에 따르면 토지의 일부가 도시계획시설로 지형도면고시가 된 당해 토지의 분할은 허가를 받지 아니하여도 되는 경미한 행위로 규정되어 있으므로 최소분할제한면적 규정이 적용되지 않는다 할 것입니다."),
]


def guide_excerpts():
    records = []
    for i, (first, last, title, answer) in enumerate(EXCERPTS, 1):
        records.append({
            "id": f"case-guide-{first}-{i}",
            "section": "분할",
            "kind": "법령해설 발췌",
            "title": title,
            "body": "국토교통부 도시정책과 「2021 개발행위허가 관련 법령 해설」 토지분할 부분 발췌",
            "answer": answer,
            "page": first + FRONT_PAGES,
            "end_page": last + FRONT_PAGES,
            "printed": str(first) if first == last else f"{first}–{last}",
        })
    return records


def main():
    parser = argparse.ArgumentParser(description="2022 지적업무 사례집 색인 생성")
    parser.add_argument("source", nargs="?", type=Path, default=SOURCE, help="PDF 파일 경로")
    parser.add_argument("--output", type=Path, default=OUTPUT, help="출력 JSON 경로")
    args = parser.parse_args()
    if hashlib.sha256(args.source.read_bytes()).hexdigest() != SOURCE_SHA256:
        parser.error("쪽수와 정정 회신을 대조한 2022 지적업무 사례집 PDF와 파일 내용이 다릅니다.")
    doc = pdfium.PdfDocument(args.source)
    try:
        pages = []
        for page in doc:
            textpage = page.get_textpage()
            pages.append(textpage.get_text_bounded().replace("\r\n", "\n"))
            textpage.close()
            page.close()
    finally:
        doc.close()
    records = sorted(numbered_cases(pages) + guide_excerpts(), key=lambda record: record["page"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=args.output.parent, delete=False) as out:
        temporary = Path(out.name)
        try:
            json.dump(records, out, ensure_ascii=False, indent=2)
            out.write("\n")
        except BaseException:
            out.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, args.output)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"번호 사례 1,295건, 이미지 법령해설 발췌 {len(EXCERPTS)}건: {args.output}")


if __name__ == "__main__":
    main()
