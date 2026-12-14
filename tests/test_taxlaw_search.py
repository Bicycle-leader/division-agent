import unittest
from unittest.mock import patch

from taxlaw_search import inspect_taxlaw_original, read_taxlaw_document


_DOCUMENT_ID = "000000000000107416"
_CASE = ("2005구합30", "인천지방법원", "2006-09-28")
_OFFICIAL_CITATION = "인천지방법원-2005-구합-30"
_HIT = {
    "dcm": {
        "DOC_ID": _DOCUMENT_ID,
        "NTST_DCM_CL_CD": "09",
        "NTST_DCM_DSCM_CNTN": _OFFICIAL_CITATION,
        "DCM_RGT_DTM_S": "20060928",
    }
}
_DETAIL = {
    "dcmDVO": {
        "ntstDcmId": _DOCUMENT_ID,
        "ntstDcmClCd": "09",
        "ntstDcmDscmCntn": _OFFICIAL_CITATION,
        "ntstDcmRgtDt": "20060928",
        "ntstDcmTtl": "부동산 양도소득 과세 사건",
        "ntstDcmCntn": "주문\n청구를 기각한다.\n이유\n이 사건 처분은 적법하다.",
    }
}


class TaxLawSearchTests(unittest.TestCase):
    def test_exact_decision_day_and_second_page_are_used(self):
        with patch("taxlaw_search._action", side_effect=[{"body": [{}] * 10}, {"body": [_HIT]}, _DETAIL]) as action:
            document, status = inspect_taxlaw_original(*_CASE)
        self.assertEqual(status, "ok")
        self.assertTrue(document["official_url"].endswith("ntstDcmId=" + _DOCUMENT_ID))
        self.assertEqual({section["title"] for section in document["sections"]}, {"공식 문서 정보", "주문", "이유"})
        queries = [call.args[1] for call in action.call_args_list[:-1]]
        self.assertEqual([query["startCount"] for query in queries], [1, 2])
        self.assertTrue(all(query["bltnStrtDt"] == query["bltnEndDt"] == "20060928" for query in queries))

    def test_search_status_distinguishes_unavailable_incomplete_and_empty(self):
        with patch("taxlaw_search._action", side_effect=TimeoutError):
            self.assertEqual(inspect_taxlaw_original(*_CASE), (None, "search_unavailable"))
        with patch("taxlaw_search._action", return_value={"body": [{}] * 10}) as action:
            self.assertEqual(inspect_taxlaw_original(*_CASE), (None, "search_limit"))
            self.assertEqual(action.call_count, 8)
        with patch("taxlaw_search._action", return_value={"body": []}):
            self.assertEqual(inspect_taxlaw_original(*_CASE), (None, "no_exact_match"))

    def test_direct_mapping_still_verifies_date_and_court(self):
        with patch("taxlaw_search._action", return_value=_DETAIL):
            self.assertIsNotNone(read_taxlaw_document(_DOCUMENT_ID, *_CASE))
            self.assertIsNone(read_taxlaw_document(_DOCUMENT_ID, _CASE[0], _CASE[1], "2006-09-29"))
            self.assertIsNone(read_taxlaw_document(_DOCUMENT_ID, _CASE[0], "서울행정법원", _CASE[2]))

    def test_alternate_docket_separators_recover_an_empty_compact_search(self):
        with patch("taxlaw_search._action", side_effect=[{"body": []}, {"body": [_HIT]}, _DETAIL]) as action:
            document, status = inspect_taxlaw_original(*_CASE)
        self.assertIsNotNone(document)
        self.assertEqual(status, "ok")
        self.assertEqual(action.call_args_list[0].args[1]["icldVcbCtl"], ["2005구합30"])
        self.assertEqual(action.call_args_list[1].args[1]["icldVcbCtl"], ["2005-구합-30"])


if __name__ == "__main__":
    unittest.main()
