#!/usr/bin/env python3
"""Standalone Linux / WSL worker. Python 3.10+ and a local ORCA installation."""

from __future__ import annotations

import argparse
from collections import deque
import http.client
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from urllib.parse import urlsplit
import uuid


def _code(source: str) -> str:
    # In ORCA a second '#' ends a comment even within a line.
    return re.sub(r"#[^#\n]*#?", " ", source.replace("\r\n", "\n").replace("\r", "\n"))


def input_resources(source: str) -> tuple[int | None, int | None]:
    """Explicit PAL process count and MaxCore (MB per process), if present."""
    code = _code(source).lower()
    pal = re.findall(r"\bpal(\d+)\b", code)
    processes = re.findall(r"\bnprocs(?:_world)?\s*=?\s*(\d+)(?=[;\s]|$)", code)
    memory = re.findall(r"%\s*maxcore\s*=?\s*(\d+)(?=[;\s]|$)", code)
    if (len(re.findall(r"%\s*pal\b", code)) != len(processes)
            or len(re.findall(r"\bnprocs(?:_world)?\b", code)) != len(processes)
            or len(pal) + len(processes) > 1):
        raise ValueError("PAL 설정 오류 · ! PAL4 또는 %pal nprocs 4 end 중 하나만 사용")
    if len(memory) > 1 or len(re.findall(r"\bmaxcore\b", code)) != len(memory):
        raise ValueError("%maxcore 설정 오류 · 프로세스당 MB 정수 1개")
    values = pal + processes + memory
    if any(len(v) > 9 or int(v) < 1 for v in values):
        raise ValueError("PAL·%maxcore 설정 오류 · 양의 정수 필요")
    return (int((pal or processes)[0]) if pal or processes else None,
            int(memory[0]) if memory else None)


def prepare_input(source: str, cores: int, memory: int) -> str:
    """Accept a self-contained calculation. The hub and its owner must be trusted."""
    if type(cores) is not int or type(memory) is not int or cores < 1 or memory < cores:
        raise ValueError("CPU·메모리 요청량 오류")
    source = source.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    code = _code(source).lower()
    if not code.strip():
        raise ValueError("빈 입력")
    # Allow auxiliary basis names such as def2/J, but no paths or external commands.
    if re.search(r"[\x00\\$|&<>\x60]|\.\.|/(?![cj](?:k)?\b|ri\b|fit\b)|(?<![\w)])/", code):
        raise ValueError("파일 경로·스크립트·다중 작업 미지원 · 단일 ORCA 입력 필요")
    if re.search(
        r"\b(?:xyzfile|xyzname|intfile|moread|moinp|pointcharges|extopt|extprog\w*|"
        r"extparams|external\w*|orca_ext|compound\w*|new_job|include|executable|"
        r"mpiparams|mpiflags|shell|system|execute|script|python|otool\w*)\b"
        r"|%\s*(?:base|compound|ext\w*|mpi\w*|include)\b", code
    ):
        raise ValueError("외부 파일·외부 프로그램 미지원 · 입력에 좌표 직접 삽입")
    explicit, per_core = input_resources(source)
    if explicit is not None and cores != explicit:
        raise ValueError("PAL 프로세스 수와 CPU 예약량 불일치")
    if per_core is not None and per_core * cores > memory:
        raise ValueError("%maxcore × PAL 프로세스 수가 예약 메모리 초과")
    prefix = ""
    if explicit is None and cores > 1:
        prefix += f"%pal nprocs {cores} end\n"
    if per_core is None:
        prefix += f"%maxcore {memory // cores}\n"
    return prefix + source.rstrip() + "\n"


NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[DEde][-+]?\d+)?"
ENERGY = re.compile(rf"^FINAL SINGLE POINT ENERGY\s+({NUMBER})(?=\s|$)", re.I)
FREQUENCY = re.compile(rf"^\s*\d+\s*:\s*({NUMBER})\s*cm(?:\*\*|\^)?-1", re.I)
ATOM = re.compile(rf"^\s*[A-Za-z]{{1,3}}\s+{NUMBER}\s+{NUMBER}\s+{NUMBER}\s*$")
MAX_XYZ = 512_000
MAX_LINE = 64 * 1024


def _float(value: str) -> float | None:
    n = float(value.lower().replace("d", "e"))
    return n if math.isfinite(n) else None


