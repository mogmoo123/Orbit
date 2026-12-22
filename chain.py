"""Validate an optional ORCA Opt → follow-up geometry transfer.

This only accepts plain inline Cartesian blocks. Never use a filename, job
directory, title or comment from a worker as part of the new ORCA input.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from worker import _code, _valid_atom, input_resources, prepare_input

_LIMIT = 1_000_000
_ELEMENTS = frozenset("""
H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr
Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu
Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db
Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og
""".split())
_HEADER = re.compile(r"\*[ \t]*xyz[ \t]+[+-]?[0-9]+[ \t]+0*[1-9][0-9]*", re.I | re.ASCII)
_BAD_UNIT = re.compile(r"\bbohrs?\b", re.I)
_OPT = frozenset("opt crudeopt sloppyopt looseopt normalopt tightopt verytightopt copt optts l-opt".split())
_SHAPE = "좌표 연계 · 단일 * xyz 전하 다중도 블록 필요"
_MATCH = "좌표 연계 · 원소·원자 수·순서 불일치"


@dataclass(frozen=True)
class _Block:
    prefix: str
    suffix: str
    newline: str
    symbols: list[str]


def _text(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("좌표 연계 · 입력 또는 XYZ 누락")
    try:
        size = len(value.encode("utf-8"))
    except UnicodeError:
        raise ValueError("좌표 연계 · UTF-8 형식 확인 필요") from None
    if size > _LIMIT:
        raise ValueError("좌표 연계 · 1 MB 초과")
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\x85\u2028\u2029]", value):
        raise ValueError("좌표 연계 · 제어 문자 제거 필요")
    return value


def _symbols(rows: list[str]) -> list[str]:
    if not rows:
        raise ValueError("좌표 연계 · 빈 좌표 블록")
    symbols = []
    for row in rows:
        if not row.isascii() or not _valid_atom(row):
            raise ValueError("좌표 연계 · 주석·추가 설정 없는 원소 기호와 유한한 XYZ 좌표 3열 필요")
        symbol = row.split(None, 1)[0].capitalize()
        if symbol not in _ELEMENTS:
            raise ValueError("좌표 연계 · 원소 기호 확인 필요")
        symbols.append(symbol)
    return symbols


def _optimization(code: str) -> bool:
    for line in code.lower().splitlines():
        line = line.strip()
        if line.startswith("!") and _OPT.intersection(line[1:].split()):
            return True
    # ORCA 7 also permits %method RunTyp Opt (or RunTyp=Geom) end.
    for block in code.lower().split("%")[1:]:
        if re.match(r"\s*method\b", block):
            body = re.split(r"\bend\b", block, maxsplit=1)[0]
            if re.search(r"\bruntyp(?:\s*=\s*|\s+)(?:opt|geom)\b", body):
                return True
    return False


def _block(source: str, *, parent: bool = False) -> _Block:
    _text(source)
    # Keep the single-job, self-contained input restrictions used by all workers.
    cores, memory = input_resources(source)
    prepare_input(source, cores or 1, (cores or 1) * (memory or 1))
    code = _code(source.lstrip("\ufeff"))
    if re.search(r"%\s*coords\b", code, re.I) or _BAD_UNIT.search(code):
        raise ValueError("좌표 연계 · Å 단위의 인라인 XYZ만 지원")
    if parent and not _optimization(code):
        raise ValueError("좌표 연계 · 선행 계산에 Opt 키워드 필요")
    clean = code.splitlines()
    marks = [i for i, line in enumerate(clean) if line.lstrip().startswith("*")]
    if len(marks) != 2:
        raise ValueError(_SHAPE)
    start, end = marks
    if not _HEADER.fullmatch(clean[start].strip()) or clean[end].strip() != "*":
        raise ValueError(_SHAPE)
    lines = source.splitlines(keepends=True)
    rows = [line.strip() for line in lines[start + 1:end] if line.strip()]
    newline = lines[start][len(lines[start].rstrip("\r\n")):]
    # Header, charge, multiplicity, block terminator and remaining directives
    # are preserved byte-for-byte, including the child's line ending style.
    return _Block("".join(lines[:start + 1]), "".join(lines[end:]), newline, _symbols(rows))


def validate_pair(parent_input: str, child_input: str) -> None:
    """Check the two submitted snapshots before waiting on the parent job."""
    if _block(parent_input, parent=True).symbols != _block(child_input).symbols:
        raise ValueError(_MATCH)


def inherit_geometry(child_input: str, result: dict) -> str:
    """Return a new execution snapshot only for a converged, matching XYZ."""
    if not isinstance(result, dict) or result.get("converged") is not True:
        raise ValueError("좌표 연계 · 선행 구조 최적화 수렴 확인 필요")
    child = _block(child_input)
    lines = _text(result.get("xyz")).lstrip("\ufeff").strip().splitlines()
    if (len(lines) < 3 or not re.fullmatch(r"[0-9]{1,7}", lines[0].strip())
            or int(lines[0]) != len(lines) - 2 or _BAD_UNIT.search(lines[1])):
        raise ValueError("좌표 연계 · 원자 수·주석 행을 포함한 단일 XYZ 구조(Å) 필요")
    rows = lines[2:]
    if child.symbols != _symbols(rows):
        raise ValueError(_MATCH)
    # The XYZ title is untrusted and deliberately excluded. Keep numeric
    # precision from ORCA, without round-tripping coordinates through floats.
    return _text(child.prefix + child.newline.join(rows) + child.newline + child.suffix)
