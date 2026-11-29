#!/usr/bin/env bash
# Checks of the access control of an installation with `auth.mode: auth`
# and the tes-authz sidecar, with tokens of the mock issuer (`idp.py`):
# rows of the caller x operation matrix of the TESK auth redesign (TESK#345;
# row numbers as in that matrix, so some are left out).
# Run by the `auth` case of `.github/actions/install-chart`, against the
# values of `values.yaml` (next to this script), whose issuer, clients and
# entitlement are the ones below. Usage:
#
#   matrix.sh <base URL of the TES API> <directory of idp.py's key> [pdp-down]
#
# Without `pdp-down`, with the sidecar:
#
# - row 1: no token: service info 200, tasks 401
# - row 10: a token for another audience: 401
# - row 3: a member creates (200), gets in all views, lists and cancels
#   its task (200)
# - a member's task with an image outside `authz.policy.imagePrefixes`: 403
# - row 2: a user without the entitlement: create 403
# - row 4: the member without the entitlement (revoked): create 403, but
#   gets, lists and cancels its own task (200)
# - row 5: another user: the member's task is 404 on get and cancel, and not
#   in the list
# - row 8: a listed service client creates, gets, lists and cancels its
#   task (200)
#
# With `pdp-down`, after the decision service was replaced by an URL that
# doesn't answer (row 18): the member gets 503 on create, but gets and
# lists its own task (from the run without `pdp-down`).
#
# Row 14 (token exchange) waits for tesk-api to accept delegated tokens,
# which it refuses (401) until then. Needs Bash, curl, jq, python3 and
# openssl. Stops at the first check that fails.
set -euo pipefail

api="${1:?usage: $0 <base URL of the TES API> <key directory> [pdp-down]}"
api="${api%/}"
keys="${2:?usage: $0 <base URL of the TES API> <key directory> [pdp-down]}"
phase="${3:-}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

issuer=http://localhost:9000/
portal=tesk-smoke-portal
gateway=tesk-smoke-gateway
entitlement=urn:example:tesk-smoke:members
# The image prefix of `values.yaml`, and an image outside it
image=alpine:3.22
other_image=busybox:1.37

body="$(mktemp)"
status=""
trap 'rm -f "${body}"' EXIT

# A token of the mock issuer for a subject: token <sub> <claims as JSON>
token() {
  local claims
  claims="$(jq -cn --arg iss "${issuer}" --arg sub "$1" --argjson more "$2" \
      '{iss: $iss, sub: $sub} + $more')"
  python3 -I "${here}/idp.py" token "${keys}" "${claims}"
}

# A user's token through the portal, with entitlements (a JSON list)
user() {
  token "$1" "$(jq -cn --arg aud "${portal}" --argjson e "$2" \
      '{aud: $aud, client_id: $aud, eduperson_entitlement: $e}')"
}

