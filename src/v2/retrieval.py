"""Reproducible local retrieval plus optional dense semantic backend and pgvector."""
import hashlib
import json
import os
import re
from collections import Counter
from functools import lru_cache

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from src.data import load_tickets, indexable
from src.masking import mask

FIELDS = ('application','category','subcategory','status','assignment_group','environment')
PUBLIC = ('ticket_id','title','description','category','subcategory','priority','application','environment','assignment_group','status','root_cause','resolution','created_at','resolved_at')
STOP = set('a an the is are was were be been to of and or it in on at for my i me we our with from this that as by have has had can could please help issue problem error not working system'.split())
CODE = re.compile(r'\b(?:0x[0-9a-f]+|[a-z]{2,}[-_]?\d{2,}|(?:error|code)\s*[:#-]?\s*\d{2,})\b', re.I)

def words(text):
    return re.findall(r'[a-z0-9]+', text.lower())

def specific(text):
    return set(words(text)) - STOP

def codes(text):
    return {re.sub(r'^(error|code)\s*[:#-]?\s*', '', c.lower()).replace('-', '').replace('_','') for c in CODE.findall(text)}

def public(row):
    return {k: mask(str(row.get(k) or '')) for k in PUBLIC}

def text_of(row):
    return mask(f"{row['title']} {row['description']}")

def weights(text):
    # Initial policy, tuned only on validation data if changed.
    return (0.80, 0.20) if codes(text) else (0.35, 0.65)

def allowed(row, filters, as_of=None):
    if any(filters.get(f) and row[f] not in filters[f] for f in FIELDS):
        return False
    day = row['created_at'][:10]
    if filters.get('date_from') and day < filters['date_from']: return False
    if filters.get('date_to') and day > filters['date_to']: return False
    if as_of and (row['created_at'] >= as_of or (row['status'] == 'Resolved' and (not row['resolved_at'] or row['resolved_at'] >= as_of))): return False
    return True

