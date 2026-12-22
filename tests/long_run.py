"""Opt-in, real-time WSL soak. python3 -B tests/long_run.py --duration 3600 --log .check/long_run.log

Private SQLite store, ephemeral loopback port and two real worker processes.
The ORCA stand-in sleeps, emits a heartbeat and writes small, verifiable files.
No external network, production credentials, user jobs or installed ORCA needed.
"""
import argparse
from collections import Counter
from contextlib import nullcontext
from datetime import datetime
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import Server
from store import Store
from worker import ARTIFACTS, process_identity


FIXTURE = r'''
import os
from pathlib import Path
import re
import sys
import time

root = Path(__file__).parent
assert sys.argv[1:] == ["job.inp"]
source = Path("job.inp").read_text()
duration = int(re.search(r"# sleep (\d+)", source)[1])
assert "He 0 0 0" in source and 1 <= duration <= 86400
job = Path.cwd().name.split("-")[0]
with (root / "launches").open("a") as stream:
    print(job, os.getpid(), file=stream)
start = time.monotonic()
while time.monotonic() - start < duration:
    if not (root / "alive").exists() or not Path("/proc", str(supervisor)).is_dir():
        sys.exit(1)
    print("fixture tick", int(time.monotonic() - start), "pid", os.getpid(), flush=True)
    time.sleep(1)
Path("job.xyz").write_text("1\nfixture " + job + "\nHe 0 0 0\n")
Path("job.gbw").write_bytes(b"fixture " + job.encode())
print("FINAL SINGLE POINT ENERGY -2.8")
print("ORCA TERMINATED NORMALLY", flush=True)
'''


def check(value, reason):
    if not value:
        raise AssertionError(reason)


