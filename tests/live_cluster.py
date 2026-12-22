"""Opt-in Linux/WSL integration test. Run python3 tests/live_cluster.py with ORCA on PATH.

Runs three serial calculations on two worker processes on one machine. An isolated,
token-authenticated hub, workers, input files and results live in a temporary folder.
"""

from http.client import HTTPConnection
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hub import Handler, Server
from store import METHANE, WATER, Store
from worker import ARTIFACTS


class LiveCluster(unittest.TestCase):
    def setUp(self):
        self.orca = shutil.which("orca")
        self.assertTrue(self.orca, "Set PATH to the ORCA installation in Linux / WSL")
        tmp = TemporaryDirectory(prefix="orbit-live-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "test-hub")
        self.server = Server(("127.0.0.1", 0), self.store, local=False)
        self.dropped = set()
        lock = threading.Lock()
        dropped = self.dropped

        class IntermittentConnection(Handler):
            def respond(self, value, status=200):
                # Simulate a disconnect *after* SQLite commits each result stage.
                if status == 200 and self.path in ("/api/worker/computed", "/api/worker/finish"):
                    with lock:
                        if self.path not in dropped:
                            dropped.add(self.path)
                            self.close_connection = True
                            return
                super().respond(value, status)

        self.server.RequestHandlerClass = IntermittentConnection
        thread = threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)
        self.workers = {}
        self.addCleanup(self.stop_workers)

    def request(self, path, data=None):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        headers = {"Authorization": "Bearer " + self.store.tokens["owner"]}
        try:
            if data is None:
                conn.request("GET", "/api/" + path, headers=headers)
            else:
                headers["Content-Type"] = "application/json"
                conn.request("POST", "/api/" + path, json.dumps(data).encode(), headers)
            resp = conn.getresponse()
            raw = resp.read()
            self.assertEqual(resp.status, 200, (path, raw[:500]))
            return raw if path.startswith("files/") else json.loads(raw)
        finally:
            conn.close()

    def launch(self, name, cores):
        env = os.environ.copy()
        env.pop("ORCA_WORKER_TOKEN", None)
        with (self.root / f"{name}.log").open("wb") as log:
            self.workers[name] = subprocess.Popen([
                sys.executable, "-B", str(ROOT / "worker.py"),
                "--hub", f"http://127.0.0.1:{self.server.server_port}",
                "--token-file", str(self.store.root / "worker.token"),
                "--name", name, "--workdir", str(self.root / name),
                "--orca", self.orca, "--cores", str(cores), "--memory", str(1024 * cores),
            ], env=env, cwd=self.root, stdout=log, stderr=subprocess.STDOUT)

    def stop_workers(self):
        # The worker intentionally detaches ORCA on exit. Cancel unfinished test jobs first.
        try:
            for job in self.request("state")["jobs"]:
                if job["status"] in ("running", "queued", "reserved"):
                    self.request("cancel", {"id": job["id"]})
            until = time.monotonic() + 15
            while time.monotonic() < until and any(
                job["status"] in ("running", "cancelling") for job in self.request("state")["jobs"]
            ):
                time.sleep(0.2)
        finally:
            for proc in self.workers.values():
                proc.terminate()
            for proc in self.workers.values():
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

    def submit(self, name, source):
        doc = self.request("tree", dict(name=name, kind="file", input=source))
        return self.request("jobs", dict(document=doc["id"], revision=doc["revision"],
                                         cores=1, maxcore=1024))["id"]

    def wait_for(self, condition, timeout=30):
        until = time.monotonic() + timeout
        while True:
            for name, proc in self.workers.items():
                if proc.poll() is not None:
                    self.fail((self.root / f"{name}.log").read_text()[-1000:])
            state = self.request("state")
            jobs = {j["id"]: j for j in state["jobs"]}
            nodes = {n["name"]: n for n in state["workers"]}
            for j in jobs.values():
                if j["status"] in ("failed", "cancelled", "offline"):
                    detail = self.request(f"jobs/{j['id']}")
                    self.fail(f"{j['name']} {j['status']} {detail['error']}\n{detail['tail'][-1200:]}")
            if condition(jobs, nodes):
                return jobs, nodes
            if time.monotonic() > until:
                self.fail(f"Timeout waiting for cluster state: {jobs} {nodes}")
            time.sleep(0.1)

    def verify_result(self, job_id, name, water):
        detail = self.request(f"jobs/{job_id}")
        result = detail["result"]
        folder, = (self.root / name).glob(job_id + "-*")
        self.assertEqual(detail["input"], (folder / "job.inp").read_text())
        self.assertEqual(detail["computed"], detail["ended"])
        self.assertEqual(detail["finalStatus"], "completed")
        self.assertIn("output", detail["files"])
        files = {}
        for artifact in detail["files"]:
            raw = self.request(f"files/{job_id}/{artifact}")
            self.assertTrue(raw)
            self.assertEqual(raw, (folder / ARTIFACTS[artifact]).read_bytes())
            files[artifact] = raw
        output = files["output"].decode("utf-8", "replace")
        self.assertIn("ORCA TERMINATED NORMALLY", output)
        energies = re.findall(r"FINAL SINGLE POINT ENERGY\s+(-?\d+\.\d+)", output)
        self.assertTrue(energies)
        self.assertAlmostEqual(result["energy"], float(energies[-1]), places=9)
        self.assertEqual(result["energy"], result["energies"][-1])
        xyz = result["xyz"].splitlines()
        self.assertEqual(int(xyz[0]), 3 if water else 5)
        self.assertEqual(len(xyz), int(xyz[0]) + 2)
        if water:
            self.assertTrue(result["converged"])
            self.assertEqual(len(result["frequencies"]), 9)
            self.assertEqual(files["xyz"].decode().strip(), result["xyz"].strip())
        print(f"{detail['name']} → {name} | {result['energy']:.10f} Eh | "
              f"{len(result['frequencies'])} modes | {', '.join(files)}", flush=True)

    def test_optimized_geometry_followup(self):
        parent=self.submit("optimization",WATER.replace("Opt Freq","Opt"))
        template=WATER.replace("Opt Freq","SP").replace("0.504284","0.450000")
        doc=self.request("tree",dict(name="sp",kind="file",input=template))
        child=self.request("jobs",dict(document=doc["id"],revision=1,dependsOn=parent,
                                      inheritXYZ=True,cores=1,maxcore=1024))["id"]
        self.assertTrue(self.request("jobs/"+child)["blocked"])
        self.launch("calc",1)
        self.wait_for(lambda j,n: all(j[k]["ended"] for k in (parent,child)),180)
        upstream=self.request("jobs/"+parent)
        downstream=self.request("jobs/"+child)
        self.assertEqual(downstream["status"],"completed")
        self.assertEqual(self.request("tree/"+doc["id"])["input"],template)
        coords=upstream["result"]["xyz"].strip().splitlines()[2:]
        for row in coords:
            self.assertIn(" ".join(row.split())," ".join(downstream["input"].split()))
        self.assertAlmostEqual(upstream["result"]["energy"],downstream["result"]["energy"],places=5)

    def test_automatic_spillover(self):
        a = self.submit("A", WATER)
        b = self.submit("B", WATER.replace("0.504284", "0.514284"))
        self.launch("node1", 2)
        jobs, nodes = self.wait_for(lambda j, n: all(j[k]["status"] == "running" for k in (a, b)))
        first = nodes["node1"]
        self.assertEqual(first["usedCores"], first["cores"])
        self.assertEqual(first["usedMemory"], first["memory"])
        self.assertEqual({jobs[a]["worker"], jobs[b]["worker"]}, {first["id"]})
        c = self.submit("C", METHANE)
        self.assertEqual(self.request(f"jobs/{c}")["status"], "queued")
        print("A+B → node1 (2/2 CPU, 2048/2048 MB) | C queued", flush=True)
        self.launch("node2", 1)
        jobs, nodes = self.wait_for(lambda j, n: j[c]["worker"] is not None)
        self.assertEqual(jobs[c]["worker"], nodes["node2"]["id"])
        self.assertNotEqual(first["id"], nodes["node2"]["id"])
        self.assertIsNone(jobs[c]["target"])
        self.assertTrue(all(jobs[k]["status"] == "running" for k in (a, b)))
        jobs, nodes = self.wait_for(lambda j, n: any(v["status"] == "uploading" for v in j.values()), 180)
        for job in jobs.values():
            if job["status"] == "uploading":
                self.assertIsNotNone(job["energy"])
                self.assertEqual(job["finalStatus"], "completed")
        for node in nodes.values():
            expected = sum(job["cores"] for job in jobs.values()
                           if job["worker"] == node["id"] and job["status"] in ("running", "reserved"))
            self.assertEqual(node["usedCores"], expected)
        _, nodes = self.wait_for(lambda j, n: all(j[k]["status"] == "completed" for k in (a,b,c))
                                 and len(list(self.root.glob("node*/*/reported.json"))) == 3, 180)
        self.assertEqual(self.dropped, {"/api/worker/computed", "/api/worker/finish"})
        for node in nodes.values():
            self.assertEqual((node["usedCores"], node["usedMemory"]), (0, 0))
        for key, name in ((a, "node1"), (b, "node1"), (c, "node2")):
            self.verify_result(key, name, key != c)


if __name__ == "__main__":
    unittest.main()
