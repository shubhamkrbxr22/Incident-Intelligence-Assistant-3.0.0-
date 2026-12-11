"""Invite-only accounts, Argon2id, signed revocable JWT sessions and Google OIDC.
Google's access/ID tokens are never stored or sent to the browser by this app.
"""
import base64
import hashlib
import os
import re
import secrets
import time
from functools import lru_cache
from urllib.parse import urlencode
import httpx
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from typing import Literal
from src.v2.storage import Store, now
from src.api.limits import quota

router = APIRouter(prefix='/auth', tags=['authentication'])
COOKIE='incident_session'; OAUTH_COOKIE='incident_oidc'; ISSUER='incident-assistant'
PH=PasswordHasher(); DUMMY_HASH=PH.hash(secrets.token_urlsafe(32))
ROLES=('admin','analyst','viewer')
Role=Literal['admin','analyst','viewer']

def secret():
    value=os.getenv('JWT_SECRET','')
    if len(value)<32 or value.startswith('replace-'): raise RuntimeError('Configure JWT_SECRET with at least 32 random characters')
    return value

def secure(): return os.getenv('COOKIE_SECURE','1')=='1'
def origin(): return os.getenv('APP_ORIGIN','http://localhost:3000').rstrip('/')
def google_config():
    return os.getenv('GOOGLE_CLIENT_ID',''),os.getenv('GOOGLE_CLIENT_SECRET',''),os.getenv('GOOGLE_REDIRECT_URI',origin()+'/api/auth/google/callback')

def email_key(value):
    value=value.strip().lower()
    if len(value)>254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',value): raise HTTPException(422,'Invalid email address')
    return value

def encode(payload,typ,ttl):
    t=int(time.time()); return jwt.encode({**payload,'iss':ISSUER,'aud':typ,'iat':t,'exp':t+ttl},secret(),algorithm='HS256')
def decode(token,typ):
    return jwt.decode(token,secret(),algorithms=['HS256'],issuer=ISSUER,audience=typ,options={'require':['iss','aud','iat','exp']})

