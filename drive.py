"""Confined access to the calculation directory, with a separate writeable workspace."""
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from threading import RLock
from urllib.parse import parse_qs
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from store import ARTIFACTS, Problem, one
from worker import parse_output, prepare_input

LOCK = RLock()
LIMIT = 512 * 1024**2


def component(value):
    if (not isinstance(value,str) or not value or value.startswith(".")
            or re.search(r'[\\/:*?"<>|\x00-\x1f]',value) or len(value.encode())>240):
        raise ValueError("파일 이름 확인 필요 · 숨김 파일 및 특수문자 제외")
    return value


def inside(root, relative):
    path = root
    if relative:
        for part in relative.split("/"):
            path = path / component(part)
            if path.is_symlink():
                raise ValueError("심볼릭 링크 접근 불가")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("작업 폴더 바깥 경로")
    return path


def entries(directory, exclude=None):
    result = []
    for path in directory.iterdir():
        if path.name.startswith(".") or path.is_symlink() or path==exclude:
            continue
        try:
            component(path.name)
            stat = path.stat()
            isdir = path.is_dir()
            if not isdir and not path.is_file():
                continue
        except (OSError,ValueError):
            continue
        result.append(dict(name=path.name,dir=isdir,size=0 if isdir else stat.st_size,modified=stat.st_mtime))
    return result


def unique(path):
    if path.exists() or path.is_symlink():
        raise Problem(409, "같은 이름의 파일 또는 폴더 존재")
    return path


def exclusive_write(path, data):
    if not path.parent.is_dir():
        raise Problem(404, "대상 폴더 없음")
    part = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".upload-",delete=False)
    try:
        with part:
            for chunk in data:
                part.write(chunk)
        with LOCK:
            if os.name=="nt":
                os.rename(part.name,unique(path))
            else:
                os.link(part.name, unique(path))
    finally:
        Path(part.name).unlink(missing_ok=True)


def stream(reader, size):
    while size:
        chunk = reader.read(min(size,262144))
        if not chunk:
            raise ValueError("전송 중단")
        size -= len(chunk)
        yield chunk