# request <token or ""> <method> <path> [JSON body]: sets `status` and
# writes the answer's body to `body`; the token goes to curl on its
# standard input
request() {
  local args=(--silent --show-error --max-time 60 --output "${body}"
      --write-out '%{http_code}' --request "$2")
  if [[ $# -ge 4 ]]; then
    args+=(--header 'Content-Type: application/json' --data "$4")
  fi
  if [[ -n "$1" ]]; then
    status="$(printf 'header = "Authorization: Bearer %s"\n' "$1" \
        | curl --config - "${args[@]}" "${api}$3")"
  else
    status="$(curl "${args[@]}" "${api}$3")"
  fi
}

# expect <status> <description>: fails unless the last request got it
expect() {
  if [[ "${status}" != "$1" ]]; then
    echo "::error::$2: status ${status}, expected $1"
    head -c 2000 "${body}" || true
    echo
    exit 1
  fi
  echo "ok: $2 ($1)"
}

task() {
  jq -cn --arg image "$1" \
      '{name: "tesk-auth-smoke", executors: [{image: $image, command: ["sleep", "600"]}]}'
}

# create <token> <image> <description>: creates a task, expecting 200, and
# prints nothing; the task's ID is in `created`
created=""
create() {
  request "$1" POST /tasks "$(task "$2")"
  expect 200 "$3"
  created="$(jq -r .id "${body}")"
}

# Whether the last list (GET /tasks) holds exactly the IDs given
listed() {
  # After --args, all arguments are positional: the body comes on stdin
  jq -e --args '[.tasks[]?.id] | sort == ($ARGS.positional | sort)' "$@" \
      < "${body}" > /dev/null
}

member="$(user alice "[\"${entitlement}\"]")"
former="$(user alice '[]')"
outsider="$(user bob '["urn:example:other"]')"
client="$(token "${gateway}" "$(jq -cn --arg c "${gateway}" \
    '{aud: $c, client_id: $c}')")"
# The member's tasks, for the run with `pdp-down`
state="${keys}/member-tasks"

if [[ "${phase}" == pdp-down ]]; then
  read -ra own < "${state}"
  request "${member}" POST /tasks "$(task "${image}")"
  expect 503 "row 18: member creates without a decision service"
  request "${member}" GET "/tasks/${own[0]}"
  expect 200 "row 18: member gets its task"
  request "${member}" GET /tasks
  expect 200 "row 18: member lists"
  listed "${own[@]}" \
      || { echo "::error::row 18: list isn't the member's tasks"; exit 1; }
  exit 0
elif [[ -n "${phase}" ]]; then
  echo "::error::unknown phase ${phase}"
  exit 2
fi

request "" GET /service-info
expect 200 "row 1: service info without a token"
request "" POST /tasks "$(task "${image}")"
expect 401 "row 1: create without a token"
request "" GET /tasks
expect 401 "row 1: list without a token"

wrong="$(token alice "$(jq -cn --arg e "${entitlement}" \
    '{aud: "another-service", client_id: "another-service",
      eduperson_entitlement: [$e]}')")"
request "${wrong}" POST /tasks "$(task "${image}")"
expect 401 "row 10: create with a token for another audience"
request "${wrong}" GET /tasks
expect 401 "row 10: list with a token for another audience"

create "${member}" "${image}" "row 3: member creates"
first="${created}"
for view in MINIMAL BASIC FULL; do
  request "${member}" GET "/tasks/${first}?view=${view}"
  expect 200 "row 3: member gets its task (${view})"
done
request "${member}" POST /tasks "$(task "${other_image}")"
expect 403 "member creates with an image outside the prefixes"
create "${member}" "${image}" "row 3: member creates another task"
second="${created}"
request "${member}" GET /tasks
expect 200 "row 3: member lists"
listed "${first}" "${second}" \
    || { echo "::error::row 3: list isn't the member's tasks"; exit 1; }
request "${member}" POST "/tasks/${first}:cancel"
expect 200 "row 3: member cancels its task"

request "${outsider}" POST /tasks "$(task "${image}")"
expect 403 "row 2: user without the entitlement creates"

request "${former}" POST /tasks "$(task "${image}")"
expect 403 "row 4: former member creates"
request "${former}" GET "/tasks/${second}?view=FULL"
expect 200 "row 4: former member gets its task"
request "${former}" GET /tasks
expect 200 "row 4: former member lists"
listed "${first}" "${second}" \
    || { echo "::error::row 4: list isn't the member's tasks"; exit 1; }

request "${outsider}" GET "/tasks/${second}"
expect 404 "row 5: other user gets the member's task"
request "${outsider}" POST "/tasks/${second}:cancel"
expect 404 "row 5: other user cancels the member's task"
request "${outsider}" GET /tasks
expect 200 "row 5: other user lists"
listed || { echo "::error::row 5: other user lists tasks of others"; exit 1; }

request "${former}" POST "/tasks/${second}:cancel"
expect 200 "row 4: former member cancels its task"

create "${client}" "${image}" "row 8: listed service client creates"
own_client="${created}"
request "${client}" GET "/tasks/${own_client}?view=BASIC"
expect 200 "row 8: service client gets its task"
request "${client}" GET /tasks
expect 200 "row 8: service client lists"
listed "${own_client}" \
    || { echo "::error::row 8: list isn't the client's task"; exit 1; }
request "${client}" POST "/tasks/${own_client}:cancel"
expect 200 "row 8: service client cancels its task"

echo "${first} ${second}" > "${state}"
