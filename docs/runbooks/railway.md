# Railway deployment

## GitHub to Railway

Railway follows `stanleykosi/psl-factory` on `main` for the API, worker and frontend in design-acceptance and production. Enable **Wait for CI** on every trigger. Require successful backend-checks, frontend-checks and security-checks runs on the exact main push SHA for each release. A PR result or an earlier SHA cannot authorize it. Both environments follow these checks independently. Production does not wait for a separate design sign-off. Use pull requests for changes that need review before release. Avoid manual CLI uploads over a connected service.

| Service | Source root | Build |
| --- | --- | --- |
| API | Repository root | Root Dockerfile |
| Worker | Repository root | /deploy/worker/Dockerfile |
| Frontend | /frontend | Railpack |

If a deployment stalls, check the main commit, GitHub checks, Railway trigger branch, GitHub integration permissions and build logs. Restore the service to a reviewed main revision. Keep both environments' databases and secrets separate.

## Trusted ingress

Set `PSL_TRUSTED_PROXIES` on the API to the comma-separated, exact ingress peer IPs or canonical CIDRs owned by the proxy infrastructure. Confirm the last hop from the server's socket peer address in each environment. Never trust all addresses or a shared client network. An empty list ignores forwarded headers and can cause HTTPS redirect loops behind TLS termination.

Have the edge overwrite `X-Forwarded-Proto` with one scheme and replace `X-Forwarded-For` or append the observed client IP. Restrict WSGI forwarded-header trust to the same ingress. After deployment, verify HTTP redirects to HTTPS once on a non-health route, HTTPS loads, and the application sees the known client IP even with spoofed forwarded headers. Verify an untrusted direct peer cannot override either scheme or address.

## Local checkout

The Windows task **PSL Factory main sync** only updates the local checkout. It runs at sign-in and every five minutes while signed in. It leaves other branches, local tracked edits, unpublished commits, active Git operations and conflicting untracked files alone. Resolve any local conflict and the next run will retry. Review `%LOCALAPPDATA%\PSLFactorySync\sync.log` for holds. Run `./scripts/install-main-sync.ps1` from reviewed main in PowerShell 7.3+ to refresh the pinned task. Git must be authenticated. Railway deployment works even if the task is disabled or the computer is off.

## Check release parity

Run `./scripts/verify-railway-sync.ps1` in PowerShell 7.2+ with Railway SSH access after release. This read-only check compares local and GitHub main, checks all six successful deployment IDs for changes and compares running source files with Git. It compares server manifests and the installed Python inventory, service UID/GID and runtime access. For Next.js it checks source, public assets, scripts, TypeScript and Next configuration, the lockfile and installed direct runtime versions. It validates the generated Next manifests and prints their combined fingerprint. Compare that fingerprint with the recorded build for that deployment. This check alone cannot attest to an image digest or reproducible build. Record the provider image digest separately. No secrets, data or generated voice pack enter the source hash. Use `-InspectRevision <commit>` only to diagnose an existing deployment. Keep the two databases, credentials and buckets separate.

Each Railway environment runs a public HTTPS API, a private worker, and PostgreSQL with persistent storage. The API mounts its own volume at `/app/.runtime` for local operator artifacts. The worker handles bounded batches of milestone handoffs, controlled publications, invoice jobs and department approval routes.

| Environment | Public API | Private worker | PostgreSQL |
| --- | --- | --- | --- |
| Production | `psl-production-api` | `psl-production-worker` | `psl-production-postgres` |
| Design acceptance | `psl-design-api` | `psl-design-worker` | `psl-design-postgres` |

Staff start a process from **Start work** or continue an existing department record. The coordinator schedules the assigned specialists and resumes when the required evidence and business decisions arrive. The private storage buckets hold file bytes. PostgreSQL holds the case, source identity, report digest, review, job state and receiving record. The API and worker services use bucket variable references prefixed `PSL_UPLOAD_`. The worker alone holds the operational `OPENROUTER_API_KEY`. Both services use `OPENROUTER_MODEL` to select the model. Its eight specialists work on scoped source projections. Operational model use requires current project authorisation. File intake supports UTF-8 text, CSV, Word, Excel and PDFs with selectable text, within the extraction limits. [Coordinator contract](../design/coordinator-specialists.md)

