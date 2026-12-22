"""Opt-in Linux/WSL fault tests. Run python3 -B tests/reconnect_cluster.py -v.

Uses the real worker process, a private ephemeral loopback hub and a short-lived
fixture executable. No installed ORCA, production endpoints or user data.
"""

from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import Handler, Server
from store import Problem, Store
from worker import process_identity


# A separate child in the driver's process group distinguishes group cancellation
# from terminating only the driver. Both programs have a bounded lifetime.
FIXTURE = r'''
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

if sys.argv[1] == "child":
    def stop_child(*_):
        Path("child.term").touch()
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop_child)
    Path("child.pid").write_text(str(os.getpid()))
    time.sleep(11)
    raise SystemExit(0)

assert sys.argv[1:] == ["job.inp"]
assert "He 0 0 0" in Path("job.inp").read_text()
with (Path(__file__).parent / "launches").open("a") as f:
    print(Path.cwd().name, os.getpid(), file=f)
child = subprocess.Popen([sys.executable, __file__, "child"])
def stop_driver(*_):
    Path("driver.term").touch()
    child.wait(timeout=1)
    print("fixture cancelled", flush=True)
    raise SystemExit(143)

signal.signal(signal.SIGTERM, stop_driver)
Path("job.xyz").write_text("1\npartial\nHe 0 0 0\n")
print("FINAL SINGLE POINT ENERGY -2.1", flush=True)
for step in range(32):
    print("fixture step", step, "pid", os.getpid(), flush=True)
    time.sleep(0.25)
child.terminate()
child.wait(timeout=1)
Path("job.xyz").write_text("1\nfinal\nHe 0 0 0\n")
Path("job.gbw").write_bytes(b"fixture orbitals")
print("FINAL SINGLE POINT ENERGY -2.8")
print("ORCA TERMINATED NORMALLY", flush=True)
'''