class Trial:
    def __init__(self, root, duration, stream):
        self.root, self.duration, self.stream = root, duration, stream
        self.start = time.monotonic()
        self.port, self.server = 0, None
        self.workers = {}
        self.expected = {}
        self.fixture = root / "driver"
        self.fixture.write_text(f"#!{sys.executable}\nsupervisor = {os.getpid()}\n" + FIXTURE)
        self.fixture.chmod(0o700)
        (root / "alive").touch()

    def log(self, event, **values):
        line = dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
                    elapsed=round(time.monotonic() - self.start, 2), event=event, **values)
        print(json.dumps(line), file=self.stream, flush=True)

    def start_hub(self):
        self.store = Store(self.root / "hub")
        self.server = Server(("127.0.0.1", self.port), self.store, local=False)
        self.port = self.server.server_port
        self.thread = Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)
        self.thread.start()

    def stop_hub(self):
        if self.server:
            self.server.shutdown()
            self.thread.join()
            self.server.server_close()
            self.server = None

    def start_worker(self, name):
        env = os.environ.copy()
        env.pop("ORCA_WORKER_TOKEN", None)
        with (self.root / (name + ".log")).open("ab") as log:
            self.workers[name] = subprocess.Popen([
                sys.executable, "-B", str(ROOT / "worker.py"),
                "--hub", f"http://127.0.0.1:{self.port}",
                "--token-file", str(self.store.root / "worker.token"),
                "--workdir", str(self.root / name), "--name", name,
                "--orca", str(self.fixture), "--cores", "1", "--memory", "1024",
            ], env=env, cwd=self.root, stdout=log, stderr=subprocess.STDOUT)

    def stop_worker(self, name):
        proc = self.workers.pop(name)
        proc.terminate()
        try:
            return proc.wait(timeout=6)
        except subprocess.TimeoutExpired:
            proc.kill()
            return proc.wait()

    def cleanup(self):
        # The detached fixtures also honor this file between heartbeats.
        (self.root / "alive").unlink(missing_ok=True)
        try:
            for name in list(self.workers):
                self.stop_worker(name)
        finally:
            self.stop_hub()
            end = time.monotonic() + 3
            while time.monotonic() < end and any(process_identity(pid) for _, pid in self.launches()):
                time.sleep(0.1)

    def launches(self):
        ledger = self.root / "launches"
        return [(line.split()[0], int(line.split()[1])) for line in ledger.read_text().splitlines()] if ledger.exists() else []

    def api(self, path, data=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        headers = {"Authorization": "Bearer " + self.store.tokens["owner"], "Content-Type": "application/json"}
        try:
            body = None if data is None else json.dumps(data).encode()
            conn.request("GET" if body is None else "POST", "/api/" + path, body, headers)
            response = conn.getresponse()
            raw = response.read()
            check(response.status == 200, f"{path} HTTP {response.status}")
            return raw if path.startswith("files/") else json.loads(raw)
        finally:
            conn.close()

    def submit(self, name, duration, node):
        source = f"! HF SP\n# sleep {duration}\n* xyz 0 1\nHe 0 0 0\n*\n"
        doc = self.api("tree", dict(name=name, kind="file", input=source))
        job = self.api("jobs", dict(document=doc["id"], revision=doc["revision"],
                                    cores=1, maxcore=1024))["id"]
        self.expected[job] = node
        return job

    def wait(self, reason, predicate, timeout=15):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            for name, proc in self.workers.items():
                check(proc.poll() is None, f"{name} stopped unexpectedly")
            if predicate():
                return
            time.sleep(0.3)
        raise TimeoutError(reason)

    def detail(self):
        return self.api("jobs/" + self.long)

    def assert_driver(self):
        check(self.identity == process_identity(self.identity[0]), "driver identity changed")
        check([pid for job, pid in self.launches() if job == self.long] == [self.identity[0]],
              "long job was launched twice")

    def health(self):
        row = self.detail()
        self.assert_driver()
        check(row["status"] == "running" and row["started"] == self.started, "long job interrupted")
        check(row["worker"] == self.node and time.time() - row["heartbeat"] < 12, "stale heartbeat")
        check(f"pid {self.identity[0]}" in row["tail"], "live output missing")
        nodes = self.api("state")["workers"]
        check(all(n["online"] and n["usedCores"] <= n["cores"] and n["usedMemory"] <= n["memory"]
                  for n in nodes), "node offline or oversubscribed")
        check(any(n["id"] == self.node and (n["usedCores"], n["usedMemory"]) == (1, 1024)
                  for n in nodes), "running allocation missing")
        return row["tail"]

    def interrupt(self):
        before = self.health()
        self.stop_hub()
        self.log("hub_stopped")
        deadline = time.monotonic() + 40
        check(self.stop_worker("node1") == 0, "worker did not detach cleanly")
        self.assert_driver()
        self.start_worker("node1")
        while time.monotonic() < deadline:
            time.sleep(min(3, max(0, deadline - time.monotonic())))
            self.assert_driver()
        with self.store.transaction(False) as db:
            offline = self.store.state(db)
        check(next(j for j in offline["jobs"] if j["id"] == self.long)["status"] == "offline",
              "lost worker was not flagged")
        self.start_hub()
        self.wait("heartbeat recovery", lambda: self.detail()["tail"] != before
                  and all(w["online"] for w in self.api("state")["workers"]))
        self.health()
        self.log("hub_restored", offline_detected=True, same_driver=True)

    def verify(self, job):
        node = self.expected[job]
        folder, = (self.root / node).glob(job + "-*")
        row = self.api("jobs/" + job)
        worker = (self.root / node / "worker.id").read_text().strip()
        check(row["worker"] == worker, "unexpected node")
        check(row["status"] == row["finalStatus"] == "completed" and not row["error"], "failed job")
        check(row["result"]["energy"] == -2.8 and row["computed"] == row["ended"], "summary")
        check(set(row["files"]) == {"output", "gbw", "xyz"}, "artifact missing")
        check(row["input"] == (folder / "job.inp").read_text(), "input changed in transit")
        check(row["result"]["xyz"] == (folder / "job.xyz").read_text(), "XYZ mismatch")
        for key in row["files"]:
            check(self.api(f"files/{job}/{key}") == (folder / ARTIFACTS[key]).read_bytes(), key)

    def reported(self, job):
        return any((self.root / self.expected[job]).glob(job + "-*/reported.json"))

    def probe(self):
        job = self.submit("probe-" + str(len(self.expected)), 2, "node2")
        self.wait("short job completion", lambda: self.reported(job))
        self.verify(job)
        self.health()
        self.log("spillover", short_jobs=len(self.expected) - 1, node="node2")

    def run(self):
        self.start_hub()
        self.log("start", duration=self.duration)
        self.long = self.submit("long", self.duration, "node1")
        self.start_worker("node1")
        self.wait("first live output", lambda: "fixture tick" in self.detail()["tail"])
        folder, = (self.root / "node1").glob(self.long + "-*")
        self.identity = json.loads((folder / "pending.json").read_text())["identity"]
        self.started, self.node = self.detail()["started"], self.detail()["worker"]
        self.start_worker("node2")
        self.probe()
        outages = [self.duration * f for f in ([0.16, 0.48, 0.78] if self.duration >= 600 else [0.16])]
        next_probe, next_log = 300, 30
        while (age := time.time() - self.started) < self.duration - 4:
            if outages and age >= outages[0]:
                outages.pop(0)
                self.interrupt()
                self.probe()
                next_probe = time.time() - self.started + 300
            elif age >= next_probe and age < self.duration - 25:
                self.probe()
                next_probe = age + 300
            else:
                self.health()
                if age >= next_log:
                    self.log("heartbeat", same_driver=True)
                    next_log = age + 30
                time.sleep(3)
        self.wait("long job report", lambda: self.reported(self.long), timeout=25)
        check(not outages, "outage test missed")
        for job in self.expected:
            self.verify(job)
        check(Counter(job for job, pid in self.launches()) == Counter(self.expected.keys()), "launch count")
        check(not list(self.root.glob("node*/*/pending.json")), "unreported results")
        nodes = self.api("state")["workers"]
        check(len(nodes) == 2 and all(n["usedCores"] == n["usedMemory"] == 0 for n in nodes),
              "resources not returned")
        self.log("passed", jobs=len(self.expected), artifacts=len(self.expected) * 3, duplicates=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--duration", type=int, default=90)
    parser.add_argument("--log", type=Path)
    options = parser.parse_args()
    if not sys.platform.startswith("linux") or not 90 <= options.duration <= 86400:
        parser.error("Linux/WSL and --duration between 90 and 86400 seconds required")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    if options.log:
        options.log.parent.mkdir(parents=True, exist_ok=True)
    output = options.log.open("a", encoding="utf-8") if options.log else nullcontext(sys.stdout)
    with output as stream, TemporaryDirectory(prefix="orbit-long-") as temp:
        trial = Trial(Path(temp), options.duration, stream)
        try:
            trial.run()
        except BaseException as exc:
            trial.log("failed", error=type(exc).__name__, reason=str(exc)[:200])
            raise
        finally:
            trial.cleanup()
