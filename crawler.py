"""Public board crawler. No accounts, attachments, external ad links or PII fields."""
import html
import re
import time
import unicodedata
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit, parse_qs, urlencode, urljoin
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser

AGENT = "MGNewsMonitor/1.0"
LIMIT = 2_000_000

class Node:
    def __init__(self, tag="", attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []
    def walk(self, tag=None):
        for item in self.children:
            if isinstance(item, Node):
                if tag is None or item.tag == tag:
                    yield item
                yield from item.walk(tag)
    def text(self):
        if self.tag in {"script","style","noscript"}:
            return ""
        return " ".join(x.text() if isinstance(x, Node) else x for x in self.children)

class Tree(HTMLParser):
    def __init__(self, raw):
        super().__init__(convert_charrefs=True)
        self.root = Node()
        self.stack = [self.root]
        self.feed(raw)
    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs)
        self.stack[-1].children.append(n)
        if tag not in {"input","img","br","hr","meta","link","area","source","wbr","col","base","embed","param"}:
            self.stack.append(n)
    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs))
    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break
    def handle_data(self, data):
        self.stack[-1].children.append(data)

def clean(s):
    return " ".join(s.split())

def mask(s):
    s = re.sub(r"\b\d{6}\s*[-–]?\s*[1-8]\d{6}\b", "[개인정보]", s)
    s = re.sub(r"(?<!\d)0\d{1,2}[\s.-]?\d{3,4}[\s.-]?\d{4}(?!\d)", "[연락처]", s)
    return re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[이메일]", s)

def origin(url):
    p = urlsplit(url)
    return p.scheme, p.netloc

def post_url(source, link):
    base = source["url"]
    p = urlsplit(base)
    q = {k:v[0] for k,v in parse_qs(p.query).items()}
    adapter = source["adapter"]
    raw = html.unescape(link.attrs.get("href") or "")
    onclick = html.unescape(link.attrs.get("onclick") or "")
    candidate = urlsplit(urljoin(base, raw))
    fields = parse_qs(candidate.query)
    if adapter == "city":
        key, path, pattern = "bIdx", p.path.replace("list.do","view.do"), r"\d{3,12}"
    elif adapter == "council":
        key, path, pattern = "uid", "/kr/freeBBSview.do", r"[A-Fa-f0-9]{32}"
    elif adapter == "tourism":
        key, path, pattern = "bbsIdx", p.path, r"\d{3,12}"
    else:
        return None
    value = fields.get(key, [""])[0]
    if not (origin(urljoin(base,raw)) == origin(base) and candidate.path == path and re.fullmatch(pattern,value)):
        # Some municipal lists expose their post identifier in a read-only JS call.
        call = onclick or (raw if raw.lower().startswith("javascript:") else "")
        m = re.search(r"(?:view|detail|read)[\w.]*\s*\(\s*['\"]?("+pattern+r")['\"]?\s*[,)]", call, re.I)
        if not m:
            return None
        value = m.group(1)
    q[key] = value
    return urlunsplit((p.scheme,p.netloc,path,urlencode(q),""))

def parse_list(source, raw):
    root=Tree(raw).root
    posts={}
    empty = False
    found_table=False
    for table in root.walk("table"):
        headers = [clean(th.text()) for th in table.walk("th")]
        if not any("제목" in h for h in headers):
            continue
        found_table=True
        title_index=next(i for i,h in enumerate(headers) if "제목" in h)
        for row in table.walk("tr"):
            cells = [x for x in row.children if isinstance(x,Node) and x.tag=="td"]
            if not cells: continue
            line = clean(row.text())
            if re.search(r"(등록된|조회된|검색된|게시된)\s*(게시물|게시글|자료|글|내용|데이터).*없",line):
                empty=True
            if title_index >= len(cells): continue
            dates = re.findall(r"\b(20\d{2})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\b",line)
            date = "%s-%02d-%02d" % (dates[0][0], int(dates[0][1]), int(dates[0][2])) if dates else ""
            cell=cells[title_index]
            for link in cell.walk("a"):
                url=post_url(source,link)
                title=clean(link.text())
                if url and title:
                    posts[url]={"url":url,"title":title,"date":date}
                    break
    if posts: return list(posts.values())
    if empty or (found_table and re.search(r"(등록된|조회된|검색된)\s*(게시물|게시글|자료|글|내용|데이터).*없", clean(root.text()))):
        return []
    if re.search(r"(로그인\s*(후|하셔야|이 필요)|회원만|접근 권한)",clean(root.text())):
        raise ValueError("로그인 또는 접근 권한 필요")
    raise ValueError("게시판 목록/게시글 링크 구조 미인식")