class Retrieval:
    def __init__(self, rows=None, mode=None):
        self.rows = [public(r) for r in indexable(load_tickets() if rows is None else rows)]
        self.texts = [text_of(r) for r in self.rows]
        if not self.rows: raise ValueError('No searchable tickets')
        self.mode = mode or os.getenv('VECTOR_MODE','local')
        self.fingerprint = hashlib.sha256(json.dumps([self.mode,os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2'),[(r['ticket_id'],t) for r,t in zip(self.rows,self.texts)]], ensure_ascii=False).encode()).hexdigest()
        self.counts = [Counter(words(t)) for t in self.texts]
        self.lengths = np.array([sum(c.values()) for c in self.counts], dtype=float)
        self.avgdl = max(1., self.lengths.mean())
        df = Counter(w for c in self.counts for w in c)
        self.idf = {w: np.log(1+(len(self.rows)-n+.5)/(n+.5)) for w,n in df.items()}
        self.word = TfidfVectorizer(ngram_range=(1,2),sublinear_tf=True,token_pattern=r'(?u)\b\w+\b')
        self.char = TfidfVectorizer(analyzer='char_wb',ngram_range=(3,5),min_df=1,sublinear_tf=True)
        self.wmat = self.word.fit_transform(self.texts)
        self.cmat = self.char.fit_transform(self.texts)
        self.model = None
        self.dense = None
        if self.mode == 'semantic':
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(os.getenv('EMBEDDING_MODEL','sentence-transformers/all-MiniLM-L6-v2'))
            self.dense = np.asarray(self.model.encode(self.texts,normalize_embeddings=True),dtype=np.float32)
        elif self.mode != 'local': raise ValueError('VECTOR_MODE must be local or semantic')
        self.pg = None
        if os.getenv('PGVECTOR_SEARCH','0') == '1':
            if self.dense is None: raise ValueError('pgvector search requires VECTOR_MODE=semantic')
            from src.v2.vector_db import VectorDB
            self.pg = VectorDB(self.fingerprint,self.rows,self.dense)

    def bm25(self, text):
        out = np.zeros(len(self.rows)); norm = 1.5*(.25+.75*self.lengths/self.avgdl)
        for w in set(words(text)):
            if w not in self.idf: continue
            tf = np.array([c.get(w,0) for c in self.counts],dtype=float)
            out += self.idf[w]*tf*2.5/(tf+norm)
        return out

    @lru_cache(maxsize=256)
    def vector(self,text):
        lexical = (.65*(self.wmat @ self.word.transform([text]).T).toarray().ravel()+.35*(self.cmat @ self.char.transform([text]).T).toarray().ravel())
        if self.dense is None: return lexical, lexical, None
        q = self.model.encode([text],normalize_embeddings=True)[0]
        return self.dense @ q, lexical, q

    def search(self,text,filters=None,k=20,method='adaptive',exclude_id=None,as_of=None):
        text=mask(text); filters=filters or {}
        ids=[i for i,r in enumerate(self.rows) if r['ticket_id']!=exclude_id and allowed(r,filters,as_of)]
        if not ids: return []
        bm=self.bm25(text); vec,lex,q=self.vector(text)
        if self.pg is not None:
            vec=np.zeros(len(self.rows)); matches=self.pg.scores(q,[self.rows[i]['ticket_id'] for i in ids]);
            for i in ids: vec[i]=matches[self.rows[i]['ticket_id']]
        b_order=sorted(ids,key=lambda i:(-bm[i],self.rows[i]['ticket_id'])); v_order=sorted(ids,key=lambda i:(-vec[i],self.rows[i]['ticket_id']))
        br={i:j+1 for j,i in enumerate(b_order)}; vr={i:j+1 for j,i in enumerate(v_order)}
        wb,wv=weights(text) if method=='adaptive' else (1/3,2/3)
        def score(i): return wb/(60+br[i])+wv/(60+vr[i])
        order=b_order if method=='bm25' else v_order if method=='vector' else sorted(ids,key=lambda i:(-score(i),self.rows[i]['ticket_id']))
        result=[]
        for i in order[:k]:
            result.append({**self.rows[i],'bm25_rank':br[i],'vector_rank':vr[i],'bm25_score':float(bm[i]),'vector_similarity':float(vec[i]),'lexical_similarity':float(lex[i]),'fused_score':float(score(i))})
        return result

    def rerank(self,text,candidates,feedback=None,cross=None):
        query_terms=specific(text); query_codes=codes(text); feedback=feedback or {}
        result=[]
        cross_scores=cross.predict([(text,text_of(r)) for r in candidates]) if cross is not None and candidates else None
        for j,r in enumerate(candidates):
            target=text_of(r); terms=specific(target); target_codes=codes(target)
            overlap=len(query_terms & terms)/max(1,len(query_terms))
            # An explicitly different code is not interchangeable evidence.
            mismatch=bool(query_codes and target_codes and not query_codes & target_codes)
            exact=bool(query_codes & target_codes)
            sim=max(0.,min(1.,r['vector_similarity']))
            lexical=r['lexical_similarity']
            score=.52*sim+.28*overlap+.20*lexical
            if exact: score=min(1.,score+.12)
            if cross_scores is not None: score=.75*score+.25*float(1/(1+np.exp(-np.clip(cross_scores[j],-30,30))))
            if mismatch: score*=.20
            rank_score=max(0.,min(1.,score+feedback.get(r['ticket_id'],0.)))
            result.append({**r,'rank_score':round(rank_score,5),'rerank_score':round(score*10,4),'support_score':round(score,5),'term_overlap':round(overlap,4),'code_match':exact,'code_conflict':mismatch,'cause_label':r['root_cause']})
        return sorted(result,key=lambda r:(-r['rank_score'],r['ticket_id']))[:5]