class Accounts:
    def __init__(self,store):
        self.store=store
        with store.connection() as c:
            pk='BIGSERIAL PRIMARY KEY' if store.dsn else 'INTEGER PRIMARY KEY AUTOINCREMENT'
            c.execute(f'CREATE TABLE IF NOT EXISTS users (id {pk}, email TEXT NOT NULL UNIQUE, password_hash TEXT, google_sub TEXT UNIQUE, role TEXT NOT NULL CHECK(role IN (\'admin\',\'analyst\',\'viewer\')), active INTEGER NOT NULL DEFAULT 1, created TEXT NOT NULL)')
            c.execute('CREATE TABLE IF NOT EXISTS auth_sessions (jti TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id), expires BIGINT NOT NULL)')
            c.execute('CREATE INDEX IF NOT EXISTS auth_sessions_expiry ON auth_sessions(expires)')
    def by_email(self,email):
        with self.store.connection() as c:
            r=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone(); return dict(r) if r else None
    def create(self,email,role,password=None):
        email=email_key(email)
        if role not in ROLES: raise HTTPException(422,'Invalid role')
        if password is not None and not 12<=len(password)<=128: raise HTTPException(422,'Password must have 12–128 characters')
        with self.store.connection() as c:
            r=c.execute('INSERT INTO users(email,role,password_hash,created) VALUES (?,?,?,?) ON CONFLICT(email) DO NOTHING RETURNING id',(email,role,PH.hash(password) if password else None,now())).fetchone()
            if not r: raise HTTPException(409,'Account already exists')
        return self.by_email(email)
    def login(self,email,password):
        row=self.by_email(email_key(email)); stored=row['password_hash'] if row and row['password_hash'] else DUMMY_HASH
        try: valid=PH.verify(stored,password)
        except (VerificationError,InvalidHashError): valid=False
        if not valid or not row or not row['active'] or not row['password_hash']: raise HTTPException(401,'Invalid credentials')
        return row
    def google_login(self,claims):
        if claims.get('email_verified') is not True or not claims.get('email') or not claims.get('sub'): raise HTTPException(403,'Verified Google identity required')
        email=email_key(claims['email']); sub=claims['sub']
        # Only pre-invited Google-only users; no automatic linking to password accounts.
        with self.store.connection() as c:
            row=c.execute('SELECT * FROM users WHERE email=?',(email,)).fetchone()
            if not row or not row['active'] or row['password_hash'] or (row['google_sub'] and row['google_sub']!=sub): raise HTTPException(403,'Google account not invited')
            # Google's verified third-party email is not necessarily authoritative.
            if not row['google_sub'] and not (email.endswith('@gmail.com') or claims.get('hd')): raise HTTPException(403,'Initial linking requires Gmail or Google Workspace')
            existing=c.execute('SELECT id FROM users WHERE google_sub=?',(sub,)).fetchone()
            if existing and existing['id']!=row['id']: raise HTTPException(403,'Google identity already linked')
            updated=c.execute('UPDATE users SET google_sub=? WHERE id=? AND active=1 AND (google_sub IS NULL OR google_sub=?) RETURNING id',(sub,row['id'],sub)).fetchone()
            if not updated: raise HTTPException(403,'Google identity could not be linked')
        return self.by_email(email)
    def session(self,row,response):
        jti=secrets.token_urlsafe(32); ttl=3600; t=int(time.time())
        with self.store.connection() as c:
            c.execute('DELETE FROM auth_sessions WHERE expires<=?',(t,)); c.execute('INSERT INTO auth_sessions(jti,user_id,expires) VALUES (?,?,?)',(jti,row['id'],t+ttl))
        token=encode({'sub':str(row['id']),'jti':jti},'session',ttl)
        response.set_cookie(COOKIE,token,max_age=ttl,httponly=True,secure=secure(),samesite='lax',path='/')
        return public(row)
    def current(self,token):
        try:
            p=decode(token,'session'); uid=int(p['sub']); jti=p['jti']
        except (jwt.InvalidTokenError,ValueError,KeyError,TypeError): raise HTTPException(401,'Session invalid or expired')
        with self.store.connection() as c:
            row=c.execute('SELECT u.* FROM users u JOIN auth_sessions s ON s.user_id=u.id WHERE s.jti=? AND u.id=? AND s.expires>? AND u.active=1',(jti,uid,int(time.time()))).fetchone()
        if not row: raise HTTPException(401,'Session revoked or expired')
        return {**public(row),'jti':jti}
    def revoke(self,jti):
        with self.store.connection() as c: c.execute('DELETE FROM auth_sessions WHERE jti=?',(jti,))
    def list(self):
        with self.store.connection() as c: return [public(r) for r in c.execute('SELECT * FROM users ORDER BY id').fetchall()]
    def change(self,uid,role,active):
        with self.store.connection() as c:
            r=c.execute('UPDATE users SET role=?,active=? WHERE id=? RETURNING id',(role,int(active),uid)).fetchone()
            if not r: raise HTTPException(404,'Account not found')
            c.execute('DELETE FROM auth_sessions WHERE user_id=?',(uid,))

def public(row): return {k:row[k] for k in ('id','email','role','active')}
@lru_cache(maxsize=1)
def accounts(): return Accounts(Store())

def current_user(request:Request, db:Accounts=Depends(accounts)):
    token=request.cookies.get(COOKIE)
    if not token: raise HTTPException(401,'Sign in required')
    return db.current(token)

def analyst(user=Depends(current_user)):
    if user['role'] not in ('analyst','admin'): raise HTTPException(403,'Analyst role required')
    return user

def admin(user=Depends(current_user)):
    if user['role']!='admin': raise HTTPException(403,'Administrator role required')
    return user

class Login(BaseModel):
    email:str=Field(max_length=254); password:str=Field(min_length=1,max_length=128)
class Invite(BaseModel):
    email:str=Field(max_length=254); role:Role='analyst'; password:str|None=Field(default=None,min_length=12,max_length=128)
class Change(BaseModel):
    role:Role; active:bool

