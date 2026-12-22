"""Wall-clock reconnect and permission expiry test. Uses 2 isolated loopback listeners.
No third-party connections, installed ORCA, saved credentials or user data.
"""
from pathlib import Path
import sys
import time
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import test_hub


class TimedSession(test_hub.HubTests):
    def test_elapsed(self):
        def until(seconds):
            time.sleep(max(0,start+seconds-time.monotonic()))

        def poll(n,active=None):
            return self.request('worker/poll',dict(workerId=str(n)*32, name='sim'+str(n),
                protocol=2, active=active or [], cores=2, memory=3000, version="simulation"),
                remote=True, role='worker')['job']

        def tablet(path,data=None,status=200):
            return self.request(path,data,status=status,remote=True,headers=auth)

        code=self.request('pair/issue',{})['code']
        pair=self.request('pair/redeem',dict(code=code,name="tablet"),role=None,remote=True)
        auth={"Authorization": "Bearer "+pair["token"]}
        start=time.monotonic()
        expired=self.request('pair/issue',{})['code']
        doc=next(d for d in tablet('state')['tree'] if d['name']=='water_freq.inp')
        options=dict(document=doc['id'],revision=doc['revision'],cores=2,maxcore=1000,requestId='d'*32)
        job=tablet('jobs',options)
        first=poll(1)
        self.assertEqual(first['id'],job['id'])
        self.assertIsNone(poll(2))
        until(18)
        state=tablet('state')
        self.assertFalse(any(w['online'] for w in state['workers']))
        self.assertEqual(state['jobs'][0]['status'],'reserved')
        self.assertIsNone(poll(2))
        until(38)
        other=poll(2)
        self.assertEqual(other['id'],job['id'])
        self.assertNotEqual(other['lease'],first['lease'])
        self.request('worker/start',first,role='worker',remote=True,status=409)
        self.request('worker/start',other,role='worker',remote=True)
        self.assertIsNone(poll(1))
        self.assertEqual(tablet('jobs',options),job)
        until(77)
        self.assertEqual(tablet('state')['jobs'][0]['status'],'offline')
        self.assertIsNone(poll(1))
        self.assertIsNone(poll(2,[job['id']]))
        self.assertEqual(tablet('state')['jobs'][0]['status'],'running')
        self.request('worker/computed',dict(other,status='completed',tail='fixture',error='',
            result={'energy':-2.75,'energies':[-2.75],'frequencies':[]}),role='worker')
        report=tablet('state')['jobs'][0]
        self.assertEqual(report['status'],'uploading')
        self.assertEqual(report['energy'],-2.75)
        self.assertEqual(sum(w['usedCores'] for w in tablet('state')['workers']),0)
        until(122)
        self.assertIsNone(poll(2))
        row=tablet('jobs/'+job['id'])
        self.assertEqual(row['status'],'completed')
        self.assertIn('전송 기록',row['error'])
        self.assertEqual(row['result']['energy'],-2.75)
        self.request('pair/redeem',dict(code=expired,name="late"),role=None,remote=True,status=400)
        self.request('pair/revoke',dict(id=pair['id']))
        tablet('state',status=401)


if __name__=='__main__':
    suite=unittest.TestSuite([TimedSession('test_elapsed')])
    raise SystemExit(0 if unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful() else 1)
