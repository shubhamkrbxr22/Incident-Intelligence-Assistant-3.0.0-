"""Evidence-first decision engine. LLM is optional, never a source of fix steps."""
import os
import re
import time
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
from src.masking import mask
from src.v2.retrieval import Retrieval,specific,codes,weights

THRESHOLD=float(os.getenv('EVIDENCE_THRESHOLD','0.46'))
MATRIX={'high':{'high':'P1','medium':'P2','low':'P3'},'medium':{'high':'P2','medium':'P3','low':'P4'},'low':{'high':'P3','medium':'P4','low':'P4'}}
INJECTION=re.compile(r'ignore (all |the |previous |prior )*(instructions|rules)|system prompt|reveal (the |your )?(api key|secret)|override (the )?instructions',re.I)

def now(): return datetime.now(timezone.utc).isoformat()

def priority(impact,urgency):
    return MATRIX.get(impact,{}).get(urgency)

def classify(rows,impact=None,urgency=None):
    usable=[r for r in rows if r['support_score']>=.20]
    labels={}; confidence={}
    for field in ('category','subcategory','assignment_group'):
        relevant=[r for r in usable if field!='subcategory' or r['category']==labels['category']]
        votes=Counter()
        for r in relevant: votes[r[field]]+=r['support_score']
        labels[field]=votes.most_common(1)[0][0] if votes else None
        confidence[field]=round(votes[labels[field]]/sum(votes.values()),3) if votes else 0.
    labels['priority']=priority(impact,urgency); confidence['priority']=1.0 if labels['priority'] else 0.
    return {**labels,'confidence':confidence,'priority_basis':'impact_urgency_policy' if labels['priority'] else 'missing_impact_or_urgency','confidence_note':'Weighted neighbour agreement, not calibrated probability; priority confidence denotes complete policy inputs.'}

def gate(text,rows,labels,threshold=THRESHOLD):
    if INJECTION.search(text): return 'needs_human_review','Suspicious instructions in untrusted ticket text.',[]
    if len(specific(text))<3: return 'needs_clarification','Too little diagnostic detail.',[]
    if labels['priority']=='P1': return 'needs_human_review','Critical incident requires immediate human triage.',[]
    query_codes=codes(text)
    qualified=[r for r in rows if r['status']=='Resolved' and r['root_cause'] and r['resolution'] and not INJECTION.search(r['root_cause']+' '+r['resolution']) and not r['code_conflict'] and (not query_codes or r['code_match']) and r['support_score']>=threshold and r['term_overlap']>=.22]
    if not qualified: return 'needs_human_review','No resolved ticket meets absolute evidence and error-code checks.',[]
    qualified.sort(key=lambda r:-r['support_score']); top=qualified[0]['support_score']; close=[r for r in qualified if r['support_score']>=top-.10]
    causes={r['root_cause'].strip().casefold() for r in close}
    # One matching record is not independent confirmation; distinguish the strong-single case.
    if len(causes)>1:
        return 'multiple_paths','Competing historical causes; verify which symptoms apply before taking action.',close
    if len(close)<2 and top<max(threshold+.12,.58) and not close[0]['code_match']:
        return 'needs_human_review','Only one moderately supported historical case.',[]
    return 'answered','Resolved evidence meets support checks; analyst must verify applicability.',close

def recommend(outcome,qualified):
    paths=[]; seen=set()
    if outcome in ('answered','multiple_paths'):
        for r in qualified:
            cause=r['root_cause']; key=cause.casefold().strip()
            if key in seen: continue
            seen.add(key)
            # Extract whole resolution verbatim: no invented steps, no semantic entailment claim.
            step=r['resolution']; citation={'ticket_id':r['ticket_id'],'quote':step,'reason':'Historical resolution for a matching incident; not an instruction to execute automatically.'}
            paths.append({'root_cause':cause,'steps':[step],'step_evidence':[{'step':step,**citation}],'evidence':[citation]})
            if len(paths)==3: break
    question='Which application/device is affected, what is the exact error, when did it start, and what is the business impact?' if outcome=='needs_clarification' else ('Which observed error or symptom distinguishes these historical cases? Verify before applying a fix.' if outcome=='multiple_paths' else None)
    return {'paths':paths,'confidence':max([r['support_score'] for r in qualified],default=0.),'clarifying_question':question,'confidence_note':'Heuristic support score, not probability.'}

