"""Authenticated incident analysis API."""
import os
import time
from collections import defaultdict,deque
from threading import Lock
from typing import Literal, Optional
from fastapi import FastAPI,Depends,HTTPException,Header,Request,Query
from pydantic import BaseModel,Field
from dotenv import load_dotenv
from src.v2.engine import get_engine
from src.api.auth import router, current_user, analyst, origin, secret
from src.api.limits import quota, limiter
from src.api.auth import accounts
from starlette.concurrency import run_in_threadpool
from src.v2.retrieval import FIELDS
from src.data import load_tickets,indexable,taxonomy
load_dotenv()
app=FastAPI(title='Incident Intelligence Assistant',version='3.0.0')
app.include_router(router)

@app.on_event("startup")
def startup():
    secret()
    accounts()
    limiter()
Role=Literal['high','medium','low']
class Filters(BaseModel):
    application:list[str]=Field(default_factory=list)
    category:list[str]=Field(default_factory=list)
    subcategory:list[str]=Field(default_factory=list)
    status:list[str]=Field(default_factory=list)
    assignment_group:list[str]=Field(default_factory=list)
    environment:list[str]=Field(default_factory=list)
    date_from:Optional[str]=None
    date_to:Optional[str]=None
class Ticket(BaseModel):
    title:str=Field(min_length=1,max_length=250)
    description:str=Field(min_length=1,max_length=6000)
    impact:Optional[Role]=None
    urgency:Optional[Role]=None
    filters:Filters=Field(default_factory=Filters)
class Feedback(BaseModel):
    target:str=Field(default='recommendation',max_length=50)
    verdict:Literal['useful','incorrect','unresolved']
    comment:str=Field(default='',max_length=2000)

def dump(m): return m.model_dump() if hasattr(m,'model_dump') else m.dict()

@app.middleware('http')
async def limit(request:Request,call_next):
    from starlette.responses import JSONResponse
    if request.method in ('POST','PATCH','PUT','DELETE'):
        if request.headers.get('X-CSRF')!='1' or (request.headers.get('Origin') and request.headers['Origin']!=origin()):
            return JSONResponse({'detail':'CSRF validation failed'},status_code=403)
        max_bytes=int(os.getenv('MAX_REQUEST_BYTES','32768'))
        try:
            if int(request.headers.get('content-length','0'))>max_bytes:
                return JSONResponse({'detail':'Request too large'},status_code=413)
        except ValueError: return JSONResponse({'detail':'Invalid content length'},status_code=400)
        chunks=[]; size=0
        async for chunk in request.stream():
            size+=len(chunk)
            if size>max_bytes: return JSONResponse({'detail':'Request too large'},status_code=413)
            chunks.append(chunk)
        request._body=b''.join(chunks)
    ip=request.client.host if request.client else 'unknown'
    try:
        if request.url.path=='/auth/login': await run_in_threadpool(quota,'login_ip',ip,'LOGIN_PER_MINUTE',10)
        if request.url.path in ('/auth/google/start','/auth/google/callback'): await run_in_threadpool(quota,'oidc_ip',ip,'OIDC_PER_MINUTE',20)
    except HTTPException as e: return JSONResponse({'detail':e.detail},status_code=e.status_code,headers=e.headers)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'; response.headers['Cache-Control']='no-store'
    return response
@app.get('/health')
def health(): return {'status':'ok','version':'3.0.0','auth_required':True}
@app.get('/taxonomy')
def get_taxonomy(role=Depends(current_user)): return taxonomy(indexable(load_tickets()))
@app.post('/analyze')
def analyze(ticket:Ticket,role=Depends(analyst)):
    quota('analysis_user',role['id'],'REQUESTS_PER_MINUTE',20)
    d=dump(ticket)
    if not d['title'].strip() or not d['description'].strip(): raise HTTPException(422,'Title and description cannot be blank')
    from datetime import date
    f=d['filters']
    try:
        for name in ('date_from','date_to'):
            if f[name]: date.fromisoformat(f[name])
        if f['date_from'] and f['date_to'] and f['date_from']>f['date_to']: raise ValueError()
    except ValueError: raise HTTPException(422,'Invalid date range')
    tax=taxonomy(indexable(load_tickets()))
    for field,key in {'application':'applications','category':'categories','subcategory':'subcategories','status':'statuses','assignment_group':'assignment_groups','environment':'environments'}.items():
        if any(v not in tax[key] for v in f[field]): raise HTTPException(422,'Invalid filter value')
    return get_engine().analyze(d,actor_id=role['id'])
@app.get('/analyses/{id}')
def read_analysis(id:int,role=Depends(current_user)):
    try: return get_engine().store.get(id)
    except KeyError: raise HTTPException(404,'Analysis not found')
@app.post('/analyses/{id}/feedback')
def feedback(id:int,body:Feedback,role=Depends(analyst)):
    quota('write_user',role['id'],'WRITES_PER_MINUTE',60)
    try: get_engine().store.feedback(id,body.target,body.verdict,body.comment,role['id']); return {'status':'recorded'}
    except KeyError: raise HTTPException(404,'Analysis not found')
    except ValueError as e: raise HTTPException(422,str(e))
@app.post('/analyses/{id}/resolve')
def resolve(id:int,role=Depends(analyst)):
    quota('write_user',role['id'],'WRITES_PER_MINUTE',60)
    try: get_engine().store.resolve(id,role['id']); return {'status':'recorded','note':'Analyst-reported resolution only; no ITSM change performed.'}
    except KeyError: raise HTTPException(404,'Analysis not found')
    except ValueError as e: raise HTTPException(409,str(e))
@app.get('/metrics')
def metrics(role=Depends(current_user)): return get_engine().store.metrics()

@app.get('/analyses')
def history(limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0),user=Depends(current_user)):
    return get_engine().store.history(limit,offset)
@app.get('/analyses/{id}/events')
def events(id:int,user=Depends(current_user)):
    try: get_engine().store.get(id); return get_engine().store.events(id)
    except KeyError: raise HTTPException(404,'Analysis not found')
