import copy
import unittest

from taxlaw_text import read_taxlaw_original


_MATCH = {"number": "2025누8260", "agency": "서울고등법원", "date": "2026-07-24"}
_DETAIL = {
    "dcmDVO": {
        "ntstDcmDscmCntn": "서울고등법원-2025-누-8260",
        "ntstDcmRgtDt": "20260724",
        "ntstDcmTtl": "공식 판례 제목",
        "ntstDcmGistCntn": "쟁점 요약",
        "ntstDcmCntn": "판결 내용은 붙임과 같습니다.",
    },
    "dcmHwpEditorDVOList": [
        {"dcmFleTy": "hwp", "dcmFleByte": None},
        {
            "dcmFleTy": "html",
            "dcmFleByte": (
                "<html><head><title>메뉴</title><style>서식 코드</style></head><body>"
                "<table><tr><td><p>사 건</p></td><td><p>2025누8260</p></td></tr></table>"
                "<p>주 문</p><p>항소를 기각한다.</p><p>이 유</p>"
                "<p>재판 기록과 <a href='javascript:;'>관계 법령</a>을 검토했다.</p>"
                "<script>숨겨진 코드</script><p>마지막 판결문 문단</p></body></html>"
            ),
        },
    ],
}


class TaxlawTextTests(unittest.TestCase):
    def test_attachment_yields_official_sections_and_complete_text(self):
        document = read_taxlaw_original(_DETAIL, **_MATCH)
        sections = {section["title"]: section["text"] for section in document["sections"]}
        self.assertEqual(["공식 문서 정보", "판결요지", "전문", "주문", "이유"], list(sections))
        self.assertIn("선고일 2026-07-24", sections["공식 문서 정보"])
        self.assertIn("사 건\t2025누8260", sections["전문"])
        self.assertIn("항소를 기각한다.", sections["주문"])
        self.assertEqual("재판 기록과 관계 법령을 검토했다.\n마지막 판결문 문단", sections["이유"])
        self.assertNotIn("붙임", str(sections))
        self.assertNotIn("숨겨진 코드", str(sections))

    def test_same_docket_must_match_court_and_known_judgment_date(self):
        variants = (
            {"number": "2025누82601"},
            {"agency": "서울행정법원"},
            {"date": "2026-07-23"},
        )
        for update in variants:
            with self.subTest(update=update):
                self.assertIsNone(read_taxlaw_original(_DETAIL, **(_MATCH | update)))
        self.assertIsNotNone(read_taxlaw_original(_DETAIL, **(_MATCH | {"date": ""})))
        self.assertIsNotNone(read_taxlaw_original(_DETAIL, **(_MATCH | {"agency": "서울고법"})))

    def test_attachments_notification_is_not_a_judgment(self):
        detail = copy.deepcopy(_DETAIL)
        detail["dcmHwpEditorDVOList"] = []
        self.assertIsNone(read_taxlaw_original(detail, **_MATCH))
        detail["dcmDVO"]["ntstDcmCntn"] = "주 문\n항소를 기각한다."
        document = read_taxlaw_original(detail, **_MATCH)
        self.assertIn({"title": "주문", "text": "항소를 기각한다."}, document["sections"])
