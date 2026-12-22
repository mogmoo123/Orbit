"""Check the shipped worker ZIP in an isolated WSL home. No real credentials, VPN, or desktop changes."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
SOURCES={
    name:ROOT/"installer"/"worker"/name for name in (
        "Installer.cmd","Start-Worker.cmd","setup_worker.py","README.txt"
    )
}
SOURCES["worker.py"]=ROOT/"worker.py"


@unittest.skipUnless(sys.platform=="linux","WSL/Linux")
class InstallCheck(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder=Path(tmp.name)
        self.home=folder/"new home"
        dest=folder/"워커 설치 폴더"
        dest.mkdir()
        with ZipFile(ROOT/"release"/"Orbit-Worker.zip") as archive:
            self.assertEqual(sorted(archive.namelist()),sorted(SOURCES))
            for name,source in SOURCES.items():
                content=archive.read(name)
                self.assertEqual(content,source.read_bytes(),name)
                (dest/name).write_bytes(content)
        spec=importlib.util.spec_from_file_location("installer_sandbox",dest/"setup_worker.py")
        self.setup=importlib.util.module_from_spec(spec)
        with patch.dict(os.environ,HOME=str(self.home)):
            spec.loader.exec_module(self.setup)
        self.assertTrue(self.setup.HOME.is_relative_to(self.home))

    def install(self,hub="https://machine.example",token="x"*43):
        m=self.setup
        with patch.object(m,"probe") as probe,patch.object(m,"read_key",return_value=token), \
             patch.object(m,"ask",side_effect=[hub,sys.executable,"WSL 작업 PC","1","512"]), \
             patch.object(m,"yes",return_value=False),patch.object(m,"desktop_shortcut") as shortcut, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            m.setup(True)
        shortcut.assert_not_called()
        self.assertNotIn(token,output.getvalue())
        self.assertEqual(probe.call_count,2)

    def test_copy_config_start_and_update(self):
        self.install()
        m=self.setup
        self.assertEqual(m.HOME.stat().st_mode&0o777,0o700)
        self.assertEqual(m.TOKEN.stat().st_mode&0o777,0o600)
        self.assertEqual((m.HOME/'worker.py').read_bytes(),SOURCES["worker.py"].read_bytes())
        self.assertNotIn("x"*43,m.CONFIG.read_text())
        with patch.object(m.os,"execv") as launch,patch.object(m.os,"chdir"), \
             patch.dict(os.environ,ORCA_WORKER_TOKEN="inherited"),contextlib.redirect_stdout(io.StringIO()):
            m.start()
            self.assertNotIn("ORCA_WORKER_TOKEN",os.environ)
            args=launch.call_args.args[1]
            self.assertIn("--name=WSL 작업 PC",args)
            self.assertIn(str(m.TOKEN),args)
            self.assertNotIn("x"*43," ".join(args))
            self.assertIn("512",args)
        self.install(token="y"*43)
        self.assertEqual(m.TOKEN.read_text().strip(),"y"*43)

    def test_pending_work_rejects_different_coordinator(self):
        self.install()
        m=self.setup
        pending=m.RUNS/'job'
        pending.mkdir()
        (pending/'pending.json').write_text(json.dumps(dict(hub="https://machine.example")))
        with self.assertRaises(m.SetupError):
            self.install(hub="https://other.example",token="z"*43)
        self.assertEqual(m.TOKEN.read_text().strip(),"x"*43)
        self.assertEqual(json.loads(m.CONFIG.read_text())["hub"],"https://machine.example")

    def test_probe_and_prompt_order(self):
        m=self.setup
        with patch.object(m,"ask",return_value="https://machine.example"), \
             patch.object(m.http.client,"HTTPSConnection") as network,patch.object(m,"read_key") as secret, \
             contextlib.redirect_stdout(io.StringIO()):
            response=network.return_value.getresponse.return_value
            response.status=200
            response.read.return_value=b'{"ok":true,"app":"different"}'
            with self.assertRaises(m.SetupError):
                m.setup(True)
            secret.assert_not_called()
            response.status=401
            with self.assertRaises(m.SetupError):
                m.probe("https://machine.example","demo")
        self.assertFalse(m.TOKEN.exists())


if __name__=='__main__':
    unittest.main()