@unittest.skipUnless(sys.platform.startswith("linux"), "Requires Linux process groups and /proc")
class ReconnectCluster(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="orbit-reconnect-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runs = self.root / "runs"
        self.log = self.root / "worker.log"
        self.fixture = self.root / "driver"
        self.fixture.write_text(f"#!{sys.executable}\n" + FIXTURE)
        self.fixture.chmod(0o700)
        self.port, self.server, self.worker = 0, None, None
        self.block_gbw = threading.Event()
        self.blocked = threading.Event()
        self.calls = []
        self.uploads = []
        self.addCleanup(self.cleanup)
        self.start_hub()

    def start_hub(self):
        case = self

        class ObservedStore(Store):
            def post(self, db, path, data):
                # Record key names only. Never retain credentials or output contents.
                if path.startswith("worker/"):
                    case.calls.append((path, data.get("id"), set(data)))
                return super().post(db, path, data)

        class FaultHandler(Handler):
            def upload(self, store, ident, name):
                if name == "gbw" and case.block_gbw.is_set():
                    self.rfile.read(self.size(1024))
                    case.blocked.set()
                    raise Problem(503, "Test transfer interruption")
                super().upload(store, ident, name)
                case.uploads.append((ident, name))

        self.store = ObservedStore(self.root / "hub")
        self.server = Server(("127.0.0.1", self.port), self.store, local=False)
        self.port = self.server.server_port
        self.server.RequestHandlerClass = FaultHandler
        self.thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        self.thread.start()

    def stop_hub(self):
        if self.server:
            self.server.shutdown()
            self.thread.join(timeout=2)
            self.server.server_close()
            self.server = None

    def start_worker(self):
        env = os.environ.copy()
        env.pop("ORCA_WORKER_TOKEN", None)
        with self.log.open("ab") as log:
            self.worker = subprocess.Popen([
                sys.executable, "-B", str(ROOT / "worker.py"),
                "--hub", f"http://127.0.0.1:{self.port}",
                "--token-file", str(self.store.root / "worker.token"),
                "--workdir", str(self.runs), "--orca", str(self.fixture),
                "--name", "reconnect", "--cores", "1", "--memory", "1024",
            ], cwd=self.root, env=env, stdout=log, stderr=subprocess.STDOUT)

    def stop_worker(self):
        if self.worker is None:
            return
        proc, self.worker = self.worker, None
        proc.terminate()
        try:
            return proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            raise

    def cleanup(self):
        try:
            self.stop_worker()
        finally:
            self.stop_hub()
            # On assertion failure the detached fixture may still be finishing.
            # Its child has an independent 11 s lifetime cap.
            until = time.monotonic() + 12
            while time.monotonic() < until:
                processes = [int(p.read_text()) for p in self.runs.glob("*/child.pid") if p.stat().st_size]
                if (self.root / "launches").exists():
                    processes += [int(row.split()[1]) for row in (self.root / "launches").read_text().splitlines()]
                if not any(process_identity(pid) for pid in processes):
                    break
                time.sleep(0.1)

    def api(self, path, data=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = {"Authorization": "Bearer " + self.store.tokens["owner"], "Content-Type": "application/json"}
        try:
            body = None if data is None else json.dumps(data).encode()
            conn.request("GET" if body is None else "POST", "/api/" + path, body, headers)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, 200, path)
            return raw if path.startswith("files/") else json.loads(raw)
        finally:
            conn.close()

    def wait_for(self, description, ready, timeout=12):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.worker is not None and self.worker.poll() is not None:
                break
            if ready():
                return
            time.sleep(0.08)
        self.fail(f"Timed out: {description}\n{self.log.read_text()[-1000:]}")

    def begin_job(self):
        doc = self.api("tree", dict(kind="file", name="fixture", input="! HF SP\n* xyz 0 1\nHe 0 0 0\n*\n"))
        self.job = self.api("jobs", dict(document=doc["id"], revision=doc["revision"], cores=1, maxcore=1024))["id"]
        self.start_worker()
        self.wait_for("fixture process group", lambda: any(self.runs.glob(self.job + "-*/child.pid")))
        self.folder, = self.runs.glob(self.job + "-*")
        self.pending = self.folder / "pending.json"
        self.reported = self.folder / "reported.json"
        self.driver = json.loads(self.pending.read_text())["identity"]
        self.child = process_identity(int((self.folder / "child.pid").read_text()))
        self.assertEqual(os.getpgid(self.child[0]), self.driver[0])
        self.assertEqual(self.detail()["status"], "running")

    def detail(self):
        return self.api(f"jobs/{self.job}")

    def verify_done(self, status, energy):
        self.wait_for("durable finish", self.reported.exists)
        self.assertFalse(self.pending.exists())
        record = json.loads(self.reported.read_text())
        self.assertEqual(record["id"], self.job)
        self.assertTrue({"source", "input", "tail", "result"}.isdisjoint(record))
        self.assertEqual((self.root / "launches").read_text().splitlines(),
                         [f"{self.folder.name} {self.driver[0]}"])
        self.assertIsNone(process_identity(self.driver[0]))
        self.assertIsNone(process_identity(self.child[0]))
        job = self.detail()
        self.assertEqual((job["status"], job["finalStatus"]), (status, status))
        self.assertEqual(job["result"]["energy"], energy)
        self.assertEqual(job["computed"], job["ended"])
        self.assertEqual(self.api(f"files/{self.job}/output"), (self.folder / "job.out").read_bytes())
        self.assertEqual(self.api(f"files/{self.job}/xyz").decode(), job["result"]["xyz"])
        for stage in ("start", "computed", "finish"):
            events = [keys for path, job_id, keys in self.calls if path == "worker/" + stage and job_id == self.job]
            self.assertEqual(len(events), 1, stage)
            if stage == "finish":
                self.assertEqual(events[0], {"id", "lease", "protocol", "warning"})
        return job

    def test_reattach_and_resume_partial_transfer(self):
        self.block_gbw.set()
        self.begin_job()
        before = self.detail()
        self.stop_hub()
        self.assertEqual(self.stop_worker(), 0)
        self.assertEqual(process_identity(self.driver[0]), self.driver)
        self.assertEqual(process_identity(self.child[0]), self.child)
        offset = self.log.stat().st_size
        self.start_worker()
        self.wait_for("reattached process during hub outage",
                      lambda: self.job + " progress:" in self.log.read_text()[offset:], timeout=4)
        self.start_hub()  # same database, same bind port, new Store and Server
        self.wait_for("live output after reconnect", lambda: "fixture step" in self.detail()["tail"])
        live = self.detail()
        self.assertEqual((live["worker"], live["started"]), (before["worker"], before["started"]))
        self.assertEqual(live["status"], "running")
        self.assertIn(f"pid {self.driver[0]}", live["tail"])
        self.wait_for("blocked GBW", self.blocked.is_set)
        partial = self.detail()
        self.assertEqual(partial["status"], "uploading")
        self.assertEqual(partial["result"]["energy"], -2.8)
        self.assertCountEqual(partial["files"], ["output", "xyz"])
        self.assertEqual(self.api("state")["workers"][0]["usedCores"], 0)
        self.assertEqual(self.stop_worker(), 0)
        self.assertCountEqual(json.loads(self.pending.read_text())["uploaded"], ["output", "xyz"])
        self.stop_hub()
        self.block_gbw.clear()
        self.start_hub()
        self.start_worker()
        done = self.verify_done("completed", -2.8)
        self.assertEqual(done["computed"], partial["computed"])
        self.assertEqual(self.api(f"files/{self.job}/gbw"), b"fixture orbitals")
        self.assertCountEqual(self.uploads, [(self.job, k) for k in ("output", "xyz", "gbw")])

    def test_cancel_process_group_keeps_partial_results(self):
        self.begin_job()
        self.wait_for("visible progress", lambda: "fixture step" in self.detail()["tail"])
        self.api("cancel", {"id": self.job})
        done = self.verify_done("cancelled", -2.1)
        self.assertTrue((self.folder / "driver.term").exists())
        self.assertTrue((self.folder / "child.term").exists())
        self.assertNotIn("ORCA TERMINATED NORMALLY", done["tail"])
        self.assertIn("partial", done["result"]["xyz"])
        self.assertCountEqual(done["files"], ["output", "xyz"])


if __name__ == "__main__":
    unittest.main()
