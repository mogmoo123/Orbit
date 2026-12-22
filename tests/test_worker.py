from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import threading
import tracemalloc
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from worker import (
    Hub, LeaseExpired, Run, input_resources, job_environment, parse_output,
    prepare_input, process_identity, tail, valid_key,
)


INPUT = """! HF def2-SVP def2/J
* xyz 0 1
He 0 0 0
*
"""
OUTPUT = """| 1> # ORCA TERMINATED NORMALLY
GEOMETRY OPTIMIZATION CYCLE 1
CARTESIAN COORDINATES (ANGSTROEM)
----------------------
   Cl  1.0    5.0   1e-3
   H  -2.0    0     0.0

FINAL SINGLE POINT ENERGY    -4.5D+02
GEOMETRY OPTIMIZATION CYCLE 2
CARTESIAN COORDINATES (ANGSTROEM)
----------------------
   Cl  0.0    5.0   1e-3
   H  -1.0    0     0.0

FINAL SINGLE POINT ENERGY   -451.12345678
 *** THE OPTIMIZATION HAS CONVERGED ***
 VIBRATIONAL FREQUENCIES
 -----------------------

  0:    0.00 cm**-1
  1:   -1.34 cm**-1 ***imaginary mode***
  2:  345.80 cm**-1

 IR SPECTRUM
  1:   1.34 cm**-1
 ****ORCA TERMINATED NORMALLY****
TOTAL RUN TIME: 0 days 0 hours 0 minutes 1 seconds
"""


