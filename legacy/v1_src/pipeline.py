"""Compatibility entry point for the upgraded live pipeline."""
from src.v2.engine import get_engine

def analyze(ticket,save=True,exclude_id=None):
    return get_engine().analyze(ticket,save=save,exclude_id=exclude_id)

if __name__=='__main__':
    import json
    print(json.dumps(analyze({'title':'MFA push notifications not arriving','description':'Outlook sign-in says notification but authenticator app only shows it when opened.','impact':'low','urgency':'medium'},save=False),indent=2))
