"""Private trial balance files, exact source declarations and actor-owned intake receipts."""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction

from apps.core.factory_api import accounting, accounting_work
from apps.core.models import Audit
from apps.core.workbench import granted
from apps.finance.rules import decimal, number
from apps.workflows import factory_accounting_intake as native
from apps.workflows.factory_accounting import DEFINITION

from .chat_line_tools import Unavailable, cases, display, file_for, invoke, past
from .chat_types import Reply, link, metric

UPLOAD = 'Upload a trial balance'
LIST = 'Show my accounting submissions'
UNITS = 'Confirm source units'
RESUME = 'Resume accounting submission'
STATUS = {
    'received': 'Received', 'configuration_needed': 'Setup needed', 'quarantined': 'Check the file',
    'followup_needed': 'Follow-up needed', 'source_units_needed': 'Check the units', 'started': 'Work started',
}
ACCESS = ('case.read', 'factory.start', 'finance.read', 'finance.import', 'finance.validate', 'finance.source', 'evidence.add')


def projects(conversation):
    return cases(conversation).filter(pk__in=granted(conversation.actor, ACCESS).values('pk')).order_by('title', 'pk')


def _receipt_scope(actor, case, pk):
    native.authority(actor, case)
    return Audit.objects.filter(case=case, actor=actor, action=native.RECEIPT, pk=pk)


def own_receipt(actor, case, pk):
    return _receipt_scope(actor, case, pk).exists()


def _proof(f, items, *, extract=False):
    name, label = ('extract', 'Extract') if extract else ('proof', 'Source proof')
    rows = [(p['id'], f"{label} #{p['id']} · v{p['version']}", f"proof {p['id']}", str(p['id'])) for p in items]
    return f.choose(name, label, rows, auto=False,
                    prompt=('Which recorded trial balance should I use?' if extract else
                            'Which Finance source record supports this declaration?'),
                    empty=('I can’t find a recorded extract. Say “Upload a trial balance” to attach one.' if extract else
                           'This project needs Finance source evidence. Add the extraction proof first, then say “check again”.'))


def _file(f, correction):
    prompt = ('Attach the corrected trial balance' if correction else 'Attach your trial balance') + (
        ' as one UTF-8 CSV with the columns account, amount, currency, period. '
        'The limit is 400,000 bytes and 100,000 characters. I’ll show the details before submitting.')
    if correction:
        prompt = (f"Returned for review · {display(correction['status_reason'])[:350]}\n"
                  f"Keep {correction['entity']} · {correction['period']} · {correction['currency']} · "
                  f"{correction['accounting_basis']}.\n" + prompt)
    ids = f.state.get('attachments', [])
    if len(ids) > 1:
        f.state.pop('attachments')
        f.ask('extract', 'Please choose just one file. ' + prompt, upload=True)
    upload = f.uploaded('extract', 'CSV file', {'.csv'}, prompt)
    if not 0 < upload.size <= 400000:
        f.clear('extract')
        f.state.pop('attachments')
        f.state.pop('files')
        f.ask('extract', prompt, upload=True)
    return upload


def _typed(pattern, value):
    if re.fullmatch(pattern, value, re.ASCII):
        return value
    raise ValueError


def _total(value):
    try:
        return number(decimal(_typed(r'[+-]?(?:\d+(?:\.\d+)?|\.\d+)', value)))
    except ValidationError as exc:
        raise ValueError from exc