def _xyz_file(path: Path) -> str:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > MAX_XYZ:
        return ""
    lines = path.read_text(encoding="utf-8", errors="replace").strip().splitlines()
    if len(lines) < 3 or not re.fullmatch(r"\d{1,7}", lines[0].strip()):
        return ""
    if len(lines) - 2 != int(lines[0]) or not all(_valid_atom(line) for line in lines[2:]):
        return ""
    return "\n".join(lines) + "\n"


def _valid_atom(row: str) -> bool:
    return bool(ATOM.fullmatch(row)) and all(_float(v) is not None for v in row.split()[1:])


def _same_geometry(xyz: str, reference: str) -> bool:
    """Same elements, atom order and coordinates within the printed .out precision."""
    rows, expected = xyz.splitlines()[2:], reference.splitlines()[2:]
    if len(rows) != len(expected):
        return False
    for row, other in zip(rows, expected):
        atom, *xyz_values = row.split()
        label, *ref_values = other.split()
        if atom.lower() != label.lower():
            return False
        for x, y in zip(xyz_values, ref_values):
            a, b = _float(x), _float(y)
            if a is None or b is None or abs(a - b) > 1e-6:
                return False
    return True


class _Output:
    """One ORCA invocation. A concatenated log must never inherit a previous success."""

    def __init__(self):
        self.energies = deque(maxlen=10000)
        self.energy = self.converged = None
        self.frequencies = []
        self.elapsed = self.xyz = ""
        self.normal = self.fatal = self.scf_failed = self.invalid_energy = False
        self.reading_freq = self.invalid_freq = False
        self.coords = None
        self.coord_size = 0

    def line(self, text):
        if self.coords is not None:
            if not text or text.startswith("---"):
                if self.coords:
                    self.xyz = f"{len(self.coords)}\nORCA Cartesian coordinates (Angstrom)\n"
                    self.xyz += "\n".join(self.coords) + "\n"
                    self.coords = None
                return
            if _valid_atom(text):
                self.coord_size += len(text) + 1
                if self.coord_size <= MAX_XYZ and len(self.coords) < 10000:
                    self.coords.append(text)
                else:
                    self.coords = None
                return
            self.coords = None
        if self.reading_freq:
            if match := FREQUENCY.match(text):
                value = _float(match[1])
                if value is None or len(self.frequencies) >= 30000:
                    self.invalid_freq = True
                else:
                    self.frequencies.append(value)
                return
            if re.match(r"^\d+\s*:", text) and "cm" in text.lower():
                self.invalid_freq = True
            if self.frequencies or text.upper().startswith(("NORMAL MODES", "IR SPECTRUM")):
                self.reading_freq = False
                if not self.frequencies:
                    self.invalid_freq = True
        if not text:
            return
        upper = text.upper()
        if upper.startswith("TOTAL RUN TIME:"):
            self.elapsed = text.split(":", 1)[1].strip()[:160]
            return
        if upper.startswith("PROGRAM VERSION ") or self.normal:
            # ORCA ends with a banner and optionally TOTAL RUN TIME. Anything
            # else following that footer must earn its own termination marker.
            self.__init__()
        if upper.startswith("FINAL SINGLE POINT ENERGY"):
            match = ENERGY.match(text)
            self.energy = _float(match[1]) if match else None
            self.invalid_energy = self.energy is None
            if self.energy is not None:
                self.energies.append(self.energy)
            if "NOT FULLY CONVERGED" in upper or "NOT CONVERGED" in upper:
                self.scf_failed = True
        elif upper.strip("* \t") == "ORCA TERMINATED NORMALLY":
            self.normal = True
        elif ("ORCA FINISHED BY ERROR TERMINATION" in upper or "ABORTING THE RUN" in upper
              or "ORCA TERMINATED ABNORMALLY" in upper):
            self.fatal = True
        elif "SCF NOT CONVERGED" in upper or "SCF HAS NOT CONVERGED" in upper or "SCF DID NOT CONVERGE" in upper:
            self.scf_failed = True
        elif "SCF CONVERGED AFTER" in upper:
            self.scf_failed = False
        elif "THE OPTIMIZATION HAS CONVERGED" in upper:
            self.converged = True
        elif ("GEOMETRY OPTIMIZATION CYCLE" in upper or "OPTIMIZATION DID NOT CONVERGE" in upper
              or "OPTIMIZATION HAS NOT CONVERGED" in upper or "OPTIMIZATION HAS NOT YET CONVERGED" in upper):
            self.converged = False
        elif upper == "VIBRATIONAL FREQUENCIES":
            self.frequencies = []
            self.invalid_freq = False
            self.reading_freq = True
        elif upper.startswith("CARTESIAN COORDINATES (ANGSTRO"):
            self.coords = []
            self.coord_size = 0
            self.xyz = ""

    def error(self):
        if self.scf_failed:
            return "SCF 미수렴"
        if self.fatal or not self.normal:
            return "ORCA 비정상 종료 · 최종 정상 종료 표시 없음" if not self.normal else "ORCA 오류 종료"
        if self.converged is False:
            return "구조 최적화 미수렴"
        if self.invalid_energy or (self.energy is None and not self.frequencies):
            return "유효한 최종 에너지 없음 · 출력 확인 필요"
        if self.invalid_freq or (self.reading_freq and not self.frequencies):
            return "진동수 출력 누락 또는 수치 오류"
        return ""