def detail_text(raw):
    root=Tree(raw).root
    # Do not classify full-page menus, policies or author/contact metadata.
    for row in root.walk("tr"):
        cells=[n for n in row.children if isinstance(n,Node)]
        if len(cells)>=2 and clean(cells[0].text()) in {"내용","본문","게시글 내용"}:
            return clean(cells[-1].text())[:20000]
    for n in root.walk():
        ident=" ".join([n.attrs.get("class",""), n.attrs.get("id","")]).lower()
        if n.tag in {"div","article","td","section"} and re.search(r"(?:^|\s)(?:bbs[_-]?(?:view[_-]?)?(?:cont(?:ent)?s?|txt)|board[_-]?(?:view[_-]?)?(?:cont(?:ent)?s?|txt)|view[_-]?cont(?:ent)?s?|view[_-]?con|bd[_-]?cont(?:ent)?s?)(?:\s|$)",ident):
            return clean(n.text())[:20000]
    return ""

RULES = {
    "도박 의심": {"score":75,"terms":["불법토토","사설토토","바카라","온라인카지노","카지노사이트","먹튀검증","스포츠토토"]},
    "사기·피싱 의심": {"score":70,"terms":["원금보장","고수익보장","수익보장","대출수수료","계좌대여","대포통장","선입금","투자리딩방"]},
    "성인·유해 의심": {"score":70,"terms":["성인사이트","성인영상","조건만남","불법촬영물","성매매알선"]},
    "욕설·위협 의심": {"score":55,"terms":["씨발","개새끼","죽여버리","협박문자"]},
    "광고성": {"score":35,"terms":["최저가","최저할인","특별할인","무료상담","상담문의","구매문의","수강료","자격증취득","수강생모집","분양문의","고액알바","재택부업","카톡문의","할인쿠폰","광고문의","온라인으로준비","면허증발급"]}
}

def normalize(s):
    return re.sub(r"[\W_]+","",unicodedata.normalize("NFKC",s).casefold())
def classify(title, body="", promo=False):
    norm=normalize(title+" "+body)
    matches=[]
    for category, rule in RULES.items():
        hits=[t for t in rule["terms"] if normalize(t) in norm]
        if hits: matches.append((category,min(95,rule["score"]+5*(len(hits)-1)),hits))
    if not matches: return None
    matches.sort(key=lambda x:-x[1])
    cat, score, _=matches[0]
    # Advertising is permitted on the dedicated promotion board; still label for review.
    return {"category":cat,"score":score,"reasons":[word for _,_,words in matches for word in words],
            "level":"높음" if score>=70 else ("주의" if score>=50 else "참고"),
            "notice":"홍보 허용 게시판 — 광고 자체는 위반이 아님" if promo and cat=="광고성" else ""}

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError("리디렉션 차단 (주소/로그인 확인 필요)")

class Fetcher:
    def __init__(self, delay=2.0):
        self.opener=build_opener(NoRedirect())
        self.robot={}
        self.last={}
        self.delay=delay
    def _get(self,url):
        o=origin(url)
        remaining=self.delay-(time.monotonic()-self.last.get(o,0))
        if remaining>0: time.sleep(remaining)
        self.last[o]=time.monotonic()
        request=Request(url,headers={"User-Agent":AGENT,"Accept":"text/html,text/plain"})
        try:
            with self.opener.open(request, timeout=12) as r:
                if r.headers.get_content_type() not in {"text/html","text/plain","application/xhtml+xml"}:
                    raise ValueError("HTML이 아닌 응답")
                raw=r.read(LIMIT+1)
                if len(raw)>LIMIT: raise ValueError("응답 크기 제한 초과")
                encoding=r.headers.get_content_charset()
                if not encoding:
                    m=re.search(rb'charset\s*=\s*["\']?([\w-]+)',raw[:4096],re.I)
                    encoding=m.group(1).decode() if m else "utf-8"
                try: return raw.decode(encoding)
                except (LookupError,UnicodeError): return raw.decode("cp949",errors="replace")
        finally:
            self.last[o]=time.monotonic()
    def get(self,url):
        o=origin(url)
        if o not in self.robot:
            rp=RobotFileParser()
            try: rp.parse(self._get(urlunsplit((*o,"/robots.txt","",""))).splitlines())
            except HTTPError as e:
                if e.code==404: rp.parse([])
                else: raise ValueError("robots.txt 확인 실패")
            except Exception as e: raise ValueError("robots.txt 확인 실패") from e
            self.robot[o]=rp
        rp=self.robot[o]
        if not rp.can_fetch(AGENT,url): raise ValueError("robots.txt 수집 제한")
        delay=rp.crawl_delay(AGENT) or rp.crawl_delay("*") or 0
        if delay>self.delay:
            time.sleep(max(0,delay-(time.monotonic()-self.last.get(o,0))))
        return self._get(url)
