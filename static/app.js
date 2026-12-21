"use strict";
const $=id=>document.getElementById(id);
let data={state:{},sources:[],findings:[]};
const el=(tag,txt,cls)=>{const e=document.createElement(tag);if(txt!==undefined)e.textContent=txt;if(cls)e.className=cls;return e;};
const pill=(s,c)=>el("span",s,"pill "+(c||""));
const name=s=>s.name+" · "+s.board;
const post=async(path,body)=>{const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});if(!r.ok)throw Error("요청 실패 ("+r.status+")");return r.json();};
const sets=(id,items)=>{const e=$(id),v=e.value; e.querySelectorAll("option:not(:first-child)").forEach(x=>x.remove());for(const [value,text] of items){const o=el("option",text);o.value=value;e.append(o);}if([...e.options].some(o=>o.value===v)) e.value=v;};
function render(){
 const s=data.state,src=data.sources;
 $("target").textContent=src.filter(x=>x.enabled).length;
 $("scanned").textContent=s.last||s.running?s.scanned:src.reduce((n,x)=>n+(x.scanned||0),0);
 $("unreviewed").textContent=data.findings.filter(x=>x.review==="미검토").length;
 $("high").textContent=data.findings.filter(x=>x.level==="높음"&&x.review!=="정상/오탐").length;
 $("scan").disabled=!!s.running;$("scan").textContent=s.running?"수집 중…":"↻　지금 수집";
 $("status-dot").className="dot "+(s.running?"busy":s.last?"":"idle");
 $("status-text").textContent=s.running?"수집 중 · "+s.current:s.last?"최근 수집 완료 · "+s.found+"건 탐지":"수집 준비 완료";
 $("last").textContent=s.last?"마지막 실행 "+s.last.replace("T"," ").slice(0,16)+" KST":"";
 sets("category",[...new Set(data.findings.map(r=>r.category))].sort().map(x=>[x,x]));
 sets("source-filter",src.map(x=>[x.id,name(x)]));
 const list=$("source-list");list.replaceChildren();
 for(const x of src){
   const card=el("article",undefined,"source"), desc=el("div");
   desc.append(el("strong",name(x)),el("small",x.note||x.detail||"아직 수집하지 않음"));
   if(x.at)desc.append(el("small",x.at.replace("T"," ").slice(0,16)+" · "+(x.scanned||0)+"건 검사 / "+(x.found||0)+"건 탐지"));
   const a=el("a","게시판 열기 ↗");a.href=x.url;a.target="_blank";a.rel="noopener noreferrer";desc.append(a);
   let status=x.enabled?(x.status||"대기"):"수집 제외";
   card.append(desc,pill(status,status==="완료"?"good":status==="확인 필요"||status==="일부 수집"?"warn":""));list.append(card);
 }
 renderRows();
}
function renderRows(){
 const term=$("search").value.trim().toLowerCase(),cat=$("category").value,source=$("source-filter").value,review=$("review-filter").value;
 const rows=data.findings.filter(r=>(!term||(r.title+" "+r.reasons.join(" ")).toLowerCase().includes(term))&&(!cat||r.category===cat)&&(!source||r.source===source)&&(!review||r.review===review));
 const body=$("rows");body.replaceChildren();
 for(const r of rows){
  const tr=el("tr"),title=el("td"),src=data.sources.find(x=>x.id===r.source);
  title.append(el("strong",r.title),el("small",(src?name(src):r.source)+" · "+r.coverage),el("small","탐지: "+r.reasons.join(", ")));
  if(r.notice)title.append(el("small",r.notice));
  const category=el("td");category.append(pill(r.category));
  const risk=el("td");risk.append(pill(r.level+" · "+r.score,r.level==="높음"?"high":r.level==="주의"?"warn":""));
  const status=el("td"),select=el("select");select.setAttribute("aria-label",r.title+" 검토 상태");for(const x of ["미검토","확인 완료","정상/오탐"]){select.append(el("option",x));}select.value=r.review;
  select.addEventListener("change",async()=>{try{await post("/api/review",{url:r.url,review:select.value});await refresh();}catch(e){select.value=r.review;alert(e.message);}});status.append(select);
  const link=el("td"),a=el("a","보기 ↗");a.href=r.url;a.target="_blank";a.rel="noopener noreferrer";link.append(a);
  tr.append(title,category,risk,el("td",r.date||"미확인"),status,link);body.append(tr);
 }
 $("empty").hidden=rows.length>0;$("empty").textContent=data.findings.length?"조건에 맞는 게시물이 없습니다.":"탐지 게시물이 없습니다. 수집 전이거나 탐지 결과가 없을 수 있습니다. 수집 대상별 상태를 확인하세요.";
 $("count").textContent="검색 결과 "+rows.length+"건 / 전체 "+data.findings.length+"건";
}
async function refresh(){try{const r=await fetch("/api/status",{cache:"no-store"});if(!r.ok)throw Error();data=await r.json();render();}catch(e){$("status-text").textContent="서버에 연결할 수 없습니다. 실행 상태를 확인하세요.";}}
$("scan").addEventListener("click",async()=>{try{$("scan").disabled=true;await post("/api/scan",{});await refresh();}catch(e){alert(e.message);await refresh();}});
for(const id of ["search","category","source-filter","review-filter"])$(id).addEventListener(id==="search"?"input":"change",renderRows);
document.querySelectorAll("nav a").forEach(a=>a.addEventListener("click",()=>{document.querySelectorAll("nav a").forEach(x=>x.classList.remove("active"));a.classList.add("active");}));
refresh();setInterval(refresh,4000);