@router.get('/config')
def config(): return {'google_enabled':all(google_config()[:2])}
@router.post('/login')
def login(body:Login,response:Response,db:Accounts=Depends(accounts)):
    quota('login_account',body.email.strip().lower(),'LOGIN_PER_ACCOUNT_PER_MINUTE',5)
    return db.session(db.login(body.email,body.password),response)
@router.get('/me')
def me(user=Depends(current_user)): return {k:v for k,v in user.items() if k!='jti'}
@router.post('/logout')
def logout(response:Response,user=Depends(current_user),db:Accounts=Depends(accounts)):
    db.revoke(user['jti']); response.delete_cookie(COOKIE,path='/',secure=secure(),httponly=True,samesite='lax'); return {'status':'signed_out'}
@router.get('/users')
def users(user=Depends(admin),db:Accounts=Depends(accounts)): return db.list()
@router.post('/users',status_code=201)
def create_user(body:Invite,user=Depends(admin),db:Accounts=Depends(accounts)): return public(db.create(body.email,body.role,body.password))
@router.patch('/users/{uid}')
def change_user(uid:int,body:Change,user=Depends(admin),db:Accounts=Depends(accounts)):
    if uid==user['id']: raise HTTPException(400,'Cannot change your own admin account')
    db.change(uid,body.role,body.active); return {'status':'updated'}

@router.get('/google/start')
def google_start():
    cid,cs,redirect=google_config()
    if not cid or not cs: raise HTTPException(503,'Google sign-in is not configured')
    state=secrets.token_urlsafe(32); nonce=secrets.token_urlsafe(32); verifier=secrets.token_urlsafe(64)
    challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
    params={'client_id':cid,'redirect_uri':redirect,'response_type':'code','scope':'openid email profile','state':state,'nonce':nonce,'code_challenge':challenge,'code_challenge_method':'S256','prompt':'select_account'}
    response=RedirectResponse('https://accounts.google.com/o/oauth2/v2/auth?'+urlencode(params))
    response.set_cookie(OAUTH_COOKIE,encode({'state':state,'nonce':nonce,'verifier':verifier},'oidc',600),max_age=600,httponly=True,secure=secure(),samesite='lax',path='/')
    return response

@lru_cache(maxsize=1)
def google_jwks(): return jwt.PyJWKClient('https://www.googleapis.com/oauth2/v3/certs',timeout=10)

def exchange_google(code,flow):
    cid,cs,redirect=google_config()
    if not cid or not cs: raise HTTPException(503,'Google sign-in is not configured')
    try:
        token=httpx.post('https://oauth2.googleapis.com/token',data={'code':code,'client_id':cid,'client_secret':cs,'redirect_uri':redirect,'grant_type':'authorization_code','code_verifier':flow['verifier']},timeout=10)
        token.raise_for_status(); raw=token.json()['id_token']; key=google_jwks().get_signing_key_from_jwt(raw)
        claims=jwt.decode(raw,key.key,algorithms=['RS256'],audience=cid,issuer=['https://accounts.google.com','accounts.google.com'],options={'require':['exp','iat','iss','aud','sub','nonce']})
        if not secrets.compare_digest(str(claims['nonce']),flow['nonce']) or claims.get('azp',cid)!=cid: raise ValueError('Wrong nonce or authorized party')
        return claims
    except (httpx.HTTPError,jwt.PyJWTError,KeyError,ValueError,TypeError): raise HTTPException(401,'Google identity verification failed')

@router.get('/google/callback')
def google_callback(request:Request,code:str='',state:str='',error:str='',db:Accounts=Depends(accounts)):
    response=RedirectResponse(origin()+'/?login=google_failed',status_code=303)
    response.delete_cookie(OAUTH_COOKIE,path='/',secure=secure(),httponly=True,samesite='lax')
    try:
        flow=decode(request.cookies.get(OAUTH_COOKIE,''),'oidc')
        if error or not code or not state or not secrets.compare_digest(state,flow['state']): return response
        row=db.google_login(exchange_google(code,flow))
        response.headers['location']=origin()+'/'
        db.session(row,response)
    except (HTTPException,jwt.InvalidTokenError,KeyError,TypeError): pass
    return response
