"""Live Streamlit client: every submission calls FastAPI, never sample JSON."""
import os
from dotenv import load_dotenv
load_dotenv()
import requests
import streamlit as st

st.set_page_config(page_title='Incident Intelligence',page_icon='🛠️',layout='wide')
API=os.getenv('API_URL','http://127.0.0.1:8000').rstrip('/')
KEY=os.getenv('UI_API_KEY','')
def call(method,path,**kwargs):
    response=requests.request(method,API+path,headers={'X-API-Key':KEY},timeout=120,**kwargs); response.raise_for_status(); return response.json()

st.title('Incident Intelligence & Resolution Assistant')
st.caption('Live evidence retrieval • conservative recommendations • analyst-controlled resolution')
with st.sidebar:
    st.header('Workspace')
    page=st.radio('View',['Analyze incident','Performance & audit'])
    st.caption('Assistant never executes fixes or closes an external ticket.')
    st.caption(f'API: {API}')
try:
    health=call('GET','/health'); tax=call('GET','/taxonomy')
except requests.RequestException:
    st.error('Backend unavailable. Start FastAPI first; check API_URL and UI_API_KEY.'); st.stop()
if page=='Analyze incident':
    with st.form('new_ticket'):
        title=st.text_input('Incident title',placeholder='MFA approval sent to old phone',max_chars=250)
        description=st.text_area('Symptoms / exact error / context',height=120,max_chars=6000)
        c1,c2=st.columns(2)
        impact=c1.selectbox('Business impact',['Unknown','low','medium','high']); urgency=c2.selectbox('Urgency',['Unknown','low','medium','high'])
        with st.expander('Search filters'):
            app=st.multiselect('Application',tax['applications']); env=st.multiselect('Environment',tax['environments']); cat=st.multiselect('Category',tax['categories']); status=st.multiselect('Historical status',tax['statuses'])
        go=st.form_submit_button('Analyze live ticket',type='primary')
    if go:
        st.session_state.pop('result',None)
        if not title.strip() or not description.strip(): st.warning('Enter both title and description.')
        else:
            try:
                with st.spinner('Retrieving historical evidence…'):
                    st.session_state.result=call('POST','/analyze',json={'title':title,'description':description,'impact':None if impact=='Unknown' else impact,'urgency':None if urgency=='Unknown' else urgency,'filters':{'application':app,'environment':env,'category':cat,'status':status}})
            except requests.RequestException as e: st.error(f'Analysis failed ({type(e).__name__}); no fix was generated.')
    r=st.session_state.get('result')
    if r:
        st.divider(); st.subheader(r['ticket']['title']); st.caption(f"Audit #{r['analysis_id']} • {r['telemetry']['vector_mode']} vector mode • {r['telemetry']['latency_ms']:.0f} ms")
        labels=r['classification']; cols=st.columns(4)
        for col,f in zip(cols,['category','subcategory','priority','assignment_group']): col.metric(f.replace('_',' ').title(),labels[f] or 'Unknown'); col.caption(f"Agreement / policy completeness: {labels['confidence'][f]:.0%}")
        st.caption(labels['confidence_note'])
        if r['outcome']=='answered': st.success('Evidence-backed historical resolution')
        elif r['outcome']=='multiple_paths': st.warning('Competing causes — verify before action')
        else: st.warning(r['outcome'].replace('_',' ').title())
        st.write(r['decision_reason']); rec=r['recommendation']
        if rec['clarifying_question']: st.info(rec['clarifying_question'])
        if r['open_duplicates']: st.info('Potential open duplicates: '+', '.join(r['open_duplicates']))
        for path in rec['paths']:
            st.markdown('**Possible historical cause**'); st.text(path['root_cause']); st.markdown('**Historical resolution (verbatim, analyst must verify)**')
            for step in path['step_evidence']: st.text(step['step']); st.caption('Source: '+step['ticket_id'])
        with st.expander('Retrieved candidates and relevance signals'):
            st.dataframe([{k:t[k] for k in ['ticket_id','title','status','application','support_score','vector_similarity','term_overlap','code_match','code_conflict']} for t in r['similar']],use_container_width=True)
            for t in r['similar']:
                st.markdown('**'+t['ticket_id']+'**'); st.text(t['description'])
        with st.expander('Decision trace'):
            st.json(r['telemetry'])
        with st.form('feedback_'+str(r['analysis_id'])):
            target=st.selectbox('Feedback target',['recommendation']+[t['ticket_id'] for t in r['similar']]); verdict=st.selectbox('Analyst verdict',['useful','incorrect','unresolved']); comment=st.text_input('Optional note',max_chars=2000)
            if st.form_submit_button('Record feedback'):
                try: call('POST',f"/analyses/{r['analysis_id']}/feedback",json={'target':target,'verdict':verdict,'comment':comment}); st.success('Feedback recorded.')
                except requests.RequestException: st.error('Feedback was not saved.')
        if st.button('Record actual resolution (analyst attestation)'):
            try: call('POST',f"/analyses/{r['analysis_id']}/resolve"); st.success('Resolution timestamp recorded.')
            except requests.RequestException: st.error('Record a recommendation decision first.')
else:
    m=call('GET','/metrics'); c=st.columns(3); c[0].metric('Analyzed tickets',m['analyses']); c[1].metric('P95 latency (ms)',m['latency_ms_p95'] or '—'); c[2].metric('Historical synthetic MTTR (h)',m['historical_synthetic_mttr_hours'] or '—'); st.info(m['note']); st.json(m)
    audit=st.number_input('Analysis ID',min_value=1,step=1)
    if st.button('Retrieve audit record'):
        try: st.json(call('GET',f'/analyses/{audit}'))
        except requests.RequestException: st.error('Audit record not found.')
