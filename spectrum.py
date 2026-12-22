"""Read ORCA thermochemistry and IR sticks from a completed job's output."""
from pathlib import Path
import re
from io import BytesIO

from worker import NUMBER, _float

MAX_BYTES = 8 * 1024 * 1024
MAX_MODES = 30000
_LINE = re.compile(rf"^(\d+)\s*:\s*({NUMBER})\s+({NUMBER})\s+({NUMBER})\s+")
_VALUE = re.compile(rf"^([A-Za-z ]+?)\s+(?:\.\.\.\s+)?({NUMBER})\s+(Eh|K|atm)(?:\s|$)",re.I)
_UNITS = {
    ("temperature","k"): "temperature",
    ("pressure","atm"): "pressure",
    ("electronic energy","eh"): "electronic",
    ("zero point energy","eh"): "zpe",
    ("total thermal energy","eh"): "thermal",
    ("total enthalpy","eh"): "enthalpy",
    ("final entropy term","eh"): "ts",
    ("final gibbs free energy","eh"): "gibbs",
}


def analyze_output(path:Path):
    if not path.is_file() or path.is_symlink():
        return {"ir": [], "thermo": [], "limited": False}
    skipped = max(0, path.stat().st_size - MAX_BYTES)
    with path.open("rb") as stream:
        stream.seek(skipped)
        content=stream.read(MAX_BYTES)
    # Do not guess units or column mapping for output variants.
    ir=[]
    thermo=[]
    header=0
    block=None
    limited=bool(skipped)
    for i,raw in enumerate(BytesIO(content)):
        if (skipped and i==0) or len(raw)>8192:
            continue
        line=raw.strip().decode("utf-8","replace")
        if not line or line.startswith("|"):
            continue
        upper=line.upper()
        if upper.startswith("PROGRAM VERSION ") or upper=="VIBRATIONAL FREQUENCIES":
            ir.clear()
            thermo.clear()
            header=0
            block=None
            limited=False
        elif upper=="IR SPECTRUM":
            ir.clear()
            header=1
        elif upper.startswith("THERMOCHEMISTRY AT "):
            header=0
            block={}
            thermo.append(block)
            if len(thermo)>64:
                thermo.pop(0)
                limited=True
        elif header:
            if line.startswith("-") and not line.strip("-"):
                continue
            if header==1 and upper.split()[:4]==["MODE","FREQ","EPS","INT"]:
                header=2
            elif header==2 and re.search(r"cm(?:\*\*|\^)-1",line) and "km/mol" in line:
                header=3
            elif header==3 and (row:=_LINE.match(line+" ")) and len(row[1])<=6:
                freq,intensity = _float(row[2]),_float(row[4])
                if len(ir)>=MAX_MODES:
                    limited=True
                elif freq is not None and intensity is not None and intensity>=0:
                    ir.append([int(row[1]),freq,intensity])
            else:
                header=0
        elif block is not None and (match:=_VALUE.match(line)):
            key=_UNITS.get((match[1].lower(),match[3].lower()))
            if key and (n:=_float(match[2])) is not None:
                block[key]=n
    return {"ir":ir, "thermo":[row for row in thermo if row], "limited":limited}
