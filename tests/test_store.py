"""Queue and tree tests against a fresh SQLite hub, without launching ORCA."""

from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from store import Problem, Store


W1, W2 = "1" * 32, "2" * 32
SOURCE = "! HF def2-SVP\n* xyz 0 1\nHe 0 0 0\n*\n"
RESULT = {"energy": -2.8, "energies": [-2.8], "xyz": "1\nHe\nHe 0 0 0\n",
          "frequencies": [], "elapsed": "1 second", "converged": None}


class StoreTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.doc = self.post("tree", name="helium", input=SOURCE, kind="file")

    def post(self, path, **data):
        with self.store.transaction() as db:
            return self.store.post(db, path, data)

    def get(self, path="state"):
        with self.store.transaction(write=False) as db:
            return self.store.get(db, path)

    def submit(self, cores=2, maxcore=1024, target=None):
        return self.post("jobs", document=self.doc["id"], revision=self.doc["revision"],
                         cores=cores, maxcore=maxcore, target=target)["id"]

    def poll(self, worker, *active, cores=4, memory=4096, **extra):
        return self.post("worker/poll", workerId=worker, name="same-hostname", active=list(active),
                         cores=cores, memory=memory, version="7.0.0", **extra)

    def finish(self, job, status="completed"):
        return self.post("worker/finish", id=job["id"], lease=job["lease"], status=status,
                         result=RESULT, tail="fixture", error="")

    def detail(self, job_id):
        return self.get(f"jobs/{job_id}")

    def age_heartbeat(self):
        with self.store.transaction() as db:
            db.execute("UPDATE jobs SET heartbeat=heartbeat-120")
            db.execute("UPDATE workers SET seen=seen-120")


class FollowupTests(StoreTest):
    def follow(self,parent,inherit=False):
        return self.post("jobs",document=self.doc["id"],revision=self.doc["revision"],
                         dependsOn=parent,inheritXYZ=inherit,cores=1,maxcore=512)["id"]

    def opt(self):
        self.doc=self.post("tree",id=self.doc["id"],revision=self.doc["revision"],input=SOURCE.replace("! HF","! HF Opt"))
        return self.submit()

    def test_waiting_chain_survives_reboot_cancel_cascades(self):
        parent=self.submit()
        child=self.follow(parent)
        grandchild=self.follow(child)
        self.store=Store(self.store.root)
        self.assertEqual(self.poll(W1)["job"]["id"],parent)
        self.assertIsNone(self.poll(W2)["job"])
        self.post("cancel",id=child)
        for ident in (child,grandchild):
            self.assertEqual(self.detail(ident)["status"],"cancelled")
            with self.assertRaises(ValueError):
                self.post("jobs",retry=ident)

    def test_worker_lost_blocks_children(self):
        parent=self.submit()
        child=self.follow(parent)
        self.poll(W1)
        self.age_heartbeat()
        self.assertIsNone(self.poll(W1)["job"])
        self.assertEqual(self.detail(child)["status"],"cancelled")

    def test_failed_parent_forbids_child(self):
        parent=self.submit()
        child=self.follow(parent)
        self.finish(self.poll(W1)["job"],"failed")
        self.assertEqual(self.detail(child)["status"],"cancelled")
        with self.assertRaises(ValueError):
            self.follow(parent)

    def test_queued_child_gets_final_geometry_once(self):
        parent=self.opt()
        child=self.follow(parent,True)
        original=self.detail(child)["input"]
        self.post("tree",id=self.doc["id"],revision=self.doc["revision"],input="different")
        assigned=self.poll(W1)["job"]
        result=dict(RESULT,converged=True,xyz="1\nHe\nHe 0 0 0.218\n")
        msg=dict(assigned,result=result,status="completed",tail="",error="")
        self.post("worker/computed",**msg)
        self.post("worker/computed",**msg)
        self.assertFalse(self.detail(child)["blocked"])
        self.assertIn("0.218",self.detail(child)["input"])
        self.assertNotEqual(original,self.detail(child)["input"])
        self.assertEqual(self.poll(W2)["job"]["id"],child)
        self.assertIsNone(self.poll(W2,child)["job"])
        self.assertEqual(self.get("tree/"+self.doc["id"])["input"],"different")

    def test_nonconverged_parent_never_leaks_template_geometry(self):
        parent=self.opt()
        child=self.follow(parent,True)
        other=self.follow(parent,False)
        self.finish(self.poll(W1)["job"])
        self.assertEqual(self.detail(child)["status"],"cancelled")
        self.assertEqual(self.poll(W2)["job"]["id"],other)
        self.assertIsNone(self.poll(W1)["job"])
        with self.assertRaises(ValueError):
            self.follow(parent,True)


