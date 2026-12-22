"""Windows DPAPI via WSL interop. Secrets stay out of subprocess arguments."""
import base64
from pathlib import Path
import subprocess

POWERSHELL=Path("/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe")
PREFIX="dpapi-v1:"
ENABLED=POWERSHELL.is_file() and Path("/proc/sys/fs/binfmt_misc/WSLInterop").exists()


def transform(data, inverse=False):
    operation="Unprotect" if inverse else "Protect"
    script=(
        "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Security; "
        "$raw=[Convert]::FromBase64String([Console]::ReadLine()); "
        f"$out=[Security.Cryptography.ProtectedData]::{operation}($raw,$null,'CurrentUser'); "
        "[Console]::WriteLine([Convert]::ToBase64String($out))")
    try:
        proc=subprocess.run([str(POWERSHELL),"-NoProfile","-NonInteractive","-Command",script],
                            input=base64.b64encode(data)+b"\n", capture_output=True, timeout=8,check=True)
        return base64.b64decode(proc.stdout.strip(),validate=True)
    except (OSError,subprocess.SubprocessError,ValueError):
        raise ValueError("Windows DPAPI 처리 실패 · WSL 연동 및 Windows 계정 확인 필요") from None


def seal(text):
    if ENABLED and text:
        return PREFIX+base64.b64encode(transform(text.encode("utf-8"))).decode("ascii")
    return text


def read(text):
    if not text.startswith(PREFIX):
        return text
    if not ENABLED:
        raise ValueError("인증 정보 잠김 · 허브 PC의 Windows 계정 필요")
    return transform(base64.b64decode(text[len(PREFIX):]),True).decode("utf-8")
