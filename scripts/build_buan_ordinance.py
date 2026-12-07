"""Build reference data from the verified HWPML export of Buan's ordinance."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "data" / "buan_ordinance.json"
SOURCE_SHA256 = "df0ebf46fbd5cec292141d659d17af86d78ff6e41e661a1d155b4320ce4c4a59"
TITLE = "부안군 군계획 조례"
ORDINANCE_NUMBER = "제2956호"
EFFECTIVE_DATE = "2025-07-18"
OFFICIAL_URL = "https://www.law.go.kr/ordinInfoP.do?ordinSeq=2059843"
ARTICLE = re.compile(r"^제\s*(\d+)\s*조(?:의\s*(\d+))?\s*(?:\(([^)]+)\)|(삭\s*제))\s*")

# This HWPML export contains the articles and addenda. The corresponding
# annexes are separately published by the official ordinance registry.
ANNEX_ZONES = (
    "제1종전용주거지역", "제2종전용주거지역", "제1종일반주거지역", "제2종일반주거지역", "제3종일반주거지역",
    "준주거지역", "중심상업지역", "일반상업지역", "근린상업지역", "유통상업지역", "전용공업지역", "일반공업지역",
    "준공업지역", "보전녹지지역", "생산녹지지역", "자연녹지지역", "보전관리지역", "생산관리지역", "계획관리지역",
    "농림지역", "자연환경보전지역", "자연취락지구",
)
ANNEX_RESTRICTIONS = {6, 7, 8, 9, 10, 13, 19}
ANNEX_HEADINGS = {
    **{number: f"{zone} 안에서 건축할 수 {'없는' if number in ANNEX_RESTRICTIONS else '있는'} 건축물"
       for number, zone in enumerate(ANNEX_ZONES, 1)},
    24: "계획관리지역 안에서 휴게음식점 등을 설치할 수 없는 지역",
    25: "건축의 집단화 유도지역 세부기준",
    26: "특정 건축물 또는 공작물에 대한 개발행위허가기준",
}
ANNEX_SUMMARIES = {
    19: (
        "계획관리지역에서 4층을 초과하는 건축물을 제한합니다. 일부 근린생활시설과 숙박시설 등에도 "
        "용도별 제한이 있습니다. 건축하려는 시설의 세부 용도와 제56조·별표 24의 입지 기준을 확인합니다."
    ),
    24: (
        "휴게음식점 등을 설치할 수 없는 구역을 상수원, 하천, 저수지 등과 관련한 일곱 유형의 집수구역으로 "
        "구분합니다. 하수종말처리시설 또는 마을하수도의 운영 여부와 10호 이상 자연마을에 해당하는지에 "
        "따라 예외가 적용될 수 있습니다. 해당 입지는 별표의 집수구역과 예외 요건을 대조합니다."
    ),
    25: (
        "계획관리지역과 농림지역의 집단화 기준은 기존 개발지와 50m 이내입니다. 계획관리지역은 기존 개발면적 "
        "4만㎡ 이상, 연결도로 8m 이상, 진입도로 6m 이상을 제시합니다. 농림지역은 각각 3만 5천㎡, 6m, 4m "
        "이상입니다. 용도, 상하수도, 경관 등 별표의 나머지 요건도 확인합니다."
    ),
    26: (
        "발전시설, 폐차장·고물상, 폐기물재활용시설과 처분시설, 특정 공장 등 시설별로 이격거리, 높이, 배치 "
        "등을 정합니다. 시설 종류와 신청일에 적용되는 별표 및 제20조의2 제3항의 예외 요건을 확인합니다."
    ),
}


def official_annexes():
    annexes = []
    for number, heading in ANNEX_HEADINGS.items():
        registry_id = 20629241 + 2 * (number - 1) if number <= 10 else 20629341 + 2 * (number - 11)
        url = (f"https://www.law.go.kr/ordinBylInfoPLinkR.do?bylSeq={registry_id}"
               "&ordinSeq=2059843&viewerPopYn=Y")
        row = {"key": str(number), "heading": heading, "url": url}
        if number in ANNEX_SUMMARIES:
            row["text"] = "공식 별표 요약\n\n" + ANNEX_SUMMARIES[number]
        annexes.append(row)
    return annexes


def ordinance_data(source):
    document = source.read_bytes()
    if hashlib.sha256(document).hexdigest() != SOURCE_SHA256:
        raise ValueError("검토한 제2956호 HWPML 판본과 파일이 다릅니다.")
    root = ElementTree.fromstring(document)
    if root.tag != "HWPML" or root.findtext("HEAD/DOCSUMMARY/TITLE") != TITLE:
        raise ValueError("HWPML 본문과 조례 제목을 확인할 수 없습니다.")

    articles, addenda = [], []
    current = None
    for paragraph in root.findall("BODY/SECTION/P"):
        text = "".join("".join(char.itertext()) for char in paragraph.findall("TEXT/CHAR"))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if text.startswith("부칙 "):
            current = {"heading": text, "text": []}
            addenda.append(current)
        elif addenda:
            current["text"].append(text)
        elif match := ARTICLE.match(text):
            article, subdivision, heading, _ = match.groups()
            key = f"{article}-{subdivision}" if subdivision else article
            current = {"key": key, "heading": heading or "삭제", "text": [text[match.end():]]}
            articles.append(current)
        elif re.match(r"^제\d+\s*[장절]", text):
            current = None
        elif current is not None:
            current["text"].append(text)

    if len(articles) != 110 or len({article["key"] for article in articles}) != len(articles):
        raise ValueError("본문 조문 번호 또는 조문 수를 확인할 수 없습니다.")
    if not addenda or ORDINANCE_NUMBER not in addenda[-1]["heading"]:
        raise ValueError("첨부 판본의 마지막 부칙을 찾지 못했습니다.")
    for entry in articles + addenda:
        entry["text"] = "\n".join(entry["text"]).strip()
    return {"title": TITLE, "number": ORDINANCE_NUMBER, "effective_on": EFFECTIVE_DATE,
            "url": OFFICIAL_URL, "articles": articles, "annexes": official_annexes(), "addenda": addenda}


def main():
    parser = argparse.ArgumentParser(description="부안군 군계획 조례 제2956호 HWPML을 질의 색인으로 변환합니다.")
    parser.add_argument("source", type=Path, help="국가법령정보센터에서 내려받은 첨부 HWPML 파일")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        data = ordinance_data(args.source)
        args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, ElementTree.ParseError) as error:
        parser.error(str(error))
    print(f"조문 {len(data['articles'])}개, 별표 {len(data['annexes'])}개, 부칙 {len(data['addenda'])}개")


if __name__ == "__main__":
    main()
