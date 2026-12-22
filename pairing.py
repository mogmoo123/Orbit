"""Single-use pairing codes and individually revocable browser credentials."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time


class Pairing:
    def __init__(self, root: Path):
        self._path = Path(root) / "paired-devices.json"
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._code = None
        if self._path.is_symlink():
            raise ValueError("기기 목록 파일 경로 확인 필요")
        self._devices = json.loads(self._path.read_text("utf-8")) if self._path.exists() else {}

    def _save(self, devices):
        # NamedTemporaryFile uses 0600 on Linux. Replace only after a complete write.
        temp = tempfile.NamedTemporaryFile(dir=self._path.parent, mode="w", encoding="utf-8", delete=False)
        try:
            with temp:
                json.dump(devices, temp, ensure_ascii=False)
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp.name, self._path)
            self._devices = devices
        finally:
            Path(temp.name).unlink(missing_ok=True)

    def issue(self) -> dict:
        with self._lock:
            self._code = f"{secrets.randbelow(100_000_000):08d}"
            self._expires = time.time() + 120
            self._deadline = time.monotonic() + 120
            self._attempts = 5
            return {"code": self._code, "expires": self._expires}

    def redeem(self, code: str, name: str) -> dict:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 80 or not name.isprintable():
            raise ValueError("기기 이름 확인 필요 · 1~80자")
        with self._lock:
            if not self._code or time.monotonic() >= self._deadline or time.time() >= self._expires:
                self._code = None
                raise ValueError("연결 코드 만료 · 허브에서 새 코드 발급 필요")
            if (not isinstance(code, str) or not re.fullmatch("[0-9]{8}", code)
                    or not secrets.compare_digest(code, self._code)):
                self._attempts -= 1
                if self._attempts == 0:
                    self._code = None
                    raise ValueError("연결 코드 5회 오류 · 새 코드 발급 필요")
                raise ValueError("연결 코드 확인 필요")
            if len(self._devices) >= 64:
                raise ValueError("등록 기기 한도 64대 · 미사용 기기 해제 필요")
            token = secrets.token_urlsafe(32)
            ident = secrets.token_hex(16)
            row = {"name": name.strip(), "created": time.time(), "digest": hashlib.sha256(token.encode()).hexdigest()}
            self._save({**self._devices, ident: row})
            self._code = None
            return {"token": token, "id": ident}

    def list_devices(self) -> list[dict]:
        with self._lock:
            return [{"id": ident, "name": row["name"], "created": row["created"]}
                    for ident, row in self._devices.items()]

    def revoke(self, id: str) -> None:
        with self._lock:
            if not isinstance(id, str) or id not in self._devices:
                raise ValueError("등록된 기기 없음")
            self._save({key: row for key, row in self._devices.items() if key != id})

    def authorized(self, token: str) -> bool:
        if not isinstance(token, str) or not re.fullmatch("[A-Za-z0-9_-]{43}", token):
            return False
        digest = hashlib.sha256(token.encode()).hexdigest()
        with self._lock:
            return any(secrets.compare_digest(row["digest"], digest) for row in self._devices.values())
