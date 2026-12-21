"""Local-first monitoring dashboard. Python 3.10+, no third-party packages."""
import base64
import hashlib
import re
import csv
import io
import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
from crawler import Fetcher, parse_list, detail_text, classify, mask

ROOT=Path(__file__).resolve().parent
SOURCES=json.loads((ROOT/"sources.json").read_text(encoding="utf-8"))
DATA=Path(os.getenv("MGNEWS_DATA",ROOT/"data"))
KST=timezone(timedelta(hours=9))
LOCK=threading.Lock()
STATE={"running":False,"current":"","last":None,"scanned":0,"found":0}
SOURCE_STATE={}
MAX_POSTS=10

def now(): return datetime.now(KST).isoformat(timespec="seconds")
def db():
    DATA.mkdir(parents=True,exist_ok=True)
    con=sqlite3.connect(DATA/"monitor.sqlite3")
    con.row_factory=sqlite3.Row
    return con
def init():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS findings
          (url TEXT PRIMARY KEY, source TEXT, title TEXT, date TEXT, category TEXT,
          score INTEGER, reasons TEXT, level TEXT, notice TEXT, coverage TEXT,
          first_seen TEXT, last_seen TEXT, review TEXT DEFAULT '미검토')""")
        con.execute("""CREATE TABLE IF NOT EXISTS scans
          (source TEXT PRIMARY KEY,status TEXT,scanned INTEGER,found INTEGER,detail TEXT,at TEXT)""")

def source_status(sid,status,scanned=0,found=0,detail=""):
    with db() as con:
        con.execute("INSERT OR REPLACE INTO scans VALUES(?,?,?,?,?,?)",(sid,status,scanned,found,detail,now()))

def save(s,p,hit,coverage):
    with db() as con:
        con.execute("""INSERT INTO findings(url,source,title,date,category,score,reasons,level,notice,coverage,first_seen,last_seen)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET title=excluded.title,date=excluded.date,
          category=excluded.category,score=excluded.score,reasons=excluded.reasons,level=excluded.level,
          notice=excluded.notice,coverage=excluded.coverage,last_seen=excluded.last_seen,
          review=CASE WHEN findings.category!=excluded.category OR findings.reasons!=excluded.reasons
            THEN '미검토' ELSE findings.review END""",
          (p["url"],s["id"],mask(p["title"])[:250],p["date"],hit["category"],hit["score"],
           json.dumps(hit["reasons"],ensure_ascii=False),hit["level"],hit["notice"],coverage,now(),now()))

def run_scan():
    fetcher=Fetcher()
    try:
        for s in SOURCES:
            if not s["enabled"]: continue
            STATE["current"]=s["name"]+" / "+s["board"]
            source_status(s["id"],"수집 중")
            scanned=found=details=0
            try:
                posts=parse_list(s,fetcher.get(s["url"]))[:MAX_POSTS]
                for p in posts:
                    scanned+=1
                    body=""
                    try: body=detail_text(fetcher.get(p["url"]))
                    except Exception: pass
                    if body: details+=1
                    hit=classify(p["title"],body,s.get("promo",False))
                    if hit:
                        save(s,p,hit,"제목 + 본문" if body else "제목만")
                        found+=1
                source_status(s["id"],"완료" if details==scanned else "일부 수집",scanned,found,
                              f"본문 확인 {details}/{scanned}건" if scanned else "게시물 없음")
            except Exception as e:
                source_status(s["id"],"확인 필요",scanned,found,mask(str(e))[:160])
            STATE["scanned"]+=scanned
            STATE["found"]+=found
        with db() as con:
            con.execute("DELETE FROM findings WHERE last_seen < ?",((datetime.now(KST)-timedelta(days=30)).isoformat(timespec="seconds"),))
    finally:
        with LOCK:
            STATE.update(running=False,current="",last=now())

def start():
    with LOCK:
        if STATE["running"]: return False
        STATE.update(running=True,current="시작 중",scanned=0,found=0)
        threading.Thread(target=run_scan,daemon=True).start()
        return True

def snapshot():
    with db() as con:
        rows=[dict(r) for r in con.execute("SELECT * FROM findings ORDER BY last_seen DESC,score DESC")]
        scans={r["source"]:dict(r) for r in con.execute("SELECT * FROM scans")}
    for r in rows: r["reasons"]=json.loads(r["reasons"])
    sources=[dict(s,**{k:v for k,v in scans.get(s["id"],{}).items() if k!="source"}) for s in SOURCES]
    return {"state":dict(STATE),"sources":sources,"findings":rows}

class Handler(BaseHTTPRequestHandler):
    def respond(self,data,content_type,status=200,headers=None):
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(data)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        csp="default-src 'self'; style-src 'self'; script-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        if content_type.startswith("text/html"):
            for tag,directive in ((b"style","style-src"),(b"script","script-src")):
                match=re.search(b"<"+tag+b">(.*?)</"+tag+b">",data,re.S)
                if match:
                    digest=base64.b64encode(hashlib.sha256(match.group(1)).digest()).decode()
                    csp=csp.replace(directive+" 'self'",directive+" 'self' 'sha256-"+digest+"'")
        self.send_header("Content-Security-Policy",csp)
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers()
        self.wfile.write(data)
    def json(self,obj,status=200):
        self.respond(json.dumps(obj,ensure_ascii=False).encode(),"application/json; charset=utf-8",status)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ("/","/index.html"):
            return self.respond((ROOT/"index.html").read_bytes(),"text/html; charset=utf-8")
        static={"/":("index.html","text/html"),"/style.css":("style.css","text/css"),"/app.js":("app.js","application/javascript")}
        if path in static:
            file,ctype=static[path]
            return self.respond((ROOT/"static"/file).read_bytes(),ctype+"; charset=utf-8")
        if path=="/api/status": return self.json(snapshot())
        if path=="/api/export":
            def safe(x):
                x=str(x or "")
                return "'"+x if x.lstrip().startswith(("=","+","-","@")) else x
            out=io.StringIO()
            w=csv.writer(out)
            w.writerow(["기관","제목","게시일","분류","점수","검토상태","원문","수집범위","탐지일"])
            names={s["id"]:s["name"]+" / "+s["board"] for s in SOURCES}
            for r in snapshot()["findings"]:
                w.writerow([safe(x) for x in [names.get(r["source"],r["source"]),r["title"],r["date"],r["category"],r["score"],r["review"],r["url"],r["coverage"],r["last_seen"]]])
            return self.respond(out.getvalue().encode("utf-8-sig"),"text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=mgnews.csv"})
        self.json({"error":"Not found"},404)
    def do_POST(self):
        # Local dashboard only. Prevent cross-origin browser requests.
        if self.headers.get("Origin") not in (None,"http://"+self.headers.get("Host","")) or self.headers.get("Sec-Fetch-Site")=="cross-site":
            return self.json({"error":"Forbidden"},403)
        if self.headers.get("Content-Type","").split(";")[0]!="application/json":
            return self.json({"error":"JSON required"},415)
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<=n<=4096: raise ValueError()
            data=json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data,dict): raise ValueError()
        except Exception: return self.json({"error":"Invalid input"},400)
        if self.path=="/api/scan":
            ok=start()
            return self.json({"started":ok},200 if ok else 409)
        if self.path=="/api/review":
            if data.get("review") not in ("미검토","확인 완료","정상/오탐"):
                return self.json({"error":"Invalid review"},400)
            with db() as con:
                result=con.execute("UPDATE findings SET review=? WHERE url=?",(data["review"],data.get("url")))
                return self.json({"ok":bool(result.rowcount)},200 if result.rowcount else 404)
        self.json({"error":"Not found"},404)

def main():
    init()
    port=int(os.getenv("PORT","8000"))
    host=os.getenv("HOST","127.0.0.1")
    hours=float(os.getenv("SCAN_INTERVAL_HOURS","0"))
    if hours:
        if hours<1: raise ValueError("SCAN_INTERVAL_HOURS must be >= 1")
        def scheduled():
            while True:
                start()
                time.sleep(hours*3600)
        threading.Thread(target=scheduled,daemon=True).start()
    print(f"MGNews: http://{host}:{port}",flush=True)
    ThreadingHTTPServer((host,port),Handler).serve_forever()

if __name__=="__main__": main()