def _context(f, correction):
    context = {}
    if correction:
        for k, label in (('entity', 'Entity'), ('period', 'Period'), ('currency', 'Currency'),
                         ('accounting_basis', 'Accounting basis')):
            if k in f.raw and f.raw[k] != correction[k]:
                raise Unavailable('A correction must keep the returned entity, period, currency and accounting basis. '
                                  'Use a new submission for a different scope.')
            f.facts.append((label, correction[k]))
    else:
        context['entity'] = f.field('entity', 'Entity', 'Which entity code appears on the source?', max_len=100,
                                    parse=lambda text: _typed(accounting.REFERENCE['pattern'], text))
        context['period'] = f.field('period', 'Period', 'Which reporting month does the file cover? Use YYYY-MM.',
                                    parse=lambda text: _typed(accounting.PERIOD['pattern'], text))
        context['currency'] = f.field('currency', 'Currency', 'What three-letter currency code does the file use?',
                                      parse=lambda text: _typed(accounting.CCY['pattern'], text.upper()))
        context['accounting_basis'] = f.field('accounting_basis', 'Accounting basis',
            'What accounting basis was used to prepare the export?', max_len=100, suggestions=['Accrual', 'Cash'])
    context['extracted_at'] = f.field('extracted_at', 'Extracted at',
        'When was it actually exported? Give the date and time in Lagos, or include a time zone offset.', parse=past)
    context['completeness'] = f.choose('completeness', 'Completeness', [
        ('complete', 'Complete'), ('partial', 'Partial'), ('unknown', 'Unknown')],
        prompt='Does this extract cover the whole reporting scope?')
    context['control_total'] = f.field('control_total', 'Control total',
        'What control total did the export give? Enter the exact amount without separators, or say “skip” if unavailable.',
        parse=_total, max_len=64, skip=True, suggestions=['Skip'])
    return context


def submit(f, options, correction=None):
    if not options['sources']:
        _proof(f, [])
    upload, evidence_id = None, None
    if f.state['action'] == 'existing':
        evidence_id = _proof(f, options['extracts'], extract=True)
    else:
        upload = _file(f, correction)
    context = _context(f, correction)
    context['source_evidence_id'] = _proof(f, options['sources'])
    reference = f.field('reference', 'Reference',
        'Which reporting reference should I save? Start with a letter or digit and use no spaces.',
        max_len=100, parse=lambda text: _typed(accounting.REFERENCE['pattern'], text))
    f.facts.append(('Supplemental adjustments', 'None'))
    body = dict(case_revision=options['case_revision'], reference=reference)
    if correction:
        body.update(head_id=correction['head'], decision_id=correction['decision'], **context)
        f.confirm('Confirm corrected extract', body,
                  'I’ll submit this changed file for fresh checks. The original return stays in the record.', durable=True)
    else:
        body.update(context=context, evidence_id=evidence_id)
        f.confirm('Confirm trial balance', body,
                  'I’ll submit this trial balance for validation. Accounting work starts only if the source checks pass.',
                  durable=bool(upload))
    body['idempotency_key'] = f.key
    corrected_file = file_for(upload) if correction else None
    with transaction.atomic():
        if correction:
            result = invoke(f.actor, accounting_work.upload_correction, correction['work'], body=body,
                            files={'file': corrected_file})
        else:
            if upload:
                recorded = invoke(f.actor, accounting.extract_file, str(f.case.pk),
                                  body={'case_revision': body['case_revision'], 'upload_id': upload.pk})
                body.update(recorded)
            result = invoke(f.actor, accounting.submit, str(f.case.pk), body=body)
        return _receipt(f, result)


def _resumable(item):
    return not (item['successor_id'] or item['can_confirm_units']) and item['status'] in {
        'received', 'configuration_needed', 'followup_needed', 'source_units_needed'}