- Use an HTTP readiness check on each website at `/` and on each API at `/health/`, with a 300-second timeout. The worker has no HTTP listener. Check for a successful response using the Railway health check host. The API checks PostgreSQL and pending migrations. Keep one API replica for the mounted volume. A production volume can still cause a short interruption while it moves.
- After changing readiness settings, trigger a fresh Git deployment of the approved revision. Replaying a previous deployment can keep that release’s previous settings. Verify the new deployment's actual path and timeout and then check the live page.
- Set `PSL_ENV=production` on both services and a strong `PSL_SECRET_KEY` on the API. Reference the same secret from the worker and set `PSL_SERVICE_ROLE=worker` there. Give both services private PostgreSQL host, port, database, user and password references from Railway.
- Deploy through the connected Git trigger. Never upload a checkout or a directory containing local files. Verify migrations, `/health/`, `/api/v1/openapi.json` and `/api/v1/session`. Django serves no staff pages. Confirm the old sign-in URL and staff assets return 404 and use the Next.js sign-in screen. Deploy the worker when its runtime changes and keep it private.
- Provision named accounts through a Railway shell. For a synthetic-only walkthrough, run `python manage.py seed_demo --username <name>` and deliver the generated password privately. For operational use, create named accounts and configure reviewed tenant and case access. Keep synthetic acceptance data in a separate environment before loading operational data.
- Read the project's **Department handoffs** and the exact work's handoff resource through the API to inspect the source and its receiving record. A named reviewer can resolve a packet that needs more information. Complete the required decision in the department workflow. Release evidence enters as an unverified lead. Finance recognition enters as a preparation packet.
- The former design checks service ran isolated test jobs and has been removed. Its historical runs used `python scripts/railway-native-stations.py --role-access` with a clean migrated template and a fresh test database for each group. The separate OpenRouter checks used synthetic data, one-use tickets and temporary worker references. [Test results](../../BUILD-TESTS.md)
- To reproduce a checks bundle from a reviewed commit, run `python scripts/stage_railway_role_checks.py checks --revision <commit>` and use an isolated test target. The `app` option prepares the matching API and worker image with normal startup and migrations. Neither image provisions trial accounts. Repeat `--group` to rerun a selected checks suite.
- Use `--group directory` for the 63 source and tracking links, the 108-entry role catalogue, and the handoff and API permission checks.
- Use `--group cutover` for the API-only surface checks and shared workflow regression. Use `--group api-only` for the focused contract and API-only tests. The test image enables the archived pages for comparison tests. API-only tests select the backend route configuration explicitly.
- Use `--coordinator-ticket <new-uuid>` with the checks image for the synthetic OpenRouter acceptance. The runner verifies its isolated database and private storage, runs the PostgreSQL controls, then tests model routing, specialist reports, coordinator findings, human approvals, downstream receipts and the assistant answers. Remove the temporary provider variable references after checking the results. The Railway worker shares its configured model across the coordinator, specialists and assistants.
- Core hosting uses no third-party API keys. Actual provider actions require the approved configuration and secret references for the selected integration. See `PSL_INTEGRATION_PROFILE` and `PSL_QUICKBOOKS_MCP_PROFILE` in the runtime loaders. Recovery profiles and an isolated restore target require a separate setup and rehearsal.

## Manual release recovery

Keep credential workbooks and keys outside every checkout. Ignore rules and Docker context filtering alone cannot protect an upload. If an upload may have contained credentials, review the historical archive and access records and rotate any exposed credentials.

Only use a manual release when the Git trigger is unavailable. In a clean trusted checkout run `./scripts/package-railway.ps1 -Revision <approved-full-SHA>` for the exact green main push. It archives tracked service inputs from the commit, validates every entry before extraction and records SHA256SUMS. Keep the release directory private. Recheck all three tar hashes against the recorded release manifest before use. Upload only the newly extracted, unmodified service subdirectory (`api`, `worker` or `frontend`) to its matching environment and service. Never upload the parent bundle directory. If anything changes, discard that staging copy and repackage into a fresh output root. Verify release parity after deployment.

## Release checks

The backend compares the PR base or previous main push SHA with the checked-out revision. Any Python migration diff, including edits, deletes and mixed dependency changes, requires a populated upgrade in group one. The verifier installs the exact previous checkout's manifests in a separate environment and seeds synthetic cases, staff membership, grants, customer coverage, an invoice and a pending job. It checks conserved fields after upgrading and compares schema, migration history, content types and permissions with a fresh install. Investigate any difference before release. Test database caches cannot waive this comparison. Without migration changes no upgrade comparison is scheduled.

Security checks build both images, verify installed Python versions against both manifests and upload the frozen inventories and CI image IDs. Cross-platform `--require-hashes` remains deferred until all target wheels are locked. The accepted Pillow 13.0.0 exception is version guarded. PSL DevOps should review it by 5 January 2027 or when the patched release becomes available, whichever comes first.

## API startup and migrations

