"""Interactive Orbit Worker installation for Linux and WSL. Requires Python 3.10+."""

import argparse
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import warnings


SOURCE = Path(__file__).resolve().parent
HOME = Path.home() / ".local/share/orbit-worker"
CONFIG = HOME / "config.json"
TOKEN = HOME / "worker.token"
RUNS = HOME / "runs"


class SetupError(Exception):
    pass


def ask(label, default=""):
    hint = f" [{default}]" if default else ""
    return input(f"{label}{hint} › ").strip() or default


def yes(label):
    return ask(label + " (Y/n)", "Y").lower() in ("y", "yes", "예", "네")


def hub_url(raw):
    try:
        url = urlsplit(raw)
        if (url.scheme == "https" and url.hostname and url.username is None
                and url.path in ("", "/") and not url.query and not url.fragment
                and url.port != 0 and re.fullmatch(r"[a-zA-Z0-9.:\[\]-]+", url.netloc)):
            return f"https://{url.netloc.lower()}"
    except ValueError:
        pass
    raise SetupError("허브 주소 형식 오류 · https://호스트명 또는 https://호스트명:포트")


def probe(hub, token=None):
    # No redirects. Verify TLS and the Orbit health response before requesting a secret.
    conn = http.client.HTTPSConnection(urlsplit(hub).netloc, timeout=10)
    try:
        if token is None:
            conn.request("GET", "/api/health")
        else:
            conn.request("POST", "/api/worker/check", b"{}", {
                "Authorization": f"Bearer {token}", "Content-Type": "application/json",
            })
        response = conn.getresponse()
        if token is not None and response.status in (401, 403):
            raise SetupError("워커 키 불일치 · 메인 PC의 워커 키 확인")
        if response.status != 200:
            raise SetupError(f"허브 응답 오류 · HTTP {response.status} · 주소·허브 버전 확인")
        data = json.loads(response.read(4096))
        if (not isinstance(data, dict) or data.get("ok") is not True
                or (token is None and data.get("app") != "Orbit")):
            raise SetupError("Orbit 허브 응답 확인 실패")
    except ssl.SSLCertVerificationError:
        raise SetupError("HTTPS 인증서 검증 실패 · 호스트명·시스템 시간·인증서 확인") from None
    except (OSError, http.client.HTTPException, ValueError):
        raise SetupError("허브 연결 실패 · 메인 PC·Tailscale 연결·HTTPS 주소 확인") from None
    finally:
        conn.close()


def read_key():
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            key = getpass.getpass("워커 키 (입력 숨김) › ").strip()
        except getpass.GetPassWarning:
            raise SetupError("입력 숨김 불가 · 대화형 터미널에서 실행 필요") from None
    if not re.fullmatch(r"[a-zA-Z0-9_-]{32,128}", key):
        raise SetupError("워커 키 형식 오류 · 메인 PC의 워커 키 복사 필요")
    return key


def orca_default():
    candidates = []
    if binary := shutil.which("orca"):
        candidates.append(Path(binary))
    for base in (Path.home(), Path("/home/user")):
        candidates.extend(sorted((base / "apps").glob("orca*/*/orca"), reverse=True))
    for path in candidates:
        # Distinguish ORCA from the Linux screen reader of the same name.
        path = path.resolve()
        if path.is_file() and os.access(path, os.X_OK) and any(
            path.with_name(module).is_file() for module in ("orca_leanscf", "orca_scf", "orca_2mkl")
        ):
            return str(path)
    return ""


def executable(raw):
    path = Path(raw).expanduser()
    if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
        raise SetupError("ORCA 실행 파일 확인 필요 · 예시 /opt/orca/orca")
    return str(path.resolve())


def budget(field, maximum):
    while True:
        raw = ask(f"{field} 상한 (1~{maximum}, Enter 자동)")
        if not raw:
            return None
        if re.fullmatch(r"[0-9]{1,8}", raw) and 1 <= int(raw) <= maximum:
            return int(raw)


