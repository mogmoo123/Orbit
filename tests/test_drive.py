"""HTTP tests for a temporary Drive and queue. No installed ORCA or user data."""
from http.client import HTTPConnection
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from zipfile import ZipFile

from drive import Drive
from hub import Server
from store import Store


class DriveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "hub")
        self.drive = Drive(self.root / "calcs")
        self.server = Server(("127.0.0.1", 0), self.store, drive=self.drive)
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, path, data=None, *, role="owner", status=200, headers=None):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        hdr = dict(headers or {})
        if role:
            hdr["Authorization"] = "Bearer " + self.store.tokens[role]
        if data is None:
            method = "GET"
        elif isinstance(data, bytes):
            method = "PUT"
        else:
            method = "POST"
            hdr["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        try:
            conn.request(method, "/api/" + path, body=data, headers=hdr)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, (method, path, body[:250]))
            self.assertEqual(int(response.getheader("Content-Length")), len(body))
            if response.getheader("Content-Type").startswith("application/json"):
                return json.loads(body)
            self.assertIn("attachment", response.getheader("Content-Disposition"))
            return body
        finally:
            conn.close()

    def op(self, op, path="", status=200, **params):
        return self.request("drive", dict(op=op, path=path, **params), status=status)

    def file(self, path, content=None, scope="files", zip_folder=False, **params):
        route = "drive/zip?" if zip_folder else "drive/file?"
        return self.request(route + urlencode(dict(path=path, scope=scope)), content, **params)

    def names(self, path="", scope="files"):
        return {row["name"] for row in self.op("list", path, scope=scope)["items"]}

    def test_confined_paths_and_role_isolation(self):
        self.request("drive", {"op": "list", "path": ""}, role=None, status=401)
        self.file("private.txt", b"denied", role="worker", status=401)
        for path in ("../outside", "/absolute", "a/../b", ".trash", "a\\b", "C:/windows"):
            with self.subTest(path=path):
                self.file(path, b"rejected", status=400)
                self.file(path, status=400)
        self.op("mkdir", name=".hidden", status=400)
        self.op("trash", status=400)
        self.op("move", target="new", status=400)
        self.assertEqual(self.names(), set())
        self.assertFalse((self.drive.base / "outside").exists())

    def test_legacy_readonly_and_separate_namespace(self):
        (self.drive.base / "old.inp").write_bytes(b"! HF")
        self.assertEqual(self.names(scope="legacy"), {"old.inp"})
        self.assertEqual(self.file("old.inp", scope="legacy"), b"! HF")
        self.assertEqual(self.op("preview", "old.inp", scope="legacy")["text"], "! HF")
        self.file("old.inp", b"new content", scope="legacy", status=403)
        self.op("trash", "old.inp", scope="legacy", status=403)
        self.op("move", "old.inp", target="new.inp", scope="legacy", status=403)
        self.op("mkdir", name="new", scope="legacy", status=403)
        self.op("list", "Orbit", scope="legacy", status=403)
        self.assertEqual(self.file("old.inp", scope="legacy"), b"! HF")
        self.assertEqual(self.names(), set())

    def test_symlinks_excluded_from_access_listing_preview_and_zip(self):
        self.op("mkdir", name="set")
        folder = self.drive.files / "set"
        outside = self.root / "outside"
        outside.mkdir()
        hidden = outside / "calc.xyz"
        hidden.write_bytes(b"1\noutside\nHe 0 0 0\n")
        try:
            (folder / "calc.xyz").symlink_to(hidden)
            (folder / "nested").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlink creation unavailable: {exc}")
        self.file("set/calc.out", b"ORCA TERMINATED NORMALLY\n")
        self.assertEqual(self.names("set"), {"calc.out"})
        self.file("set/calc.xyz", status=400)
        self.file("set/nested/calc.xyz", status=400)
        self.file("set/nested/file", b"no", status=400)
        self.assertFalse((outside / "file").exists())
        self.assertFalse(self.op("preview", "set/calc.out").get("xyz"))
        with ZipFile(io.BytesIO(self.file("set", zip_folder=True))) as z:
            self.assertEqual(z.namelist(), ["set/calc.out"])

    def test_nested_binary_upload_no_overwrite_and_zip(self):
        self.op("mkdir", name="계산")
        self.op("mkdir", "계산", name="run 01")
        binary = bytes(range(256)) * 3000
        path = "계산/run 01/test.gbw"
        self.file(path, binary)
        self.file(path, b"duplicate", status=409)
        self.assertEqual(self.file(path), binary)
        self.assertTrue(self.op("preview", path)["binary"])
        self.file("계산/a.inp", b"input")
        (self.drive.files / "계산" / ".temporary").write_bytes(b"private")
        with ZipFile(io.BytesIO(self.file("계산", zip_folder=True))) as z:
            self.assertEqual(set(z.namelist()), {path, "계산/a.inp"})
            self.assertEqual(z.read(path), binary)
        self.file("", zip_folder=True, status=404)
        self.file("missing/file", b"data", status=404)
        self.file("huge.out", b"", headers={"Content-Length": str(512 * 1024**2 + 1)}, status=413)
        self.assertEqual(self.names(), {"계산"})

    def test_preview_reads_head_tail_and_result(self):
        self.file("job.out", b"first line\n" + b"x" * 100000 +
                  b"\nTHE OPTIMIZATION HAS CONVERGED\nFINAL SINGLE POINT ENERGY -2.87\n"
                  b"ORCA TERMINATED NORMALLY\n")
        self.file("job.xyz", b"1\nhelium\nHe 0 0 0\n")
        result = self.op("preview", "job.out")
        self.assertTrue(result["truncated"])
        self.assertTrue(result["text"].startswith("first line"))
        self.assertIn("TERMINATED NORMALLY", result["text"])
        self.assertLess(len(result["text"]), 90000)
        self.assertTrue(result["normal"] and result["converged"])
        self.assertEqual(result["energy"], -2.87)
        self.assertIn("He 0 0 0", result["xyz"])

    def test_rename_move_trash_and_restore_conflicts(self):
        self.op("mkdir", name="results")
        self.op("move", "results", target="results/sub", status=400)
        self.file("old.inp", b"first")
        self.op("move", "old.inp", target="results/new.inp")
        self.assertEqual(self.names(), {"results"})
        self.assertEqual(self.names("results"), {"new.inp"})
        self.op("trash", "results/new.inp")
        self.assertEqual(self.names("results"), set())
        item = self.op("list", scope="trash")["items"][0]
        self.assertEqual(item["name"], "results/new.inp")
        self.file("results/new.inp", b"replacement")
        self.op("restore", id=item["id"], status=409)
        self.assertEqual(self.file("results/new.inp"), b"replacement")
        self.op("move", "results", target="renamed")
        self.op("restore", id=item["id"])
        self.assertEqual(self.file("new.inp"), b"first")
        self.assertEqual(self.file("renamed/new.inp"), b"replacement")
        self.op("trash", "renamed")
        folder = self.op("list", scope="trash")["items"][0]
        self.assertTrue(folder["dir"])
        self.op("restore", id=folder["id"])
        self.assertEqual(self.names(scope="trash"), set())
        self.assertEqual(self.file("renamed/new.inp"), b"replacement")

    def job_spec(self):
        doc = self.request("tree", dict(kind="file", name="He", input="! HF SP\n*xyz 0 1\nHe 0 0 0\n*"))
        return dict(document=doc["id"], revision=doc["revision"], cores=2, maxcore=512)

    def poll(self):
        payload = dict(name="worker", workerId="2" * 32, memory=1024, cores=2, version="7.0", active=[])
        return self.request("worker/poll", payload, role="worker")["job"]

    def test_job_export_generated_input_artifacts_and_xyz_fallback(self):
        ident = self.request("jobs", self.job_spec())["id"]
        job = self.poll()
        self.request(f"worker/files/{ident}/output", b"output", role="worker", headers={"X-Lease": job["lease"]})
        xyz = "1\nhelium\nHe 0 0 0\n"
        result = dict(energy=-2.8, energies=[-2.8], frequencies=[], xyz=xyz)
        self.request("worker/finish", dict(id=ident, lease=job["lease"], status="completed", result=result,
                                          error="", tail="done"), role="worker")
        self.op("export", id=ident, name="helium")
        self.op("export", id=ident, name="helium", status=409)
        self.assertEqual(self.names("helium"), {"helium.inp", "helium.xyz", "helium.out"})
        self.assertEqual(self.file("helium/helium.out"), b"output")
        self.assertEqual(self.file("helium/helium.xyz").decode().splitlines(), xyz.splitlines())
        source = self.file("helium/helium.inp")
        self.assertIn(b"%maxcore 512", source)
        self.assertIn(b"%pal nprocs 2 end", source)

    def test_batch_rollback_and_priority(self):
        item = self.job_spec()
        for items in ([], [item] * 101, [item, {**item, "revision": -1}], [item, {**item, "cores": 0}]):
            self.request("batch", {"jobs": items}, status=400)
            self.assertEqual(self.request("state")["jobs"], [])
        first, second = self.request("batch", {"jobs": [item, item]})["ids"]
        self.request("priority", {"id": second, "priority": True})
        priority = {job["id"]: job["priority"] for job in self.request("state")["jobs"]}
        self.assertEqual(priority, {first: 0, second: 1})
        self.assertEqual(self.poll()["id"], second)
        self.request("priority", {"id": second, "priority": False}, status=409)


if __name__ == "__main__":
    unittest.main()
