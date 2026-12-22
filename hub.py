#!/usr/bin/env python3
"""Orbit coordinator. Local browser on 7842, authenticated reverse proxy on 7843."""
import argparse
import base64
import gzip
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from integrations import send_email, send_notice
from drive import Drive
from spectrum import analyze_output
from store import Store, Problem, ARTIFACTS, field, settings

HERE = Path(__file__).resolve().parent
DIST = HERE / "dist"
FILE = re.compile(r"(worker/)?files/([a-f0-9]{32})/(output|xyz|gbw|trajectory)")


def notifications(store, stop):
    while not stop.wait(1):
        with store.transaction(False) as db:
            row = db.execute("""SELECT * FROM outbox WHERE due<=? AND state='pending'
                              ORDER BY due LIMIT 1""", (time.time(),)).fetchone()
            config = settings(db)
        if not row:
            continue
        try:
            send_notice(config, row["channel"], row["message"])
            state = "sent"
        except Exception as exc:
            logging.warning("Notification %s: %s", row["id"], type(exc).__name__)
            state = "pending" if row["attempts"] < 3 else "failed"
        with store.transaction() as db:
            db.execute("UPDATE outbox SET state=?,attempts=attempts+1,due=? WHERE id=?",
                       (state,time.time() + 10 * 3**row["attempts"],row["id"]))


class Server(ThreadingHTTPServer):
    def __init__(self, addr, store, local=False, drive=None):
        self.store = store
        self.drive = drive
        self.local = local
        super().__init__(addr, Handler)