def write_private(path, content):
    with tempfile.NamedTemporaryFile(dir=HOME, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def desktop_shortcut():
    # Static PowerShell only. No user input, host name, paths or tokens in this command.
    command = r"""
        $ErrorActionPreference = 'Stop'
        $desktop = [Environment]::GetFolderPath('DesktopDirectory')
        $path = Join-Path $desktop 'Orbit Worker.lnk'
        if (Test-Path -LiteralPath $path) { exit 2 }
        $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
        $link.TargetPath = Join-Path $env:SystemRoot 'System32\wsl.exe'
        $link.WorkingDirectory = $env:USERPROFILE
        $link.Arguments = '--exec bash -lic ' + [char]34 + 'exec python3 -I ~/.local/share/orbit-worker/setup_worker.py --start' + [char]34
        $link.Save()
    """
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=15)
        if result.returncode == 0:
            print("바탕화면 바로가기 생성 · Orbit Worker")
            return
        if result.returncode == 2:
            print("기존 바로가기 유지 · Orbit Worker")
            return
    except (OSError, subprocess.TimeoutExpired):
        pass
    print("바로가기 생성 실패 · Start-Worker.cmd 실행 가능")


def start():
    if not CONFIG.is_file() or not TOKEN.is_file() or not (HOME / "worker.py").is_file():
        raise SetupError("설치 파일 누락 · 설치 프로그램 재실행 필요")
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    args = [sys.executable, "-I", str(HOME / "worker.py"), "--workdir", str(RUNS),
            "--token-file", str(TOKEN), "--hub", hub_url(config["hub"]),
            "--orca", executable(config["orca"]), "--name=" + config["name"]]
    for key in ("cores", "memory"):
        if config.get(key):
            args.extend(["--" + key, str(config[key])])
    os.environ.pop("ORCA_WORKER_TOKEN", None)
    os.chdir(HOME)
    print("워커 실행 · 창 유지 · 중지 Ctrl+C", flush=True)
    os.execv(sys.executable, args)


def setup(windows):
    import fcntl

    if not (SOURCE / "worker.py").is_file():
        raise SetupError("worker.py 누락 · ZIP 전체 압축 해제 필요")
    if HOME.is_symlink() or RUNS.is_symlink():
        raise SetupError("설치 경로 확인 필요 · 심볼릭 링크 감지")
    print("Orbit Worker · 추가 PC 설치")
    hub = hub_url(ask("메인 PC의 HTTPS 주소 (https://…ts.net)"))
    probe(hub)
    key = read_key()
    probe(hub, key)
    print("허브 인증 완료")
    orca = executable(ask("ORCA 실행 파일 절대 경로", orca_default()))
    name = ask("워커 이름", socket.gethostname())
    if len(name) > 255 or not name.isprintable():
        raise SetupError("워커 이름 확인 필요 · 255자 이내")
    cores = budget("CPU 코어 수", min(4096, len(os.sched_getaffinity(0))))
    total = int(re.search(r"MemTotal:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) // 1024
    memory = budget("총 메모리 MB", min(10_000_000, total))
    config = dict(hub=hub, orca=orca, name=name, cores=cores, memory=memory)

    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    HOME.chmod(0o700)
    RUNS.mkdir(mode=0o700, exist_ok=True)
    with (RUNS / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SetupError("기존 워커 실행 중 · Ctrl+C로 중지 후 재설치 필요") from None
        for path in RUNS.glob("*/pending.json"):
            if json.loads(path.read_text(encoding="utf-8"))["hub"] != hub:
                raise SetupError("기존 허브 전송 대기 작업 존재 · 전송 완료 후 허브 변경 가능")
        write_private(HOME / "worker.py", (SOURCE / "worker.py").read_bytes())
        write_private(HOME / "setup_worker.py", Path(__file__).read_bytes())
        write_private(TOKEN, (key + "\n").encode("ascii"))
        write_private(CONFIG, json.dumps(config, ensure_ascii=False, indent=2).encode("utf-8"))
    print(f"설치 완료 · {HOME}")
    if windows and yes("Windows 바탕화면 바로가기 생성"):
        desktop_shortcut()
    if yes("지금 워커 실행"):
        start()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--windows", action="store_true")
    parser.add_argument("--start", action="store_true")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or sys.version_info < (3, 10):
        raise SystemExit("Linux 또는 WSL · Python 3.10 이상 필요")
    os.umask(0o077)
    try:
        start() if args.start else setup(args.windows)
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("입력 중지") from None
    except SetupError as exc:
        raise SystemExit(str(exc)) from None
    except (OSError, ValueError, KeyError, TypeError):
        raise SystemExit("설치 경로·파일 권한·설정 확인 필요") from None


if __name__ == "__main__":
    main()
