"""Audit, feedback and actual lifecycle times; SQLite or PostgreSQL."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
from collections import defaultdict,Counter
from src.data import load_tickets,indexable
from src.masking import mask

def now(): return datetime.now(timezone.utc).isoformat()
def seconds(start,end):
    try: return max(0.,(datetime.fromisoformat(end)-datetime.fromisoformat(start)).total_seconds())
    except (ValueError,TypeError): return None

def mean(v): return round(sum(v)/len(v),3) if v else None

class Store:
    def __init__(self,path=None,dsn=None):
        self.dsn=dsn if dsn is not None else (os.getenv('DATABASE_URL') if path is None else None)
        self.path=str(path or os.getenv('AUDIT_DB','data/assistant_v2.db'))
        if not self.dsn: Path(self.path).parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as c:
            pk='BIGSERIAL PRIMARY KEY' if self.dsn else 'INTEGER PRIMARY KEY AUTOINCREMENT'
            c.execute(f'CREATE TABLE IF NOT EXISTS v2_analyses (id {pk}, query_key TEXT NOT NULL, payload TEXT NOT NULL, started TEXT NOT NULL, recommended TEXT NOT NULL, decided TEXT, resolved TEXT, verdict TEXT)')
            c.execute(f'CREATE TABLE IF NOT EXISTS v2_feedback (id {pk}, analysis_id BIGINT NOT NULL REFERENCES v2_analyses(id), target TEXT NOT NULL, verdict TEXT NOT NULL, comment TEXT NOT NULL, created TEXT NOT NULL)')
            c.execute('CREATE INDEX IF NOT EXISTS v2_query_idx ON v2_analyses(query_key)')
            # Idempotent additive migration for existing V2 databases.
            for table in ('v2_analyses','v2_feedback'):
                if self.dsn: c.execute(f'ALTER TABLE {table} ADD COLUMN IF NOT EXISTS actor_id BIGINT')
                elif 'actor_id' not in {r['name'] for r in c.execute(f'PRAGMA table_info({table})').fetchall()}: c.execute(f'ALTER TABLE {table} ADD COLUMN actor_id INTEGER')
            c.execute('CREATE TABLE IF NOT EXISTS incident_events (analysis_id BIGINT NOT NULL REFERENCES v2_analyses(id), actor_id BIGINT, action TEXT NOT NULL, created TEXT NOT NULL)')
    @contextmanager
    def connection(self):
        if self.dsn:
            import psycopg
            from psycopg.rows import dict_row
            conn=psycopg.connect(self.dsn,row_factory=dict_row)
        else:
            conn=sqlite3.connect(self.path,timeout=15); conn.row_factory=sqlite3.Row; conn.execute('PRAGMA foreign_keys=ON'); conn.execute('PRAGMA journal_mode=WAL')
        try:
            with conn: yield Adapter(conn,bool(self.dsn))
        finally: conn.close()
    def save(self,result,actor_id=None):
        with self.connection() as c:
            cur=c.execute('INSERT INTO v2_analyses(query_key,payload,started,recommended,actor_id) VALUES (?,?,?,?,?)'+(' RETURNING id' if self.dsn else ''),(result['query_key'],json.dumps(result),result['timestamps']['created_at'],result['timestamps']['recommended_at'],actor_id))
            id=cur.fetchone()['id'] if self.dsn else cur.lastrowid
            c.execute('INSERT INTO incident_events VALUES (?,?,?,?)',(id,actor_id,'analyzed',now()))
            return id
    def get(self,id):
        with self.connection() as c:
            row=c.execute('SELECT * FROM v2_analyses WHERE id=?',(id,)).fetchone()
            if row is None: raise KeyError(id)
            r=json.loads(row['payload']); r['analysis_id']=id; r['actor_id']=row['actor_id']; r['lifecycle']={k:row[k] for k in ('started','recommended','decided','resolved','verdict')}; r['feedback']=[dict(x) for x in c.execute('SELECT target,verdict,comment,created,actor_id FROM v2_feedback WHERE analysis_id=? ORDER BY id',(id,)).fetchall()]; return r
    def feedback(self,id,target,verdict,comment='',actor_id=None):
        if verdict not in ('useful','incorrect','unresolved'): raise ValueError('Invalid verdict')
        with self.connection() as c:
            row=c.execute('SELECT payload,resolved FROM v2_analyses WHERE id=?',(id,)).fetchone()
            if row is None: raise KeyError(id)
            p=json.loads(row['payload']); allowed={r['ticket_id'] for r in p['similar']}
            if target!='recommendation' and target not in allowed: raise ValueError('Feedback target not in analysis')
            c.execute('INSERT INTO v2_feedback(analysis_id,target,verdict,comment,created,actor_id) VALUES(?,?,?,?,?,?)',(id,target,verdict,mask(comment),now(),actor_id))
            c.execute('INSERT INTO incident_events VALUES (?,?,?,?)',(id,actor_id,'feedback',now()))
            if target=='recommendation': c.execute('UPDATE v2_analyses SET decided=COALESCE(decided,?),verdict=? WHERE id=?',(now(),verdict,id))
    def resolve(self,id,actor_id=None):
        with self.connection() as c:
            row=c.execute('SELECT decided FROM v2_analyses WHERE id=?',(id,)).fetchone()
            if row is None: raise KeyError(id)
            if not row['decided']: raise ValueError('Record analyst decision before resolution')
            c.execute('UPDATE v2_analyses SET resolved=COALESCE(resolved,?) WHERE id=?',(now(),id))
            c.execute('INSERT INTO incident_events VALUES (?,?,?,?)',(id,actor_id,'resolution_reported',now()))
    def history(self,limit=50,offset=0):
        with self.connection() as c:
            rows=c.execute('SELECT id,payload,started,resolved,verdict,actor_id FROM v2_analyses ORDER BY id DESC LIMIT ? OFFSET ?',(limit,offset)).fetchall()
        return [{**{k:r[k] for k in ('id','started','resolved','verdict','actor_id')},'title':json.loads(r['payload'])['ticket']['title'],'outcome':json.loads(r['payload'])['outcome']} for r in rows]
    def events(self,id):
        with self.connection() as c: return [dict(r) for r in c.execute('SELECT actor_id,action,created FROM incident_events WHERE analysis_id=? ORDER BY created',(id,)).fetchall()]
    def adjustments(self,key):
        # Latest verdict per (analysis, candidate); same normalized masked query only.
        with self.connection() as c:
            rows=c.execute('SELECT f.analysis_id,f.target,f.verdict FROM v2_feedback f JOIN v2_analyses a ON a.id=f.analysis_id WHERE a.query_key=? AND f.target<>? ORDER BY f.id',(key,'recommendation')).fetchall()
        latest={(r['analysis_id'],r['target']):r['verdict'] for r in rows}; votes=defaultdict(list)
        for (_,target),v in latest.items(): votes[target].append({'useful':1,'incorrect':-1,'unresolved':0}[v])
        return {t:.08*sum(v)/(len(v)+2) for t,v in votes.items()}
    def metrics(self):
        with self.connection() as c: rows=c.execute('SELECT * FROM v2_analyses').fetchall()
        latency=[]; decision=[]; resolution=[]; outcomes=Counter(); verdicts=Counter()
        for r in rows:
            p=json.loads(r['payload']); outcomes[p['outcome']]+=1; latency.append(p['telemetry']['latency_ms']);
            if r['verdict']: verdicts[r['verdict']]+=1
            d=seconds(r['started'],r['decided']); t=seconds(r['started'],r['resolved'])
            if d is not None: decision.append(d)
            if t is not None: resolution.append(t)
        hist=[seconds(r['created_at'],r['resolved_at']) for r in indexable(load_tickets()) if r['status']=='Resolved']; hist=[v for v in hist if v is not None]
        latency.sort(); import math
        return {'analyses':len(rows),'outcomes':dict(outcomes),'verdicts':dict(verdicts),'latency_ms_mean':mean(latency),'latency_ms_p95':latency[max(0,math.ceil(.95*len(latency))-1)] if latency else None,'decision_seconds_mean':mean(decision),'decision_count':len(decision),'recorded_resolution_seconds_mean':mean(resolution),'resolution_count':len(resolution),'historical_synthetic_mttr_hours':mean([v/3600 for v in hist]),'historical_count':len(hist),'note':'Historical synthetic creation-to-resolution and live assistant submission-to-decision/resolution are different populations and start times. No causal saving is claimed.'}

class Adapter:
    def __init__(self,conn,pg): self.conn=conn; self.pg=pg
    def execute(self,sql,args=()): return self.conn.execute(sql.replace('?','%s') if self.pg else sql,args)
