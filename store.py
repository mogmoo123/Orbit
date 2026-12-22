"""SQLite-backed input tree and resource-aware pull queue."""
import json
import re
import secrets
import socket
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from integrations import DEFAULTS, public_settings, settings_update
from pairing import Pairing
from worker import input_resources, prepare_input
from chain import validate_pair, inherit_geometry

ETHANOL = """! B3LYP D3BJ def2-SVP Opt TightSCF

%pal
  nprocs 4
end
%maxcore 2000

* xyz 0 1
  C    -0.9254    0.0742    0.0328
  C     0.5123   -0.4192   -0.0743
  O     1.3778    0.4494    0.6044
  H    -1.0225    1.0731   -0.4429
  H    -1.6044   -0.6368   -0.4832
  H    -1.2236    0.1472    1.1002
  H     0.8058   -0.5060   -1.1451
  H     0.5852   -1.4274    0.3853
  H     1.4948    1.2455    0.0227
*
"""
WATER = """! HF def2-SVP Opt Freq TightSCF

* xyz 0 1
  O   0.000000   0.000000   0.000000
  H   0.758602   0.000000   0.504284
  H  -0.758602   0.000000   0.504284
*
"""
METHANE = """! HF def2-SVP SP

* xyz 0 1
  C   0.0000   0.0000   0.0000
  H   0.6291   0.6291   0.6291
  H  -0.6291  -0.6291   0.6291
  H  -0.6291   0.6291  -0.6291
  H   0.6291  -0.6291  -0.6291
*
"""
SCHEMA = """
CREATE TABLE IF NOT EXISTS tree (
    id TEXT PRIMARY KEY, parent TEXT REFERENCES tree(id), name TEXT, kind TEXT, input TEXT, revision INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY, name TEXT, cores INTEGER, memory INTEGER, version TEXT, seen REAL
);
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY, document TEXT, name TEXT, input TEXT, status TEXT, cores INTEGER, memory INTEGER, target TEXT,
    worker TEXT, lease TEXT, created REAL, started REAL, ended REAL, heartbeat REAL,
    error TEXT DEFAULT '', result TEXT DEFAULT '{}', tail TEXT DEFAULT '', cancel INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS queue ON jobs(status,created);
CREATE INDEX IF NOT EXISTS job_end ON jobs(ended);
CREATE TABLE IF NOT EXISTS submissions (
    id TEXT PRIMARY KEY, body TEXT NOT NULL, response TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    document TEXT NOT NULL, revision INTEGER NOT NULL, name TEXT NOT NULL, input TEXT NOT NULL,
    saved REAL NOT NULL, PRIMARY KEY(document,revision)
);
CREATE TABLE IF NOT EXISTS config (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS outbox (
    id INTEGER PRIMARY KEY, channel TEXT, message TEXT, due REAL, attempts INTEGER DEFAULT 0, state TEXT DEFAULT 'pending'
);
CREATE TABLE IF NOT EXISTS inbox (
    id TEXT PRIMARY KEY, created REAL NOT NULL, message TEXT NOT NULL, done REAL
);
"""
IDENT = re.compile(r"[a-f0-9]{32}")
ARTIFACTS = {"output": ".out", "xyz": ".xyz", "trajectory": "_trj.xyz", "gbw": ".gbw"}
RESERVATION_SECONDS = 35
FINAL_STATES = ("completed", "failed", "cancelled")