class SchedulingTests(StoreTest):
    def test_pause_drains_while_preserving_cancel_and_reconnect(self):
        first=self.submit(1)
        second=self.submit(1)
        self.assertEqual(self.poll(W1)["job"]["id"],first)
        self.post("node",id=W1,paused=True)
        self.store=Store(self.store.root)
        self.post("cancel",id=first)
        reply=self.poll(W1,first)
        self.assertIsNone(reply["job"])
        self.assertEqual(reply["cancel"],[first])
        self.assertTrue(self.get()["workers"][0]["paused"])
        self.post("node",id=W1,paused=False)
        self.assertEqual(self.poll(W1,first)["job"]["id"],second)

    def test_memory_probe_and_queued_reassignment(self):
        self.poll(W1)
        pinned=self.submit(1,1024,W1)
        self.assertIsNone(self.poll(W1,freeMemory=500)["job"])
        self.assertIsNone(self.poll(W2)["job"])
        self.assertEqual(next(w for w in self.get()["workers"] if w["id"]==W1)["freeMemory"],500)
        with self.assertRaises(Problem):
            self.post("target",id=pinned,target=None,previous=None)
        self.post("target",id=pinned,target=None,previous=W1)
        self.assertEqual(self.poll(W2,freeMemory=1024)["job"]["id"],pinned)
        with self.assertRaises(Problem):
            self.post("target",id=pinned,target=W1,previous=None)

    def test_branch_name_and_revision_are_captured_for_retries(self):
        top=self.post("tree",name="A",kind="branch")
        child=self.post("tree",name="B",parent=top["id"],kind="branch")
        self.doc=self.post("tree",id=self.doc["id"],revision=1,parent=child["id"])
        job=self.submit()
        self.post("tree",id=top["id"],revision=top["revision"],name="C")
        self.post("delete",id=self.doc["id"],revision=self.doc["revision"])
        self.post("cancel",id=job)
        retry=self.post("jobs",retry=job)["id"]
        for row in [self.detail(job),self.detail(retry),*self.get()["jobs"]]:
            self.assertEqual(row["branchPath"], "A/B")
            self.assertEqual(row["sourceRevision"], 2)

    def test_existing_jobs_upgrade_preserves_input(self):
        item=next(n for n in self.get()["tree"] if n["name"]=="water_freq.inp")
        self.doc=item
        job=self.submit()
        initial=self.detail(job)["input"]
        with self.store.transaction() as db:
            db.execute("ALTER TABLE jobs DROP COLUMN branchPath")
            db.execute("ALTER TABLE jobs DROP COLUMN sourceRevision")
        self.store=Store(self.store.root)
        row=self.detail(job)
        self.assertEqual(row["branchPath"], "Examples")
        self.assertIsNone(row["sourceRevision"])
        self.assertEqual(row["input"],initial)

    def test_spillover_after_two_concurrent_jobs_and_reclaim(self):
        a, b, c = [self.submit() for _ in range(3)]
        job_a = self.poll(W1)["job"]
        self.assertEqual(job_a["id"], a)
        self.assertEqual(self.poll(W1, a)["job"]["id"], b)
        self.assertIsNone(self.poll(W1, a, b)["job"])
        self.assertEqual(self.poll(W2)["job"]["id"], c)
        state = self.get()
        workers = {w["id"]: (w["usedCores"], w["usedMemory"]) for w in state["workers"]}
        self.assertEqual(workers, {W1: (4, 4096), W2: (2, 2048)})
        self.assertEqual(self.detail(c)["worker"], W2)
        self.finish(job_a)
        d = self.submit()
        self.assertEqual(self.poll(W1, b)["job"]["id"], d)

    def test_memory_limit_backfill_and_pin(self):
        self.poll(W2)
        pinned = self.submit(1, 1024, target=W2)
        big = self.submit(2, 3000)
        small = self.submit(1, 3500)
        next_job = self.submit(1, 1024)
        self.assertEqual(self.poll(W1)["job"]["id"], small)
        self.assertIsNone(self.poll(W1, small)["job"])
        self.assertEqual(self.poll(W2)["job"]["id"], pinned)
        self.assertEqual(self.poll(W2, pinned)["job"]["id"], next_job)
        self.assertEqual(self.poll(W1, small, memory=10000)["job"]["id"], big)

    def test_atomic_assignment_across_connections(self):
        job = self.submit()
        barrier = Barrier(4)

        def competing_poll(i):
            barrier.wait(timeout=10)
            return self.poll(str(i) * 32)["job"]

        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(competing_poll, range(1, 5)))
        self.assertEqual([r["id"] for r in replies if r], [job])
        self.assertEqual(sum(w["usedCores"] for w in self.get()["workers"]), 2)

    def test_resource_overrides_and_snapshot_retry(self):
        source = "! PAL2\n%maxcore 512\n" + SOURCE
        self.doc = self.post("tree", id=self.doc["id"], revision=self.doc["revision"], input=source)
        original = self.submit(8, 2000)
        self.post("tree", id=self.doc["id"], revision=self.doc["revision"], input=SOURCE)
        with self.assertRaises(Problem) as problem:
            self.submit()
        self.assertEqual(problem.exception.status, 409)
        job = self.poll(W1)["job"]
        self.assertEqual((job["cores"], job["memory"], job["input"]), (2, 1024, source))
        with self.assertRaises(ValueError):
            self.post("jobs", retry=original)
        self.finish(job, "failed")
        retry = self.post("jobs", retry=original)["id"]
        self.assertNotEqual(retry, original)
        self.assertEqual(self.detail(retry)["input"], source)