class Engine:
    def __init__(self,retrieval=None,store=None,cross=None,threshold=THRESHOLD):
        self.retrieval=retrieval or Retrieval(); self.store=store; self.cross=cross; self.threshold=threshold
    def analyze(self,ticket,save=True,exclude_id=None,as_of=None,method='adaptive',actor_id=None):
        start=time.perf_counter(); created=now(); title=mask(ticket.get('title','')); description=mask(ticket.get('description','')); text=(title+' '+description).strip()
        filters=ticket.get('filters') or {}; impact=ticket.get('impact'); urgency=ticket.get('urgency'); warnings=[]; stages={}; llm={'status':'disabled','calls':0}
        key=__import__('hashlib').sha256(text.lower().encode()).hexdigest()
        t=time.perf_counter(); candidates=[]; ranked=[]
        try:
            candidates=self.retrieval.search(text,filters,exclude_id=exclude_id,as_of=as_of,method=method); stages['retrieval_ms']=round((time.perf_counter()-t)*1000,2)
            t=time.perf_counter(); feedback=self.store.adjustments(key) if self.store and save else {}
            try: ranked=self.retrieval.rerank(text,candidates,feedback,self.cross)
            except Exception:
                if self.cross is None: raise
                warnings.append('Cross-encoder unavailable; deterministic reranker used.'); ranked=self.retrieval.rerank(text,candidates,feedback)
            stages['rerank_ms']=round((time.perf_counter()-t)*1000,2)
            labels=classify(ranked,impact,urgency); outcome,reason,qualified=gate(text,ranked,labels,self.threshold)
        except Exception:
            labels=classify([],impact,urgency); outcome,reason,qualified='needs_human_review','Retrieval or scoring unavailable; no recommendation generated.',[]; warnings.append('Analysis degraded; inspect service logs.'); ranked=[]
        if os.getenv('LLM_TRIAGE','0')=='1' and ranked and not INJECTION.search(text):
            try:
                from src.v2.llm_triage import apply_triage
                labels,llm=apply_triage(text,ranked,labels)
            except Exception:
                llm={'status':'fallback','calls':0}; warnings.append('Optional LLM triage unavailable; neighbour classification retained.')
        recommendation=recommend(outcome,qualified)
        result={'ticket':{'title':title,'description':description,'filters':filters,'impact':impact,'urgency':urgency},'query_key':key,'classification':labels,'similar':ranked,'outcome':outcome,'decision_reason':reason,'recommendation':recommendation,'open_duplicates':[r['ticket_id'] for r in ranked if r['status']=='Open' and r['support_score']>=self.threshold and not r['code_conflict'] and (not codes(text) or r['code_match'])],'timestamps':{'created_at':created,'recommended_at':now()},'telemetry':{'vector_mode':self.retrieval.mode,'retrieval_method':method,'weights':list(weights(text)),'latency_ms':round((time.perf_counter()-start)*1000,2),'stages':stages,'llm_calls':llm['calls'],'llm_triage':llm,'reranker':'cross_encoder_plus_rules' if self.cross and not warnings else 'deterministic','warnings':warnings}}
        if save and self.store: result['analysis_id']=self.store.save(result,actor_id)
        return result

@lru_cache(maxsize=1)
def get_engine():
    from src.v2.storage import Store
    from dotenv import load_dotenv
    load_dotenv()
    cross=None
    if os.getenv('CROSS_ENCODER','0')=='1':
        from sentence_transformers import CrossEncoder
        try: cross=CrossEncoder(os.getenv('CROSS_ENCODER_MODEL','cross-encoder/ms-marco-MiniLM-L-6-v2'))
        except Exception: cross=None
    try: retrieval=Retrieval()
    except Exception:
        if os.getenv('VECTOR_MODE','local')!='semantic': raise
        # Do not silently fall back: active mode shown in every response.
        retrieval=Retrieval(mode='local') if os.getenv('PGVECTOR_SEARCH','0')!='1' else None
        if retrieval is None: raise
    return Engine(retrieval,Store(),cross)
