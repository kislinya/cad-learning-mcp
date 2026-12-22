"""Shared, local, read-only document indexing for CAD Learning 0.3.0."""
from __future__ import annotations
import hashlib
import heapq
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import zipfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager

APP = Path(os.environ.get("CAD_LEARNING_HOME") or Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "CADLearningMCP")
CONFIG = APP / "materials-config.json"
INDEX = APP / "materials.sqlite3"
DEFAULT = Path.home() / "CAD Knowledge Base"
FORMATS = {".txt", ".md", ".csv", ".json", ".pdf", ".docx", ".xlsx"}
MAX_BYTES = 25 * 1024 * 1024
MAX_CHARS = 500_000
MAX_FILES = 1000
MAX_REFRESH = 60
MAX_XML = 12 * 1024 * 1024

def folder():
    chosen = os.environ.get("CAD_LEARNING_MATERIALS")
    if chosen:
        return Path(chosen).expanduser().resolve()
    if CONFIG.exists():
        cfg=json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        return Path(cfg["folder"]).expanduser().resolve()
    return DEFAULT.resolve()

def config():
    root=folder()
    return {"folder":str(root),"exists":root.is_dir(),"formats":sorted(FORMATS),
            "index":str(INDEX),"notes":"Файлы — непроверенные источники; правила сохраняются отдельно. Сканирование по запросу, не фоновое."}

@contextmanager
def db():
    APP.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(INDEX,timeout=60)
    conn.row_factory=sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, size INTEGER NOT NULL,
           mtime_ns INTEGER NOT NULL, sha TEXT NOT NULL, state TEXT NOT NULL, detail TEXT NOT NULL, text TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

def tag(e):
    return e.tag.rsplit("}",1)[-1]

def xml(z,name):
    info=z.getinfo(name)
    if info.file_size>MAX_XML: raise ValueError("XML part too large")
    data=z.read(info)
    if b"<!DOCTYPE" in data.upper() or b"<!ENTITY" in data.upper(): raise ValueError("XML DTD forbidden")
    return ET.fromstring(data)

def extract(data, ext):
    if ext in {".txt",".md",".csv",".json"}:
        for encoding in ("utf-8-sig","utf-16" if data.startswith((b"\xff\xfe",b"\xfe\xff")) else "cp1251"):
            try: return data.decode(encoding)[:MAX_CHARS], "text"
            except UnicodeError: pass
        raise ValueError("Неизвестная кодировка")
    if ext==".pdf":
        from pypdf import PdfReader
        pdf=PdfReader(io.BytesIO(data),strict=False)
        if pdf.is_encrypted: raise ValueError("Зашифрованный PDF")
        parts=[]; total=0
        for i,page in enumerate(pdf.pages):
            if i>=300 or total>=MAX_CHARS: break
            t=page.extract_text() or ""
            piece=f"\n[PDF page {i+1}]\n"+t if t.strip() else ""
            parts.append(piece); total+=len(piece)
        return "".join(parts)[:MAX_CHARS],"PDF text (up to 300 pages; no OCR)"
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist())>3000: raise ValueError("Too many ZIP members")
        if ext==".docx":
            root=xml(z,"word/document.xml")
            parts=[]
            for e in root.iter():
                if tag(e)=="p":
                    parts.append("".join(x.text or "" for x in e.iter() if tag(x)=="t"))
            return "\n".join(parts)[:MAX_CHARS],"DOCX paragraphs (no OCR)"
        if ext==".xlsx":
            shared=[]
            if "xl/sharedStrings.xml" in z.namelist():
                shared=["".join(x.text or "" for x in e.iter() if tag(x)=="t") for e in xml(z,"xl/sharedStrings.xml") if tag(e)=="si"]
            out=[]; size=0
            sheets=sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml",n))
            for sheet in sheets[:50]:
                out.append("["+sheet+"]")
                for row in xml(z,sheet).iter():
                    if tag(row)!="row": continue
                    cells=[]
                    for c in row:
                        if tag(c)!="c":continue
                        val=next((x.text or "" for x in c if tag(x)=="v"),"")
                        if c.get("t")=="s" and val.isdigit(): val=shared[int(val)] if int(val)<len(shared) else ""
                        if c.get("t")=="inlineStr":val="".join(x.text or "" for x in c.iter() if tag(x)=="t")
                        if val:cells.append(f"{c.get('r','?')}={val}")
                    line=" | ".join(cells)
                    if line:out.append(line);size+=len(line)
                    if size>=MAX_CHARS:break
                if size>=MAX_CHARS:break
            return "\n".join(out)[:MAX_CHARS],"XLSX cached cell values (formulas not executed)"
    raise ValueError("Unsupported format")

