import json
import os
import subprocess
import sys
from django.conf import settings
from django.db import connection
from apps.baas import support_agent as native,support_release as d
from apps.policy.support_release_validators import COMPONENT
from .support_agent_helpers import fixture,extracted
from .support_helpers import policy


def run_support_worker(case_id):
    """Use the parent test's isolated database, including Django's parallel suffix."""
    database = connection.settings_dict['NAME']
    if not database.startswith('test_'):
        raise RuntimeError('The support worker test requires an isolated test database.')
    return subprocess.run(
        [sys.executable, str(settings.BASE_DIR / 'manage.py'), 'work_support_responses',
         '--case', str(case_id), '--limit', '1'],
        cwd=settings.BASE_DIR, capture_output=True, text=True, timeout=60,
        env=dict(os.environ, PGDATABASE=database, PYTHONIOENCODING='utf-8'),
    )


def ready(prefix='response-release',configured=True):
 f=fixture(prefix);r=extracted(f);draft=native.reuse(f['actor'],f['case'].pk,r.pk,'response-draft');native.review(f['reviewer'],f['case'].pk,draft.pk,'approve');f['draft']=draft
 f['release_rules']=dict(json.loads((settings.BASE_DIR/'fixtures/support-release.json').read_text(encoding='utf-8'))['rules'],releaser_id=f['reviewer'].pk,recipient_id=f['actor'].pk)
 if configured:f['release_policy']=policy(f,COMPONENT,f['release_rules'])
 return f

def packet(f,key='response'):
 return d.prepare(f['actor'],f['case'].pk,f['draft'].pk,key)
def release(f,p=None):
 p=p or packet(f);d.decide(f['reviewer'],f['case'].pk,p.pk,'release');return d.Job.objects.get(packet=p)
