import json
import re
from contextlib import nullcontext
from datetime import datetime
from functools import wraps
from itertools import islice

from django.core.exceptions import ObjectDoesNotExist, PermissionDenied, RequestDataTooBig, ValidationError
from django.http import Http404, HttpResponseBase, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from jsonschema import Draft202012Validator, FormatChecker, validators

from apps.core.read_budget import ReadLimit
from apps.core.read_observation import read_only_request
from apps.identity.factory_access import LineNotInRole

from .refusal_codes import classify


MAX_JSON_BYTES = 256 * 1024
FORMATS = FormatChecker()
REQUIRED_MEMBER = re.compile(r"'(.*)' is a required property")


@FORMATS.checks('date-time')
def _check_datetime(value):
    # A nullable date-time (e.g. an open-ended policy) uses JSON null.
    # The schema's type constraint still rejects null for a required instant.
    if value is None:
        return True
    if not isinstance(value, str) or ('T' not in value and 't' not in value and ' ' not in value):
        return False
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00').replace('z', '+00:00'))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None
STRICT_VALIDATOR = validators.extend(
    Draft202012Validator,
    type_checker=Draft202012Validator.TYPE_CHECKER.redefine('integer', lambda _, value: type(value) is int),
)

TEXT = {'type': 'string', 'minLength': 1}
ID = {'type': 'integer', 'minimum': 1, 'maximum': 2**63 - 1}
REVISION = {'type': 'integer', 'minimum': 1, 'maximum': 2**31 - 1}
BOOLEAN = {'type': 'boolean'}
UUID = {'type': 'string', 'format': 'uuid'}
DATETIME = {'type': 'string', 'format': 'date-time'}


def obj(properties, *, optional=()):
    return {'type': 'object', 'properties': properties,
            'required': [key for key in properties if key not in optional],
            'additionalProperties': False}


def array(items, *, limit=None):
    schema = {'type': 'array', 'items': items}
    if limit is not None:
        schema['maxItems'] = limit
    return schema


def choice(*values):
    return {'type': 'string', 'enum': list(values)}


def nullable(schema):
    return {'anyOf': [schema, {'type': 'null'}]}


class Problem(Exception):
    def __init__(self, status, code, message, *, fields=None, next=None, retry_after=None):
        self.retry_after = retry_after
        self.status, self.code, self.message, self.fields, self.next = status, code, message, fields, next


def error(status, code, message, *, fields=None, next=None):
    body = {'code': code, 'message': message}
    if fields:
        body['fields'] = fields
    if next:
        body['next'] = next
    return JsonResponse(body, status=status, headers={'Cache-Control': 'no-store'})


def missing():
    return error(404, 'not_found', 'This record is unavailable.')


@sensitive_variables('raw', 'body', 'failures')
def json_body(request, schema):
    if request.content_type != 'application/json':
        raise Problem(415, 'unsupported_media_type', 'Send an application/json request.')
    try:
        raw = request.body
        if len(raw) > MAX_JSON_BYTES:
            raise Problem(413, 'request_too_large', 'The request exceeds the JSON size limit.')
        body = json.loads(raw, parse_constant=_invalid_constant)
    except RequestDataTooBig:
        raise Problem(413, 'request_too_large', 'The request exceeds the JSON size limit.') from None
    except (ValueError, RecursionError):
        raise Problem(400, 'invalid_json', 'Send a valid JSON document.') from None
    failures = list(islice(STRICT_VALIDATOR(schema, format_checker=FORMATS).iter_errors(body), 12))
    if failures:
        fields = [{'name': _field_name(item), 'message': _plain_failure(item)} for item in _leaf_failures(failures)][:12]
        raise Problem(422, 'invalid_input', 'Something you entered needs changing.', fields=fields)
    return body


# 10 Dec 2026: a refused field says what is wrong with it in plain words, never "check the required fields and allowed values".
PLAIN_FAILURES = {
    'minLength': 'Write something here; it can’t be empty.',
    'maxLength': 'This is too long. Shorten it.',
    'required': 'Something needed is missing.',
    'enum': 'Choose one of the listed options.',
    'const': 'Choose one of the listed options.',
    'format': 'This isn’t in the form expected, such as a date.',
    'type': 'This isn’t the kind of value expected.',
    'minimum': 'This number is too small.',
    'maximum': 'This number is too large.',
}


def _leaf_failures(failures):
    """A failed "one of these shapes" names the field that is wrong in the shape nearest the one sent, not the whole body."""
    leaves = []
    for item in failures:
        if item.validator in ('oneOf', 'anyOf') and item.context:
            branches = {}
            for inner in item.context:
                branches.setdefault(inner.schema_path[0], []).append(inner)
            # the shape with the fewest faults, and one that names the chosen action rather than refusing it, is the one meant
            nearest = min(branches.values(), key=lambda errors: (len(errors), any(e.validator == 'const' and list(e.absolute_path)[-1:] == ['action'] for e in errors)))
            leaves.extend(_leaf_failures(nearest))
        else:
            leaves.append(item)
    return leaves


def _field_name(item):
    """The field a refusal is about; a missing member is named, not just the body that lacks it."""
    path = list(item.absolute_path)
    missing = REQUIRED_MEMBER.match(item.message) if item.validator == 'required' else None
    return '.'.join(map(str, path + ([missing.group(1)] if missing else []))) or 'body'


def _plain_failure(item):
    return PLAIN_FAILURES.get(item.validator, 'This isn’t a value that can be used here.')