class InputTests(unittest.TestCase):
    def test_injection(self):
        self.assertEqual(input_resources(INPUT), (None, None))
        self.assertEqual(prepare_input(INPUT, 1, 1024), "%maxcore 1024\n" + INPUT)
        self.assertEqual(prepare_input(INPUT.rstrip(), 3, 4096),
                         "%pal nprocs 3 end\n%maxcore 1365\n" + INPUT)

    def test_explicit_resources(self):
        source = "%PAL\n NProcs_World = 4; # TEST # NProcs_Group 2\nend\n%MaxCore 1024\n" + INPUT
        self.assertEqual(input_resources(source), (4, 1024))
        self.assertEqual(prepare_input(source, 4, 4096), source)
        self.assertEqual(input_resources("! PAL8(4x2)"), (8, None))
        self.assertEqual(input_resources("!Pal4\n# PAL10\n%maxcore=256"), (4, 256))
        self.assertEqual(input_resources("# PAL8\r\n# %maxcore 99"), (None, None))
        self.assertEqual(input_resources("#comment# %pal nprocs 2 end"), (2, None))

    def test_resource_rejections(self):
        for prefix in ("! PAL8", "! PAL2 PAL2", "%maxcore 2049", "%maxcore -10",
                       "%maxcore 2.5", "%maxcore 1\n%maxcore 2", "%pal end",
                       "%pal nprocs 2 nprocs 2 end", "%pal nprocs 9 end",
                       "%pal nprocs 2 end\n! PAL2", "%pal nprocs 2.1 end"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                prepare_input(prefix + "\n" + INPUT, 2, 4096)

    def test_prohibited_inputs(self):
        for prefix in ("* xyzfile 0 1 f.xyz", "$new_job", "%base foo", "! EXTopt",
                       "%method ExtProg foo end", '# test # %moinp "x.gbw"',
                       "/absolute", "%compound", "abc\\def", "../../sibling",
                       "%pal mpiParams blah end", "abc|cmd"):
            with self.subTest(prefix=prefix), self.assertRaises(ValueError):
                prepare_input(prefix + "\n" + INPUT, 1, 1024)
        self.assertIn("HF", prepare_input("# /ignored\n" + INPUT, 1, 1024))

    def test_no_inherited_worker_token(self):
        with patch.dict(os.environ, {"ORCA_WORKER_TOKEN": "secret", "ORBIT_TOKEN": "secret"}):
            env = job_environment(Path("/opt/orca/orca"))
            self.assertNotIn("ORCA_WORKER_TOKEN", env)
            self.assertNotIn("ORBIT_TOKEN", env)
            self.assertEqual(env["OMP_NUM_THREADS"], "1")

    def test_keys(self):
        self.assertTrue(valid_key({"id": "a" * 32, "lease": "0" * 32}))
        for value in ("../worker", "a" * 33, "x" * 32, None, True):
            self.assertFalse(valid_key({"id": value, "lease": "a" * 32}))


class TempCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "job.out"


class OutputTests(TempCase):
    def test_parse_optimization(self):
        self.path.write_text(OUTPUT)
        result, normal = parse_output(self.path)
        self.assertTrue(normal)
        self.assertTrue(result["converged"])
        self.assertEqual(result["energy"], -451.12345678)
        self.assertEqual(result["energies"], [-450, -451.12345678])
        self.assertEqual(result["frequencies"], [0, -1.34, 345.8])
        self.assertTrue(result["elapsed"].endswith("1 seconds"))
        self.assertIn("H  -1.0", result["xyz"])
        self.assertNotIn("H  -2.0", result["xyz"])

    def test_external_xyz_precision(self):
        self.path.write_text(OUTPUT)
        xyz = "2\nfinal\nCl 0.00000043129 5 1e-3\nH -1 0 0\n"
        self.path.with_suffix(".xyz").write_text(xyz)
        self.assertEqual(parse_output(self.path)[0]["xyz"], xyz)
        self.path.with_suffix(".xyz").write_text(xyz.rsplit("H", 1)[0])
        self.assertIn("Angstrom", parse_output(self.path)[0]["xyz"])

    def test_stale_xyz_rejected_for_other_geometry_order_and_size(self):
        self.path.write_text(OUTPUT)
        for rows in ("2\nfinal\nCl 0.00123456789 5 1e-3\nH -1 0 0\n",
                     "2\nfinal\nH 0 5 1e-3\nCl -1 0 0\n", "1\nwrong size\nHe 0 0 0\n"):
            self.path.with_suffix(".xyz").write_text(rows)
            self.assertIn("Angstrom", parse_output(self.path)[0]["xyz"])
        self.path.write_text("ORCA TERMINATED NORMALLY\n")
        self.assertEqual(parse_output(self.path)[0]["xyz"], rows)

    def test_abnormal_termination(self):
        self.path.write_text(OUTPUT.split(" *** THE OPTIMIZATION")[0])
        result, normal = parse_output(self.path)
        self.assertFalse(normal)
        self.assertFalse(result["converged"])
        self.assertIsNone(parse_output(self.folder / "absent.out")[0]["energy"])

    def test_latest_run_only_and_trailing_interruption(self):
        self.path.write_text(OUTPUT + "\nProgram Version 7.0.0  -  RELEASE   -\n"
                             "FINAL SINGLE POINT ENERGY   -9.1\n")
        result, normal = parse_output(self.path)
        self.assertFalse(normal)
        self.assertEqual(result["energies"], [-9.1])
        self.assertEqual(result["frequencies"], [])
        self.assertEqual(result["xyz"], "")
        self.assertIsNone(result["converged"])
        self.path.write_text(OUTPUT + "\nProgram Version 7.0.0\n"
                             "FINAL SINGLE POINT ENERGY -7.0\n****ORCA TERMINATED NORMALLY****\n")
        result, normal = parse_output(self.path)
        self.assertTrue(normal)
        self.assertEqual(result["energies"], [-7.0])
        self.assertEqual(result["elapsed"], "")

    def test_invalid_final_energy_never_reuses_previous_step(self):
        for value in ("NaN", "Infinity", "1.0D999", "-45.4E", "-3.7*", "*********"):
            with self.subTest(value=value):
                self.path.write_text("FINAL SINGLE POINT ENERGY -2.3\n"
                                     f"FINAL SINGLE POINT ENERGY {value}\nORCA TERMINATED NORMALLY\n")
                result, normal = parse_output(self.path)
                self.assertFalse(normal)
                self.assertIsNone(result["energy"])
                self.assertEqual(result["energies"], [-2.3])

    def test_termination_must_be_a_real_footer(self):
        for false_banner in ("| 6> ORCA TERMINATED NORMALLY", "# ORCA TERMINATED NORMALLY",
                             "missing ORCA TERMINATED NORMALLY", "ORCA TERMINATED NORMALLY interrupted"):
            self.path.write_text("FINAL SINGLE POINT ENERGY -1.5\n" + false_banner)
            self.assertFalse(parse_output(self.path)[1])
        self.path.write_text("ORCA TERMINATED NORMALLY\n")
        self.assertFalse(parse_output(self.path)[1])

    def test_empty_or_malformed_frequency_table(self):
        for table in ("", "  0: 0.00 cm**-1\n  1: *** cm**-1\n", "0: 1D999 cm**-1\n"):
            self.path.write_text("FINAL SINGLE POINT ENERGY -10.0\nVIBRATIONAL FREQUENCIES\n"
                                 + table + "NORMAL MODES\nORCA TERMINATED NORMALLY\n")
            self.assertFalse(parse_output(self.path)[1])

    def test_nonfinite_xyz_is_not_returned(self):
        self.path.with_suffix(".xyz").write_text("1\nunrepresentable\nHe 1E999 0 0\n")
        self.assertEqual(parse_output(self.path)[0]["xyz"], "")

    def test_single_huge_line_does_not_allocate_the_whole_file(self):
        block = b"x" * 65536
        with self.path.open("wb") as file:
            for _ in range(128):
                file.write(block)
            file.write(b"ORCA TERMINATED NORMALLY\nFINAL SINGLE POINT ENERGY -1.23\n")
        tracemalloc.start()
        try:
            result, normal = parse_output(self.path)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        self.assertFalse(normal)
        self.assertEqual(result["energy"], -1.23)
        self.assertLess(peak, 2 * 1024**2)

    def test_large_history_is_bounded_and_keeps_final_energy(self):
        with self.path.open("w") as out:
            for step in range(12000):
                out.write(f"FINAL SINGLE POINT ENERGY -{step}.123\n")
            out.write("ORCA TERMINATED NORMALLY\n")
        result, normal = parse_output(self.path)
        self.assertTrue(normal)
        self.assertEqual(len(result["energies"]), 10000)
        self.assertEqual(result["energy"], -11999.123)

    def test_tail_limit(self):
        self.path.write_bytes(b"a" * 50000 + b"end")
        self.assertEqual(tail(self.path), "a" * 23997 + "end")


class TestHub:
    def __init__(self):
        self.files = []
        self.finish = None
        self.computed = None

    def upload(self, key, label, path):
        self.files.append(label)
        return True

    def post(self, path, data):
        if path == "computed":
            self.computed = data
            return {"ok": True}
        if path != "finish":
            raise AssertionError(path)
        self.finish = data
        return {"ok": True}


class ReportTests(TempCase):
    def setUp(self):
        super().setUp()
        self.path.write_text(OUTPUT)
        self.hub = TestHub()
        state = {"id": "e" * 32, "lease": "b" * 32, "cores": 1, "memory": 1024}
        self.run_job = Run(SimpleNamespace(max_file_mb=1), self.hub, threading.Event(),
                           self.folder, state)
        self.run_job.persist()

    def test_retry_after_network_disconnect(self):
        with patch.object(self.hub, "post", side_effect=OSError("offline")):
            with self.assertRaises(OSError):
                self.run_job.report()
        self.assertTrue(self.run_job.pending.exists())
        self.run_job.run()
        self.assertEqual(self.hub.files, ["output"])
        self.assertEqual(self.hub.finish["status"], "completed")
        self.assertFalse(self.run_job.pending.exists())

    def restore(self):
        state = json.loads(self.run_job.pending.read_text(encoding="utf-8"))
        return Run(self.run_job.options, self.hub, threading.Event(), self.folder, state)

    def test_reservation_restart_and_lost_start_ack_launch_once(self):
        self.run_job.persist(protocol=2, phase="reserved", source=INPUT)
        run = self.restore()
        real_post = self.hub.post
        calls = []
        def respond(path, data):
            calls.append(path)
            if path == "start":
                if len(calls) == 1:
                    raise OSError("lost start acknowledgement")
                return {"ok": True}
            return real_post(path, data)
        with patch.object(self.hub, "post", side_effect=respond), patch.object(run, "launch") as launch:
            with patch.object(run.stop, "wait", return_value=False):
                run.run()
            launch.assert_called_once()
            self.assertEqual(run.source, INPUT)
        self.assertEqual(calls, ["start", "start", "computed", "finish"])
        self.assertEqual(self.hub.computed["status"], "completed")

    def test_expired_start_never_launches(self):
        self.run_job.persist(protocol=2, phase="reserved", source=INPUT)
        run = self.restore()
        with patch.object(self.hub, "post", side_effect=LeaseExpired), patch.object(run, "launch") as launch:
            run.run()
            launch.assert_not_called()
        self.assertTrue((self.folder / "expired.json").exists())

    def test_reboot_after_launch_never_relaunches(self):
        self.run_job.persist(protocol=2, phase="running", identity=[123, "old", "old-boot-id"])
        run = self.restore()
        with patch.object(run, "launch") as launch:
            run.run()
            launch.assert_not_called()
        self.assertEqual(self.hub.computed["status"], "completed")

    def test_resume_upload_after_reboot_without_recomputing(self):
        self.run_job.persist(protocol=2, phase="running", exit=0)
        (self.folder / "job.gbw").write_bytes(b"orbitals")
        (self.folder / "job.xyz").write_bytes(b"coordinates")
        run = self.restore()
        uploaded = self.hub.upload
        def lose_output(key, label, path):
            self.assertEqual(self.hub.computed["status"], "completed")
            if label == "output":
                raise OSError("interrupted transfer")
            return uploaded(key, label, path)
        with patch.object(self.hub, "upload", side_effect=lose_output):
            with self.assertRaises(OSError):
                run.report()
        self.assertEqual(self.hub.files, ["xyz", "gbw"])
        self.assertIsNone(self.hub.finish)
        restored = self.restore()
        with patch.object(restored, "launch") as launch, patch.object(restored, "summarize") as summarize:
            restored.run()
            launch.assert_not_called()
            summarize.assert_not_called()
        self.assertEqual(self.hub.files, ["xyz", "gbw", "output"])
        self.assertEqual(self.hub.finish["protocol"], 2)
        self.assertTrue((self.folder / "reported.json").exists())

    def test_stale_lease(self):
        with patch.object(self.hub, "upload", side_effect=LeaseExpired):
            self.run_job.run()
        self.assertIsNone(self.hub.finish)
        self.assertTrue((self.folder / "expired.json").is_file())

    def test_nonconvergence(self):
        self.path.write_text(OUTPUT.replace("THE OPTIMIZATION HAS CONVERGED", "Optimization did not converge"))
        self.run_job.run()
        self.assertEqual(self.hub.finish["status"], "failed")
        self.assertFalse(self.hub.finish["result"]["converged"])

    def test_orca7_error_exit_zero_and_normal_banner_nonconvergence(self):
        self.run_job.persist(exit=0)
        for excerpt, message in [
            ("* SCF NOT CONVERGED AFTER 7 CYCLES *\nORCA finished by error termination in LEANSCF\n",
             "SCF 미수렴"),
            ("FINAL SINGLE POINT ENERGY -7.8 (Wavefunction not fully converged!)\n"
             "****ORCA TERMINATED NORMALLY****\n", "SCF 미수렴"),
            ("FINAL SINGLE POINT ENERGY -75.958379449292\n"
             " The optimization did not converge but reached the maximum number of\n"
             " ****ORCA TERMINATED NORMALLY****\nTOTAL RUN TIME: 0 days 0 hours 0 minutes 0 seconds 684 msec\n",
             "구조 최적화 미수렴"),
            ("FINAL SINGLE POINT ENERGY -4.3\nORCA finished by error termination in LEANSCF\n"
             "ORCA TERMINATED NORMALLY\n", "오류 종료"),
        ]:
            with self.subTest(message=message):
                self.path.write_text(excerpt)
                summary = self.run_job.summarize()
                self.assertEqual(summary["status"], "failed")
                self.assertIn(message, summary["error"])

    def test_nonzero_exit_and_cancellation_override_complete_output(self):
        self.run_job.persist(exit=-9)
        summary = self.run_job.summarize()
        self.assertEqual(summary["status"], "failed")
        self.assertIn("exit -9", summary["error"])
        self.run_job.persist(cancelled=True)
        self.assertEqual(self.run_job.summarize()["status"], "cancelled")

    def test_limits(self):
        (self.folder / "job.gbw").write_bytes(b"x" * (1024**2 + 1))
        (self.folder / "job_trj.xyz").write_bytes(b"xyz")
        self.run_job.run()
        self.assertEqual(self.hub.files, ["output", "trajectory"])
        self.assertIn("job.gbw", self.hub.finish["error"])

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux process groups")
    def test_process_cancel(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)"],
                                start_new_session=True)
        try:
            run = self.run_job
            run.persist(identity=process_identity(proc.pid))
            self.assertTrue(run.alive())
            run.cancel.set()
            run.run()
            proc.wait(timeout=2)
            self.assertFalse(run.alive())
            self.assertEqual(self.hub.finish["status"], "cancelled")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()