class Drive:
    def __init__(self, path):
        self.base = Path(path).expanduser().resolve()
        self.files = inside(self.base,"Orbit")
        self.trash = self.files / ".trash"
        if self.trash.is_symlink():
            raise ValueError("휴지통 경로 확인 필요")
        self.trash.mkdir(mode=0o700,exist_ok=True,parents=True)

    def locate(self, data, write=False):
        scope = data.get("scope","files")
        if scope=="legacy" and not write:
            target=inside(self.base,data["path"])
            if target.is_relative_to(self.files):
                raise Problem(403,"내 파일에서 열기")
            return target
        if scope!="files":
            raise Problem(403,"읽기 전용")
        return inside(self.files,data["path"])

    def listing(self, data):
        usage=shutil.disk_usage(self.files)
        if data.get("scope")=="trash":
            rows=[]
            for path in self.trash.iterdir():
                if path.is_symlink() or not re.fullmatch("[a-f0-9]{32}",path.name):
                    continue
                try:
                    meta=json.loads((path/"meta.json").read_text(encoding="utf-8"))
                    item=path/"item"
                    if item.exists():
                        rows.append(dict(id=path.name,name=meta["path"],size=0 if item.is_dir() else item.stat().st_size,
                                         modified=path.stat().st_mtime,dir=item.is_dir()))
                except (OSError,ValueError,KeyError):
                    continue
        else:
            path=self.locate(data)
            rows=entries(path,self.files)
        return dict(items=rows, free=usage.free, total=usage.total, base=str(self.base))

    def modify(self, store, data):
        op=data["op"]
        if op=="list":
            return self.listing(data)
        if op=="restore":
            directory=inside(self.trash,component(data["id"]))
            meta=json.loads((directory/"meta.json").read_text(encoding="utf-8"))
            target=inside(self.files,meta["path"])
            if not target.parent.is_dir():
                target=self.files/target.name
            (directory/"item").rename(unique(target))
            (directory/"meta.json").unlink()
            directory.rmdir()
            return {"ok":True}
        if op=="preview":
            path=self.locate(data)
            if not path.is_file():
                raise ValueError("일반 파일만 열기 가능")
            size=path.stat().st_size
            with path.open("rb") as src:
                start=src.read(65536)
                if b'\x00' in start:
                    return {"binary":True}
                if size>81920:
                    src.seek(size-16384)
                    start+=b"\n...\n"+src.read(16384)
                else:
                    start+=src.read(16384)
            info={"text":start.decode("utf-8",errors="replace"),"truncated":size>81920}
            if path.suffix.lower()==".out" and size<=100_000_000 and not path.with_suffix(".xyz").is_symlink():
                result,normal=parse_output(path)
                info.update(energy=result["energy"],xyz=result["xyz"],normal=normal,converged=result["converged"])
            return info
        path=self.locate(data,write=True)
        if op=="mkdir":
            unique(path/component(data["name"])).mkdir()
        elif op=="export":
            with store.transaction(False) as db:
                job=one(db,"SELECT * FROM jobs WHERE id=?",data["id"])
            folder=unique(path/component(data["name"]))
            name=folder.name[:65]
            with tempfile.TemporaryDirectory(dir=path,prefix=".export-") as temp:
                tmp=Path(temp)
                (tmp/(name+".inp")).write_text(prepare_input(job["input"],job["cores"],job["memory"]),encoding="utf-8")
                for key,suffix in ARTIFACTS.items():
                    source=store.root/job["id"]/key
                    if source.is_file():
                        shutil.copyfile(source,tmp/(name+suffix))
                if not (tmp/(name+".xyz")).exists() and (xyz:=json.loads(job["result"]).get("xyz")):
                    (tmp/(name+".xyz")).write_text(xyz,encoding="utf-8")
                tmp.rename(unique(folder))
        elif op=="move" and path!=self.files:
            target=inside(self.files,data["target"])
            if target==self.files or not target.parent.is_dir() or target.is_relative_to(path):
                raise ValueError("이동 경로 확인 필요")
            path.rename(unique(target))
        elif op=="trash" and path!=self.files:
            destination=self.trash/uuid4().hex
            destination.mkdir()
            (destination/"meta.json").write_text(json.dumps({"path":data["path"]}),encoding="utf-8")
            path.rename(destination/"item")
        else:
            raise ValueError("작업 종류 오류")
        return {"ok":True}

    def deliver(self, handler, path, query):
        try:
            if path=="drive" and handler.command=="POST":
                data=json.loads(handler.rfile.read(handler.size(65536)))
                if not isinstance(data,dict):
                    raise ValueError("요청 형식 오류")
                if data.get("op")=="preview":
                    answer=self.modify(handler.server.store,data)
                else:
                    with LOCK:
                        answer=self.modify(handler.server.store,data)
                return handler.respond(answer)
            params={k:v[0] for k,v in parse_qs(query,keep_blank_values=True).items()}
            upload=handler.command=="PUT"
            target=self.locate(params,write=upload)
            if path=="drive/file" and upload and target!=self.files:
                exclusive_write(target,stream(handler.rfile,handler.size(LIMIT)))
                return handler.respond({"ok":True})
            if path=="drive/file" and handler.command=="GET" and target.is_file():
                return handler.serve_file(target,"orbit-file"+re.sub(r'[^a-zA-Z0-9.]','',target.suffix)[:12])
            if path=="drive/zip" and handler.command=="GET" and target.is_dir() and target not in [self.base,self.files]:
                with tempfile.TemporaryDirectory() as td:
                    archive=Path(td)/"folder.zip"
                    total=0
                    with ZipFile(archive,"w",ZIP_DEFLATED,compresslevel=1) as z:
                        for root,dirs,files in os.walk(target):
                            dirs[:]=[d for d in dirs if not d.startswith(".") and not (Path(root)/d).is_symlink()]
                            for filename in files:
                                source=Path(root)/filename
                                if filename.startswith(".") or source.is_symlink() or not source.is_file():
                                    continue
                                total+=source.stat().st_size
                                if total>LIMIT:
                                    raise Problem(413,"폴더 ZIP 제한 512 MiB · 개별 파일 다운로드 가능")
                                z.write(source,source.relative_to(target.parent))
                    return handler.serve_file(archive,"folder.zip")
            raise Problem(404,"파일 또는 경로 없음")
        except FileNotFoundError:
            raise Problem(404,"파일 또는 경로 없음")
        except FileExistsError:
            raise Problem(409,"동일한 이름 존재")
        except PermissionError:
            raise Problem(403,"폴더 접근 권한 확인 필요")