def _receipt(f, item):
    pk = item['id']
    declared = _receipt_scope(f.actor, f.case, pk).values_list('data__request', flat=True).first()
    if not isinstance(declared, dict):
        raise PermissionDenied
    work = item['work_id']
    state = dict(flow='accounting', line=DEFINITION, action='submissions', receipt_id=pk, case_id=str(f.case.pk),
                 work_id=work, source_id=item['source_id'])
    status = STATUS.get(item['status'], 'Check the source')
    if item['successor_id']:
        status = 'Earlier submission'
    elif item['status'] == 'source_units_needed' and not item['can_confirm_units']:
        status = 'Conversion needed'
    statements = [f'Submission #{pk} · {status}']
    period = declared.get('period')
    if isinstance(period, str) and re.fullmatch(r'\d{4}-(?:0[1-9]|1[0-2])', period):
        coverage = {'complete': 'You declared the file complete. That declaration alone cannot verify every expected account.',
                    'partial': 'You marked the file as partial. Check what was left out before relying on these totals.'}
        statements.append(f"{period} · " + coverage.get(declared.get('completeness'), 'The file’s coverage is unknown.'))
    links = [link('Open accounting intake', f'/projects/{f.case.pk}/accounts')]
    suggestions = []
    if item['successor_id']:
        statements.append(f"Submission #{item['successor_id']} contains the newer declaration. This original is preserved.")
        suggestions.append(f"Check accounting submission #{item['successor_id']}")
    elif item['can_confirm_units']:
        statements.append('I need the units shown on the export and the evidence for them before calculations can begin.')
        suggestions.append(UNITS)
    elif item['status'] == 'source_units_needed':
        statements.append('The units are recorded. Finance needs a matching conversion rule before calculations can '
                          'begin. Ask me to resume this submission once the rule is active.')
        suggestions.append(RESUME)
    elif work:
        statements.append(f'The submission is linked to accounting work #{work}. Check progress for the review outcome.')
        links.append(link('Open work', f'/work/{work}'))
        suggestions.append('Check accounting work')
    elif item['status'] == 'quarantined':
        statements.append('The original stays in your history. Submit a fresh extract with the corrected values.')
        suggestions.append(UPLOAD)
    elif _resumable(item):
        statements.append('Resolve the hold first. I can recheck this same submission without another upload.')
        suggestions.append(RESUME)
    for record in item['finding_details'][:4]:
        if record['code'] == 'source_units_needed':
            continue
        location = f"Line {record['line']} · " if record['line'] and not record['message'].startswith('Line ') else ''
        message = display(record['message'])[:240]
        if record['code'] == 'amount_missing':
            message = 'An amount is missing. It remains unknown.'
        elif record['code'] == 'configuration_needed' and message.startswith('D06.source_schema_ref'):
            message = 'Finance needs the source file format set up.'
        statements.append('• ' + location + message)
    if len(item['finding_details']) > 4:
        statements.append('Open the intake record for the remaining findings.')
    statements.append('No ledger entry was posted.')
    facts = [metric('Submission', f'#{pk}'), metric('Findings', len(item['findings']))]
    return Reply('\n'.join(statements), state=state, title=f.title, status=status,
                 metrics=facts, links=links, suggestions=suggestions + [LIST], work_id=work)


def submission(f, options):
    action = f.state['action']
    rows = [r for r in options['submissions'] if (action == 'submissions' or
            action == 'units' and r['can_confirm_units'] or action == 'resume' and _resumable(r))]
    if not rows:
        f.reply('There’s no matching submission among your latest 30 in this project. '
                'I can check your other submissions or take a new trial balance.', 'No matching submission',
                suggestions=[UPLOAD] if action == 'submissions' else [LIST, UPLOAD])
    labels = [(r['id'], f"Submission #{r['id']} · {STATUS.get(r['status'], 'Check the source')}", str(r['id'])) for r in rows]
    pk = f.choose('receipt', 'Submission', labels, prompt='Which of your recent submissions should I check?')
    item = next(r for r in rows if r['id'] == pk)
    if action == 'submissions':
        return _receipt(f, item)
    body = dict(case_revision=options['case_revision'])
    if action == 'units':
        unit = f.choose('unit', 'Units', [(value, label, value) for value, label in native.UNIT_CHOICES],
                        prompt='How are the amounts expressed in the original export?')
        proof = _proof(f, options['sources'])
        note = f.field('note', 'Evidence note', 'Where did you confirm these units in the source?')
        body.update(action='confirm_units', unit=unit, evidence_id=proof, note=note)
        f.confirm('Confirm unit declaration', body,
                  'I’ll save the observed units in a new submission and keep the original. Conversion still needs an approved rule.')
    else:
        body.update(action='resume')
        f.confirm('Confirm submission recheck', body, 'I’ll recheck the held submission using the original extract.')
    with transaction.atomic():
        return _receipt(f, invoke(f.actor, accounting.resume, str(f.case.pk), pk, body=body))