class LifecycleTests(StoreTest):
    def test_lease_and_persisted_result(self):
        ident = self.submit()
        job = self.poll(W1)["job"]
        wrong = {**job, "lease": "invalid"}
        with self.assertRaises(Problem) as problem:
            self.post("worker/progress", **wrong, tail="incorrect")
        self.assertEqual(problem.exception.status, 409)
        with self.assertRaises(Problem):
            self.finish(wrong)
        self.assertEqual(self.detail(ident)["tail"], "")
        self.post("worker/progress", **job, tail="1" * 32000)
        self.assertEqual(len(self.detail(ident)["tail"]), 24000)
        self.finish(job)
        with self.assertRaises(Problem):
            self.finish(job, "failed")
        self.store = Store(self.store.root)
        detail = self.detail(ident)
        self.assertEqual(detail["result"], RESULT)
        self.assertEqual(detail["status"], "completed")
        self.assertNotIn("lease", detail)
        self.assertIn("%pal nprocs 2 end", detail["input"])
        self.assertIn("%maxcore 1024", detail["input"])
        self.assertEqual(self.get()["jobs"][0]["energy"], RESULT["energy"])

    def test_cancel_queued_and_running(self):
        queued = self.submit()
        self.post("cancel", id=queued)
        self.assertEqual(self.detail(queued)["status"], "cancelled")
        self.assertIsNone(self.poll(W1)["job"])
        running = self.submit()
        job = self.poll(W1)["job"]
        self.post("cancel", id=running)
        self.assertEqual(self.get()["jobs"][0]["status"], "cancelling")
        self.assertEqual(self.poll(W1, running)["cancel"], [running])
        self.assertTrue(self.post("worker/progress", **job, tail="cleanup")["cancel"])
        self.finish(job, "cancelled")
        self.assertEqual(self.detail(running)["status"], "cancelled")
        self.assertEqual(self.get()["workers"][0]["usedMemory"], 0)

    def test_offline_worker_returns_without_duplicate_execution(self):
        ident = self.submit()
        job = self.poll(W1)["job"]
        self.age_heartbeat()
        state = self.get()
        self.assertFalse(state["workers"][0]["online"])
        self.assertEqual(state["jobs"][0]["status"], "offline")
        self.assertIsNone(self.poll(W2)["job"])
        self.assertIsNone(self.poll(W1, ident)["job"])
        self.assertEqual(self.get()["jobs"][0]["status"], "running")
        self.finish(job)

    def test_lost_assignment_and_missing_local_record(self):
        ident = self.submit(4)
        lost = self.poll(W1)["job"]
        waiting = self.submit()
        self.assertIsNone(self.poll(W1)["job"])
        self.age_heartbeat()
        self.assertEqual(self.poll(W1)["job"]["id"], waiting)
        self.assertEqual(self.detail(ident)["status"], "failed")
        with self.assertRaises(Problem):
            self.finish(lost)


