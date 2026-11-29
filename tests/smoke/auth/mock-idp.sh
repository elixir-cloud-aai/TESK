#!/usr/bin/env bash
# Adds the mock issuer to the API's pod of an installation with the values
# of `values.yaml`, for the `auth` case of `.github/actions/install-chart`:
# a container that serves the JWKS of `idp.py` (in the ConfigMap
# `tesk-smoke-idp`) at http://localhost:9000/jwks.json, on the pod's
# loopback, where tesk-api accepts plain http. It runs the image of the
# tes-authz sidecar (which has Python) with a restricted security context
# and resources with limits, like the chart's containers. Patches the
# Deployment `tesk-api` (not part of the chart), and waits for the rollout;
# does nothing if the container is there already (e.g., after a `helm
# upgrade`, which keeps it). Usage:
#
#   mock-idp.sh <namespace> <directory of idp.py's key>
#
# The first run keeps the sidecar's image in the key directory, for runs
# after the sidecar is gone. Needs kubectl and jq.
set -euo pipefail

namespace="${1:?usage: $0 <namespace> <key directory>}"
keys="${2:?usage: $0 <namespace> <key directory>}"
deployment=deployment/tesk-api

kubectl create configmap tesk-smoke-idp --namespace "${namespace}" \
    --from-file=jwks.json="${keys}/jwks.json" --dry-run=client -o yaml \
    | kubectl apply --namespace "${namespace}" -f -

spec="$(kubectl get "${deployment}" --namespace "${namespace}" -o json)"
if jq -e '.spec.template.spec.containers | any(.name == "mock-idp")' \
    <<< "${spec}" > /dev/null; then
  echo "The mock issuer is in the API's pod already"
  exit 0
fi
if [[ ! -s "${keys}/image" ]]; then
  jq -r '.spec.template.spec.containers[] | select(.name == "tes-authz") | .image' \
      <<< "${spec}" > "${keys}/image"
fi
image="$(cat "${keys}/image")"
if [[ -z "${image}" ]]; then
  echo "::error::No tes-authz sidecar, whose image the mock issuer runs"
  exit 1
fi

check='import urllib.request as u; u.urlopen("http://127.0.0.1:9000/jwks.json", timeout=2)'
patch="$(jq -cn --arg image "${image}" --arg check "${check}" '[
  {op: "add", path: "/spec/template/spec/containers/-", value: {
    name: "mock-idp",
    image: $image,
    imagePullPolicy: "IfNotPresent",
    command: ["python", "-m", "http.server", "9000", "--bind", "127.0.0.1",
              "--directory", "/idp"],
    readinessProbe: {exec: {command: ["python", "-c", $check]},
                     periodSeconds: 2},
    resources: {requests: {cpu: "10m", memory: "32Mi"},
                limits: {cpu: "100m", memory: "64Mi"}},
    securityContext: {allowPrivilegeEscalation: false,
                      readOnlyRootFilesystem: true,
                      capabilities: {drop: ["ALL"]}},
    volumeMounts: [{name: "mock-idp", mountPath: "/idp", readOnly: true}]}},
  {op: "add", path: "/spec/template/spec/volumes/-", value: {
    name: "mock-idp", configMap: {name: "tesk-smoke-idp"}}}
]')"
kubectl patch "${deployment}" --namespace "${namespace}" --type json \
    --patch "${patch}"
kubectl rollout status "${deployment}" --namespace "${namespace}" --timeout 600s