class ProtocolTests(unittest.TestCase):
    def test_http_200_requires_complete_positive_upload_acknowledgement(self):
        hub = Hub("https://example.com", "abc")
        with patch.object(hub, "connection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            for payload, length in [(b'{"ok":true}', 100), (b'{"ok":false}', 12),
                                    (b'{}', 2), (b'<html>error</html>', 18), (b'', 0)]:
                with self.subTest(payload=payload):
                    response.read.return_value = payload
                    response.length = length
                    with self.assertRaises((OSError, ValueError)):
                        hub._request("PUT", "files/id/gbw", b"data", {}, 60)
                    with self.assertRaises((OSError, ValueError)):
                        hub.post("finish", {})
            response.read.return_value = b'{"ok":true}'
            response.length = 11
            self.assertTrue(hub._request("PUT", "files/id/gbw", b"data", {}, 60))

    def test_bearer_and_http_status(self):
        hub = Hub("https://example.com/orbit", "abc")
        with patch.object(hub, "connection") as connect:
            connection = connect.return_value
            response = connection.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"cancel":false}'
            self.assertEqual(hub.post("progress", {}), {"cancel": False})
            method, path, body, headers = connection.request.call_args.args
            self.assertEqual((method, path), ("POST", "/orbit/api/worker/progress"))
            self.assertEqual(headers["Authorization"], "Bearer abc")
            response.status = 409
            with self.assertRaises(LeaseExpired):
                hub.post("progress", {})
            response.status = 401
            with self.assertRaises(OSError):
                hub.post("progress", {})


if __name__ == "__main__":
    unittest.main()
