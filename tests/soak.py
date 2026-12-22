"""Independent low-load, long-running reliability checks. No real jobs or external connections."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import random
import tempfile
import time
import traceback
from store import Store


def run(store, tick, rng):
    def call(path,**kwargs):
        with store.transaction() as db:
            return store.post(db,path,kwargs)

    def state():
        with store.transaction(False) as db:
            return store.state(db)
    doc=next(d for d in state()["tree"] if d["name"]=="water_freq.inp")
    hosts=[format(i,"032x") for i in range(1,5)]
    nodes={name:[] for name in hosts}
    for i in range(7):
        j=call("jobs",document=doc["id"],revision=doc["revision"],cores=rng.choice([1,2,3,4]),maxcore=rng.choice([512,1000,1800]))
        if i==0:
            call("cancel",id=j["id"])
        if i==1:
            call("priority",id=j["id"],priority=True)
    def poll(host):
        return host,call("worker/poll",workerId=host,active=[j["id"] for j in nodes[host]],
                         name="node",version="simulation",cores=4,memory=8000)
    count=0
    for _ in range(15):
        rng.shuffle(hosts)
        with ThreadPoolExecutor(4) as pool:
            for name,reply in pool.map(poll,hosts):
                if job:=reply["job"]:
                    nodes[name].append(job)
        s=state()
        for w in s["workers"]:
            assert 0<=w["usedCores"]<=w["cores"] and 0<=w["usedMemory"]<=w["memory"]
        assert sum(len(n) for n in nodes.values())==sum(1 for j in s["jobs"] if j["status"]=="running")
        for name in hosts:
            if nodes[name] and (rng.random()>.25 or len(nodes[name])>=2):
                work=nodes[name].pop(0)
                st=rng.choice(["completed","failed","cancelled"])
                if st=="cancelled":
                    call("cancel",id=work["id"])
                msg=call("worker/progress",**work,tail="fixture")
                assert msg["cancel"]==(st=="cancelled")
                call("worker/finish",**work,status=st,result={"energies":[],"frequencies":[]},tail="",error="")
                count+=1
        if count==6:
            break
    assert count==6
    assert len(state()["jobs"])==tick*7
    return count


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--until",type=float,required=True)
    parser.add_argument("--log",type=Path,required=True)
    parser.add_argument("--interval",type=int,default=65)
    options=parser.parse_args()
    t=0
    rng=random.Random(42)
    with tempfile.TemporaryDirectory(prefix="orbit-check-") as td, options.log.open("w",encoding="utf-8") as log:
        while time.time()<options.until:
            t+=1
            try:
                count=run(Store(td),t,rng)
                print(json.dumps(dict(time=time.time(),round=t,finished=count,registered=t*7)),file=log,flush=True)
            except Exception:
                traceback.print_exc(file=log)
                log.flush()
                raise
            time.sleep(max(0,min(options.interval,options.until-time.time())))
        print("PASS",t,"rounds",file=log,flush=True)