def _scan_output(path: Path) -> tuple[dict, str]:
    summary = _Output()
    if path.is_file() and not path.is_symlink():
        with path.open("rb", buffering=256 * 1024) as output:
            while raw := output.readline(MAX_LINE):
                if len(raw) == MAX_LINE and not raw.endswith(b"\n"):
                    # A huge unbroken line must not allocate its entire size or
                    # let a trailing fragment masquerade as a termination banner.
                    while len(raw) == MAX_LINE and not raw.endswith(b"\n"):
                        raw = output.readline(MAX_LINE)
                    summary.coords = None
                    summary.normal = False
                    continue
                raw = raw.strip()
                if raw.startswith(b"|"):  # echoed input
                    continue
                if summary.coords is None and not summary.reading_freq and not summary.normal:
                    # Ignore numerical tables without decoding or applying regexes.
                    if not raw or raw[0] in b"0123456789+-.=":
                        continue
                summary.line(raw.decode("utf-8", "replace"))
    precise = _xyz_file(path.with_suffix(".xyz"))
    xyz = summary.xyz
    if precise and (not xyz or _same_geometry(precise, xyz)):
        xyz = precise
    return {
        "energy": summary.energy, "energies": list(summary.energies),
        "xyz": xyz if len(xyz) <= MAX_XYZ else "", "converged": summary.converged,
        "frequencies": summary.frequencies, "elapsed": summary.elapsed,
    }, summary.error()


def parse_output(path: Path) -> tuple[dict, bool]:
    """Return the last invocation's partial data and whether it completed successfully."""
    result, error = _scan_output(path)
    return result, not error


def tail(path: Path) -> str:
    if not path.is_file() or path.is_symlink():
        return ""
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - 24000))
        return stream.read(24000).decode("utf-8", "replace")


class LeaseExpired(Exception):
    pass


class Hub:
    def __init__(self, url, token):
        target = urlsplit(url)
        if (target.scheme not in ("http", "https") or not target.hostname
                or target.username or target.query or target.fragment):
            raise ValueError("허브 주소 형식 오류")
        self.host = target.netloc
        self.base = target.path.rstrip("/") + "/api/worker/"
        self.connection = (http.client.HTTPSConnection if target.scheme == "https"
                           else http.client.HTTPConnection)
        self.headers = {"Authorization": f"Bearer {token}"}

    def _request(self, method, path, body, headers, timeout):
        conn = self.connection(self.host, timeout=timeout, blocksize=256 * 1024)
        try:
            conn.request(method, self.base + path, body, {**self.headers, **headers})
            response = conn.getresponse()
            if response.status == 409:
                raise LeaseExpired()
            if response.status == 413 and method == "PUT":
                return False
            if not 200 <= response.status < 300:
                raise OSError(f"{path}: HTTP {response.status}")
            # Only a complete Orbit acknowledgement can retire an upload or run
            # journal. A reverse proxy may otherwise return a 200 error page.
            expected = response.length
            limit = 4_000_000 if path == "poll" else 64 * 1024
            raw = response.read(limit + 1)
            if len(raw) > limit or (isinstance(expected, int) and len(raw) != expected):
                raise OSError(f"{path}: incomplete or oversized response")
            reply = json.loads(raw)
            if not isinstance(reply, dict):
                raise OSError(f"{path}: invalid response")
            if path == "poll":
                if "job" not in reply or not isinstance(reply.get("cancel"), list):
                    raise OSError("poll: invalid response")
            elif path == "progress":
                if not isinstance(reply.get("cancel"), bool):
                    raise OSError("progress: invalid response")
            elif reply.get("ok") is not True:
                raise OSError(f"{path}: acknowledgement missing")
            return reply if method == "POST" else True
        finally:
            conn.close()

    def post(self, path, data):
        return self._request("POST", path, json.dumps(data, ensure_ascii=False).encode(),
                             {"Content-Type": "application/json"}, 5)

    def upload(self, key, label, path):
        with path.open("rb") as stream:
            return self._request("PUT", f"files/{key['id']}/{label}", stream, {
                "X-Lease": key["lease"], "Content-Type": "application/octet-stream",
                "Content-Length": str(os.fstat(stream.fileno()).st_size),
            }, 60)