class Handler(BaseHTTPRequestHandler):
    timeout = 90

    def log_message(self, *args):
        pass

    def headers_for(self, status, mime, size, name=None, compressed=False):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        if compressed:
            self.send_header("Content-Encoding","gzip")
            self.send_header("Vary","Accept-Encoding")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; object-src 'none'")
        if name:
            self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.end_headers()

    def respond(self, value, status=200):
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",",":")).encode()
        compressed=(len(raw)>1500 and urlsplit(self.path).path=="/api/state"
                    and "gzip" in [enc.strip() for enc in self.headers.get("Accept-Encoding","").lower().split(",")])
        if compressed:
            raw=gzip.compress(raw,compresslevel=2)
        self.headers_for(status, "application/json; charset=utf-8", len(raw),compressed=compressed)
        self.wfile.write(raw)

    def serve_file(self, path, name=None):
        if not path.is_file():
            raise Problem(404, "파일 없음")
        mime = "application/octet-stream" if name else mimetypes.guess_type(str(path))[0] or "text/plain"
        with path.open("rb") as stream:
            self.headers_for(200, mime, os.fstat(stream.fileno()).st_size, name)
            shutil.copyfileobj(stream, self.wfile)

    def size(self, limit):
        n = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= n <= limit:
            raise Problem(413, "크기 제한 초과")
        return n

    def upload(self, store, ident, name):
        lease = self.headers.get("X-Lease")
        with store.transaction(False) as db:
            store.lease(db, ident, lease)
        size = self.size(512 * 1024**2)
        directory = store.root / ident
        directory.mkdir(exist_ok=True)
        part = tempfile.NamedTemporaryFile(dir=directory, delete=False)
        try:
            with part:
                while size:
                    chunk = self.rfile.read(min(262144, size))
                    if not chunk:
                        raise ValueError("전송 중단")
                    part.write(chunk)
                    size -= len(chunk)
            with store.transaction() as db:
                store.lease(db, ident, lease)
                os.replace(part.name, directory / name)
        finally:
            Path(part.name).unlink(missing_ok=True)
        self.respond({"ok": True})

    def dispatch(self):
        store = self.server.store
        path = urlsplit(self.path).path
        if not path.startswith("/api/"):
            if self.command != "GET":
                raise Problem(405, "잘못된 요청")
            file = (DIST / ("index.html" if path == "/" else path[1:])).resolve()
            if not file.is_relative_to(DIST):
                raise Problem(404, "경로 없음")
            return self.serve_file(file)
        path = path[5:]
        if path == "health" and self.command == "GET":
            return self.respond({"app":"Orbit","ok":True})
        if path == "pair/redeem" and self.command=="POST" and not self.server.local:
            if self.headers.get_content_type()!="application/json":
                raise Problem(415,"JSON 필요")
            data=json.loads(self.rfile.read(self.size(1024)))
            return self.respond(store.pairing.redeem(data["code"],data["name"]))
        role = "worker" if path.startswith("worker/") else "owner"
        # Port 7843 always requires a bearer token, even for a loopback proxy.
        host = self.headers.get("Host", "")
        local = (self.server.local and role == "owner"
                 and self.client_address[0] == "127.0.0.1"
                 and host in {f"{h}:{self.server.server_port}" for h in ["127.0.0.1","localhost"]}
                 and self.headers.get("Origin", "http://" + host) == "http://" + host
                 and self.headers.get("X-Orbit") == "1"
                 and self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
                 and not any(k.lower().startswith(("forwarded","x-forwarded","tailscale-")) for k in self.headers))
        auth=self.headers.get("Authorization","")
        paired=(role=="owner" and auth.startswith("Bearer ") and store.pairing.authorized(auth[7:]))
        if not local and not paired and not secrets.compare_digest(auth.encode(), ("Bearer " + store.tokens[role]).encode()):
            raise Problem(401, "접속 키 확인 필요")
        if path in ("inbox","inbox/complete") and not local:
            raise Problem(403,"보관함 열람·처리 · 제어 허브 PC 전용")
        if path.startswith("pair/"):
            if not local:
                raise Problem(403,"제어 허브 전용")
            if path=="pair/qr" and self.command=="GET":
                image = HERE / ".check/android/pair-qr.png"
                if not image.is_file() or image.is_symlink() or image.stat().st_size > 100_000:
                    return self.respond({"qr": None})
                return self.respond({"qr": base64.b64encode(image.read_bytes()).decode("ascii")})
            if path=="pair/devices" and self.command=="GET":
                return self.respond({"devices":store.pairing.list_devices()})
            if self.command=="POST" and self.headers.get_content_type()=="application/json":
                data=json.loads(self.rfile.read(self.size(1024)))
                if path=="pair/issue":
                    return self.respond(store.pairing.issue())
                if path=="pair/revoke":
                    store.pairing.revoke(data["id"])
                    return self.respond({"ok":True})
            raise Problem(404,"경로 없음")
        if path == "keys" and self.command == "GET":
            if not local:
                raise Problem(403, "로컬 PC에서만 확인 가능")
            return self.respond(store.tokens)
        if path == "worker.py" and self.command == "GET":
            return self.serve_file(HERE / "worker.py", "worker.py")
        if path == "android.apk" and self.command == "GET":
            return self.serve_file(HERE / "release/Orbit-Android.apk", "Orbit-Android.apk")
        if path == "inputs/archive" and self.command == "GET":
            from portable import export_tree
            root = parse_qs(urlsplit(self.path).query).get("root",[None])[0]
            with store.transaction(False) as db:
                content=export_tree(db,root)
            self.headers_for(200,"application/zip",len(content),"Orbit-inputs.zip")
            self.wfile.write(content)
            return
        if path == "inputs/import" and self.command == "PUT":
            from portable import import_tree
            options=parse_qs(urlsplit(self.path).query)
            name=field(options["name"][0])
            parent=options.get("parent",[None])[0]
            size=self.size(25*1024**2)
            content=self.rfile.read(size)
            if len(content)!=size:
                raise ValueError("ZIP 업로드 중단")
            with store.transaction() as db:
                answer=import_tree(store,db,name=name,parent=parent,content=content)
            return self.respond(answer)
        if path == "inputs/multiple" and self.command == "POST":
            if self.headers.get_content_type()!="application/json":
                raise Problem(415,"JSON 필요")
            data=json.loads(self.rfile.read(self.size(25*1024**2)))
            files=data["files"]
            if not isinstance(files,list) or not 1<=len(files)<=100:
                raise ValueError("한 번에 입력 파일 1~100개")
            with store.transaction() as db:
                branch=store.edit(db,dict(kind="branch",name=data["name"],parent=data.get("parent")))
                entries=[store.edit(db,dict(kind="file",parent=branch["id"],name=f["name"],input=f["input"])) for f in files]
            return self.respond(dict(id=branch["id"],first=entries[0]["id"],count=len(entries),skipped=0))
        if self.command=="GET" and (match:=re.fullmatch(r"spectrum/([a-f0-9]{32})",path)):
            return self.respond(analyze_output(store.root / match[1] / "output"))
        if self.server.drive and path in ("drive", "drive/file", "drive/zip"):
            return self.server.drive.deliver(self,path,urlsplit(self.path).query)
        if match := FILE.fullmatch(path):
            worker, ident, name = match.groups()
            if worker and self.command == "PUT":
                return self.upload(store,ident,name)
            if not worker and self.command == "GET":
                return self.serve_file(store.root / ident / name, ident[:8]+ARTIFACTS[name])
        if self.command == "GET":
            with store.transaction(False) as db:
                if path == "state":
                    history=parse_qs(urlsplit(self.path).query).get("history",[None])[0]
                    result=store.state(db,history)
                    result["local"] = local
                    if local:
                        result["inbox"]=db.execute("SELECT count(*) FROM inbox WHERE done IS NULL").fetchone()[0]
                else:
                    result = store.get(db,path)
        elif self.command == "POST":
            if self.headers.get_content_type() != "application/json":
                raise Problem(415, "JSON 필요")
            data = json.loads(self.rfile.read(self.size(4_000_000)))
            if not isinstance(data,dict):
                raise ValueError("JSON 객체 필요")
            if path in ("dot","test"):
                with store.transaction(False) as db:
                    config = settings(db)
                try:
                    if path == "dot":
                        send_email(config, "Orbit · ORCA 작업 요청", field(data["message"],100_000), True)
                    else:
                        send_notice(config, data["channel"], "Orbit · ORCA 알림 연결 확인")
                except (OSError, RuntimeError) as exc:
                    raise Problem(502, "전송 실패 · 계정·연결 확인 (" + type(exc).__name__ + ")")
                result = {"ok": True}
            else:
                with store.transaction() as db:
                    result = store.post(db,path,data)
        else:
            raise Problem(405, "잘못된 요청")
        self.respond(result)

    def handle_request(self):
        try:
            self.dispatch()
        except Problem as exc:
            self.respond({"error": str(exc)}, exc.status)
        except (KeyError,TypeError,ValueError) as exc:
            self.respond({"error": str(exc) if type(exc) is ValueError else "요청 형식 오류"},400)
        except (ConnectionError,TimeoutError):
            pass
        except Exception:
            logging.exception("Request failed")
            self.respond({"error": "허브 오류 · 로그 확인 필요"},500)

    do_POST = do_GET = do_PUT = handle_request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path.home()/".local/share/orbit/hub")
    parser.add_argument("--port", type=int, default=7842)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--drive",type=Path,default=Path.home()/"orca-cals")
    args = parser.parse_args()
    os.umask(0o077)
    store = Store(args.data.expanduser().resolve())
    logging.basicConfig(filename=store.root/"orbit.log",level=logging.INFO,format="%(asctime)s %(message)s")
    drive = Drive(args.drive)
    local = Server(("127.0.0.1",args.port),store,True,drive)
    remote = Server(("127.0.0.1",args.port+1),store,False,drive)
    (store.root/"hub.pid").write_text(str(os.getpid()))
    stop = threading.Event()
    for sig in [signal.SIGTERM,signal.SIGINT]:
        signal.signal(sig,lambda *_: stop.set())
    for srv in (local,remote):
        threading.Thread(target=srv.serve_forever,daemon=True).start()
    threading.Thread(target=notifications,args=(store,stop),daemon=True).start()
    logging.info("Orbit http://127.0.0.1:%d",args.port)
    child = None
    with (store.root/"worker.log").open("ab") as log:
        while not stop.is_set():
            if args.worker and (child is None or child.poll() is not None):
                child = subprocess.Popen([sys.executable,str(HERE/"worker.py"),"--token-file",str(store.root/"worker.token"),
                                          "--hub", f"http://127.0.0.1:{args.port}"], stdout=log,stderr=log)
            stop.wait(10)
        if child and child.poll() is None:
            child.terminate()
            child.wait(timeout=10)
    local.shutdown()
    remote.shutdown()


if __name__ == "__main__":
    main()
