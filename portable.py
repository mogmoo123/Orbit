"""Portable ORCA input trees. ZIP entries stay in memory, never on disk."""
from __future__ import annotations

from collections import deque
from io import BytesIO
import re
import stat
import struct
import unicodedata
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

LIMIT = 25 * 1024**2
MAX_ENTRIES = 1000
MAX_INPUT = 1_000_000
_SIZE = "ZIP 압축·해제 용량 각각 25 MiB 이하 필요"
_COUNT = "ZIP 파일·폴더 합계 1,000개 이하 필요"
_INPUT = "입력 파일당 최대 1 MB · UTF-8 텍스트 필요"
_PATH = "ZIP 파일·폴더 이름 또는 경로 확인 필요"
_DUPLICATE = "동일 이름의 파일·폴더 존재 · 대소문자와 유니코드 표기 확인 필요"
_DEVICE = re.compile(r"^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])$", re.I)


def _key(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def _check_name(value: str, *, file=False) -> None:
    if (not isinstance(value, str) or not value or not value.isprintable()
            or value != value.strip() or value.endswith(".")
            or re.search(r'[\\/:*?"<>|]', value)
            or _DEVICE.fullmatch(value.partition(".")[0].rstrip())):
        raise ValueError(_PATH)
    # Store.edit can append ".inp" after validating the 100-character stem.
    auto_suffix = (file and value.endswith(".inp") and not value[:-4].lower().endswith(".inp")
                   and value[:-4] == value[:-4].rstrip())
    if len(value) > (104 if auto_suffix else 100) or len(value.encode()) > 255:
        raise ValueError(_PATH)


def _register(nodes, parts: tuple[str, ...], folder: bool) -> None:
    """Count implicit folders too. A common prefix must have one spelling."""
    if len(parts) > 128 or len("/".join(parts).encode()) > 4096:
        raise ValueError(_PATH)
    key = ()
    for i, part in enumerate(parts, start=1):
        explicit = i == len(parts)
        directory = not explicit or folder
        _check_name(part, file=not directory)
        key += (_key(part),)
        old = nodes.get(key)
        if old:
            if (old[0] != part or not directory or not old[1] or (explicit and old[2])):
                raise ValueError(_DUPLICATE)
            if not explicit:
                continue
        nodes[key] = (part, directory, explicit)
        if len(nodes) > MAX_ENTRIES:
            raise ValueError(_COUNT)


def _check_parent(db, parent) -> None:
    if parent is not None and (not isinstance(parent, str) or not db.execute(
            "SELECT 1 FROM tree WHERE id=? AND kind='branch'", (parent,)).fetchone()):
        raise ValueError("대상 브랜치 확인 필요")


def _member_path(info) -> tuple[str, ...]:
    raw = info.orig_filename
    if not raw or not info.filename or "\0" in raw or "\\" in raw:
        raise ValueError(_PATH)
    name = info.filename
    # Some Linux ZIP tools store UTF-8 without setting the language flag.
    # Only reinterpret zipfile's legacy CP437 fallback, never a Unicode extra field.
    if name == raw and not info.flag_bits & 0x800 and not raw.isascii():
        encoded = raw.encode("cp437")
        try:
            name = encoded.decode("utf-8")
        except UnicodeDecodeError:
            # Older Korean Windows archives may contain CP949 names.
            try:
                candidate = encoded.decode("cp949")
            except UnicodeDecodeError:
                candidate = ""
            if re.search("[가-힣]", candidate):
                name = candidate
    return tuple(name.removesuffix("/").split("/"))


def export_tree(db, root_id: str | None = None) -> bytes:
    """Back up the current input snapshots beneath root_id, omitting root_id itself."""
    _check_parent(db, root_id)
    output = BytesIO()
    nodes = {}
    total = 0
    branches = deque([(root_id, ())])
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        while branches:
            parent, prefix = branches.popleft()
            entries = db.execute("""SELECT id,name,kind FROM tree WHERE parent IS ?
                AND (kind='branch' OR (kind='file' AND lower(substr(name,-4))='.inp'))
                ORDER BY rowid""", (parent,))
            empty = True
            for ident, name, kind in entries:
                empty = False
                parts = prefix + (name,)
                _register(nodes, parts, kind == "branch")
                if kind == "branch":
                    branches.append((ident, parts))
                    continue
                text = db.execute("SELECT input FROM tree WHERE id=?", (ident,)).fetchone()[0]
                if not isinstance(text, str) or "\0" in text:
                    raise ValueError(_INPUT)
                content = text.encode("utf-8")
                if len(content) > MAX_INPUT:
                    raise ValueError(_INPUT)
                total += len(content)
                if total > LIMIT:
                    raise ValueError(_SIZE)
                archive.writestr("/".join(parts), content)
            if empty and prefix:
                archive.writestr("/".join(prefix) + "/", b"")
    if output.tell() > LIMIT:
        raise ValueError(_SIZE)
    return output.getvalue()


def _read(content: bytes):
    if not isinstance(content, bytes):
        raise ValueError("ZIP 형식 확인 필요")
    if len(content) > LIMIT:
        raise ValueError(_SIZE)
    # Bound central-directory allocation before zipfile constructs its ZipInfos.
    if content.count(b"PK\x01\x02") > MAX_ENTRIES:
        raise ValueError(_COUNT)
    nodes, plan = {}, {}
    total = skipped = 0
    with ZipFile(BytesIO(content)) as archive:
        members = archive.infolist()
        if len(members) > MAX_ENTRIES:
            raise ValueError(_COUNT)
        for info in members:
            total += info.file_size
            if total > LIMIT:
                raise ValueError(_SIZE)
            parts = _member_path(info)
            directory = info.is_dir()
            file_type = stat.S_IFMT(info.external_attr >> 16)
            if (info.flag_bits & 1
                    or file_type not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                    or (directory and info.file_size)):
                raise ValueError("ZIP 링크·특수 파일·암호화 항목 미지원")
            _register(nodes, parts, directory)
            if not directory and not parts[-1].lower().endswith(".inp"):
                skipped += 1
                continue
            for i in range(1, len(parts)):
                plan.setdefault(parts[:i], None)
            if directory:
                plan[parts] = None
                continue
            if info.compress_type not in (ZIP_STORED, ZIP_DEFLATED):
                raise ValueError("ZIP 압축 방식 · 저장 또는 Deflate 필요")
            if info.file_size > MAX_INPUT:
                raise ValueError(_INPUT)
            with archive.open(info) as source:
                data = source.read(MAX_INPUT + 1)
            if len(data) != info.file_size or b"\0" in data:
                raise ValueError(_INPUT)
            try:
                plan[parts] = data.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError(_INPUT) from None
    return plan, skipped


def import_tree(store, db, *, name: str, parent: str | None, content: bytes) -> dict:
    """Create a fresh branch in the caller's transaction. Never enqueue a job."""
    _check_parent(db, parent)
    _check_name(name)
    if any(_key(row[0]) == _key(name) for row in db.execute("SELECT name FROM tree WHERE parent IS ?", (parent,))):
        raise ValueError(_DUPLICATE)
    try:
        plan, skipped = _read(content)
    except (BadZipFile, EOFError, OSError, RuntimeError, UnicodeError, struct.error, zlib.error):
        raise ValueError("ZIP 형식·무결성 확인 필요") from None

    root = store.edit(db, dict(kind="branch", name=name, parent=parent))["id"]
    branches = {(): root}
    count, first = 0, None
    for parts, text in plan.items():
        target = branches[parts[:-1]]
        filename = parts[-1]
        if text is None:
            branches[parts] = store.edit(db, dict(kind="branch", name=filename, parent=target))["id"]
        else:
            if len(filename) > 100:
                filename = filename[:-4]
            doc = store.edit(db, dict(kind="file", name=filename, input=text, parent=target))
            first = first or doc["id"]
            count += 1
    return {"id": root, "first": first, "count": count, "skipped": skipped}
