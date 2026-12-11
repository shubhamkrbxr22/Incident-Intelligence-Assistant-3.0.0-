import pytest
from fastapi.testclient import TestClient
from src.api.main import app
from src.api.auth import accounts, Accounts
from src.api.limits import limiter, Limiter
from src.v2.storage import Store
from src.v2.engine import Engine
from src.v2.retrieval import Retrieval
import src.api.main as main

H={'X-CSRF':'1'}
BODY={'title':'MFA requests going to old phone','description':'MFA approvals still go to my previous phone. New phone has the app but no account in it.'}
PASS='test-password-long-123'
@pytest.fixture
def env(tmp_path,monkeypatch):
    monkeypatch.setenv('JWT_SECRET','test-only-'+('x'*40));monkeypatch.setenv('COOKIE_SECURE','0');monkeypatch.setenv('AUDIT_DB',str(tmp_path/'test.db'));monkeypatch.delenv('DATABASE_URL',raising=False)
    monkeypatch.setenv('LOGIN_PER_MINUTE','100');monkeypatch.setenv('LOGIN_PER_ACCOUNT_PER_MINUTE','100');monkeypatch.setenv('REQUESTS_PER_MINUTE','20')
    accounts.cache_clear();limiter.cache_clear()
    db=accounts();db.create('admin@example.com','admin',PASS);db.create('viewer@example.com','viewer',PASS);db.create('analyst@example.com','analyst',PASS)
    eng=Engine(Retrieval(mode='local'),db.store);monkeypatch.setattr(main,'get_engine',lambda:eng)
    yield db
    accounts.cache_clear();limiter.cache_clear()

def login(c,email='admin@example.com'):
    return c.post('/auth/login',json={'email':email,'password':PASS},headers=H)

def test_access_and_lifecycle(env):
    c=TestClient(app);assert c.get('/analyses').status_code==401;assert c.post('/analyze',json=BODY,headers=H).status_code==401
    assert login(c,'viewer@example.com').status_code==200;assert c.post('/analyze',json=BODY,headers=H).status_code==403;assert c.get('/auth/users').status_code==403
    assert login(c,'analyst@example.com').status_code==200
    r=c.post('/analyze',json=BODY,headers=H);assert r.status_code==200,r.text
    ident=r.json()['analysis_id'];assert c.get('/analyses').json()[0]['id']==ident;assert c.get(f'/analyses/{ident}/events').json()[0]['actor_id']==env.by_email('analyst@example.com')['id']
    assert c.post(f'/analyses/{ident}/feedback',json={'verdict':'useful'},headers=H).status_code==200
    assert c.post(f'/analyses/{ident}/resolve',headers=H).status_code==200
    assert c.get('/metrics').json()['resolution_count']==1

def test_logout_revokes_jwt(env):
    c=TestClient(app);r=login(c);assert r.status_code==200;token=c.cookies.get('incident_session');assert 'HttpOnly' in r.headers['set-cookie'];assert c.post('/auth/logout',headers=H).status_code==200
    c.cookies.set('incident_session',token);assert c.get('/auth/me').status_code==401

def test_csrf_and_request_limit(env,monkeypatch):
    c=TestClient(app);assert c.post('/auth/login',json={'email':'admin@example.com','password':PASS}).status_code==403
    assert c.post('/auth/login',json={'email':'admin@example.com','password':PASS},headers={**H,'Origin':'https://evil.test'}).status_code==403
    monkeypatch.setenv('MAX_REQUEST_BYTES','100');assert c.post('/auth/login',content='x'*101,headers=H).status_code==413

def test_analysis_quota(env,monkeypatch):
    monkeypatch.setenv('REQUESTS_PER_MINUTE','1');c=TestClient(app);login(c);assert c.post('/analyze',json=BODY,headers=H).status_code==200
    r=c.post('/analyze',json=BODY,headers=H);assert r.status_code==429;assert int(r.headers['retry-after'])>0

def test_login_quota(env,monkeypatch):
    monkeypatch.setenv('LOGIN_PER_ACCOUNT_PER_MINUTE','1');c=TestClient(app);assert c.post('/auth/login',json={'email':'admin@example.com','password':'wrong'},headers=H).status_code==401;assert login(c).status_code==429

def test_shared_limit(env):
    from fastapi import HTTPException
    a=Limiter(env.store);b=Limiter(env.store);a.check('test','user',1,3600)
    with pytest.raises(HTTPException) as e:b.check('test','user',1,3600)
    assert e.value.status_code==429

def test_admin_controls(env):
    c=TestClient(app);login(c);assert c.get('/auth/users').status_code==200
    r=c.post('/auth/users',json={'email':'new@example.com','role':'viewer','password':PASS},headers=H);assert r.status_code==201
    viewer=TestClient(app);assert login(viewer,'new@example.com').status_code==200
    assert c.patch('/auth/users/'+str(r.json()['id']),json={'role':'viewer','active':False},headers=H).status_code==200
    assert viewer.get('/auth/me').status_code==401

def test_google_invite_rules(env):
    from fastapi import HTTPException
    env.create('invited@gmail.com','analyst');r=env.google_login({'email':'invited@gmail.com','email_verified':True,'sub':'123'});assert r['google_sub']=='123'
    with pytest.raises(HTTPException):env.google_login({'email':'unknown@gmail.com','email_verified':True,'sub':'456'})
    with pytest.raises(HTTPException):env.google_login({'email':'invited@gmail.com','email_verified':True,'sub':'456'})
