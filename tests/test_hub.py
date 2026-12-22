"""Loopback HTTP integration tests with fresh SQLite data and no external delivery."""
import io
import gzip
import json
import socket
import tempfile
import threading
import unittest
from zipfile import ZipFile
from http.client import HTTPConnection
from unittest.mock import patch

from hub import Server, Store, notifications


CONFIG = dict(
    gmail="owner@example.org", password="fake app pass word", mailEnabled=True,
    webhook="https://chat.googleapis.com/v1/spaces/test-1/messages?key=demo&token=hidden",
    chatEnabled=True, dot="demo@dotmail.com",
)


class HubTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        for key, target in (("smtp", "integrations.smtplib.SMTP_SSL"),
                            ("chat", "integrations.urllib.request.urlopen")):
            transport = patch(target)
            setattr(self, key, transport.start())
            self.addCleanup(transport.stop)
        self.mail = self.smtp.return_value.__enter__.return_value
        self.local = self.start_server(local=True)
        self.remote = self.start_server(local=False)

    def start_server(self, local):
        server = Server(("127.0.0.1", 0), self.store, local=local)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def request(self, path, data=None, *, status=200, role="local", headers=None,
                remote=False, truncate=False):
        server = self.remote if remote else self.local
        conn = HTTPConnection(*server.server_address, timeout=5)
        hdr = {}
        if role == "local":
            hdr["X-Orbit"] = "1"
        elif role:
            hdr["Authorization"] = "Bearer " + self.store.tokens[role]
        if data is None:
            method = "GET"
        elif isinstance(data, bytes):
            method = "PUT"
            hdr["Content-Length"] = str(len(data))
            data = io.BytesIO(data)
        else:
            method = "POST"
            hdr["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        try:
            conn.request(method, "/api/" + path, body=data, headers={**hdr, **(headers or {})})
            if truncate:
                conn.sock.shutdown(socket.SHUT_WR)
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, status, (path, body[:300]))
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertEqual(int(response.getheader("Content-Length")), len(body))
            if response.getheader("Content-Encoding")=="gzip":
                self.assertIn("gzip",(headers or {}).get("Accept-Encoding",""))
                body=gzip.decompress(body)
            if response.getheader("Content-Type").startswith("application/json"):
                return json.loads(body)
            return body, response.headers
        finally:
            conn.close()

    def test_local_session_and_remote_tokens(self):
        self.assertTrue(self.request("health", role=None, remote=True)["ok"])
        self.assertTrue(self.request("state")["local"])
        self.assertEqual(self.request("keys"), self.store.tokens)
        self.request("state", role=None, status=401)
        for header in ({"Host": "other.test"}, {"Origin": "https://other.test"},
                       {"Sec-Fetch-Site": "cross-site"}, {"X-Forwarded-For": "127.0.0.1"}):
            with self.subTest(header=header):
                self.request("state", headers=header, status=401)
        self.request("state", remote=True, status=401)
        self.assertFalse(self.request("state", remote=True, role="owner")["local"])
        self.request("keys", remote=True, role="owner", status=403)
        self.request("worker/poll", {}, role="owner", status=401)
        self.request("worker/poll", {}, status=401)
        self.request("state", role="worker", status=401)
        self.request("settings", CONFIG, role="worker", status=401)

    def test_serve_headers_never_replace_device_pairing(self):
        headers = {"Host": "hub.demo.ts.net", "Tailscale-User-Login": "me@example.org",
                   "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"}
        self.request("state", remote=True, headers=headers, status=401)
        self.request("keys", remote=True, headers=headers, status=401)
        self.request("state", headers=headers, status=401)
        self.request("pair/qr", remote=True, role="owner", status=403)
        self.request("android.apk", remote=True, role=None, status=401)
        self.request("android.apk", remote=True, role="worker", status=401)

    def test_phone_materials(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp, patch("hub.HERE", Path(tmp)):
            self.assertIsNone(self.request("pair/qr")["qr"])
            qr = Path(tmp) / ".check/android/pair-qr.png"
            qr.parent.mkdir(parents=True)
            qr.write_bytes(b"png")
            self.assertEqual(self.request("pair/qr")["qr"], "cG5n")
            apk = Path(tmp) / "release/Orbit-Android.apk"
            apk.parent.mkdir()
            apk.write_bytes(b"apk")
            content, headers = self.request("android.apk", remote=True, role="owner")
            self.assertEqual(content, b"apk")
            self.assertIn("Orbit-Android.apk", headers["Content-Disposition"])

    def test_hub_inbox_is_local_only_and_never_forwards_messages(self):
        request=dict(message="입력 검토 요청",requestId="e"*32)
        self.request("inbox/send",request,role="worker",remote=True,status=401)
        for _ in range(2):
            self.request("inbox/send",request,role="owner",remote=True)
        self.request("inbox/send",{**request,"message":"변경"},role="owner",remote=True,status=409)
        self.assertEqual(self.request("state")["inbox"],1)
        self.assertNotIn("inbox",self.request("state",role="owner",remote=True))
        self.request("inbox",role="owner",remote=True,status=403)
        items=self.request("inbox")["items"]
        self.assertEqual([item["message"] for item in items],[request["message"]])
        self.request("inbox/complete",dict(id=items[0]["id"]),role="owner",remote=True,status=403)
        self.request("inbox/complete",dict(id=items[0]["id"]))
        self.assertEqual(self.request("state")["inbox"],0)
        self.assertTrue(self.request("inbox")["items"][0]["done"])
        self.assertEqual(self.request("state")["notices"],[])
        self.smtp.assert_not_called()
        self.chat.assert_not_called()

    def test_history_delta_and_gzip(self):
        doc=self.request("tree",dict(kind="file",name="A",input="! HF SP\n* xyz 0 1\nHe 0 0 0\n*"))
        opts=dict(document=doc["id"],revision=1,cores=1,maxcore=400)
        first,second=[self.request("jobs",opts) for _ in range(2)]
        initial=self.request("state")
        self.request("cancel",first)
        full=self.request("state?history="+initial["historyKey"],headers={"Accept-Encoding":"gzip"})
        self.assertFalse(full["delta"])
        self.assertEqual(len(full["jobs"]),2)
        delta=self.request("state?history="+full["historyKey"])
        self.assertTrue(delta["delta"])
        self.assertEqual([j["id"] for j in delta["jobs"]],[second["id"]])
        self.request("cancel",second)
        full2=self.request("state?history="+full["historyKey"])
        self.assertFalse(full2["delta"])
        self.assertEqual(len(full2["jobs"]),2)
        self.assertEqual(self.request("state?history="+full2["historyKey"])["jobs"],[])
        self.assertNotEqual(full2["historyKey"],Store(self.store.root).history_epoch+"-2")

    def test_zip_backup_and_restore_in_new_branch(self):
        sample=self.request("state")
        raw,headers=self.request("inputs/archive")
        self.assertEqual(headers["Content-Type"],"application/zip")
        with ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(sorted(name for name in z.namelist() if not name.endswith("/")),
                             ["Ethanol/ethanol_opt.inp","Ethanol/ethanol_sp.inp",
                              "Examples/methane_sp.inp","Examples/water_freq.inp"])
            self.assertNotIn(self.store.tokens["owner"].encode(),b"".join(z.read(f) for f in z.namelist()))
        self.request("inputs/archive",role="worker",status=401)
        result=self.request("inputs/import?name=Backup",raw)
        self.assertEqual(result["count"],4)
        restored=self.request("state")
        self.assertEqual(len(restored["tree"]),len(sample["tree"])*2+1)
        self.assertEqual(restored["jobs"],[])
        self.request("inputs/import?name=Backup2",b"not a zip",status=400)
        self.assertEqual(len(self.request("state")["tree"]),len(restored["tree"]))

    def test_many_inputs_all_or_nothing(self):
        files=[dict(name="A.inp",input="!SP"),dict(name="B.inp",input="!Opt")]
        previous=len(self.request("state")["tree"])
        self.request("inputs/multiple",dict(name="folder",files=files+[files[1]]),status=400)
        self.assertEqual(len(self.request("state")["tree"]),previous)
        saved=self.request("inputs/multiple",dict(name="folder",files=files))
        self.assertEqual(saved["count"],2)
        self.assertEqual(self.request("tree/"+saved["first"])["parent"],saved["id"])
        self.assertEqual(len(self.request("state")["tree"]),previous+3)

    def test_pairing_scope_and_revocation(self):
        self.request("pair/issue", {}, remote=True, role="owner", status=403)
        issue=self.request("pair/issue", {})
        data={"code":issue["code"],"name":"tablet"}
        pair=self.request("pair/redeem",data,role=None,remote=True)
        self.request("pair/redeem",data,role=None,remote=True,status=400)
        headers={"Authorization":"Bearer "+pair["token"]}
        self.assertFalse(self.request("state",headers=headers,remote=True)["local"])
        self.request("keys",headers=headers,remote=True,status=403)
        self.request("worker/check",{},headers=headers,remote=True,status=401)
        self.request("pair/devices",headers=headers,remote=True,status=403)
        self.assertEqual(self.request("pair/devices")["devices"][0]["name"], "tablet")
        self.request("pair/revoke", {"id":pair["id"]})
        self.request("state",headers=headers,remote=True,status=401)

    def test_receipts_and_revision_history(self):
        doc = self.request("tree",dict(kind="file",name="A",input="! HF SP\n* xyz 0 1\nHe 0 0 0\n*"))
        request = dict(document=doc["id"],revision=doc["revision"],cores=1,maxcore=300,requestId="7"*32)
        job = self.request("jobs",request)
        self.assertEqual(self.request("jobs",request), job)
        self.request("jobs",{**request,"cores":2},status=409)
        self.assertEqual(len(self.request("state")["jobs"]),1)
        body={"jobs":[request,request],"requestId":"8"*32}
        self.assertEqual(self.request("batch",body),self.request("batch",body))
        self.assertEqual(len(self.request("state")["jobs"]),3)
        for revision in range(1,34):
            self.request("tree",dict(id=doc["id"],revision=revision,input="revision "+str(revision+1)))
        history="history/"+doc["id"]
        rows=self.request(history)["entries"]
        self.assertEqual(len(rows),30)
        self.assertEqual(self.request(history+"/33")["input"],"revision 33")
        self.request(history+"/1",status=404)

    def start_job(self):
        doc = self.request("tree", dict(kind="file", name="분자", input="! HF SP\n*xyz 0 1\nHe 0 0 0\n*"))
        job = self.request("jobs", dict(document=doc["id"], revision=doc["revision"], cores=1, maxcore=800))
        poll = dict(name="box", workerId="1" * 32, cores=2, memory=2048, active=[], version="7.0")
        assigned = self.request("worker/poll", poll, role="worker", remote=True)["job"]
        self.assertEqual(assigned["id"], job["id"])
        return assigned

    def finish(self, job):
        data = dict(id=job["id"], lease=job["lease"], status="completed", error="", tail="done",
                    result=dict(energy=-2.8, energies=[-2.8], frequencies=[]))
        self.request("worker/finish", data, role="worker", remote=True)

    def test_upload_stream_and_download_require_correct_roles_and_lease(self):
        job = self.start_job()
        path = f"files/{job['id']}/output"
        worker = dict(role="worker", remote=True, headers={"X-Lease": job["lease"]})
        content = bytes(range(256)) * 2053  # More than two server read buffers.
        self.request("worker/" + path, b"x", role="owner", status=401)
        self.request("worker/" + path, b"x", role="worker", status=409)
        self.request(path, status=404)
        self.request("worker/" + path, content, **worker)
        self.request(path, role="worker", status=401)
        self.request(path, role=None, remote=True, status=401)
        self.finish(job)
        self.request("worker/" + path, b"stale", status=409, **worker)
        raw, headers = self.request(path, role="owner", remote=True)
        self.assertEqual(raw, content)
        self.assertIn(".out", headers["Content-Disposition"])
        detail = self.request("jobs/" + job["id"])
        self.assertIn("output", detail["files"])
        self.assertNotIn("lease", detail)

    def test_truncated_or_oversize_upload_keeps_previous_file(self):
        job = self.start_job()
        path = f"files/{job['id']}/gbw"
        headers = {"X-Lease": job["lease"]}
        self.request("worker/" + path, b"valid", role="worker", headers=headers)
        self.request("worker/" + path, b"short", role="worker", status=400, truncate=True,
                     headers={**headers, "Content-Length": "400"})
        self.request("worker/" + path, b"", role="worker", status=413,
                     headers={**headers, "Content-Length": str(512 * 1024**2 + 1)})
        self.assertEqual(self.request(path)[0], b"valid")
        self.assertEqual([p.name for p in (self.store.root / job["id"]).iterdir()], ["gbw"])

    def test_settings_validation_masking_and_reset(self):
        for invalid in ({"dot": "user@other.test"}, {"chatEnabled": True}, {"mailEnabled": True},
                        {"webhook": CONFIG["webhook"].replace("chat.googleapis.com", "other.test")},
                        {"webhook": CONFIG["webhook"].split("&token")[0]}):
            with self.subTest(invalid=invalid):
                self.request("settings", invalid, status=400)
        masked = self.request("settings", CONFIG)
        self.assertIs(masked["password"], True)
        self.assertIs(masked["webhook"], True)
        self.assertEqual(self.request("state", role="owner", remote=True)["settings"], masked)
        self.assertEqual(self.request("settings", {"password": "", "webhook": ""}), masked)
        cleared = self.request("settings", {"clearMail": True, "clearChat": True})
        for key in ("password", "webhook", "mailEnabled", "chatEnabled"):
            self.assertFalse(cleared[key])
        self.request("test", {"channel": "chat"}, status=400)
        self.request("test", {"channel": "mail"}, status=400)
        self.smtp.assert_not_called()
        self.chat.assert_not_called()

    def test_dot_explicit_dispatch_and_delivery_errors(self):
        message = {"message": "계산 결과 검토"}
        self.request("dot", message, status=400)
        self.request("settings", CONFIG)
        self.request("dot", {"message": " "}, status=400)
        self.request("dot", message, role="worker", status=401)
        self.smtp.assert_not_called()
        self.request("dot", message, role="owner", remote=True)
        self.assertEqual(self.smtp.call_args.args, ("smtp.gmail.com", 465))
        self.mail.login.assert_called_once_with(CONFIG["gmail"], CONFIG["password"].replace(" ", ""))
        mail = self.mail.send_message.call_args.args[0]
        self.assertEqual(mail["To"], CONFIG["dot"])
        self.assertEqual(mail["From"], CONFIG["gmail"])
        self.assertEqual(mail.get_content().strip(), message["message"])
        self.chat.assert_not_called()
        self.chat.side_effect = OSError(CONFIG["webhook"])
        self.smtp.side_effect = OSError(CONFIG["password"])
        for channel, secret in (("chat", "webhook"), ("mail", "password")):
            error = self.request("test", {"channel": channel}, status=502)
            self.assertNotIn(CONFIG[secret], error["error"])

    def test_completion_notifications(self):
        self.request("settings", CONFIG)
        self.finish(self.start_job())
        self.assertEqual([n["state"] for n in self.request("state")["notices"]], ["pending"] * 2)
        self.smtp.assert_not_called()
        self.chat.assert_not_called()
        # Drive two queue ticks synchronously without starting a background sender.
        class TwoTicks:
            steps = iter([False, False, True])

            def wait(self, _):
                return next(self.steps)

        notifications(self.store, TwoTicks())
        self.assertEqual([n["state"] for n in self.request("state")["notices"]], ["sent"] * 2)
        self.mail.send_message.assert_called_once()
        mail = self.mail.send_message.call_args.args[0]
        self.assertEqual(mail["To"], CONFIG["gmail"])
        self.chat.assert_called_once()
        req = self.chat.call_args.args[0]
        self.assertEqual(req.full_url, CONFIG["webhook"])
        self.assertEqual(req.get_method(), "POST")
        text = json.loads(req.data)["text"]
        self.assertEqual(text, mail.get_content().strip())
        for part in ("분자.inp", "완료", "-2.8 Eh"):
            self.assertIn(part, text)


if __name__ == "__main__":
    unittest.main()