class Problem(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def key():
    return secrets.token_hex(16)


def number(n, maximum=10_000_000):
    if type(n) is not int or not 1 <= n <= maximum:
        raise ValueError("자원 설정 범위 확인 필요")
    return n


def field(v, limit=100):
    if not isinstance(v, str) or not v.strip() or len(v) > limit or "\0" in v:
        raise ValueError("입력값·길이 확인 필요")
    return v.strip()


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise Problem(404, "항목 없음")
    return dict(row)


def branch_path(db, parent):
    """Capture the input's location before it can be moved or renamed."""
    labels = []
    while parent:
        branch = one(db, "SELECT parent,name FROM tree WHERE id=?", parent)
        labels.append(branch["name"])
        parent = branch["parent"]
    return "/".join(reversed(labels))


def settings(db):
    return {**DEFAULTS, **json.loads(one(db, "SELECT value FROM config WHERE key='settings'")["value"])}


def notify(db, job, status, result=None):
    config = settings(db)
    label = {"completed": "완료", "failed": "실패", "cancelled": "취소"}[status]
    text = f"Orbit · {job['name']} · {label}"
    if result and result.get("energy") is not None:
        text += f"\nE = {result['energy']} Eh"
    for channel in ("mail", "chat"):
        if config[channel + "Enabled"]:
            db.execute("INSERT INTO outbox(channel,message,due) VALUES (?,?,?)", (channel, text, time.time()))


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.root / "orbit.sqlite"
        self.history_epoch = key()
        self.pairing = Pairing(self.root)
        self.tokens = {}
        for role in ["worker", "owner"]:
            path = self.root / (role + ".token")
            if not path.exists():
                path.write_text(secrets.token_urlsafe(32), encoding="ascii")
            self.tokens[role] = path.read_text(encoding="ascii").strip()
            if len(self.tokens[role]) < 32:
                raise RuntimeError(f"{role}.token 확인 필요")
        with self.transaction() as db:
            db.executescript(SCHEMA)
            machine_columns = {col[1] for col in db.execute("PRAGMA table_info(workers)")}
            if "paused" not in machine_columns:
                db.execute("ALTER TABLE workers ADD COLUMN paused INTEGER DEFAULT 0")
            if "freeMemory" not in machine_columns:
                db.execute("ALTER TABLE workers ADD COLUMN freeMemory INTEGER")
            columns = {row[1] for row in db.execute("PRAGMA table_info(jobs)")}
            for col, kind in (("priority", "INTEGER DEFAULT 0"), ("finalStatus", "TEXT"),
                              ("computed", "REAL"), ("energy","REAL"), ("branchPath","TEXT"),
                              ("sourceRevision","INTEGER"), ("dependsOn","TEXT"),
                              ("blocked","INTEGER DEFAULT 0"), ("inheritXYZ","INTEGER DEFAULT 0")):
                if col not in columns:
                    db.execute(f"ALTER TABLE jobs ADD COLUMN {col} {kind}")
                    if col=="energy":
                        db.execute("UPDATE jobs SET energy=json_extract(result,'$.energy')")
                    if col=="branchPath":
                        for row in db.execute("SELECT DISTINCT document,parent FROM jobs JOIN tree ON document=tree.id"):
                            db.execute("UPDATE jobs SET branchPath=? WHERE document=?",
                                       (branch_path(db,row["parent"]),row["document"]))
            db.execute("CREATE INDEX IF NOT EXISTS followups ON jobs(dependsOn,blocked,status)")
            if not db.execute("SELECT * FROM config WHERE key='settings'").fetchone():
                db.execute("INSERT INTO config VALUES ('settings','{}')")
                ethanol, examples = key(), key()
                db.executemany("INSERT INTO tree(id,parent,name,kind,input) VALUES (?,?,?,?,?)", [
                    (ethanol, None, "Ethanol", "branch", ""),
                    (key(), ethanol, "ethanol_opt.inp", "file", ETHANOL),
                    (key(), ethanol, "ethanol_sp.inp", "file", ETHANOL.replace("Opt", "SP")),
                    (examples, None, "Examples", "branch", ""),
                    (key(), examples, "water_freq.inp", "file", WATER),
                    (key(), examples, "methane_sp.inp", "file", METHANE),
                ])

    @contextmanager
    def transaction(self, write=True):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        finally:
            db.close()

    def state(self, db, history=None):
        now = time.time()
        workers = [dict(w, online=now-w["seen"] < 15, usedCores=0, usedMemory=0)
                   for w in db.execute("SELECT * FROM workers ORDER BY name COLLATE NOCASE, id")]
        by_id = {w["id"]: w for w in workers}
        # Final summaries never change, and are not deleted. Refresh the client
        # archive after any completion or hub restart, including a restored DB.
        history_key=self.history_epoch+"-"+str(db.execute("SELECT count(*) FROM jobs WHERE ended IS NOT NULL").fetchone()[0])
        delta=history==history_key
        jobs = []
        query="""SELECT id,document,name,status,cores,memory,target,worker,created,started,ended,priority,
                         computed,finalStatus,branchPath,sourceRevision,dependsOn,blocked,inheritXYZ,
                         cancel,heartbeat,energy FROM jobs"""
        if delta:
            query+=" WHERE ended IS NULL"
        for row in db.execute(query+" ORDER BY created DESC"):
            job = dict(row)
            if job["status"] == "reserved" and now - job["heartbeat"] > RESERVATION_SECONDS:
                job.update(status="queued", worker=None)
            if job["status"] in ("running", "reserved"):
                w = by_id[job["worker"]]
                w["usedCores"] += job["cores"]
                w["usedMemory"] += job["memory"]
                if now - job["heartbeat"] > 35:
                    job["status"] = "offline"
                elif job["cancel"]:
                    job["status"] = "cancelling"
            jobs.append(job)
        return dict(tree=[dict(row) for row in db.execute("SELECT id,parent,name,kind,revision FROM tree ORDER BY rowid")],
                    jobs=jobs, delta=delta, historyKey=history_key,
                    workers=workers, hub=socket.gethostname(), settings=public_settings(settings(db)),
                    notices=[dict(row) for row in db.execute("SELECT id,channel,state,attempts FROM outbox ORDER BY id DESC LIMIT 10")])

    def edit(self, db, data):
        ident = data.get("id")
        old = one(db, "SELECT * FROM tree WHERE id=?", ident) if ident else {}
        if old and old["revision"] != data.get("revision"):
            raise Problem(409, "다른 기기에서 변경됨 · 복사본 저장 또는 새로고침 필요")
        kind = old.get("kind") or data["kind"]
        name = field(data.get("name", old.get("name")))
        parent = data.get("parent", old.get("parent"))
        content = data.get("input", old.get("input", ""))
        if kind not in ("file", "branch") or not isinstance(content, str) or len(content.encode()) > 1_000_000:
            raise ValueError("파일 형식 확인 · 최대 1 MB")
        if re.search(r'[/\\\r\n]', name):
            raise ValueError("파일 이름에 경로 구분자 사용 불가")
        if kind == "file" and not name.lower().endswith(".inp"):
            name += ".inp"
        if db.execute("SELECT 1 FROM tree WHERE parent IS ? AND name=? AND id IS NOT ?", (parent,name,ident)).fetchone():
            raise ValueError("같은 브랜치에 동일 이름 존재")
        p = parent
        while p is not None:
            if p == ident:
                raise ValueError("하위 브랜치로 이동 불가")
            p = one(db, "SELECT parent FROM tree WHERE id=? AND kind='branch'", p)["parent"]
        if ident:
            if kind=="file" and old["input"]!=content:
                db.execute("INSERT INTO history VALUES (?,?,?,?,?)",
                           (ident,old["revision"],old["name"],old["input"],time.time()))
                db.execute("""DELETE FROM history WHERE document=? AND revision NOT IN
                              (SELECT revision FROM history WHERE document=? ORDER BY revision DESC LIMIT 30)""",
                           (ident,ident))
            db.execute("UPDATE tree SET name=?,parent=?,input=?,revision=revision+1 WHERE id=?", (name,parent,content,ident))
        else:
            ident = key()
            db.execute("INSERT INTO tree(id,parent,name,kind,input) VALUES (?,?,?,?,?)", (ident,parent,name,kind,content))
        return one(db, "SELECT * FROM tree WHERE id=?", ident)

    def submit(self, db, data):
        parent_id, blocked, inherit = None, 0, 0
        if data.get("retry"):
            doc = one(db, "SELECT * FROM jobs WHERE id=?", data["retry"])
            if doc["status"] not in FINAL_STATES:
                raise ValueError("종료된 계산만 재실행 가능")
            if doc["blocked"]:
                raise ValueError("선행 조건 미충족 · 선행 결과에서 후속 계산 다시 예약")
            parent_id, inherit = doc["dependsOn"], doc["inheritXYZ"]
            source, document = doc["input"], doc["document"]
            cores, memory, target = doc["cores"], doc["memory"], doc["target"]
            path, revision = doc["branchPath"], doc["sourceRevision"]
        else:
            doc = one(db, "SELECT * FROM tree WHERE id=? AND kind='file'", data["document"])
            if doc["revision"] != data["revision"]:
                raise Problem(409, "입력 변경됨 · 저장 후 재시도")
            source, document = doc["input"], doc["id"]
            path, revision = branch_path(db,doc["parent"]), doc["revision"]
            pal, maxcore = input_resources(source)
            cores = number(pal or data["cores"], 4096)
            memory = number(cores * (maxcore or number(data["maxcore"])))
            target = data.get("target") or None
            if data.get("dependsOn"):
                parent_id=field(data["dependsOn"])
                parent=one(db,"SELECT * FROM jobs WHERE id=?",parent_id)
                status=parent["finalStatus"] or parent["status"]
                if status in ("failed","cancelled") or parent["cancel"]:
                    raise ValueError("선행 계산 실패 또는 취소 · 후속 예약 불가")
                inherit=int(data.get("inheritXYZ") is True)
                if inherit:
                    validate_pair(parent["input"],source)
                if status=="completed":
                    if inherit:
                        source=inherit_geometry(source,json.loads(parent["result"]))
                else:
                    blocked=1
        if target:
            one(db, "SELECT id FROM workers WHERE id=?", target)
        prepare_input(source, cores, memory)
        ident = key()
        db.execute("""INSERT INTO jobs(id,document,name,input,status,cores,memory,target,created,branchPath,sourceRevision,
                     dependsOn,blocked,inheritXYZ) VALUES (?,?,?,?,'queued',?,?,?,?,?,?,?,?,?)""",
                   (ident,document,doc["name"],source,cores,memory,target,time.time(),path,revision,parent_id,blocked,inherit))
        return {"id": ident}

    @staticmethod
    def resolve_followups(db, parent_id, status, result=None):
        """Only schedule immutable snapshots. Propagate unmet dependencies atomically."""
        pending=[(parent_id,status)]
        while pending:
            current,outcome=pending.pop()
            jobs=db.execute("""SELECT * FROM jobs WHERE dependsOn=? AND blocked=1
                               AND status='queued'""",(current,)).fetchall()
            for job in jobs:
                reason="선행 계산 실패·취소 · 후속 계산 미실행"
                if outcome=="completed":
                    try:
                        source=job["input"]
                        if job["inheritXYZ"]:
                            source=inherit_geometry(source,result or {})
                            prepare_input(source,job["cores"],job["memory"])
                    except (ValueError,TypeError) as exc:
                        reason="좌표 적용 실패 · "+str(exc)
                    else:
                        db.execute("UPDATE jobs SET blocked=0,input=? WHERE id=?",(source,job["id"]))
                        continue
                db.execute("UPDATE jobs SET status='cancelled',ended=?,error=? WHERE id=?",
                           (time.time(),reason,job["id"]))
                notify(db,job,"cancelled")
                pending.append((job["id"],"cancelled"))

    def poll(self, db, data):
        ident = field(data["workerId"])
        if not IDENT.fullmatch(ident) or not isinstance(data["active"], list):
            raise ValueError("워커 ID 확인 필요")
        now = time.time()
        cores, memory = number(data["cores"], 4096), number(data["memory"])
        free=data.get("freeMemory")
        if type(free) is not int or free<0:
            free=None
        else:
            free=min(free,memory)
        db.execute("""INSERT INTO workers(id,name,cores,memory,version,seen,freeMemory) VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name,cores=excluded.cores,memory=excluded.memory,
                   version=excluded.version,seen=excluded.seen,freeMemory=excluded.freeMemory""",
                   (ident,field(data["name"],255),cores,memory,field(data["version"]),now,free))
        active = set(data["active"])
        cancel = []
        # Only unconfirmed reservations can be reassigned automatically. A running
        # process may still be working even if its worker loses network access.
        db.execute("""UPDATE jobs SET status='queued',worker=NULL,lease=NULL,heartbeat=NULL
                      WHERE status='reserved' AND heartbeat<?""", (now - RESERVATION_SECONDS,))
        for job in db.execute("""SELECT id,name,status,cancel,heartbeat,cores,memory FROM jobs
                              WHERE worker=? AND status IN ('reserved','running','uploading')""", (ident,)).fetchall():
            if job["status"] == "uploading":
                if job["id"] in active:
                    db.execute("UPDATE jobs SET heartbeat=? WHERE id=?", (now, job["id"]))
                elif now - job["heartbeat"] > 35:
                    # The worker returned but its upload journal was lost. Keep the computed result.
                    db.execute("""UPDATE jobs SET status=finalStatus,ended=computed,
                                  error=trim(error || char(10) || '워커 전송 기록 없음 · 파일 누락 가능')
                                  WHERE id=?""", (job["id"],))
                continue
            cores -= job["cores"]
            memory -= job["memory"]
            if job["status"] == "reserved":
                continue
            if job["id"] in active:
                db.execute("UPDATE jobs SET heartbeat=? WHERE id=?", (now,job["id"]))
                if job["cancel"]:
                    cancel.append(job["id"])
            elif now - job["heartbeat"] > 35:
                status = "cancelled" if job["cancel"] else "failed"
                db.execute("UPDATE jobs SET status=?,error=?,ended=? WHERE id=?",
                           (status, "워커 재연결 후 실행 기록 없음", now,job["id"]))
                notify(db, job, status)
                self.resolve_followups(db,job["id"],status)
                cores += job["cores"]
                memory += job["memory"]
        # A drained node continues to report and cancel its existing runs.
        if one(db, "SELECT paused FROM workers WHERE id=?",ident)["paused"]:
            return {"job":None, "cancel":cancel}
        if free is not None:
            memory=min(memory,free)
        candidates = db.execute("""SELECT id,cores,memory FROM jobs WHERE status='queued' AND blocked=0
                              AND cores<=? AND memory<=? AND (target IS NULL OR target=?)
                              ORDER BY priority DESC, created""", (cores,memory,ident))
        pending = next((row for row in candidates if row["id"] not in active), None)
        job = None
        if pending:
            job = dict(pending, lease=key(), input=one(db, "SELECT input FROM jobs WHERE id=?", pending["id"])["input"])
            reserve = data.get("protocol") == 2
            if reserve:
                job["protocol"] = 2
            db.execute("""UPDATE jobs SET worker=?,lease=?,started=?,heartbeat=?,status=?
                          WHERE id=?""", (ident,job["lease"],None if reserve else now,now,
                                          "reserved" if reserve else "running",job["id"]))
        return {"job": job, "cancel": cancel}

    @staticmethod
    def lease(db, ident, lease, allowed=("running", "uploading")):
        row = db.execute("SELECT * FROM jobs WHERE id=? AND lease=?", (ident,lease)).fetchone()
        if not row or row["status"] not in allowed:
            raise Problem(409, "종료된 작업")
        return dict(row)

    def start_job(self, db, data):
        job = self.lease(db, data["id"], data["lease"], ("reserved", "running"))
        now = time.time()
        if job["status"] == "reserved" and now - job["heartbeat"] > RESERVATION_SECONDS:
            raise Problem(409, "배정 확인 시간 초과")
        # Idempotent if the initial acknowledgement was lost.
        db.execute("""UPDATE jobs SET status='running',started=coalesce(started,?),heartbeat=?
                      WHERE id=?""", (now, now, job["id"]))
        return {"ok": True, "cancel": bool(job["cancel"])}

    def record_result(self, db, data, uploading):
        states = ("running", "uploading") if uploading else ("running",)
        job = self.lease(db, data["id"], data["lease"], states)
        if job["status"] == "uploading":
            return {"ok": True}
        result, status = data["result"], data["status"]
        if status not in FINAL_STATES:
            raise ValueError("잘못된 작업 상태")
        if not isinstance(result, dict) or not all(isinstance(result.get(k), list) for k in ("energies","frequencies")):
            raise ValueError("결과 형식 확인 필요")
        now = time.time()
        energy=result.get("energy")
        if energy is not None and type(energy) not in (float,int):
            raise ValueError("에너지 값 오류")
        db.execute("""UPDATE jobs SET status=?,finalStatus=?,computed=?,energy=?,result=?,error=?,ended=?,
                      tail=?,heartbeat=? WHERE id=?""",
                   ("uploading" if uploading else status, status, now, energy, json.dumps(result, allow_nan=False),
                    data["error"][:1500], None if uploading else now, data["tail"][-24000:], now, job["id"]))
        notify(db, job, status, result)
        self.resolve_followups(db,job["id"],status,result)
        return {"ok": True}

    def finish_transfer(self, db, data):
        job = self.lease(db, data["id"], data["lease"], ("uploading", *FINAL_STATES))
        if not job["finalStatus"]:
            raise Problem(409, "전송 대기 작업 없음")
        if job["status"] == "uploading":
            error = "\n".join(filter(None, [job["error"], data.get("warning", "")]))
            db.execute("""UPDATE jobs SET status=finalStatus, ended=computed, error=?, heartbeat=?
                          WHERE id=?""", (error[:2000], time.time(), job["id"]))
        return {"ok": True}

    def post(self, db, path, data):
        if path in ("jobs","batch") and "requestId" in data:
            # The browser retries a failed connection with the original id.
            # Assignment and receipt commit in the same SQLite transaction.
            ident=field(data["requestId"])
            if not IDENT.fullmatch(ident):
                raise ValueError("요청 ID 오류")
            body=json.dumps([path,data],sort_keys=True)
            if len(body)>131072:
                raise ValueError("등록 정보 크기 초과")
            previous=db.execute("SELECT body,response FROM submissions WHERE id=?", (ident,)).fetchone()
            if previous:
                if body!=previous["body"]:
                    raise Problem(409,"이미 처리된 다른 요청")
                return json.loads(previous["response"])
            payload={k:v for k,v in data.items() if k!="requestId"}
            response=self.post(db,path,payload)
            db.execute("INSERT INTO submissions VALUES (?,?,?,?)",(ident,body,json.dumps(response),time.time()))
            return response
        if path == "tree":
            return self.edit(db, data)
        if path == "delete":
            item = one(db, "SELECT * FROM tree WHERE id=?", data["id"])
            if item["revision"] != data["revision"]:
                raise Problem(409, "항목 변경됨")
            if db.execute("SELECT id FROM tree WHERE parent=?", (item["id"],)).fetchone():
                raise ValueError("빈 브랜치만 삭제 가능")
            db.execute("DELETE FROM history WHERE document=?", (item["id"],))
            db.execute("DELETE FROM tree WHERE id=?", (item["id"],))
        elif path == "jobs":
            return self.submit(db, data)
        elif path == "batch":
            items = data["jobs"]
            if not isinstance(items,list) or not 1 <= len(items) <= 100:
                raise ValueError("일괄 등록 · 1~100건")
            ids=[]
            for item in items:
                try:
                    ids.append(self.submit(db,item)["id"])
                except ValueError as exc:
                    raise ValueError(f"{len(ids)+1}번째 입력 오류 · {exc}") from exc
            return {"ids":ids}
        elif path == "node":
            if type(data["paused"]) is not bool:
                raise ValueError("노드 상태 확인 필요")
            changed=db.execute("UPDATE workers SET paused=? WHERE id=?",(int(data["paused"]),data["id"]))
            if not changed.rowcount:
                raise Problem(404,"등록된 워커 없음")
        elif path=="inbox/send":
            ident=field(data["requestId"])
            if not IDENT.fullmatch(ident):
                raise ValueError("요청 ID 오류")
            message=field(data["message"],100_000)
            previous=db.execute("SELECT message FROM inbox WHERE id=?", (ident,)).fetchone()
            if previous:
                if previous["message"]!=message:
                    raise Problem(409,"이미 처리된 다른 요청")
                return {"ok":True}
            if db.execute("SELECT count(*) FROM inbox WHERE done IS NULL").fetchone()[0]>=100:
                raise Problem(409,"허브 명령함 미처리 한도 100건")
            db.execute("INSERT INTO inbox(id,created,message) VALUES (?,?,?)",(ident,time.time(),message))
        elif path=="inbox/complete":
            changed=db.execute("UPDATE inbox SET done=coalesce(done,?) WHERE id=?",(time.time(),data["id"]))
            if not changed.rowcount:
                raise Problem(404,"요청 없음")
            db.execute("""DELETE FROM inbox WHERE done IS NOT NULL AND id NOT IN
                          (SELECT id FROM inbox WHERE done IS NOT NULL ORDER BY done DESC LIMIT 30)""")
        elif path == "target":
            target=data.get("target") or None
            if target:
                one(db, "SELECT id FROM workers WHERE id=?",target)
            changed=db.execute("""UPDATE jobs SET target=? WHERE id=? AND status='queued' AND target IS ?""",
                               (target,data["id"],data.get("previous") or None))
            if not changed.rowcount:
                raise Problem(409,"이미 배정되었거나 다른 기기에서 변경된 작업")
        elif path == "priority":
            changed=db.execute("UPDATE jobs SET priority=? WHERE id=? AND status='queued'",
                               (int(data["priority"] is True),data["id"]))
            if not changed.rowcount:
                raise Problem(409,"대기 중인 작업만 우선순위 변경 가능")
        elif path == "worker/check":
            return {"ok":True}
        elif path == "cancel":
            job = one(db, "SELECT * FROM jobs WHERE id=?", data["id"])
            if job["status"] in ("queued", "reserved"):
                db.execute("UPDATE jobs SET status='cancelled',ended=? WHERE id=?", (time.time(),job["id"]))
                notify(db, job, "cancelled")
                self.resolve_followups(db,job["id"],"cancelled")
            elif job["status"] == "running":
                db.execute("UPDATE jobs SET cancel=1 WHERE id=?", (job["id"],))
            elif job["status"] == "uploading":
                raise Problem(409, "계산 종료 · 결과 파일 전송 중")
        elif path == "settings":
            config = settings_update(settings(db), data)
            db.execute("UPDATE config SET value=? WHERE key='settings'", (json.dumps(config),))
            return public_settings(config)
        elif path == "worker/poll":
            return self.poll(db, data)
        elif path == "worker/start":
            return self.start_job(db, data)
        elif path == "worker/progress":
            job = self.lease(db, data["id"], data["lease"], ("running",))
            db.execute("UPDATE jobs SET tail=?,heartbeat=? WHERE id=?", (data["tail"][-24000:],time.time(),job["id"]))
            return {"cancel": bool(job["cancel"])}
        elif path == "worker/computed":
            return self.record_result(db, data, uploading=True)
        elif path == "worker/finish":
            if data.get("protocol") == 2:
                return self.finish_transfer(db, data)
            return self.record_result(db, data, uploading=False)
        else:
            raise Problem(404, "경로 없음")
        return {"ok": True}

    def get(self, db, path):
        if path == "state":
            return self.state(db)
        if path=="inbox":
            rows=db.execute("SELECT * FROM inbox ORDER BY done IS NULL DESC, done DESC, created DESC")
            return {"items":[dict(row) for row in rows]}
        if match:=re.fullmatch(r"history/([0-9a-f]{32})(?:/(\d+))?",path):
            ident,revision=match.groups()
            if revision:
                return one(db,"SELECT * FROM history WHERE document=? AND revision=?",ident,int(revision))
            return {"entries":[dict(r) for r in db.execute(
                "SELECT revision,name,saved FROM history WHERE document=? ORDER BY revision DESC",(ident,))]}
        if path.startswith("tree/"):
            return one(db, "SELECT * FROM tree WHERE id=?", path[5:])
        if path.startswith("jobs/"):
            job = one(db, "SELECT * FROM jobs WHERE id=?", path[5:])
            job.pop("lease")
            job["result"] = json.loads(job["result"])
            job["files"] = [k for k in ARTIFACTS if (self.root / job["id"] / k).is_file()]
            job["input"] = prepare_input(job["input"],job["cores"],job["memory"])
            return job
        raise Problem(404, "경로 없음")
