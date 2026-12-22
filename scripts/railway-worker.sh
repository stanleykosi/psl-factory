#!/bin/sh
set -eu

export PSL_OPENROUTER_COORDINATION=${PSL_OPENROUTER_COORDINATION:-1}

# Configuration errors are fatal. Only retry once settings have loaded.
python -c 'import config.settings'
until python manage.py migrate --check; do
    sleep 10
done

run_child() {
    "$@" &
    child=$!
    if ! wait "$child"; then
        echo "Worker command failed (continuing poll loop): $*" >&2
    fi
    child=
}

poll() {
    child=
    trap 'if [ -n "$child" ]; then kill "$child" 2>/dev/null || true; wait "$child" || true; fi; exit 0' TERM INT
    while true; do
        "$1"
        run_child sleep 30
    done
}

effects() {
    run_child python manage.py work_outbox --limit 20
    run_child python manage.py work_publications --limit 20
    run_child python manage.py work_archive_files --limit 10
    run_child python manage.py work_invoices --limit 20
    run_child python manage.py work_payment_reminders
    run_child python manage.py work_rfp_followup
    run_child python manage.py work_issue_messages --limit 20
    run_child python manage.py work_account_delivery --limit 20
    run_child python manage.py work_approval_routes --limit 20
}

progress() {
    run_child python manage.py work_native_stations --limit 20
    run_child python manage.py work_factory_progress
    run_child python manage.py work_reports --limit 20
    run_child python manage.py work_escalations --limit 50
    run_child python manage.py work_delivery_obligations --limit 50
    run_child python manage.py work_emergency_obligations --limit 50
}

uploads() {
    run_child python manage.py work_agent_uploads
}

pmo_documents() {
    run_child python manage.py work_pmo_document_checks
}

assistant() {
    run_child python manage.py work_assistant --watch
}

python manage.py work_specialist_readings --watch &
source_worker=$!
poll_finance() {
    run_child python manage.py work_finance_reports --watch
}
poll poll_finance &
finance_worker=$!
poll effects &
effect_worker=$!
poll progress &
progress_worker=$!
poll uploads &
upload_worker=$!
poll pmo_documents &
pmo_worker=$!
poll assistant &
assistant_worker=$!

workers="$source_worker $effect_worker $progress_worker $upload_worker $assistant_worker $finance_worker $pmo_worker"
if [ -n "${PSL_PMO_TRACKERS:-}${PSL_JIRA_CONNECTIONS:-}" ]; then
    trackers() { run_child python manage.py sync_pmo_trackers || echo 'Check PMO tracker configuration' >&2; }
    poll trackers &
    tracker_worker=$!
    workers="$workers $tracker_worker"
fi
trap 'kill $workers 2>/dev/null || true; wait || true' EXIT
trap 'exit 0' TERM INT
while true; do
    for runner in "specialist:$source_worker" "finance:$finance_worker" "effects:$effect_worker" "progress:$progress_worker" \
                  "uploads:$upload_worker" "assistant:$assistant_worker" "documents:$pmo_worker" ${tracker_worker:+"trackers:$tracker_worker"}; do
        if ! kill -0 "${runner#*:}" 2>/dev/null; then
            echo "The ${runner%:*} runner stopped. Restarting the worker service." >&2
            exit 1
        fi
    done
    sleep 3
done
