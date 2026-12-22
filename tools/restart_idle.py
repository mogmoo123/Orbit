"""Stop only this project's local coordinator, and only when no work is in flight."""
from pathlib import Path
import os
import json
import urllib.request
import time
import signal
import subprocess
import sys

root=Path(__file__).resolve().parent.parent
# Leave the live process untouched when new Python sources cannot load.
subprocess.run([sys.executable, "-B", "-c", "import hub, worker, chain, spectrum, portable"], cwd=root, check=True)
service=[]
for path in Path("/proc").glob("[0-9]*"):
    try:
        argv=(path/"cmdline").read_bytes().decode(errors="replace").rstrip("\0").split("\0")
        if (len(argv)==3 and Path(argv[0]).name=="python3" and argv[1:]==["hub.py","--worker"]
                and (path/"cwd").resolve()==root and path.stat().st_uid==os.getuid()):
            service.append(path)
    except (FileNotFoundError,PermissionError,ProcessLookupError):
        continue
if not service:
    print("Orbit not running in this project.")
    raise SystemExit()
if len(service)!=1:
    raise SystemExit("Multiple hubs; leaving services alone.")
request=urllib.request.Request("http://127.0.0.1:7842/api/state",headers={"X-Orbit":"1"})
state=json.load(urllib.request.urlopen(request,timeout=5))
if any(not job["ended"] for job in state["jobs"]):
    raise SystemExit("Pending jobs; leaving hub running.")
path=service[0]
os.kill(int(path.name),signal.SIGTERM)
for _ in range(90):
    if not path.exists():
        print("Idle hub stopped.")
        break
    time.sleep(.2)
else:
    raise SystemExit("Shutdown pending.")