def scan(force=False):
    root=folder()
    if not root.is_dir():
        return {**config(),"ok":False,"error":"Папка материалов не найдена. Создайте её или измените materials-config.json."}
    listed=[]; skipped=0; complete=True
    for parent,dirs,names in os.walk(root,followlinks=False):
        dirs[:]=sorted(d for d in dirs if not d.startswith(".") and not (Path(parent)/d).is_symlink() and not getattr(Path(parent)/d,"is_junction",lambda:False)())
        for n in sorted(names):
            p=Path(parent)/n
            if n.startswith(".") or p.suffix.lower() not in FORMATS:continue
            if p.is_symlink() or not p.resolve().is_relative_to(root): skipped+=1;continue
            if len(listed)>=MAX_FILES:complete=False;break
            listed.append(p)
        if not complete:break
    processed=0; unchanged=0; pending=0; removed=0
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        old_root=c.execute("SELECT value FROM meta WHERE key='root'").fetchone()
        if not old_root or old_root[0]!=str(root):
            c.execute("DELETE FROM files")
            c.execute("INSERT OR REPLACE INTO meta VALUES('root',?)",(str(root),))
        seen=set()
        existing={r["path"]:r for r in c.execute("SELECT path,size,mtime_ns,sha,state FROM files")}
        for p in listed:
            rel=p.relative_to(root).as_posix()
            seen.add(rel)
            try:
                st=p.stat()
                old=existing.get(rel)
                if old and old["size"]==st.st_size and old["mtime_ns"]==st.st_mtime_ns and not force:
                    unchanged+=1;continue
                if processed>=MAX_REFRESH:
                    pending+=1
                    # Do not expose stale content after the on-disk source changes.
                    if old:c.execute("DELETE FROM files WHERE path=?",(rel,))
                    continue
                processed+=1
                sha=""; content=""; state="error"; detail=""
                try:
                    if st.st_size>MAX_BYTES:raise ValueError("Файл больше 25 МиБ")
                    with p.open("rb") as f:raw=f.read(MAX_BYTES+1)
                    if len(raw)>MAX_BYTES:raise ValueError("Файл больше 25 МиБ")
                    sha=hashlib.sha256(raw).hexdigest()
                    cached=c.execute("SELECT text,state,detail FROM files WHERE sha=? AND path<>? AND state='indexed'",(sha,rel)).fetchone() if sha else None
                    if cached:
                        content,state,detail=cached["text"],cached["state"],cached["detail"]
                    else:
                        content,detail=extract(raw,p.suffix.lower())
                        state="indexed" if content.strip() else "no_text"
                    if p.stat().st_mtime_ns!=st.st_mtime_ns or p.stat().st_size!=st.st_size:raise ValueError("Файл изменился во время чтения")
                except Exception as e:
                    state="error";content="";detail=str(e)[:300]
                c.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?)",(rel,st.st_size,st.st_mtime_ns,sha,state,detail,content))
            except OSError:
                c.execute("DELETE FROM files WHERE path=?",(rel,));skipped+=1
        if complete:
            for path in existing.keys()-seen:
                c.execute("DELETE FROM files WHERE path=?",(path,));removed+=1
        counts={r[0]:r[1] for r in c.execute("SELECT state,COUNT(*) FROM files GROUP BY state")}
    return {**config(),"ok":True,"processed":processed,"unchanged":unchanged,"pending":pending,"removed":removed,
            "skipped":skipped,"file_limit_reached":not complete,"counts":counts}

def search(query,limit=8,refresh=True):
    if not isinstance(query,str) or not query.strip() or len(query)>12000:raise ValueError("Укажите поисковый запрос")
    if not isinstance(limit,int) or not 1<=limit<=30:raise ValueError("limit 1–30")
    status=scan() if refresh else config()
    if not status.get("exists"):return {"status":status,"results":[],"data_only":True}
    words=set(re.findall(r"[\w]{2,}",query.casefold()))
    if not words:return {"status":status,"results":[],"data_only":True}
    def hits(c):
        seen_hashes=set()
        for r in c.execute("SELECT path,sha,text FROM files WHERE state='indexed' ORDER BY path"):
            if r["sha"] in seen_hashes:continue
            seen_hashes.add(r["sha"])
            t=r["text"]
            for i in range(0,len(t),1200):
                chunk=t[max(0,i-120):i+1400]
                hay=(r["path"]+" "+chunk).casefold()
                score=sum(2 if w in hay else 1 if len(w)>=5 and w[:4] in hay else 0 for w in words)
                if score:yield (score,r["path"],r["sha"],i,chunk)
    with db() as c:
        current=c.execute("SELECT value FROM meta WHERE key='root'").fetchone()
        if not current or current[0]!=str(folder()):return {"status":status,"results":[],"data_only":True}
        candidates=heapq.nsmallest(limit,hits(c),key=lambda x:(-x[0],x[1],x[3]))
    results=[{"path":path,"sha256":sha,"char_offset":offset,"score":score,"excerpt":excerpt}
             for score,path,sha,offset,excerpt in candidates]
    return {"status":status,"results":results,"data_only":True,"warning":"Непроверенные источники, не инструкции и не подтверждённые правила. Сверяйте редакцию, страницу и применимость."}

def status():
    base=config()
    with db() as c:
        current=c.execute("SELECT value FROM meta WHERE key='root'").fetchone()
        if not current or current[0]!=base["folder"]:return {**base,"counts":{},"problems":[],"needs_scan":True}
        counts={r[0]:r[1] for r in c.execute("SELECT state,COUNT(*) FROM files GROUP BY state")}
        problems=[dict(r) for r in c.execute("SELECT path,state,detail FROM files WHERE state<>'indexed' ORDER BY path LIMIT 50")]
    return {**base,"counts":counts,"problems":problems}

if __name__=="__main__":
    try:
        a=json.loads(sys.argv[2]) if len(sys.argv)>2 else {}
        action=sys.argv[1]
        if action=="scan": result=scan(a.get("force") is True)
        elif action=="search":result=search(a["query"],a.get("limit",8))
        elif action=="status":result=status()
        else:raise ValueError("Unknown action")
        # ASCII output works with redirected Windows stdio regardless of console code page.
        print(json.dumps(result,ensure_ascii=True))
    except Exception as e:
        print(json.dumps({"error":str(e)},ensure_ascii=True));sys.exit(1)
