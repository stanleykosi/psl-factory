"""Exercise the current session APIs and the same scoped work reader used by the API."""
from django.test import Client

from apps.core.factory_api.work import observed_work


def read(test, path, *, client=None, status=200, query=None):
    response = (client or test.client).get('/api/v1/' + path, query or {})
    test.assertEqual(response.status_code, status, response.content[:700])
    test.assertIn('no-store', response['Cache-Control'])
    return response.json()


def policy_domains(test, actor, case):
    """Read the same authorised impact domains that Setup offers to this person."""
    client = Client()
    client.force_login(actor)
    return read(test, f'setup/{case.pk}/policy-impact', client=client)['available_adapters']


def send(test, path, values, *, client=None, status=200):
    response = (client or test.client).post('/api/v1/' + path, values, content_type='application/json')
    test.assertEqual(response.status_code, status, response.content[:700])
    test.assertIn('no-store', response['Cache-Control'])
    return response.json()


def csrf_denied(test, actor, path, values):
    client = Client(enforce_csrf_checks=True)
    client.force_login(actor)
    denied = send(test, path, values, client=client, status=403)
    test.assertEqual(denied['code'], 'csrf_failed')


def row(actor, work):
    return observed_work(actor, work.pk)[1]


def task(test, task_id, *, client=None):
    result = read(test, f'tasks/{task_id}', client=client)
    test.assertEqual(result['task']['id'], task_id)
    return result['task']


def claim(test, task, *, client=None, status=200):
    return send(test, f'tasks/{task.pk}/claim', {'expected_revision': task.revision}, client=client, status=status)


def decide(test, task, verdict, proof, note, *, client=None, status=200):
    return send(test, f'tasks/{task.pk}/decision', {
        'expected_revision': task.revision, 'verdict': verdict, 'evidence_id': proof, 'note': note,
    }, client=client, status=status)


def queue(test, name, *, client=None, **filters):
    return read(test, 'work', query={'queue': name, **filters}, client=client)['items']


def start(test, case, revision, line, key, intake, *, background=False, client=None, status=200, **extra):
    return send(test, 'work', {
        'case_id': str(case.pk), 'case_revision': revision, 'line': line, 'idempotency_key': key,
        'intake': intake, 'background': background, **extra,
    }, client=client, status=status)


def policy_review(test, case, config, transition, *, client=None, status=200, state_id=None):
    from tests.helpers import rev
    return send(test, f'setup/{case.pk}/policy-configurations/{config.pk}/review', {
        'case_revision': rev(case), 'transition': transition,
        'state_id': config.states.latest('pk').pk if state_id is None else state_id,
    }, status=status, client=client)


def sources(test, case, line, field, *, client=None):
    return read(test, f'projects/{case.pk}/intake-sources', client=client,
                query={'line': line, 'field': field})['items']


def public_runs(actor, case):
    from apps.agents.models import AgentRun
    from apps.core.evidence_access import public_agent_runs
    from apps.identity.factory_access import project_cases
    return public_agent_runs(AgentRun.objects.filter(case=case, case__in=project_cases(actor)))


def versions(work):
    from tests.helpers import rev
    work.refresh_from_db(fields=['revision'])
    return {'expected_revision': work.revision, 'case_revision': rev(work.case)}


def review(test, work, kind, *, client=None, status=200, **values):
    return send(test, f'work/{work.pk}/reviews', {
        **versions(work), 'kind': kind, **values,
    }, client=client, status=status)


def correct(test, work, source, reason, *, client=None, status=200):
    return send(test, f'work/{work.pk}/corrections', {
        **versions(work), 'line': work.definition, 'source': source, 'reason': reason,
    }, client=client, status=status)


def advance(test, work, *, client=None, status=202):
    work.refresh_from_db(fields=['revision'])
    return send(test, f'work/{work.pk}/background', {
        'expected_revision': work.revision, 'enabled': True,
    }, client=client, status=status)


def decisions(test, work, *, client=None):
    return read(test, f'work/{work.pk}/history', query={'kind': 'decision'}, client=client)['items']


def changed_after_verification(test, work, *, client=None):
    """A later source change marks history while the work detail rechecks the current output."""
    verified = queue(test, 'verified', client=client)
    item = next(row for row in verified if row['id'] == work.pk)
    test.assertIn('changed after this was verified', item['status_label'])
    test.assertNotIn(work.pk, [row['id'] for row in queue(test, 'exceptions', client=client)])
