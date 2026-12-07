from django.core.exceptions import ValidationError,PermissionDenied
from adapters.forecast import obj
from adapters.costing import ID,HASH
from .document_validators import typed
import copy
COMPONENT='P14-Q01.commercial_costing_rule_oracle'
SCHEMAS={COMPONENT:('schema:psl/commercial-costing-oracle/v1',obj({'rule_id':ID,'rule_sha256':HASH,'rule_review_id':ID,'oracle_id':ID,'oracle_sha256':HASH,'oracle_review_id':ID}))}
STUDIO_SCHEMA = 'schema:psl/commercial-costing-oracle/v2'
STUDIO_VALUE = copy.deepcopy(SCHEMAS[COMPONENT][1])
STUDIO_VALUE['properties']['studio_source_id'] = ID
STUDIO_VALUE['required'].append('studio_source_id')
WORKBOOK_SCHEMA = 'schema:psl/official-costing-workbook/v1'
WORKBOOK_VALUE = obj({'rule_id': ID, 'rule_sha256': HASH, 'upload_id': ID, 'upload_sha256': HASH})
WORKBOOK_VALUE['properties']['studio_source_id'] = ID

def validate_reference(component,target,case,runtime=False):
    if target.schema_ref == WORKBOOK_SCHEMA:
        from apps.pmo import costing, official_costing_workbook
        from apps.pmo.costing_studio import source_case as studio_case
        value = typed(target, WORKBOOK_SCHEMA, WORKBOOK_VALUE)
        owner = studio_case(None, case, value) if 'studio_source_id' in value else case
        rule = costing.rule_for(owner, value['rule_id'])
        official_costing_workbook.receipt(owner, rule, value)
        return

    studio = target.schema_ref == STUDIO_SCHEMA
    v=typed(target,STUDIO_SCHEMA,STUDIO_VALUE) if studio else typed(target,*SCHEMAS[component])
    from apps.pmo import costing as d
    source_case=case;kept=False
    if studio:
        from apps.pmo.costing_studio import kept as kept_by, source_case as studio_case
        source_case=studio_case(None,case,v);kept=kept_by(case,v['studio_source_id'])
    r=d.rule_for(source_case,v['rule_id']);o=d.oracle_for(r,v['oracle_id'])
    try:rr=d.confirmed(r,kept=kept);review=d.confirmed(r,o,kept=kept)
    except PermissionDenied:raise ValidationError('Current costing owner/oracle authority and source access required')
    expected={'rule_id':r.pk,'rule_sha256':r.sha256,'rule_review_id':rr.pk,'oracle_id':o.pk,'oracle_sha256':o.sha256,'oracle_review_id':review.pk}
    if studio:expected['studio_source_id']=v['studio_source_id']
    if v!=expected:raise ValidationError('Exact current rule, independent oracle and reviews required')
    d.oracle_results(r,o,require_match=True)
