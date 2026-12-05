"""Exercise specialist handoffs in a disposable PostgreSQL database."""
import os
import sys
from pathlib import Path
from uuid import uuid4
import unittest
import traceback
from contextlib import contextmanager
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if os.getenv('RAILWAY_ENVIRONMENT_NAME') not in (None, 'design-acceptance'):
    raise SystemExit('Use the Railway design environment for this check.')
os.environ.update(DJANGO_SETTINGS_MODULE='config.settings', PSL_ENV='development', PSL_DJANGO_UI='1')
os.environ.pop('RAILWAY_PUBLIC_DOMAIN', None)
live = (os.getenv('RAILWAY_ENVIRONMENT_NAME') == 'design-acceptance'
        and os.getenv('RAILWAY_SERVICE_NAME') == 'psl-design-worker' and os.getenv('PSL_RUN_LIVE_RELIABILITY') == '1')
if live:
    os.environ.update(PSL_ACCEPTANCE_SOURCE_MODEL=os.environ['OPENROUTER_MODEL'],
                      PSL_ACCEPTANCE_SOURCE_KEY=os.environ['OPENROUTER_API_KEY'])
os.environ.pop('PSL_OPENROUTER_COORDINATION', None)
for key in ('OPENROUTER_API_KEY','OPENROUTER_MODEL','PSL_STATION_LIVE','PSL_SPECIALIST_LIVE_TEST'):
    os.environ.pop(key, None)
if live:
    os.environ.update(PSL_STATION_LIVE='1',PSL_SPECIALIST_LIVE_TEST='1',PSL_STATION_SUITE='reliability')
import django
django.setup()
from django.conf import settings
from django.test.runner import DiscoverRunner

database = settings.DATABASES['default']
database['TEST']['NAME'] = 'test_factory_reliability_' + uuid4().hex[:12]
if not os.getenv('RAILWAY_ENVIRONMENT_NAME') and os.getenv('PSL_LOCAL_TEST_TEMPLATE'):
    database['TEST']['TEMPLATE'] = os.environ['PSL_LOCAL_TEST_TEMPLATE']

modules = ['specialist_coordination', 'specialist_role_receipts', 'specialist_loop', 'finance_document_review',
           'assistant_open_conversation', 'finance_coordinator_accounts', 'finance_coordinator_operations',
           'pmo_coordinator_stations', 'agent_source_visibility', 'specialist_reliability',
           'file_draft_reviews', 'upload_recovery', 'bid_assignment_work']
labels = ['tests.test_' + name for name in modules]
labels.extend('tests.test_factory_reporting.FactoryReportingTests.' + test for test in
    ['test_verified_comparison_precedes_lead_approval_and_recipient_download',
     'test_incomplete_comparison_cannot_approve_or_send',
     'test_returned_report_requires_explicit_rework_and_new_exact_version_review'])
labels.extend([
    'tests.test_rfp.RFPTests.test_rfp_weekly_report_survives_roundtrip_and_requires_checked_approval',
    'tests.test_factory_rfp.FactoryRFPTests.test_uncertain_publication_reconciles_exact_receipts_before_cancellation',
])
class Results(unittest.TextTestResult):
    def startTest(self, test):
        self.environment = dict(os.environ)
        super().startTest(test)

    def stopTest(self, test):
        os.environ.clear()
        os.environ.update(self.environment)
        super().stopTest(test)

    def addSuccess(self, test):
        super().addSuccess(test)
        print('SPECIALIST_WORKFLOW_PASS', test.id(), flush=True)

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        print('SPECIALIST_WORKFLOW_SKIP', test.id(), reason, flush=True)

    def addFailure(self, test, err):
        super().addFailure(test,err)
        frame = next((f for f in reversed(traceback.extract_tb(err[2])) if Path(f.filename).name.startswith('test_')), None)
        where = f'{Path(frame.filename).name}:{frame.lineno}' if frame else test.id()
        print('SPECIALIST_WORKFLOW_FAILURE',test.id(),where,' '.join(str(err[1]).split())[:450],flush=True)

    def addError(self, test, err):
        super().addError(test,err)
        print('SPECIALIST_WORKFLOW_ERROR',test.id(),type(err[1]).__name__,' '.join(str(err[1]).split())[:450],flush=True)


class WorkflowRunner(DiscoverRunner):
    def get_resultclass(self):
        return Results


def execute():
    return bool(WorkflowRunner(verbosity=2, interactive=False).run_tests(sys.argv[1:] or labels))


if live:
    from adapters import case_uploads
    original_client = case_uploads.storage_client
    prefix = 'acceptance/' + database['TEST']['NAME'] + '/'

    @contextmanager
    def isolated_bucket():
        with original_client() as (client, bucket):
            class Files:
                def __getattr__(self, method):
                    if method not in ('get_object','put_object','delete_object'):
                        raise AttributeError(method)
                    def operation(*, Key, **kwargs):
                        name = prefix+Key
                        result = getattr(client,method)(Key=name,**kwargs)
                        return result
                    return operation
            yield Files(), bucket

    try:
        with patch.object(case_uploads,'storage_client',isolated_bucket):
            raise SystemExit(execute())
    finally:
        with original_client() as (client,bucket):
            pages = client.get_paginator('list_object_versions').paginate(Bucket=bucket,Prefix=prefix)
            for page in pages:
                for item in page.get('Versions', []) + page.get('DeleteMarkers', []):
                    if item['Key'].startswith(prefix):
                        client.delete_object(Bucket=bucket,Key=item['Key'],VersionId=item['VersionId'])
raise SystemExit(execute())
