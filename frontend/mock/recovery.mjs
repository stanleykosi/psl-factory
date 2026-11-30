// F-59: the four password-recovery routes in the live shapes (API 1.24.0). None needs a signed-in person; both POSTs need
// the current CSRF token. The binding is the cookie psl_mock_recovery ("bound", then "consumed"). Tokens are fixtures only.
//   mock-recovery-good binds the browser; every other token answers ready:false (expired, used, wrong: one answer).
export const RECOVERY_PATHS = ['/api/v1/accounts/recovery/request', '/api/v1/accounts/recovery/link', '/api/v1/accounts/recovery/password'];
export const RECOVERY_COOKIE = 'psl_mock_recovery';
const GOOD_TOKEN = 'mock-recovery-good';
const CSRF_FAILED = { code: 'csrf_failed', message: 'Your session check failed. Reload and try again.' };
const UNAVAILABLE = { code: 'recovery_unavailable', message: 'This recovery session is unavailable.' };
const SCENARIO_ERRORS = {
  429: { code: 'rate_limited', message: 'Too many requests.' },
  500: { code: 'server_error', message: 'Something went wrong.' },
  503: { code: 'unavailable', message: 'Not available right now.' },
};

const cookie = (value) => ({ 'Set-Cookie': `${RECOVERY_COOKIE}=${value}; Path=/; SameSite=Lax` });
const invalid = (fields, message = 'Check the details and try again.') => [422, { code: 'invalid_input', message, fields }];
const text = (value, max) => typeof value === 'string' && value.length >= 1 && value.length <= max;

/** Reply: [status, body, extra headers]. Scenario errors first, then the token check (writes only), then the body. */
export function recoveryRoute({ method, path, raw, scenario, token, expectedToken, cookies }) {
  if (SCENARIO_ERRORS[scenario]) return [Number(scenario), SCENARIO_ERRORS[scenario]];
  const bound = cookies[RECOVERY_COOKIE] === 'bound';
  if (method === 'get') return [200, { ready: bound }];
  if (token !== expectedToken) return [403, CSRF_FAILED];
  let body;
  try {
    body = JSON.parse(raw);
  } catch {
    return invalid([{ name: 'body', message: 'Enter a valid body.' }]);
  }
  if (typeof body !== 'object' || body === null || Array.isArray(body)) return invalid([{ name: 'body', message: 'Enter a valid body.' }]);
  const keys = Object.keys(body);
  if (path.endsWith('/request')) {
    if (keys.some((key) => key !== 'email')) return invalid([{ name: 'body', message: 'Unknown field.' }]);
    if (!text(body.email, 254) || !body.email.includes('@')) return invalid([{ name: 'email', message: 'Enter a valid email address.' }]);
    return [202, { requested: true }];
  }
  if (path.endsWith('/link')) {
    if (keys.some((key) => key !== 'token') || !text(body.token, 128)) return invalid([{ name: 'token', message: 'Enter a valid token.' }]);
    return body.token === GOOD_TOKEN ? [200, { ready: true }, cookie('bound')] : [200, { ready: false }, cookie('none')];
  }
  const bad = keys.filter((key) => key !== 'new_password1' && key !== 'new_password2').map((name) => ({ name, message: 'Unknown field.' }));
  if (!text(body.new_password1, 128)) bad.push({ name: 'new_password1', message: 'Enter a password.' });
  if (!text(body.new_password2, 128)) bad.push({ name: 'new_password2', message: 'Enter a password.' });
  if (bad.length > 0) return invalid(bad);
  if (!bound) return [422, UNAVAILABLE];
  const check = 'Check the new password fields.';
  if (body.new_password1 !== body.new_password2) return invalid([{ name: 'new_password2', message: 'The two password fields didn’t match.' }], check);
  // Test text mirroring the live validators, never rules the page knows.
  if (body.new_password1.length < 12) return invalid([{ name: 'new_password1', message: 'This password is too short. It must contain at least 12 characters.' }], check);
  if (body.new_password1 === 'password1234') return invalid([{ name: 'new_password1', message: 'This password is too common.' }], check);
  return [200, { complete: true }, cookie('consumed')];
}
