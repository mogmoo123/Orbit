"""Measure completed-history transfer with a disposable hub and browser gzip headers."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from threading import Thread
from http.client import HTTPConnection
import gzip
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hub import Server
from store import Store

def run():
    with TemporaryDirectory() as folder:
        store=Store(folder)
        with store.transaction() as db:
            doc=next(item for item in store.state(db)["tree"] if item["kind"]=="file")
            for _ in range(1000):
                item=store.submit(db,dict(document=doc["id"],revision=1,cores=2,maxcore=512))
                store.post(db,"cancel",item)
        with Server(("127.0.0.1",0),store,local=True) as server:
            thread=Thread(target=server.serve_forever,args=(0.1,),daemon=True)
            thread.start()
            try:
                def get(suffix):
                    conn=HTTPConnection(*server.server_address,timeout=10)
                    try:
                        start=perf_counter()
                        conn.request("GET","/api/state"+suffix,headers={"X-Orbit":"1","Accept-Encoding":"gzip"})
                        reply=conn.getresponse()
                        assert reply.status==200
                        body=reply.read()
                        raw=gzip.decompress(body) if reply.getheader("Content-Encoding")=="gzip" else body
                        return json.loads(raw),dict(raw=len(raw),wire=len(body),elapsed_ms=round(1000*(perf_counter()-start),2))
                    finally:
                        conn.close()
                data,full=get("")
                update,delta=get("?history="+data["historyKey"])
                assert len(data["jobs"])==1000 and not data["delta"]
                assert update["jobs"]==[] and update["delta"]
                assert full["wire"]>delta["wire"]*10
                print(json.dumps(dict(history=full,delta=delta)))
            finally:
                server.shutdown()
                thread.join()

if __name__=="__main__":
    run()