def save_state(path, data):
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, path)


def process_identity(pid):
    # Compare Linux process start time and boot ID before reattaching after a restart.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        if stat[0] != "Z":
            return [pid, stat[19], Path("/proc/sys/kernel/random/boot_id").read_text().strip()]
    except (OSError, IndexError):
        pass
    return None


def find_detached_driver(folder, orca):
    """Recover the narrow crash window between spawning the driver and recording its PID."""
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            pid = int(proc.name)
            if (os.getpgid(pid) == pid and (proc / "cwd").samefile(folder)
                    and (proc / "exe").samefile(orca)):
                return process_identity(pid)
        except (ValueError, OSError):
            continue
    return None


def job_environment(orca):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCA_WORKER_", "ORBIT_"))}
    env.update(OMP_NUM_THREADS="1", MKL_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1",
               OMPI_MCA_hwloc_base_binding_policy="none")
    for key in ("PATH", "LD_LIBRARY_PATH"):
        env[key] = os.pathsep.join(filter(None, (str(orca.parent), env.get(key))))
    return env


NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError)
ARTIFACTS = {"output": "job.out", "xyz": "job.xyz", "trajectory": "job_trj.xyz", "gbw": "job.gbw"}


class Run(threading.Thread):
    """The run outlives a network outage. A pending record survives worker restarts."""

    def __init__(self, options, hub, stop, folder, state, source=None):
        super().__init__(daemon=True)
        self.options, self.hub, self.stop = options, hub, stop
        self.folder, self.state, self.source = folder, state, source
        self.pending = folder / "pending.json"
        self.output = folder / ARTIFACTS["output"]
        self.key = {k: state[k] for k in ("id", "lease")}
        self.cancel = threading.Event()
        self.process = None
        self.protocol2 = state.get("protocol") == 2
        self.summary = None

    def persist(self, **values):
        self.state.update(values)
        save_state(self.pending, self.state)

    def launch(self):
        source = prepare_input(self.source, self.state["cores"], self.state["memory"])
        (self.folder / "job.inp").write_text(source, encoding="utf-8")
        # Persist intent before Popen. A recovered 'launching' journal may reattach
        # to an existing process but must never issue a second launch.
        self.state.pop("source", None)
        self.persist(phase="launching")
        with self.output.open("xb") as stream:
            self.process = subprocess.Popen(
                [str(self.options.orca), "job.inp"], cwd=self.folder,
                env=job_environment(self.options.orca), stdin=subprocess.DEVNULL,
                stdout=stream, stderr=subprocess.STDOUT, start_new_session=True,
            )
        self.persist(phase="running", identity=process_identity(self.process.pid))

    def alive(self):
        if self.process is not None:
            return self.process.poll() is None
        identity = self.state.get("identity")
        return bool(identity and identity == process_identity(identity[0]))

    def terminate(self):
        if not self.alive():
            return
        self.persist(cancelled=True)
        pid = self.process.pid if self.process else self.state["identity"][0]
        try:
            os.killpg(pid, signal.SIGTERM)
            for _ in range(50):
                if not self.alive():
                    break
                time.sleep(0.1)
            # A child may survive even when the ORCA driver exited on SIGTERM.
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        if self.process:
            self.process.wait(timeout=5)

    def monitor(self):
        while self.alive():
            if self.cancel.is_set() or self.state.get("cancelled"):
                self.terminate()
                break
            if self.stop.is_set():
                return
            try:
                reply = self.hub.post("progress", {**self.key, "tail": tail(self.output)})
                if reply.get("cancel"):
                    self.cancel.set()
                    continue
            except NETWORK_ERRORS as exc:
                logging.warning("%s progress: %s", self.key["id"], exc)
            self.cancel.wait(2)
        if self.process:
            self.persist(exit=self.process.returncode)

    def summarize(self):
        result, parse_error = _scan_output(self.output)
        error = self.state.get("error", "")
        if self.state.get("cancelled"):
            status = "cancelled"
        elif error or self.state.get("exit") or parse_error:
            status = "failed"
            error = error or parse_error or "ORCA 비정상 종료"
            if self.state.get("exit"):
                error += f" · exit {self.state['exit']}"
        else:
            status = "completed"
        return {**self.key, "status": status, "result": result, "tail": tail(self.output), "error": error}

    def upload_artifacts(self):
        warnings, failures = [], []
        uploaded = self.state.get("uploaded", [])
        for label, name in ARTIFACTS.items():
            if self.stop.is_set():
                return None
            path = self.folder / name
            if label in uploaded:
                continue
            if not path.is_file() or path.is_symlink() or not path.stat().st_size:
                if label in self.state.get("artifacts", []):
                    warnings.append(f"{name} · 워커 원본 파일 누락")
                continue
            try:
                if (path.stat().st_size > self.options.max_file_mb * 1024**2
                        or not self.hub.upload(self.key, label, path)):
                    warnings.append(f"{name} 업로드 제한 초과 · 워커 보관")
                else:
                    uploaded.append(label)
                    self.persist(uploaded=uploaded)
            except NETWORK_ERRORS as exc:
                # Still attempt the smaller files if the output or trajectory failed.
                failures.append(exc)
        if failures:
            raise failures[0]
        return warnings

    def report(self):
        if self.state.get("phase") != "uploading":
            if self.summary is None:
                self.summary = self.summarize()
            if self.protocol2:
                files = [k for k, name in ARTIFACTS.items() if (self.folder / name).is_file()]
                self.hub.post("computed", self.summary)
                self.persist(phase="uploading", finalStatus=self.summary["status"], artifacts=files)
                self.summary = None
        warnings = self.upload_artifacts()
        if warnings is None:
            return
        if self.protocol2:
            status = self.state["finalStatus"]
            self.hub.post("finish", {**self.key, "protocol": 2, "warning": "\n".join(warnings)})
        else:
            status = self.summary["status"]
            error = "\n".join(filter(None, [self.summary["error"], *warnings]))
            self.hub.post("finish", {**self.summary, "error": error})
        logging.info("%s %s", self.key["id"], status)
        self.pending.rename(self.folder / "reported.json")

    def retry(self, label, action):
        delay = 1
        while not self.stop.is_set():
            try:
                return action()
            except NETWORK_ERRORS as exc:
                logging.warning("%s %s: %s", self.key["id"], label, exc)
                self.stop.wait(delay)
                delay = min(delay * 2, 30)

    def run(self):
        try:
            phase = self.state.get("phase")
            if phase == "reserved":
                # The hub can safely reassign an expired reservation until this
                # acknowledgement is committed. A lost response is safe to retry.
                ack = self.retry("start", lambda: self.hub.post("start", self.key))
                if self.stop.is_set():
                    return
                if not ack or not ack.get("ok"):
                    raise LeaseExpired()
                if ack.get("cancel") or self.cancel.is_set():
                    self.persist(cancelled=True)
                else:
                    self.source = self.state["source"]
            elif phase == "launching" and not self.state.get("identity"):
                self.persist(identity=find_detached_driver(self.folder, self.options.orca))
            if self.source is not None and not self.state.get("error") and not self.state.get("cancelled"):
                try:
                    self.launch()
                except (ValueError, OSError) as exc:
                    if self.process is None:
                        self.persist(error=str(exc), phase="failed")
                    else:
                        logging.warning("%s PID journal: %s", self.key["id"], exc)
            if phase != "uploading":
                self.monitor()
            self.retry("result", self.report)
        except LeaseExpired:
            self.terminate()
            logging.warning("%s stale lease", self.key["id"])
            self.pending.rename(self.folder / "expired.json")