def _invalid_constant(value):
    raise ValueError(value)


def multipart_body(request, schema):
    if request.content_type != 'multipart/form-data':
        raise Problem(415, 'unsupported_media_type', 'Send a multipart form.')
    expected = schema['properties']
    names = (set(request.POST) | set(request.FILES)) - {'csrfmiddlewaretoken'}
    invalid = (names - set(expected)) | (set(schema['required']) - names)
    for name in names & set(expected):
        field = expected[name]
        binary = field.get('format') == 'binary'
        values, other = (request.FILES, request.POST) if binary else (request.POST, request.FILES)
        count = len(values.getlist(name))
        repeated = not binary and field.get('type') == 'array'
        if name in other or (repeated and count > field.get('maxItems', 100)) or (not repeated and count != 1):
            invalid.add(name)
        elif not binary and 'const' in field and values[name] != field['const']:
            invalid.add(name)
    if invalid:
        fields = [{'name': name, 'message': 'Send the declared field once in the correct part.'}
                  for name in sorted(invalid)[:12]]
        raise Problem(422, 'invalid_input', 'Check the multipart fields.', fields=fields)


# 8 Dec 2026: a rule the step needs that Setup has not got yet, said in business words (never "D11.x: MISSING ...").
SETUP_WORDS = {
    'D11.engagement_assignment': 'who confirms the project manager for a new engagement',
    'D11.project_identifiers': 'who registers a new engagement and how its project reference is formed',
    'D11.engagement_identity_resolution': 'who settles two projects that may be the same engagement',
    'D11.shared_project_view': 'what the shared project view shows',
    'D11.planning_alignment': 'how the departments’ planning inputs are lined up',
}


def setup_missing(message):
    """The plain sentence for a policy hold on one of the engagement rules, or None."""
    component, _, rest = message.partition(': ')
    if component in SETUP_WORDS:
        return f'Setup is missing {SETUP_WORDS[component]}. Ask the PMO Lead to set it in Setup.'
    return None


def validation_parts(exc):
    """Return (status, code, sentence) for a native refusal."""
    message = exc.messages[0]
    if getattr(exc, 'code', None) == 'invalid_station_payload':
        return 400, 'invalid_input', message
    plain = setup_missing(message)
    if plain:
        return 422, 'setup_required', plain
    prefix, _, reason = message.partition(':')
    known = classify(message)
    if known:
        return known[0], known[1], reason.strip() if prefix in {'STALE_VERSION', 'STALE_EVIDENCE', 'CONFLICT'} and reason.strip() else message
    if prefix in {'STALE_VERSION', 'STALE_EVIDENCE', 'CONFLICT', 'IDEMPOTENCY_CONFLICT'}:
        return 409, prefix.lower(), reason.strip() or 'Reload and check the current record.'
    if message.startswith('Stale revision'):
        return 409, 'stale_version', 'Reload and check the current record.'
    if prefix in {'policy_unconfigured', 'policy_missing', 'owner_needed', 'configuration_needed'}:
        return 422, 'setup_required', reason.strip() or 'This action needs current setup.'
    return 422, 'action_unavailable', message


def validation_problem(exc):
    return error(*validation_parts(exc))


def endpoint(*, method='GET', request=None, response=None, status=200, summary, query=None,
             required_query=(), path_parameters=None, multipart=False, authenticated=True, media_type='application/json'):
    """Describe one operation and apply the same request contract at runtime."""
    def decorate(fn):
        @never_cache
        @wraps(fn)
        @sensitive_post_parameters()
        @sensitive_variables('kwargs')
        def view(http, *args, **kwargs):
            methods = [method, 'HEAD'] if method == 'GET' else [method]
            if authenticated and (not http.user.is_authenticated or not http.user.is_active):
                return error(401, 'unauthenticated', 'Sign in to continue.')
            if http.method not in methods:
                result = error(405, 'method_not_allowed', 'The requested method is unavailable.')
                result['Allow'] = ', '.join(methods)
                return result
            try:
                if request is not None:
                    if multipart:
                        multipart_body(http, request)
                    else:
                        kwargs['body'] = json_body(http, request)
                with read_only_request() if method == 'GET' else nullcontext():
                    result = fn(http, *args, **kwargs)
                if media_type != 'application/json':
                    if (not isinstance(result, HttpResponseBase) or result['Content-Type'] != media_type
                            or result.status_code != status):
                        raise TypeError('The declared download response must match its media type and status.')
                    return result
                return JsonResponse(result, status=status)
            except Problem as exc:
                response = error(exc.status, exc.code, exc.message, fields=exc.fields, next=exc.next)
                if exc.retry_after is not None:
                    response['Retry-After'] = str(exc.retry_after)
                return response
            except (Http404, ObjectDoesNotExist):
                return missing()
            except RequestDataTooBig:
                return error(413, 'request_too_large', 'The request exceeds the application size limit.')
            except LineNotInRole as exc:
                return error(403, 'line_not_in_role', str(exc))
            except PermissionDenied:
                return error(403, 'forbidden', 'You do not have permission for this action.')
            except ReadLimit:
                return error(503, 'read_limited', 'The source needs a closer review. Check its current record.')
            except ValidationError as exc:
                return validation_problem(exc)
        view.operation = {'method': method, 'request': request, 'response': response, 'status': status,
                          'summary': summary, 'query': query or {}, 'required_query': required_query,
                          'path_parameters': path_parameters or {}, 'multipart': multipart, 'authenticated': authenticated,
                          'media_type': media_type}
        return view
    return decorate
