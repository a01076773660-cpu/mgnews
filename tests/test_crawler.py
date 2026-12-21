import json
import unittest
from pathlib import Path
from crawler import parse_list, classify, detail_text, mask

S=json.loads((Path(__file__).resolve().parents[1]/"sources.json").read_text())
class Tests(unittest.TestCase):
    def test_city(self):
        fixture='<table><tr><th>번호</th><th>제목</th><th>작성일</th></tr><tr><td>11</td><td><a href="view.do?bIdx=123456">최저할인 교육</a></td><td>2026-12-21</td></tr></table>'
        p=parse_list(S[0],fixture)[0]
        self.assertEqual(p["title"],"최저할인 교육")
        self.assertIn("bIdx=123456",p["url"])
        self.assertEqual(p["date"],"2026-12-21")
    def test_council(self):
        u="ABCD"*8
        fixture=f'<table><tr><th>제목</th></tr><tr><td><a href="freeBBSview.do?uid={u}">테스트</a></td></tr></table>'
        self.assertIn(u,parse_list(S[3],fixture)[0]["url"])
    def test_tourism(self):
        fixture='<table><tr><th>제목</th></tr><tr><td><a href="board.do?bbsIdx=2208628&amp;menuIdx=414">테스트</a></td></tr></table>'
        self.assertIn("bbsIdx=2208628",parse_list(S[4],fixture)[0]["url"])
    def test_empty(self):
        self.assertEqual(parse_list(S[0],'<table><tr><th>제목</th></tr><tr><td>등록된 게시물이 없습니다</td></tr></table>'),[])
    def test_invalid(self):
        with self.assertRaises(ValueError): parse_list(S[0],'<div>로그인 후 열람</div>')
        with self.assertRaises(ValueError): parse_list(S[0],'<table><tr><th>제목</th></tr><tr><td><a href="https://example.com/portal/bbs/view.do?bIdx=123456">광고</a></td></tr></table>')
    def test_body(self):
        self.assertEqual(detail_text('<nav>카지노</nav><div class="bbs_view_cont">정상 본문</div>'),"정상 본문")
    def test_rules(self):
        self.assertIsNone(classify("시청 도로 안내"))
        self.assertEqual(classify("최저할인 자격증 취득")["category"],"광고성")
        self.assertEqual(classify("안내","원금 보장")["category"],"사기·피싱 의심")
        self.assertTrue(classify("최저할인",promo=True)["notice"])
    def test_mask(self):
        self.assertNotIn("010-1234-5678",mask("문의 010-1234-5678 test@example.com"))
if __name__=="__main__": unittest.main()