Both images run as `psl` (10001:10001), including command overrides. Leave the start command unset. Use `PSL_SERVICE_ROLE=api` (default only when unset) or `worker`. Before cutover, back up the API volume and have the volume administrator initialize its mount and existing artifacts for owner 10001:10001 offline. Verify write and traversal access to `/app/.runtime` as that identity. The API refuses root and inaccessible mounts. Never use a root runtime override or world-writable permissions.

- For production, set the API pre-deploy command to `python scripts/run_migrations.py` and set `PSL_RUN_MIGRATIONS=0` on the serving API. Startup runs only `python manage.py migrate --check` and fails closed if migrations remain. The existing `PSL_MIGRATION_MODE=predeploy` alias is supported. Conflicting modes fail. With neither option set, or with `PSL_RUN_MIGRATIONS=1`, startup performs the serialized migration before Gunicorn. Workers never migrate.
- Give the deployment job a direct PostgreSQL session with DDL authority. Use separate runtime credentials without DDL rights on the API and worker. Where pre-deploy and runtime share variables, use a dedicated migration job with its own scoped PG variables and gate rollout on success. Never put migration credentials into shared service variables.
- The advisory lock spans migration commits. Lock waits are limited to 15 seconds and individual statements to 120 seconds. On failure inspect active sessions, applied migrations and partial non-atomic effects before retrying. Never bypass serialization. Rehearse on a populated restore first. Check grants and pending work before and after. Rolling back the image cannot reverse permission or data changes such as identity 0025. Stop affected writes and use reviewed compensation or a verified restore before resuming.
- Gunicorn defaults to two workers, four threads, a 120-second request timeout and a 120-second graceful timeout. Tune `PSL_GUNICORN_WORKERS`, `PSL_GUNICORN_THREADS`, `PSL_GUNICORN_TIMEOUT` and `PSL_GUNICORN_GRACEFUL_TIMEOUT` with database capacity and drain time in mind.
- No trial commands run at startup. Manual `provision_agent_trial` in production requires `PSL_ALLOW_PRODUCTION_TRIAL_PROVISIONING=1` for that invocation and a dedicated trial password. Keep the override unset in service variables.

## Readiness and worker recovery

`/health/` returns 200 with `ok` or 503 JSON with reason `database_unavailable` or `pending_migrations`. Every probe checks PostgreSQL. A successful migration check is cached for up to 30 seconds. Match `X-Request-ID` to `request_id` in structured logs. The `revision` field uses `RAILWAY_GIT_COMMIT_SHA` or the build identity. Logs use route templates and omit raw request data and exception messages.

Set the private worker restart policy to **On Failure**. Inspect `PSL_WORKER_STATE_DIR` (default `/tmp/psl-worker`). These are local, ephemeral health signals. Export them to monitoring before replacement.

- `startup.state`, `startup.heartbeat` and `startup.failures` cover settings, migration checks, pending migrations, readiness, shutdown and failure. Only a valid pending migration plan retries, every 10 seconds, with `PSL_WORKER_STARTUP_ATTEMPTS` defaulting to the failure limit (10). Exhaustion exits 75. Invalid settings, database errors, timeouts and broken history exit nonzero immediately. Investigate the first failure before restarting repeatedly.
- Each independent consumer has a heartbeat and failure count. Check both assistant and specialist slots, including the `_2` files, and weekly writing separately. Batch `.last_success` records a complete healthy pass. Watch `.last_progress` records completed polls including idle polls. The `.handled` file modification time indicates a handled attempt. Verify successful business outcomes against job records and downstream receipts. Alert on stale progress, old queued jobs and expired leases.
- `PSL_WORKER_CMD_TIMEOUT` defaults to 180 seconds. A completed watch iteration renews its own deadline. A timeout logs status 124 and allows five seconds before forced termination. Other batch commands continue. Failed passes and unexpected watcher exits count toward `PSL_WORKER_MAX_CONSECUTIVE_FAILURES` (10). Restart delay is `PSL_WORKER_POLL_SECONDS` (30). A healthy batch or sustained watcher progress over `PSL_WORKER_RECOVERY_SECONDS` (60) clears the streak. Use positive integers.
- Set [Railway's drain interval](https://docs.railway.com/variables/reference) `RAILWAY_DEPLOYMENT_DRAINING_SECONDS=150` on both services. Keep it longer than Gunicorn's graceful timeout and `PSL_WORKER_GRACE_SECONDS` (120). SIGTERM stops launches and signals active processes. Warm consumers finish the current operation before exiting. Batch commands receive group termination. Stuck processes are killed at the deadline. Exercise an in-flight synthetic request and worker operation during a design-acceptance redeploy. Verify clean exit, no next claim and one downstream receipt. Reconcile interrupted effects by original operation key and receipt before retrying.