class ReservationTests(StoreTest):
    def reserve(self, worker=W1):
        job = self.poll(worker, protocol=2)["job"]
        self.assertEqual(job["protocol"], 2)
        return {"id": job["id"], "lease": job["lease"]}

    def computed(self, key, status="completed"):
        return self.post("worker/computed", **key, status=status, result=RESULT, error="", tail="done")

    def test_lost_poll_reassigns_only_unconfirmed_reservation(self):
        ident = self.submit(4)
        stale = self.reserve()
        self.assertEqual(self.detail(ident)["status"], "reserved")
        self.assertIsNone(self.detail(ident)["started"])
        self.assertEqual(self.get()["workers"][0]["usedCores"], 4)
        self.assertIsNone(self.poll(W2, protocol=2)["job"])
        self.age_heartbeat()
        with self.assertRaises(Problem):
            self.post("worker/start", **stale)
        replacement = self.reserve(W2)
        self.assertEqual(replacement["id"], ident)
        self.assertNotEqual(stale["lease"], replacement["lease"])
        with self.assertRaises(Problem):
            self.post("worker/start", **stale)
        self.assertTrue(self.post("worker/start", **replacement)["ok"])
        self.age_heartbeat()
        self.assertIsNone(self.poll(W1, protocol=2)["job"])
        self.assertEqual(self.detail(ident)["worker"], W2)

    def test_lost_start_ack_survives_hub_reboot(self):
        ident = self.submit()
        key = self.reserve()
        self.post("worker/start", **key)
        started = self.detail(ident)["started"]
        self.store = Store(self.store.root)
        self.age_heartbeat()
        self.assertTrue(self.post("worker/start", **key)["ok"])
        self.assertEqual(self.detail(ident)["started"], started)
        self.assertEqual(self.get()["jobs"][0]["status"], "running")
        self.post("cancel", id=ident)
        self.assertTrue(self.post("worker/start", **key)["cancel"])
        self.computed(key, status="cancelled")
        self.post("worker/finish", **key, protocol=2)
        self.assertEqual(self.detail(ident)["status"], "cancelled")

    def test_cancel_before_ack(self):
        ident = self.submit()
        key = self.reserve()
        self.post("cancel", id=ident)
        with self.assertRaises(Problem):
            self.post("worker/start", **key)
        self.assertEqual(self.detail(ident)["status"], "cancelled")
        self.assertEqual(self.get()["workers"][0]["usedCores"], 0)

    def test_summary_before_artifacts_releases_capacity_once(self):
        with self.store.transaction() as db:
            db.execute("""UPDATE config SET value='{"chatEnabled":true}' WHERE key='settings'""")
        ident = self.submit(4)
        waiting = self.submit(4)
        key = self.reserve()
        self.post("worker/start", **key)
        self.assertIsNone(self.poll(W1, ident, protocol=2)["job"])
        self.computed(key)
        self.store = Store(self.store.root)
        self.computed(key)  # retry lost response
        job = self.detail(ident)
        self.assertEqual((job["status"],job["finalStatus"]), ("uploading", "completed"))
        self.assertEqual(job["result"], RESULT)
        self.assertIsNone(job["ended"])
        self.assertEqual(self.get()["workers"][0]["usedMemory"], 0)
        self.assertEqual(self.poll(W1, ident, protocol=2)["job"]["id"], waiting)
        with self.assertRaises(Problem):
            self.post("cancel", id=ident)
        with self.assertRaises(Problem):
            self.post("worker/start", **key)
        with self.assertRaises(Problem):
            self.post("worker/progress", **key, tail="stale")
        for _ in range(2):
            self.post("worker/finish", **key, protocol=2, warning="gbw over limit")
        done = self.detail(ident)
        self.assertEqual(done["tail"], "done")
        self.assertEqual(done["error"], "gbw over limit")
        self.assertEqual(done["ended"], job["computed"])
        self.assertEqual(done["status"], "completed")
        self.assertEqual(len(self.get()["notices"]), 1)

    def test_missing_upload_journal_keeps_result(self):
        ident = self.submit()
        key = self.reserve()
        self.post("worker/start", **key)
        self.computed(key)
        self.age_heartbeat()
        self.poll(W2, protocol=2)
        self.assertEqual(self.detail(ident)["status"], "uploading")
        self.poll(W1, protocol=2)
        job = self.detail(ident)
        self.assertEqual(job["status"], "completed")
        self.assertEqual(job["result"], RESULT)
        self.assertIn("누락", job["error"])


class TreeTests(StoreTest):
    def test_move_cycle_and_revision_check(self):
        root = self.post("tree", kind="branch", name="A")
        child = self.post("tree", kind="branch", name="B", parent=root["id"])
        with self.assertRaises(ValueError):
            self.post("tree", id=root["id"], revision=1, parent=child["id"])
        with self.assertRaises(ValueError):
            self.post("delete", id=root["id"], revision=1)
        moved = self.post("tree", id=self.doc["id"], revision=1, parent=child["id"])
        self.assertEqual(moved["revision"], 2)
        self.assertEqual(moved["name"], "helium.inp")
        with self.assertRaises(Problem) as problem:
            self.post("tree", id=moved["id"], revision=1, input="stale")
        self.assertEqual(problem.exception.status, 409)
        self.assertEqual(self.get("tree/" + moved["id"])["input"], SOURCE)
        with self.assertRaises(ValueError):
            self.post("tree", kind="file", name="helium", parent=child["id"])
        self.post("delete", id=moved["id"], revision=2)
        self.post("delete", id=child["id"], revision=1)
        self.post("delete", id=root["id"], revision=1)
        self.assertFalse({moved["id"], child["id"], root["id"]} &
                         {item["id"] for item in self.get()["tree"]})