def valid_key(state):
    return all(isinstance(state.get(k), str) and re.fullmatch("[0-9a-f]{32}", state[k])
               for k in ("id", "lease"))


def available_memory():
    """Current conservative budget for new work, independently of reservations."""
    try:
        info = Path("/proc/meminfo").read_text()
        match = re.search(r"^MemAvailable:\s+(\d+)\s+kB", info, re.M)
        if match:
            return int(match[1]) * 3 // 4096
    except OSError:
        pass
    return None


def run_worker(options, hub, stop):
    root = options.workdir
    identity = root / "worker.id"
    if not identity.exists():
        identity.write_text(uuid.uuid4().hex)
    metadata = dict(workerId=uuid.UUID(identity.read_text().strip()).hex, name=options.name, protocol=2,
                    cores=options.cores, memory=options.memory, version=options.version)
    active = {}
    for pending in root.glob("*/pending.json"):
        if pending.parent.is_symlink() or pending.is_symlink():
            continue
        state = json.loads(pending.read_text(encoding="utf-8"))
        if state.get("hub") != options.hub or not valid_key(state):
            raise SystemExit(f"미전송 작업 확인 필요 · {pending}")
        run = Run(options, hub, stop, pending.parent, state)
        active[state["id"]] = run
        run.start()
    logging.info("%s · ORCA %s · %s CPU · %s MB · %s", options.name, options.version,
                 options.cores, options.memory, options.hub)
    while not stop.is_set():
        active = {job_id: run for job_id, run in active.items() if run.is_alive()}
        try:
            reply = hub.post("poll", {**metadata, "active": list(active),"freeMemory":available_memory()})
        except NETWORK_ERRORS as exc:
            logging.warning("poll: %s", exc)
            stop.wait(3)
            continue
        for job_id in reply.get("cancel", []):
            if job_id in active:
                active[job_id].cancel.set()
        job = reply.get("job")
        if job and valid_key(job) and job["id"] not in active:
            folder = root / f"{job['id']}-{uuid.uuid4().hex[:8]}"
            folder.mkdir(mode=0o700)
            state = dict(hub=options.hub, **{k: job[k] for k in ("id", "lease", "cores", "memory")})
            if job.get("protocol") == 2:
                state.update(protocol=2, phase="reserved", source=job["input"])
            for resource in ("cores", "memory"):
                reserved = sum(r.state[resource] for r in active.values() if r.alive())
                if not 1 <= job[resource] <= getattr(options, resource) - reserved:
                    state["error"] = f"워커 가용 자원 초과 · {resource}"
            run = Run(options, hub, stop, folder, state, job["input"])
            run.persist()
            active[job["id"]] = run
            run.start()
            logging.info("%s assigned · %s", job["id"], folder)
        stop.wait(0.5 if job else 2)
    deadline = time.monotonic() + 3
    for run in active.values():
        run.join(timeout=max(0, deadline - time.monotonic()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hub", default="http://127.0.0.1:7842")
    parser.add_argument("--token-file", type=Path, default=Path("data/worker.token"))
    parser.add_argument("--name", default=socket.gethostname())
    parser.add_argument("--cores", type=int)
    parser.add_argument("--memory", type=int, help="Total MaxCore budget in MB")
    parser.add_argument("--orca", default=shutil.which("orca"))
    parser.add_argument("--workdir", type=Path, default=Path.home() / ".local/share/orbit/runs")
    parser.add_argument("--max-file-mb", type=int, default=512)
    options = parser.parse_args()
    if not hasattr(os, "sched_getaffinity") or not Path("/proc/meminfo").exists():
        parser.error("Linux 또는 WSL에서 실행")
    import fcntl

    if not options.orca or not Path(options.orca).is_file() or not os.access(options.orca, os.X_OK):
        parser.error("ORCA 실행 파일 미발견 · --orca /path/to/orca")
    options.orca = Path(options.orca).resolve()
    version = re.search(r"orca[_-]?(\d+)[._](\d+)[._](\d+)", str(options.orca), re.I)
    options.version = ".".join(version.groups()) if version else "unknown"
    available = int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) // 1024
    cpu_count = len(os.sched_getaffinity(0))
    options.cores = min(cpu_count, options.cores if options.cores is not None else cpu_count)
    budget = available * 3 // 4
    options.memory = min(options.memory if options.memory is not None else budget, budget)
    if min(options.cores, options.memory, options.max_file_mb) < 1:
        parser.error("CPU·메모리·업로드 제한량은 양의 정수 필요")
    token = os.getenv("ORCA_WORKER_TOKEN")
    if not token:
        if not options.token_file.is_file():
            parser.error("워커 토큰 미발견 · --token-file 또는 ORCA_WORKER_TOKEN")
        token = options.token_file.read_text(encoding="utf-8-sig").strip()
    if not token:
        parser.error("워커 토큰 누락")
    options.hub = options.hub.rstrip("/")
    hub = Hub(options.hub, token)
    os.umask(0o077)
    options.workdir = options.workdir.expanduser().resolve()
    options.workdir.mkdir(mode=0o700, parents=True, exist_ok=True)
    logging.basicConfig(format="%(asctime)s %(message)s", level=logging.INFO)
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with (options.workdir / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            parser.error("동일 작업 디렉터리의 워커 실행 중")
        run_worker(options, hub, stop)


if __name__ == "__main__":
    main()
