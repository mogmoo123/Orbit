"""Read only Orbit's endurance logs. Exit early on errors, stale output, or the requested milestone."""
import argparse
from pathlib import Path
import json
import time

parser=argparse.ArgumentParser()
parser.add_argument('--long',type=Path,default=Path('.check/long_run.log'))
parser.add_argument('--batch',type=Path,default=Path('.check/soak2.log'))
parser.add_argument('--suite',type=Path,default=Path('.check/endurance2.log'))
parser.add_argument('--until',type=float,required=True)
parser.add_argument('--restores',type=int,default=4)
parser.add_argument('--after',type=int,default=4)
options=parser.parse_args()


def read(path, seconds):
    if time.time()-path.stat().st_mtime>seconds:
        raise RuntimeError("Stale log: "+str(path))
    lines=path.read_text(encoding="utf-8").splitlines(keepends=True)
    return [json.loads(line) for line in lines if line.endswith("\n") and not line.startswith("PASS")]


while True:
    batch=read(options.batch,190)
    suite=read(options.suite,620)
    trial=read(options.long,180)
    failed=[row for row in suite if row["iteration"]>options.after and not row["passed"]]
    if failed:
        raise AssertionError(failed[-1]["error"][-600:])
    if trial[-1]["event"]=="failed":
        raise RuntimeError(trial[-1])
    restores=sum(row["event"]=="hub_restored" for row in trial)
    if time.time()>=options.until or restores>=options.restores or trial[-1]["event"]=="passed":
        print(json.dumps(dict(latest=trial[-1],reconnections=restores,
                  registered=batch[-1]["registered"],suites=len(suite),
                  passed_since_fix=sum(row["iteration"]>options.after for row in suite))))
        break
    time.sleep(min(12,max(0.2,options.until-time.time())))
