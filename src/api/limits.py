"""Atomic fixed-window quotas shared by API workers via PostgreSQL (SQLite for tests)."""
import time, os, hashlib
from functools import lru_cache
from fastapi import HTTPException
from src.v2.storage import Store

class Limiter:
    def __init__(self, store):
        self.store=store
        with store.connection() as c:
            c.execute('CREATE TABLE IF NOT EXISTS rate_limits (bucket TEXT NOT NULL, window BIGINT NOT NULL, hits INTEGER NOT NULL, PRIMARY KEY(bucket,window))')
            c.execute('CREATE INDEX IF NOT EXISTS rate_limits_window ON rate_limits(window)')
    def check(self,scope,key,limit,period=60):
        now=int(time.time()); window=now//period*period
        bucket=scope+':'+hashlib.sha256(str(key).encode()).hexdigest()
        with self.store.connection() as c:
            row=c.execute('INSERT INTO rate_limits(bucket,window,hits) VALUES (?,?,1) ON CONFLICT(bucket,window) DO UPDATE SET hits=rate_limits.hits+1 RETURNING hits',(bucket,window)).fetchone()
            if now%60==0: c.execute('DELETE FROM rate_limits WHERE window<?',(now-86400,))
        if row['hits']>limit:
            raise HTTPException(429,'Rate limit exceeded',headers={'Retry-After':str(window+period-now)})
@lru_cache(maxsize=1)
def limiter(): return Limiter(Store())

def quota(scope,key,env,default,period=60):
    limiter().check(scope,key,max(1,int(os.getenv(env,str(default)))),period)
