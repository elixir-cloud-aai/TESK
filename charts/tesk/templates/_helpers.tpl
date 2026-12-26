{{/*
The chart's name (`nameOverride` replaces it), for the label
`app.kubernetes.io/name`: cut to 63 characters, without trailing dashes.
Fails if it isn't a valid label value (letters, digits, `-`, `_` and `.`,
starting and ending with a letter or digit).
*/}}
{{- define "tesk.name" -}}
{{- $name := regexReplaceAll "-+$" (default .Chart.Name .Values.nameOverride | toString | trunc 63) "" -}}
{{- if not (regexMatch "^[A-Za-z0-9]([-A-Za-z0-9_.]*[A-Za-z0-9])?$" $name) -}}
{{- fail (printf "nameOverride %q isn't a valid label value (letters, digits, -, _ and ., starting and ending with a letter or digit)" $name) -}}
{{- end -}}
{{- $name -}}
{{- end -}}

{{/*
The prefix of the names of the chart's objects, as in `helm create`:
`fullnameOverride` if set, else the release name if it contains the chart's
name (`tesk`, or `nameOverride`), else `<release>-<name>`. Cut to 50
characters, so that the names with the longest suffix (`-service-info`)
fit the 63 characters of a DNS label. Fails if the prefix isn't a valid
start of a Service name (DNS-1035: a lowercase letter first, then
lowercase letters, digits and dashes), e.g. for the release names `123` or
`tesk.prod`, which Helm accepts: set `fullnameOverride` then.
*/}}
{{- define "tesk.fullname" -}}
{{- $name := default .Chart.Name .Values.nameOverride | toString -}}
{{- $fullname := printf "%s-%s" .Release.Name $name -}}
{{- if .Values.fullnameOverride -}}
{{- $fullname = toString .Values.fullnameOverride -}}
{{- else if contains $name .Release.Name -}}
{{- $fullname = .Release.Name -}}
{{- end -}}
{{- $fullname = regexReplaceAll "-+$" ($fullname | trunc 50) "" -}}
{{- if not (regexMatch "^[a-z]([-a-z0-9]*[a-z0-9])?$" $fullname) -}}
{{- fail (printf "the names of the objects would start with %q, which isn't a valid Service name (a lowercase letter first, then lowercase letters, digits and dashes): use another release name or nameOverride, or set fullnameOverride" $fullname) -}}
{{- end -}}
{{- $fullname -}}
{{- end -}}

{{/*
Names of the chart's objects, derived from `tesk.fullname`: the API's
Deployment and Service, the taskmasters' ServiceAccount, Role and
RoleBinding, the ConfigMaps with the service info and the executors'
security context, and the secret with the OAuth client. tesk-api gets
the names that it passes on to the taskmasters (service account, FTP
secret) from its environment.
*/}}
{{- define "tesk.apiName" -}}
{{- include "tesk.fullname" . }}-api
{{- end -}}

{{- define "tesk.taskmasterName" -}}
{{- include "tesk.fullname" . }}-taskmaster
{{- end -}}

{{- define "tesk.serviceInfoName" -}}
{{- include "tesk.fullname" . }}-service-info
{{- end -}}

{{/*
The ConfigMap with the service info that the API mounts: the operator's
(`serviceInfo.existingConfigMap`, if set, also if YAML reads it as 0 or
false) or the chart's (`tesk.serviceInfoName`, rendered only then).
*/}}
{{- define "tesk.serviceInfoConfigMapName" -}}
{{- $existing := (default dict .Values.serviceInfo).existingConfigMap -}}
{{- if include "tesk.isSet" $existing -}}
{{- toString $existing -}}
{{- else -}}
{{- include "tesk.serviceInfoName" . -}}
{{- end -}}
{{- end -}}

{{/*
The tag of the API's image (tesk-api): `tesk.image.tag`, or the chart's
`appVersion` if it is unset or empty (not `default`, which would replace a
tag of 0). Whole numbers, which Helm reads from values files as floats,
are rendered as written (e.g., 20261110, not 2.026111e+07) up to 2^53, and
fail above, where they would be rounded (as in `tesk.yamlText`).
*/}}
{{- define "tesk.apiImageTag" -}}
{{- $tag := dig "image" "tag" "" .Values.tesk -}}
{{- if or (kindIs "invalid" $tag) (eq (toString $tag) "") -}}
{{- $tag = .Chart.AppVersion -}}
{{- end -}}
{{- if and (kindIs "float64" $tag) (eq (floor $tag) $tag) -}}
{{- if not (and (lt $tag 9007199254740992.0) (gt $tag -9007199254740992.0)) -}}
{{- fail "tesk.image.tag is a number too large to be exact: quote it in the values file or use --set-string" -}}
{{- end -}}
{{- printf "%.0f" $tag -}}
{{- else -}}
{{- toString $tag -}}
{{- end -}}
{{- end -}}

{{- /* An image tag as the version to compare: without a digest (a suffix
from `@`, e.g., 1.2.0@sha256:...) and a leading `v`, and X.Y as X.Y.0
(e.g., a quoted 0.12; numbers fail for the taskmaster and filer). The argument is the
tag */ -}}
{{- define "tesk.tagVersion" -}}
{{- $tag := regexReplaceAll "@.*$" (toString .) "" | trimPrefix "v" -}}
{{- if regexMatch "^(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)$" $tag -}}
{{- printf "%s.0" $tag -}}
{{- else -}}
{{- $tag -}}
{{- end -}}
{{- end -}}

{{- /* "true" if an image tag (`tag`, compared as `tesk.tagVersion`) is a
version before `version`, also a pre-release of an earlier version; else
empty. The pre-releases of `version` itself count as `version` (`-0`), and
tags that aren't SemVer versions (e.g., dev, or 1.2.3-) are assumed to be
newer. Arguments: `tag` and `version` (X.Y.Z) */ -}}
{{- define "tesk.tagBefore" -}}
{{- $tag := include "tesk.tagVersion" .tag -}}
{{- if and (regexMatch (include "tesk.semver" .) $tag) (semverCompare (printf "<%s-0" .version) $tag) -}}
true
{{- end -}}
{{- end -}}

{{- /* "true" if the tag of tesk-api's image (`tesk.apiImageTag`) is a
version before `version` (`tesk.tagBefore`); else empty. Arguments: `root`
(the chart's context) and `version` (X.Y.Z) */ -}}
{{- define "tesk.apiBefore" -}}
{{- include "tesk.tagBefore" (dict "tag" (include "tesk.apiImageTag" .root) "version" .version) -}}
{{- end -}}

{{- /* The tag of the taskmaster's image (`tesk.taskmaster.image.tag`), as
text */ -}}
{{- define "tesk.taskmasterImageTag" -}}
{{- toString (dig "taskmaster" "image" "tag" "" .Values.tesk) -}}
{{- end -}}

{{- /* "true" if the tag of the taskmaster's image
(`tesk.taskmasterImageTag`) is a version before `version`
(`tesk.tagBefore`); else empty. Arguments: `root` (the chart's context) and
`version` (X.Y.Z) */ -}}
{{- define "tesk.taskmasterBefore" -}}
{{- include "tesk.tagBefore" (dict "tag" (include "tesk.taskmasterImageTag" .root) "version" .version) -}}
{{- end -}}

{{- /* The keys of the taskmaster's and filer's image tags that are releases
(X.Y.Z, compared as `tesk.tagVersion`) up to `version`, as a JSON array.
Pre-releases count as their release (X.Y.ZrcN, as tesk-core tags them, or
X.Y.Z-rc.N). Other tags are assumed to be newer: dev, sha-<commit>, and
builds after a release (e.g., X.Y.Z-5-g0123abc). Arguments: `root` (the
chart's context) and `version` (X.Y.Z) */ -}}
{{- define "tesk.oldCoreImages" -}}
{{- $keys := list -}}
{{- $version := .version -}}
{{- $tesk := .root.Values.tesk -}}
{{- $release := "^([0-9]+\\.[0-9]+\\.[0-9]+)(-?(a|b|rc|alpha|beta)[.-]?[0-9]*)?$" -}}
{{- range $component := list "taskmaster" "filer" -}}
{{- $tag := include "tesk.tagVersion" (dig $component "image" "tag" "" $tesk) -}}
{{- if and (regexMatch $release $tag) (semverCompare (printf "<=%s" $version) (regexReplaceAll $release $tag "${1}")) -}}
{{- $keys = append $keys (printf "tesk.%s.image.tag" $component) -}}
{{- end -}}
{{- end -}}
{{- toJson $keys -}}
{{- end -}}

{{- /* "true" if the tag of tesk-api's image is a release that reports the
version of its build in the service info when the file sets none
(elixir-cloud-aai/tesk-api#246, TESK#354): a SemVer version of
`tesk.apiReportsVersionFrom` or later, also a pre-release of it; else
empty. Tags that aren't versions (e.g., dev, sha-156724f) say more than
the version of their build, so the chart keeps writing them. Takes the
chart's context */ -}}
{{- define "tesk.apiReportsVersion" -}}
{{- $tag := include "tesk.tagVersion" (include "tesk.apiImageTag" .) -}}
{{- if and (regexMatch (include "tesk.semver" .) $tag) (not (include "tesk.apiBefore" (dict "root" . "version" (include "tesk.apiReportsVersionFrom" .)))) -}}
true
{{- end -}}
{{- end -}}

{{- /* The first tesk-api release that reports its own version
(`tesk.apiReportsVersion`) */ -}}
{{- define "tesk.apiReportsVersionFrom" -}}
2.1.2
{{- end -}}

{{- /* "true" if the image tags are tesk-api 2.0.0 or later and a taskmaster
of 0.12.0 or later, which TES 1.1 needs (tags that aren't versions count as
newer); else empty. tesk-api 2.0.0 accepts TES 1.1 tasks also with older
taskmasters, which don't run them as asked */ -}}
{{- define "tesk.tes11" -}}
{{- if not (or (include "tesk.apiBefore" (dict "root" . "version" "2.0.0")) (include "tesk.taskmasterBefore" (dict "root" . "version" "0.12.0"))) -}}
true
{{- end -}}
{{- end -}}

{{- /* A regular expression of the SemVer versions that semverCompare
reads as written: numbers without leading zeros, and pre-release
identifiers that are numbers without leading zeros or contain a letter or
`-`. The patch number is optional, as in X.Y pre-releases of tesk-api
(`tesk.tagVersion` turns plain X.Y tags into X.Y.0). Other tags (e.g.,
dev, 1.2.3-, 01.2.3) aren't compared. Takes no arguments */ -}}
{{- define "tesk.semver" -}}
{{- $number := "(0|[1-9][0-9]*)" -}}
{{- $identifier := "(0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)" -}}
{{- printf "^%s\\.%s(\\.%s)?(-%s(\\.%s)*)?(\\+[0-9A-Za-z-]+(\\.[0-9A-Za-z-]+)*)?$" $number $number $number $identifier $identifier -}}
{{- end -}}

{{- /* Fails if the taskmaster is 0.12.0 or later (also a pre-release) and
tesk-api older than 2.0.0: such taskmasters label the filer jobs with the
task, which older APIs take for executor jobs, and report wrong task states
(tesk-core#147, tesk-api#183); e.g., with values that pin an older
`tesk.image.tag` but not the taskmaster's. Tags are compared as
`tesk.tagVersion` (e.g., also when pinned by digest); tags that aren't
versions aren't checked */ -}}
{{- define "tesk.checkApiTaskmaster" -}}
{{- $taskmasterTag := include "tesk.tagVersion" (include "tesk.taskmasterImageTag" .) -}}
{{- if and (regexMatch (include "tesk.semver" .) $taskmasterTag) (semverCompare ">=0.12.0-0" $taskmasterTag) (include "tesk.apiBefore" (dict "root" . "version" "2.0.0")) -}}
{{- fail (printf "tesk.taskmaster.image.tag (%s) needs tesk-api 2.0.0 or later, not %s (tesk.image.tag): older APIs take the filer jobs of taskmaster 0.12.0 and later for executor jobs, and report wrong task states. Upgrade tesk-api, or keep the taskmaster and filer before 0.12.0; see https://tesk.readthedocs.io/en/latest/upgrading/#tesk-api-200-taskmaster-and-filer-0120" (include "tesk.taskmasterImageTag" .) (include "tesk.apiImageTag" .)) -}}
{{- end -}}
{{- end -}}

{{- define "tesk.oauthClientName" -}}
{{- include "tesk.fullname" . }}-oauth-client
{{- end -}}

{{/*
The data of the OAuth client's Secret (`stringData`), also for the
checksum that restarts the API's pod when they change (tesk-api reads them
into variables at startup). The client ID is empty if unset, not null: the
API server refuses null in stringData (Helm accepts it). The secret is
deprecated (tesk-api 1.2.0 and later ignore it: public client), and empty
if unset, so that an upgrade also clears a value set before (Helm can't
remove a key of stringData from the stored data)
*/}}
{{- define "tesk.oauthClientData" -}}
{{- $id := .Values.auth.clientId -}}
{{- $secret := .Values.auth.clientSecret -}}
id: {{ if include "tesk.isSet" $id }}{{ include "tesk.secretValue" $id }}{{ else }}""{{ end }}
secret: {{ if include "tesk.isSet" $secret }}{{ include "tesk.secretValue" $secret }}{{ else }}""{{ end }}
{{- end -}}

{{- define "tesk.executorConfigName" -}}
{{- include "tesk.fullname" . }}-executor
{{- end -}}

{{/*
The executors' pod security context as tesk-api reads it from the
ConfigMap of `CONFIGMAP` (`KubernetesObjectsSupplier`), which all versions
of tesk-api read: the fields `fsGroup`, `runAsGroup` and `runAsUser` as
integers (Helm reads numbers in values files as floats, which YAML would
render as, e.g., 1e+06), and `runAsNonRoot` as `nonRoot`; empty if none is
set. They come from `tesk.executor.podSecurityContext`, and `runAsGroup`,
`runAsUser` and `runAsNonRoot` of `tesk.executor.securityContext` (the
container's) replace them, as Kubernetes lets the container's fields win:
the same for the executor, the pod's only container, and so tesk-api before
2.1.0, which ignores the container's context, still applies them. Null
fields are left out (tesk-api 2.1.0 removes them with the JSON of the pod's
context). Fails on a non-null `fsGroup` in the container's context (the
pod's context up to chart 0.4.0), which Kubernetes doesn't know there,
and on root with `runAsNonRoot`.
*/}}
{{- define "tesk.executorSecurityContext" -}}
{{- $executor := default dict .Values.tesk.executor -}}
{{- $pod := default dict $executor.podSecurityContext -}}
{{- $container := default dict $executor.securityContext -}}
{{- if and (hasKey $container "fsGroup") (not (kindIs "invalid" (index $container "fsGroup"))) -}}
{{- fail "tesk.executor.securityContext is the executors' container context after chart 0.4.0, which has no fsGroup: move fsGroup to tesk.executor.podSecurityContext (see https://tesk.readthedocs.io/en/latest/upgrading/#security-contexts-and-resources-of-task-pods)" -}}
{{- end -}}
{{- $context := dict -}}
{{- range $key := list "fsGroup" "runAsGroup" "runAsUser" "runAsNonRoot" -}}
{{- if and (hasKey $pod $key) (not (kindIs "invalid" (index $pod $key))) -}}
{{- $_ := set $context $key (index $pod $key) -}}
{{- end -}}
{{- end -}}
{{- range $key := list "runAsGroup" "runAsUser" "runAsNonRoot" -}}
{{- if and (hasKey $container $key) (not (kindIs "invalid" (index $container $key))) -}}
{{- $_ := set $context $key (index $container $key) -}}
{{- end -}}
{{- end -}}
{{- $lines := list -}}
{{- range $key := list "fsGroup" "runAsGroup" "runAsUser" -}}
{{- if hasKey $context $key -}}
{{- $lines = append $lines (printf "%s: %d" $key (index $context $key | int64)) -}}
{{- end -}}
{{- end -}}
{{- if and (hasKey $context "runAsUser") (eq (index $context "runAsUser" | int64) 0) (eq (toString (index $context "runAsNonRoot")) "true") -}}
{{- fail "tesk.executor: runAsUser 0 contradicts runAsNonRoot true (of tesk.executor.podSecurityContext or tesk.executor.securityContext); Kubernetes wouldn't start the executors" -}}
{{- end -}}
{{- if hasKey $context "runAsNonRoot" -}}
{{- $lines = append $lines (printf "nonRoot: %t" (index $context "runAsNonRoot")) -}}
{{- end -}}
{{- join "\n" $lines -}}
{{- end -}}

{{/*
Resources (`requests`, `limits` and `claims` of a Kubernetes
ResourceRequirements) as JSON, with the quantities of `requests` and
`limits` as strings, which the taskmaster needs for the filer's
(`FILER_RESOURCES`) and tesk-api accepts: whole numbers, which Helm reads
from values files as floats, as written (e.g., 536870912, not
5.36870912e+08) up to 2^53, failing above (quote them); other numbers as Go
writes them (e.g., 0.5). Other fields are passed on as they are (tesk-api
and the taskmaster check them). Arguments: `value` (a map) and `key` (its
name, for the errors).
*/}}
{{- define "tesk.resourcesJson" -}}
{{- $resources := deepCopy .value -}}
{{- $key := .key -}}
{{- range $field := list "requests" "limits" -}}
{{- $quantities := get $resources $field -}}
{{- if kindIs "map" $quantities -}}
{{- $strings := dict -}}
{{- range $name, $quantity := $quantities -}}
{{- if and (kindIs "float64" $quantity) (eq (floor $quantity) $quantity) -}}
{{- if not (and (lt $quantity 9007199254740992.0) (gt $quantity -9007199254740992.0)) -}}
{{- fail (printf "%s.%s.%s is a number too large to be exact: quote it in the values file or use --set-string" $key $field $name) -}}
{{- end -}}
{{- $_ := set $strings $name (printf "%.0f" $quantity) -}}
{{- else if kindIs "invalid" $quantity -}}
{{- fail (printf "%s.%s.%s has no value: give a quantity, or leave it out" $key $field $name) -}}
{{- else if kindIs "bool" $quantity -}}
{{- fail (printf "%s.%s.%s is %t, not a quantity: give one, e.g., 1, 500m or 512Mi" $key $field $name $quantity) -}}
{{- else -}}
{{- $_ := set $strings $name (toString $quantity) -}}
{{- end -}}
{{- end -}}
{{- $_ := set $resources $field $strings -}}
{{- end -}}
{{- end -}}
{{- toJson $resources -}}
{{- end -}}

{{/*
Name of the secret with the FTP credentials: `ftp.classicFtpSecret`, or
`<fullname>-ftp` if it is null (unset); empty (no secret) if it is empty or
otherwise false (e.g., `false`), as in earlier versions of the chart. Also
empty without credentials: neither `ftp.username` nor `ftp.password` is set
(any value counts, also one that YAML reads as 0 or false), so that the
chart creates no secret with empty credentials and tesk-api gets no FTP
secret.
*/}}
{{- define "tesk.ftpSecretName" -}}
{{- $name := .Values.ftp.classicFtpSecret -}}
{{- $credentials := or (include "tesk.isSet" .Values.ftp.username) (include "tesk.isSet" .Values.ftp.password) -}}
{{- if $credentials -}}
{{- if kindIs "invalid" $name -}}
{{- include "tesk.fullname" . }}-ftp
{{- else if $name -}}
{{- toString $name -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/*
Name of the secret with the S3 configuration and credentials that the
taskmasters mount into the filers (#368): `aws-secret`, with `storage: s3`
only; empty without it, so that the chart creates no secret and names none
to the taskmasters (TESK_S3_SECRET_NAME). Taskmasters up to 0.13.0 ignore
the name and mount `aws-secret` by name. The name stays fixed until a
taskmaster release reads it.
*/}}
{{- define "tesk.s3SecretName" -}}
{{- if eq (toString .Values.storage) "s3" -}}
aws-secret
{{- end -}}
{{- end -}}

{{/*
Selector labels of the API's pods, as in `helm create`: they tell the pods
of different releases apart. Selectors can't change after an install.
*/}}
{{- define "tesk.selectorLabels" -}}
app.kubernetes.io/name: {{ include "tesk.name" . | quote }}
app.kubernetes.io/instance: {{ .Release.Name | quote }}
{{- end -}}

{{/*
Standard labels (https://helm.sh/docs/chart_best_practices/labels/) of all
objects of the chart, in their metadata.
*/}}
{{- define "tesk.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{ include "tesk.selectorLabels" . }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/*
Values keys of earlier versions of the chart, which this one no longer
reads, and what replaces them: the map that holds the old key (empty: the
top level; nested maps separated by dots), the old key, the replacement,
and optionally the anchor of the section of the upgrade notes
(docs/upgrading.md) that explains it, if not "Resource names from the
release name". The chart fails if any of them is set
(`tesk.checkRemovedValues`), so that they aren't ignored unnoticed; the
schema (`values.schema.json`) lets them through for that. Besides the keys
of released charts, the list has `auth.envBasegroup`, a name that the chart
had on `dev` only, as it would otherwise fall back to the default group.
The values of the group model and of the service clients of tesk-api 2.0.0
(`auth.userInfoUri` to `auth.tokenClients`) are gone with tesk-api 2.1.0,
which refuses their settings; so are their older names.
`auth.taskVisibility` of charts 0.5.0 and 0.5.1 is removed too: tesk-api
2.1.0 has no task visibility (tasks are owner-only unless a decision
service decides) and refuses its setting.
Keep in sync (tests/test_chart.py checks it): the removed keys in
`values.schema.json`, `REMOVED` in tests/test_chart.py and the tables in
docs/upgrading.md.
*/}}
{{- define "tesk.removedValues" -}}
- ["", host_name, hostName]
- [tesk, tes_api_base_path, tesk.tesApiBasePath]
- [tesk, taskmaster_image_name, tesk.taskmaster.image.repository]
- [tesk, taskmaster_image_version, tesk.taskmaster.image.tag]
- [tesk, taskmaster_filer_image_name, tesk.filer.image.repository]
- [tesk, taskmaster_filer_image_version, tesk.filer.image.tag]
- [tesk, executor_retries, tesk.executorRetries]
- [tesk, filer_retries, tesk.filerRetries]
- [tesk, limitsCpu, tesk.resources.limits.cpu]
- [tesk, limitsMemory, tesk.resources.limits.memory]
- [tesk, requestsCpu, tesk.resources.requests.cpu]
- [tesk, requestsMemory, tesk.resources.requests.memory]
- [transfer, wes_base_path, transfer.wesBasePath]
- [transfer, tes_base_path, transfer.tesBasePath]
- [transfer, pvc_name, transfer.pvcName]
- [auth, env_subgroup, "nothing (the group model is gone: a decision service decides who may create tasks, authz.decisionService)", access-control-of-tesk-api-210]
- [auth, env_basegroup, "nothing (the group model is gone: a decision service decides who may create tasks, authz.decisionService)", access-control-of-tesk-api-210]
- [auth, service_info_public, auth.serviceInfoPublic]
- [auth, client_id, auth.clientId]
- [auth, client_secret, "nothing (auth.clientSecret, its new name, is deprecated: leave it unset)"]
- [service, node_port, service.nodePort]
- [ftp, classic_ftp_secret, ftp.classicFtpSecret]
- [ftp, netrc_secret, ftp.netrcSecret]
- [ingress, tls_secret_name, ingress.tlsSecretName]
- [tesk.securityContext, enabled, tesk.podSecurityContext and tesk.securityContext (maps; null for none)]
- [transfer, active, transfer.enabled]
- [auth, envBasegroup, "nothing (the group model is gone: a decision service decides who may create tasks, authz.decisionService)", access-control-of-tesk-api-210]
- [ftp, hostip, ftp.hostIp]
- [ingress, rules, ingress.enabled]
- [ingress, ingressClassName, ingress.className]
- [auth, userInfoUri, "auth.issuers (tesk-api checks tokens against the issuers' keys; auth.issuers[].userinfoUri only serves claims for the decision service)", access-control-of-tesk-api-210]
- [auth, groups, "nothing (the group model is gone: a decision service decides who may create tasks, authz.decisionService)", access-control-of-tesk-api-210]
- [auth, envSubgroup, "nothing (the group model is gone: a decision service decides who may create tasks, authz.decisionService)", access-control-of-tesk-api-210]
- [auth, envBaseGroup, "nothing (the group model is gone: a decision service decides who may create tasks, authz.decisionService)", access-control-of-tesk-api-210]
- [auth, legacyUserLabels, "nothing (every caller has only the tasks it created; tasks from before tesk-api 2.1.0 belong to nobody)", access-control-of-tesk-api-210]
- [auth, claim, "authz.decisionService.claims and the policy of the decision service", access-control-of-tesk-api-210]
- [auth, tokenClients, "auth.issuers[].serviceClients", access-control-of-tesk-api-210]
- [auth, taskVisibility, "nothing (tesk-api 2.1.0 has no task visibility: every caller gets, lists and cancels only the tasks that it created, unless a decision service decides these operations too, authz.operations)", no-task-visibility]
{{- end -}}

{{/*
Fails if the values set keys of `tesk.removedValues` (also to null or
empty) or `tesk.image` as a string (the old form), listing them with their
replacements and the sections of the upgrade notes that explain them, but
not their values; renders nothing otherwise.
*/}}
{{- define "tesk.checkRemovedValues" -}}
{{- $values := .Values -}}
{{- $upgrading := "https://tesk.readthedocs.io/en/latest/upgrading/" -}}
{{- $found := list -}}
{{- $unlinked := false -}}
{{- range include "tesk.removedValues" . | fromYamlArray -}}
{{- $map := $values -}}
{{- $prefix := "" -}}
{{- if index . 0 -}}
{{- range $part := splitList "." (index . 0) -}}
{{- if kindIs "map" $map -}}
{{- $map = get $map $part -}}
{{- end -}}
{{- end -}}
{{- $prefix = printf "%s." (index . 0) -}}
{{- end -}}
{{- if and (kindIs "map" $map) (hasKey $map (index . 1)) -}}
{{- $line := printf "%s%s: use %s" $prefix (index . 1) (index . 2) -}}
{{- if gt (len .) 3 -}}
{{- $line = printf "%s (see %s#%s)" $line $upgrading (index . 3) -}}
{{- else -}}
{{- $unlinked = true -}}
{{- end -}}
{{- $found = append $found $line -}}
{{- end -}}
{{- end -}}
{{- if and (kindIs "map" $values.tesk) (kindIs "string" $values.tesk.image) -}}
{{- $found = append $found "tesk.image (a string): use tesk.image.repository and tesk.image.tag" -}}
{{- $unlinked = true -}}
{{- end -}}
{{- if $found -}}
{{- $how := "as each line says" -}}
{{- if $unlinked -}}
{{- $how = printf "(see\n%s#resource-names-from-the-release-name)" $upgrading -}}
{{- end -}}
{{- fail (printf "\n\nThe values use keys that this chart no longer reads. Rename or remove them %s:\n  - %s\n" $how (join "\n  - " $found)) -}}
{{- end -}}
{{- end -}}

{{/*
Fails if the taskmaster and the filer are of different releases, one of
them 0.11.0 or later: from 0.11.0 on, the filer must be of the taskmaster's
release, and a task with another one fails. Release tags are compared as
`tesk.tagVersion` (`v0.11.0` and `0.11.0@sha256:...` are `0.11.0`);
releases up to v0.10.6 could be mixed, and tags that aren't release
versions (e.g., `dev`) aren't checked. Also fails if a tag isn't text, e.g., a number
(unquoted in a values file), as YAML reads, e.g., 0.10 as 0.1, which would
name another image (and 010 as 8).
*/}}
{{- define "tesk.checkImageReleases" -}}
{{- $tags := dict -}}
{{- range $component := list "taskmaster" "filer" -}}
{{- $rawTag := dig $component "image" "tag" "" $.Values.tesk -}}
{{- if not (or (kindIs "string" $rawTag) (kindIs "invalid" $rawTag)) -}}
{{- fail (printf "tesk.%s.image.tag is a number or another non-text value: quote it in the values file (e.g., \"0.12\") or use --set-string, as YAML reads, e.g., 0.10 as 0.1 and 010 as 8" $component) -}}
{{- end -}}
{{- $_ := set $tags $component (toString (dig $component "image" "tag" "" $.Values.tesk)) -}}
{{- end -}}
{{- $taskmaster := include "tesk.tagVersion" $tags.taskmaster -}}
{{- $filer := include "tesk.tagVersion" $tags.filer -}}
{{- $release := "^[0-9]+\\.[0-9]+\\.[0-9]+$" -}}
{{- if and (regexMatch $release $taskmaster) (regexMatch $release $filer) (ne $taskmaster $filer) (or (semverCompare ">0.10.6" $taskmaster) (semverCompare ">0.10.6" $filer)) -}}
{{- fail (printf "tesk.taskmaster.image.tag (%s) and tesk.filer.image.tag (%s) must be the same release: from 0.11.0 on, the filer must be of the taskmaster's release; see https://tesk.readthedocs.io/en/latest/upgrading/#tesk-api-120-taskmaster-and-filer-0110" $tags.taskmaster $tags.filer) -}}
{{- end -}}
{{- end -}}

{{/*
The notes that `helm install` and `helm upgrade` print (`NOTES.txt`).
*/}}
{{- define "tesk.notes" -}}
TESK is deployed as release {{ .Release.Name }} in namespace {{ .Release.Namespace }}.
See https://tesk.readthedocs.io/en/latest/deployment/ to check the installation.
{{- $serviceInfo := default dict .Values.serviceInfo -}}
{{- if and (not (include "tesk.isSet" $serviceInfo.existingConfigMap)) (eq (toString $serviceInfo.id) "uk.ac.ebi.tsc.tesk") }}

NOTE: serviceInfo.id is the chart's default, so GET /service-info describes
no particular deployment. Set serviceInfo.id, serviceInfo.organization,
serviceInfo.contactUrl and serviceInfo.environment for yours; see
https://tesk.readthedocs.io/en/latest/configuration/#service-info-serviceinfo
{{- end }}
{{- /* Any user name, also one that YAML reads as 0 or false */ -}}
{{- $username := .Values.ftp.username -}}
{{- $hasUsername := include "tesk.isSet" $username -}}
{{- if and (include "tesk.ftpSecretName" .) (not .Values.ftp.netrcSecret) $hasUsername (not .Values.ftp.hosts) }}

WARNING: ftp.username is set, but ftp.hosts is empty. With taskmaster and
filer images newer than v0.10.6, the filer sends the FTP credentials to no
host, and logs in anonymously. Set ftp.hosts to the hosts of the FTP
account, or use a .netrc file (ftp.netrcSecret); see
https://tesk.readthedocs.io/en/latest/upgrading/#ftp-credentials-go-only-to-configured-hosts
{{- end }}
{{- /* Releases up to 0.13.0 ignore ftp.httpHosts */ -}}
{{- $noHttpHosts := include "tesk.oldCoreImages" (dict "root" . "version" "0.13.0") | fromJsonArray -}}
{{- if and .Values.ftp.netrcSecret (not .Values.ftp.httpHosts) }}

WARNING: ftp.netrcSecret is set, but ftp.httpHosts is empty. With taskmaster
and filer images newer than 0.13.0, the filer sends the credentials of the
.netrc file over HTTP(S) to no host. If tasks need them for http:// or
https:// URLs, set ftp.httpHosts to the hosts; FTP doesn't need it. See
https://tesk.readthedocs.io/en/latest/upgrading/#netrc-credentials-over-https
{{- end }}
{{- if and .Values.ftp.httpHosts .Values.ftp.netrcSecret $noHttpHosts }}

WARNING: ftp.httpHosts is set, but {{ join " and " $noHttpHosts }} {{ ternary "is" "are" (eq (len $noHttpHosts) 1) }}
0.13.0 or older, which ignores ftp.httpHosts:
{{- if has "tesk.filer.image.tag" $noHttpHosts }} the filer sends the .netrc
credentials over HTTP(S) to every host with an entry, and those of a default
entry to every other host that a task names, as before.
{{- else }} the filer gets no hosts, and
sends the .netrc credentials over HTTP(S) to no host.
{{- end }} Use taskmaster and
filer images newer than 0.13.0.
{{- end }}
{{- /* A secret named in the values, but no credentials for it: the chart
creates and passes on none (`tesk.ftpSecretName`), also not a secret of
that name made outside the chart */ -}}
{{- $ftpSecret := .Values.ftp.classicFtpSecret -}}
{{- if and $ftpSecret (not (include "tesk.ftpSecretName" .)) }}

WARNING: ftp.classicFtpSecret is set, but neither ftp.username nor
ftp.password is: the chart creates no FTP secret, and tasks get none, also
if a secret of that name exists. Put the FTP credentials into the values
(secrets.yaml); see
https://tesk.readthedocs.io/en/latest/upgrading/#no-ftp-secret-without-credentials
{{- end }}
{{- /* Any client secret, also one that YAML reads as 0 or false */ -}}
{{- if include "tesk.isSet" .Values.auth.clientSecret }}

WARNING: auth.clientSecret is deprecated: the Swagger UI is a public client,
which needs no secret, and tesk-api 1.2.0 and later ignore it. Register the
Swagger UI's client as a public client, remove auth.clientSecret from your
values, and rotate the secret at your identity provider; see
https://tesk.readthedocs.io/en/latest/upgrading/#swagger-ui-client-secret-deprecated
{{- end }}
{{- /* Releases up to v0.10.6 ignore ftp.hosts, tesk.filerHttpTimeout,
tesk.taskTtlSeconds and tesk.maxQueueSeconds */ -}}
{{- $oldImages := include "tesk.oldCoreImages" (dict "root" . "version" "0.10.6") | fromJsonArray -}}
{{- if and .Values.ftp.hosts $oldImages }}

WARNING: ftp.hosts is set, but {{ join " and " $oldImages }} {{ ternary "is" "are" (eq (len $oldImages) 1) }}
v0.10.6 or older, which ignores ftp.hosts: the filer sends the FTP
credentials to every FTP host, as before. Use images newer than v0.10.6.
{{- end }}
{{- $oldTaskmaster := has "tesk.taskmaster.image.tag" $oldImages -}}
{{- range $name, $minimum := dict "taskTtlSeconds" 0 "maxQueueSeconds" 1 -}}
{{- if and (include "tesk.seconds" (dict "root" $ "name" $name "minimum" $minimum)) $oldTaskmaster }}

WARNING: tesk.{{ $name }} is set, but tesk.taskmaster.image.tag is
v0.10.6 or older, which ignores it. Use a taskmaster image newer than
v0.10.6.
{{- end -}}
{{- end -}}
{{- /* tesk-api 1.1 and older report a task whose executor was deleted for
the max queue time as COMPLETE (tesk-api#104); tags that aren't versions
(e.g., dev) are assumed to be newer */ -}}
{{- $apiTag := toString (dig "image" "tag" "" .Values.tesk) | default .Chart.AppVersion | trimPrefix "v" -}}
{{- if and (include "tesk.seconds" (dict "root" . "name" "maxQueueSeconds" "minimum" 1)) (include "tesk.apiBefore" (dict "root" . "version" "1.2.0")) }}

WARNING: tesk.maxQueueSeconds is set, but tesk-api {{ $apiTag }} (tesk.image.tag)
reports a task whose executor wasn't scheduled in time as COMPLETE instead
of SYSTEM_ERROR. Set it only with a tesk-api image newer than 1.1; see
https://tesk.readthedocs.io/en/latest/deployment/#tasks-that-cant-be-scheduled
{{- end }}
{{- /* tesk-api before 2.0.0 ignores the CORS origins (tesk-api#195) */ -}}
{{- if and (dig "cors" "allowedOrigins" list .Values.tesk) (include "tesk.apiBefore" (dict "root" . "version" "2.0.0")) }}

WARNING: tesk.cors.allowedOrigins is set, but tesk-api {{ $apiTag }} (tesk.image.tag)
ignores it and sends no CORS headers, so browsers refuse its answers to
those origins. It is for tesk-api 2.0.0 or later; see
https://tesk.readthedocs.io/en/latest/deployment/#browser-clients-cors
{{- end }}
{{- /* tesk-api before 2.1.0 ignores the security contexts and resources
of the taskmasters, the executors' container context and the fields of
their pod context other than those of the ConfigMap, and the executors'
default CPU (tesk-api#209) */ -}}
{{- if include "tesk.apiBefore" (dict "root" . "version" "2.1.0") -}}
{{- $ignored := list -}}
{{- $taskmaster := default dict .Values.tesk.taskmaster -}}
{{- range $key := list "podSecurityContext" "securityContext" -}}
{{- $context := get $taskmaster $key -}}
{{- if kindIs "map" $context -}}
{{- $set := false -}}
{{- range $value := values $context -}}
{{- if not (kindIs "invalid" $value) -}}
{{- $set = true -}}
{{- end -}}
{{- end -}}
{{- if $set -}}
{{- $ignored = append $ignored (printf "tesk.taskmaster.%s" $key) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if and (kindIs "map" $taskmaster.resources) $taskmaster.resources -}}
{{- $ignored = append $ignored "tesk.taskmaster.resources" -}}
{{- end -}}
{{- $executor := default dict .Values.tesk.executor -}}
{{- range $key, $legacy := dict "podSecurityContext" (list "fsGroup" "runAsGroup" "runAsUser" "runAsNonRoot") "securityContext" (list "runAsGroup" "runAsUser" "runAsNonRoot") -}}
{{- $context := get $executor $key -}}
{{- if kindIs "map" $context -}}
{{- $others := list -}}
{{- range $field := keys $context | sortAlpha -}}
{{- if and (not (has $field $legacy)) (not (kindIs "invalid" (get $context $field))) -}}
{{- $others = append $others $field -}}
{{- end -}}
{{- end -}}
{{- if $others -}}
{{- $ignored = append $ignored (printf "tesk.executor.%s (%s)" $key (join ", " $others)) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if and (not (kindIs "invalid" $executor.defaultCpu)) (ne (toString $executor.defaultCpu) "") -}}
{{- $ignored = append $ignored "tesk.executor.defaultCpu" -}}
{{- end -}}
{{- if $ignored }}

WARNING: {{ join ", " $ignored }} {{ ternary "is" "are" (eq (len $ignored) 1) }} set,
but tesk-api {{ $apiTag }} (tesk.image.tag) ignores {{ ternary "it" "them" (eq (len $ignored) 1) }}: task pods don't get
these settings, and namespaces that enforce the restricted Pod Security
Standard refuse them. They are for tesk-api 2.1.0 or later; see
https://tesk.readthedocs.io/en/latest/deployment/#restricted-namespaces-and-quotas
{{- end }}
{{- end }}
{{- /* Taskmasters before 0.12.0 (tags compared as `tesk.tagVersion`; tags
that aren't versions, e.g., dev, are assumed to be newer) don't run TES
1.1 tasks as asked, give the filer jobs the FTP credentials as values, and
ignore the filer's security contexts and resources */ -}}
{{- $taskmasterTag := include "tesk.taskmasterImageTag" . -}}
{{- $oldTaskmaster12 := include "tesk.taskmasterBefore" (dict "root" . "version" "0.12.0") -}}
{{- if and $oldTaskmaster12 (not (include "tesk.apiBefore" (dict "root" . "version" "2.0.0"))) }}

WARNING: tesk-api {{ $apiTag }} (tesk.image.tag) accepts TES 1.1 tasks, but the
taskmaster is {{ $taskmasterTag }} (tesk.taskmaster.image.tag), a release
before 0.12.0, which runs TES 1.1 features not as asked: executors with
ignore_error stop the task, outputs with wildcards or path_prefix fail or
land in the wrong place, and output file logs stay empty.
{{- if include "tesk.isSet" (default dict .Values.serviceInfo).existingConfigMap }} Set type.version
to 1.0.0 in your service info (serviceInfo.existingConfigMap) meanwhile.
{{- else }} GET /service-info
reports TES 1.0.0.
{{- end }}
This happens, e.g., after helm upgrade --reuse-values
from chart 0.3.0, which also leaves out the API's update strategy Recreate.
Set tesk.taskmaster.image.tag and tesk.filer.image.tag to 0.12.0, and
upgrade with your values files instead of --reuse-values; see
https://tesk.readthedocs.io/en/latest/upgrading/#tesk-api-200-taskmaster-and-filer-0120
{{- end }}
{{- if and $oldTaskmaster12 (include "tesk.ftpSecretName" .) }}

WARNING: the chart creates an FTP secret (ftp.username, ftp.password), but
the taskmaster is {{ $taskmasterTag }} (tesk.taskmaster.image.tag), a release
before 0.12.0: its filer jobs hold the FTP credentials as values, which
anyone who may read jobs in the namespace can read, instead of referencing
the secret. Use taskmaster and filer 0.12.0 or later; see
https://tesk.readthedocs.io/en/latest/upgrading/#tesk-api-200-taskmaster-and-filer-0120
{{- end }}
{{- $filerValues := default dict .Values.tesk.filer -}}
{{- range $key := list "podSecurityContext" "securityContext" "resources" -}}
{{- if and $oldTaskmaster12 (kindIs "map" (get $filerValues $key)) }}

WARNING: tesk.filer.{{ $key }} is set, but the taskmaster is
{{ $taskmasterTag }} (tesk.taskmaster.image.tag), a release before 0.12.0,
which ignores it: filer pods run with that taskmaster's defaults. Use
taskmaster and filer 0.12.0 or later; see
https://tesk.readthedocs.io/en/latest/upgrading/#tesk-api-200-taskmaster-and-filer-0120
{{- end -}}
{{- end -}}
{{- if and .Values.tesk.filerHttpTimeout $oldImages }}

WARNING: tesk.filerHttpTimeout is set, but {{ join " and " $oldImages }} {{ ternary "is" "are" (eq (len $oldImages) 1) }}
v0.10.6 or older, which ignores it: HTTP(S) requests of the filer have no
timeout, as before. Use images newer than v0.10.6.
{{- end }}
{{- /* Service clients whose tokens are accepted for any audience (with
mode auth, where the chart passes them on), by client ID */ -}}
{{- if eq (toString .Values.auth.mode) "auth" -}}
{{- $anyAudience := list -}}
{{- range $i, $issuer := default list .Values.auth.issuers -}}
{{- range $j, $client := default list (default dict $issuer).serviceClients -}}
{{- if eq (lower (toString (default dict $client).allowAnyAudience)) "true" -}}
{{- $key := printf "auth.issuers[%d].serviceClients[%d].clientId" $i $j -}}
{{- $anyAudience = append $anyAudience (trim (include "tesk.text" (dict "value" $client.clientId "key" $key))) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- if $anyAudience }}

WARNING: auth.issuers lists service clients with allowAnyAudience: true
({{ join ", " $anyAudience }}). tesk-api accepts their tokens whatever their
audience, also tokens meant for other services, so a token leaked from or
replayed by another service can run tasks here. Use it for testing or
while setting up a federation only; see
https://tesk.readthedocs.io/en/latest/deployment/#tokens-of-services
{{- end }}
{{- end }}
{{- /* The tes-authz sidecar's policy data lets nobody create tasks: no
entitlements and no service clients */ -}}
{{- if include "tesk.authzDeploy" . -}}
{{- $clients := list -}}
{{- range $issuer := default list .Values.auth.issuers -}}
{{- $clients = concat $clients (default list (default dict $issuer).serviceClients) -}}
{{- end -}}
{{- $serviceInfo := default dict .Values.serviceInfo -}}
{{- if and (include "tesk.isSet" $serviceInfo.existingConfigMap) (eq (toString $serviceInfo.id) "uk.ac.ebi.tsc.tesk") }}

WARNING: serviceInfo.id is the chart's default, but the service info comes
from serviceInfo.existingConfigMap. The tes-authz sidecar lets callers
create tasks only for serviceInfo.id, so set it to the ID in your
ConfigMap, or callers get 403 on creating tasks.
{{- end }}
{{- if not (or (default dict (default dict .Values.authz).policy).createEntitlements $clients) }}

WARNING: the decision service (the tes-authz sidecar) lets nobody create
tasks: authz.policy.createEntitlements is empty, and auth.issuers lists no
serviceClients. Callers get 403 on creating tasks. List the entitlements
of those who may create tasks; see
https://tesk.readthedocs.io/en/latest/deployment/#decision-service
{{- end }}
{{- end }}
{{- /* What exposes the API outside the cluster: the Ingress, the
OpenShift Route (as in openshift/oc-route.yaml) and a NodePort or
LoadBalancer Service */ -}}
{{- $route := and (.Capabilities.APIVersions.Has "route.openshift.io/v1") (eq .Values.ingress.enabled false) -}}
{{- $exposures := list -}}
{{- if .Values.ingress.enabled -}}
{{- $exposures = append $exposures "an Ingress" -}}
{{- end -}}
{{- if $route -}}
{{- $exposures = append $exposures "an OpenShift Route" -}}
{{- end -}}
{{- $serviceType := toString (dig "type" "" (default dict .Values.service)) -}}
{{- if has $serviceType (list "NodePort" "LoadBalancer") -}}
{{- $exposures = append $exposures (printf "a %s Service" $serviceType) -}}
{{- end -}}
{{- if and (eq (toString .Values.auth.mode) "noauth") $exposures }}

WARNING: auth.mode is noauth, so all endpoints are open, and the API is
exposed by {{ join " and " $exposures }}: anyone who reaches it can run
tasks with any container image in the namespace. Use noauth only on
local or trusted networks, or set auth.mode to auth; see
https://tesk.readthedocs.io/en/latest/deployment/#authentication-and-authorisation
{{- end }}
{{- $hostEffect := "OpenShift gives the Route a generated host\nname" -}}
{{- if .Values.ingress.enabled -}}
{{- $hostEffect = "the Ingress matches requests for every host\nname that reaches the Ingress controller" -}}
{{- end -}}
{{- if and (or .Values.ingress.enabled $route) (not (include "tesk.isSet" .Values.hostName)) }}

WARNING: hostName is empty, so {{ $hostEffect }}. Set hostName to the
API's host name (FQDN); see
https://tesk.readthedocs.io/en/latest/deployment/#exposing-the-api
{{- end }}
{{- end -}}

{{/*
The service info (`serviceInfo`) as the YAML file that tesk-api reads
(`TesServiceInfo`), or nothing with `serviceInfo.existingConfigMap`. Text
fields are quoted (`tesk.yamlText`), so that tesk-api reads them as
text whatever they look like; `createdAt` and `updatedAt` are YAML
timestamps, unquoted, as tesk-api reads them as dates. Empty optional
fields are left out; the fields that the GA4GH service-info specification
requires fail if empty. `type` (the TES version that TESK runs: 1.1.0 from
tesk-api 2.0.0 and taskmaster 0.12.0 on, also for their pre-releases and
for tags that aren't versions, e.g., dev (`tesk.tes11`); 1.0.0 before,
also for tesk-api 2.0.0 with an older taskmaster) and `version` are set
here: `serviceInfo.version` if set; else nothing for SemVer tags of
tesk-api 2.1.2 or later, which report the version of their build
(`tesk.apiReportsVersion`); else the tag of tesk-api's image. From
tesk-api 2.0.0 on, also
`tesResources_backend_parameters: []` (TES 1.1): TESK supports no backend
parameters, and earlier tesk-api releases can't read the service info
with the key.
`type.artifact` is `TES`, the name of tesk-api's Java enum constant, which
it reads with SnakeYAML and serves as `tes` (the TES specification's
artifact); with `tes` here, tesk-api can't read the service info.
*/}}
{{- define "tesk.serviceInfo" -}}
{{- $info := default dict .Values.serviceInfo -}}
{{- if not (include "tesk.isSet" $info.existingConfigMap) -}}
{{- $organization := default dict $info.organization -}}
{{- range $field, $value := dict "id" $info.id "name" $info.name "organization.name" $organization.name "organization.url" $organization.url -}}
{{- if not (include "tesk.isSet" $value) -}}
{{- fail (printf "serviceInfo.%s must be set: the GA4GH service-info specification requires it" $field) -}}
{{- end -}}
{{- end -}}
{{- /* YAML 1.1 timestamps, as SnakeYAML resolves them (two-digit month
and day without a time); the same pattern as `$defs/timestamp` in
values.schema.json, which checks them first */ -}}
{{- $timestamp := "^([0-9]{4}-[0-9]{2}-[0-9]{2}|[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}([Tt]|[ \t]+)[0-9]{1,2}:[0-9]{2}:[0-9]{2}(\\.[0-9]*)?([ \t]*(Z|[-+][0-9]{1,2}(:[0-9]{2})?))?)$" -}}
{{- range $field := list "createdAt" "updatedAt" -}}
{{- $value := index $info $field -}}
{{- if include "tesk.isSet" $value -}}
{{- $text := toString $value -}}
{{- /* Dates and times that don't exist (e.g., 2021-02-30, 24:00:00),
which SnakeYAML would read as other ones, fail too: Go's parser rejects
them, and `toDate` then gives the zero time. The date part has no colons,
so the first match of the time pattern is the time */ -}}
{{- $valid := regexMatch $timestamp $text -}}
{{- if $valid -}}
{{- $valid = not (toDate "2006-1-2" (regexFind "^[0-9]{4}-[0-9]{1,2}-[0-9]{1,2}" $text)).IsZero -}}
{{- end -}}
{{- $time := regexFind "[0-9]{1,2}:[0-9]{2}:[0-9]{2}" $text -}}
{{- if and $valid $time -}}
{{- $valid = not (toDate "15:04:05" $time).IsZero -}}
{{- end -}}
{{- if not $valid -}}
{{- fail (printf "serviceInfo.%s must be a date (e.g., 2026-11-10) or a date and time (e.g., 2026-11-10T12:00:00Z), not %q" $field $text) -}}
{{- end -}}
{{- end -}}
{{- end -}}
id: {{ include "tesk.yamlText" (dict "value" $info.id "key" "serviceInfo.id") }}
name: {{ include "tesk.yamlText" (dict "value" $info.name "key" "serviceInfo.name") }}
type:
  group: "org.ga4gh"
  {{- /* tesk-api serves "tes"; see above */}}
  artifact: "TES"
  version: {{ ternary "1.1.0" "1.0.0" (not (empty (include "tesk.tes11" .))) | quote }}
{{- if include "tesk.isSet" $info.description }}
description: {{ include "tesk.yamlText" (dict "value" $info.description "key" "serviceInfo.description") }}
{{- end }}
organization:
  name: {{ include "tesk.yamlText" (dict "value" $organization.name "key" "serviceInfo.organization.name") }}
  url: {{ include "tesk.yamlText" (dict "value" $organization.url "key" "serviceInfo.organization.url") }}
{{- range $field := list "contactUrl" "documentationUrl" }}
{{- $value := index $info . }}
{{- if include "tesk.isSet" $value }}
{{ $field }}: {{ include "tesk.yamlText" (dict "value" $value "key" (printf "serviceInfo.%s" $field)) }}
{{- end }}
{{- end }}
{{- range $field := list "createdAt" "updatedAt" }}
{{- $value := index $info . }}
{{- if include "tesk.isSet" $value }}
{{ $field }}: {{ toString $value }}
{{- end }}
{{- end }}
{{- if include "tesk.isSet" $info.environment }}
environment: {{ include "tesk.yamlText" (dict "value" $info.environment "key" "serviceInfo.environment") }}
{{- end }}
{{- /* `serviceInfo.version` if set; else nothing for tesk-api releases that
report their own version (`tesk.apiReportsVersion`), which stays right
after an image-only upgrade; else the tag of the API's image, without a
digest (`<tag>@sha256:...`) */}}
{{- if include "tesk.isSet" $info.version }}
version: {{ include "tesk.yamlText" (dict "value" $info.version "key" "serviceInfo.version") }}
{{- else if not (include "tesk.apiReportsVersion" .) }}
version: {{ regexReplaceAll "@.*$" (include "tesk.apiImageTag" .) "" | toJson }}
{{- end }}
{{- with $info.storage }}
storage:
{{- range . }}
- {{ include "tesk.yamlText" (dict "value" . "key" "serviceInfo.storage") }}
{{- end }}
{{- end }}
{{- if empty (include "tesk.apiBefore" (dict "root" . "version" "2.0.0")) }}
tesResources_backend_parameters: []
{{- end }}
{{- end -}}
{{- end -}}

{{/*
A value as a quoted YAML string (a JSON string, which YAML reads as a
double-quoted scalar, with DEL and NEL escaped too, which JSON leaves as
they are and Helm's YAML parser rejects). Other characters that YAML
doesn't allow and JSON doesn't escape (the other C1 controls, U+FFFE and
U+FFFF) fail with the value's key. Whole numbers, which Helm reads from values files as floats,
are rendered as written (e.g., 12345678, not 1.2345678e+07) up to 2^53,
and fail above, where they would be rounded: quote them in the values
file. Decimals lose trailing zeros (1.10 is 1.1).

Takes the value (`value`) and its key (`key`), for the errors.
*/}}
{{- define "tesk.yamlText" -}}
{{- $text := toString .value -}}
{{- if not (kindIs "invalid" .value) -}}
{{- $text = include "tesk.text" . -}}
{{- end -}}
{{- if regexMatch "[\u0080-\u0084\u0086-\u009f\ufffe\uffff]" $text -}}
{{- fail (printf "%s has a control character that YAML doesn't allow (U+0080 to U+009F but U+0085, U+FFFE or U+FFFF)" .key) -}}
{{- end -}}
{{- toJson $text | replace "\u007f" "\\u007f" | replace "\u0085" "\\u0085" -}}
{{- end -}}

{{/*
Whole seconds from a value under `tesk` (`name`), with a `minimum` (0 or 1),
as the taskmaster reads them: empty if unset (null or empty); fails on
anything but whole seconds from `minimum` to 2147483647, which the
taskmaster would ignore, also without the schema. Numbers from values files
are floats, rendered as integers; strings of digits lose their leading
zeros. The range is checked on the digits, not with `atoi`, whose `int` has
32 bits on some platforms.
*/}}
{{- define "tesk.seconds" -}}
{{- $value := index .root.Values.tesk .name -}}
{{- if include "tesk.isSet" $value -}}
{{- $seconds := "" -}}
{{- if kindIs "string" $value -}}
{{- $seconds = $value -}}
{{- else if and (or (kindIs "int" $value) (kindIs "int64" $value) (kindIs "float64" $value)) (eq (float64 $value) (floor $value)) -}}
{{- $seconds = printf "%d" ($value | int64) -}}
{{- end -}}
{{- $digits := regexReplaceAll "^0+([0-9])" $seconds "${1}" -}}
{{- if or (not (regexMatch "^[0-9]+$" $seconds)) (gt (len $digits) 10) (and (eq (len $digits) 10) (gt $digits "2147483647")) (and (eq (int .minimum) 1) (eq $digits "0")) -}}
{{- fail (printf "tesk.%s must be whole seconds from %d to 2147483647, not %q" .name (int .minimum) (toString $value)) -}}
{{- end -}}
{{- $digits -}}
{{- end -}}
{{- end -}}

{{/*
"true" if a value is set: not null and not empty, also if YAML reads it as
0 or false; empty otherwise.
*/}}
{{- define "tesk.isSet" -}}
{{- if and (not (kindIs "invalid" .)) (ne (toString .) "") -}}
true
{{- end -}}
{{- end -}}

{{/*
A secret value as a quoted YAML string. Helm parses numbers in values
files as floats, which Go renders in scientific notation from 1e21 (and
rounds above 2^53); whole numbers up to 2^53 are rendered as written, and
larger ones fail: quote them in the values file (e.g., `"12345678901234567890"`)
or set them with `--set-string`. Also used for the Swagger UI's provider
values under `auth.swaggerOauth`, which tesk-api reads as text.
*/}}
{{- define "tesk.secretValue" -}}
{{- if and (kindIs "float64" .) (eq (floor .) .) -}}
{{- if and (lt . 9007199254740992.0) (gt . -9007199254740992.0) -}}
{{- printf "%.0f" . | quote -}}
{{- else -}}
{{- fail "a value (a secret, or a value of auth.swaggerOauth) is a number too large to be exact: quote it in the values file or use --set-string" -}}
{{- end -}}
{{- else -}}
{{- quote . -}}
{{- end -}}
{{- end -}}

{{/*
A value as text, unquoted: empty for null; whole numbers, which Helm reads
from values files as floats, as written (e.g., 12345678, not
1.2345678e+07) up to 2^53, failing above, where they would be rounded
(quote them in the values file). Takes the value (`value`) and its key
(`key`), for the errors.
*/}}
{{- define "tesk.text" -}}
{{- $value := .value -}}
{{- if and (kindIs "float64" $value) (eq (floor $value) $value) -}}
{{- if not (and (lt $value 9007199254740992.0) (gt $value -9007199254740992.0)) -}}
{{- fail (printf "%s is a number too large to be exact: quote it in the values file or use --set-string" .key) -}}
{{- end -}}
{{- printf "%.0f" $value -}}
{{- else if not (kindIs "invalid" $value) -}}
{{- toString $value -}}
{{- end -}}
{{- end -}}

{{/*
A whole number of the access control (`auth`, `authz`) as tesk-api reads
it: empty if unset (null or empty); fails on anything but a whole number
from `minimum` to `maximum` (a number, or a string of digits), naming the
key (`key`), as tesk-api wouldn't start with it, also without the schema.
Numbers from values files are floats, rendered as integers; strings of
digits lose their leading zeros. Takes `value`, `key`, `minimum` and
`maximum` (up to 2147483647).
*/}}
{{- define "tesk.wholeNumber" -}}
{{- $value := .value -}}
{{- if include "tesk.isSet" $value -}}
{{- $digits := "" -}}
{{- if kindIs "string" $value -}}
{{- $digits = $value -}}
{{- else if and (or (kindIs "int" $value) (kindIs "int64" $value) (kindIs "float64" $value)) (eq (float64 $value) (floor $value)) (ge (float64 $value) 0.0) (lt (float64 $value) 1e10) -}}
{{- $digits = printf "%d" ($value | int64) -}}
{{- end -}}
{{- $digits = regexReplaceAll "^0+([0-9])" $digits "${1}" -}}
{{- if or (not (regexMatch "^[0-9]{1,10}$" $digits)) (lt (int64 $digits) (int64 .minimum)) (gt (int64 $digits) (int64 .maximum)) -}}
{{- fail (printf "%s must be a whole number from %d to %d, not %q" .key (int64 .minimum) (int64 .maximum) (toString $value)) -}}
{{- end -}}
{{- $digits -}}
{{- end -}}
{{- end -}}

{{/*
The Secret with the decision service's credential
(`authz.decisionService.credentialSecret.name`), trimmed, with mode auth;
empty otherwise.
*/}}
{{- define "tesk.authzCredentialSecret" -}}
{{- if eq (toString .Values.auth.mode) "auth" -}}
{{- $decision := default dict (default dict .Values.authz).decisionService -}}
{{- $secret := default dict $decision.credentialSecret -}}
{{- trim (toString (default "" $secret.name)) -}}
{{- end -}}
{{- end -}}

{{/*
The environment variables of the access control of tesk-api 2.1.0 and
later, as YAML entries of `env`: `auth.*` as `TESK_API_AUTH_*`, `authz.*` as
`TESK_API_AUTHZ_*`, lists as numbered variables (`..._0`, `..._1`), with
mode auth only. With mode noauth, nothing: tesk-api refuses the settings of
the decision service then, and checks no tokens (the chart's default
`authz.decisionService.claims` is left out too). The names of the variables
are only here (and the credential's path, `tesk.authzCredentialPath`).

With mode noauth, fails if `auth.issuers` or `authz.decisionService.url`
is set, which suggests that mode auth is meant. With mode auth, fails with
tesk-api before 2.1.0 (`tesk.apiBefore`), which has the group model and
doesn't start with these settings, without an issuer or a decision
service, and on what tesk-api 2.1.0 refuses at startup: an issuer without
`url`, or without `audiences` and `serviceClients`, an issuer listed twice,
a blank audience, claim or client ID, a client listed twice for one
issuer (after trimming), operations without create, and whole numbers out
of range. The schema checks the URLs (https, or http to localhost), the
algorithms, the operations and the failure modes. Values that YAML reads as
numbers or booleans are passed on as text (`tesk.text`); blank optional
values (`jwksUri`, `userinfoUri`, `clientClaim`, `tokenValidator`) leave tesk-api's
defaults.

The decision service is the tes-authz sidecar (`tesk.authzDeploy`), at its
loopback URL (`tesk.authzSidecarUrl`); then the chart fails if
`authz.decisionService.url` or a credential is set, which are for an
external decision service. Without the sidecar, it fails without
`authz.decisionService.url`, and if the sidecar's policy data
(`authz.policy.createEntitlements`, `imagePrefixes`) is set, which would
have no effect.
*/}}
{{- define "tesk.authEnv" -}}
{{- $auth := default dict .Values.auth -}}
{{- $authz := default dict .Values.authz -}}
{{- $decision := default dict $authz.decisionService -}}
{{- $issuers := default list $auth.issuers -}}
{{- $mode := toString $auth.mode -}}
{{- $guide := "https://tesk.readthedocs.io/en/latest/deployment/#authentication-and-authorisation" -}}
{{- if ne $mode "auth" -}}
{{- if $issuers -}}
{{- fail (printf "auth.issuers needs auth.mode auth, not %q: with noauth, all endpoints are open and tesk-api checks no token" $mode) -}}
{{- end -}}
{{- if include "tesk.isSet" $decision.url -}}
{{- fail (printf "authz.decisionService.url needs auth.mode auth, not %q: tesk-api refuses the settings of the decision service without authentication" $mode) -}}
{{- end -}}
{{- else -}}
{{- if include "tesk.apiBefore" (dict "root" . "version" "2.1.0") -}}
{{- fail (printf "auth.mode auth needs tesk-api 2.1.0 or later, not %s (tesk.image.tag): the chart renders the access control of tesk-api 2.1.0 (issuers and a decision service), which earlier versions don't have. Upgrade tesk-api, or keep chart 0.4.0 for tesk-api 2.0.0; see %s" (include "tesk.apiImageTag" .) $guide) -}}
{{- end -}}
{{- if not $issuers -}}
{{- fail (printf "auth.mode auth needs at least one issuer in auth.issuers (its url, and audiences or serviceClients), as tesk-api doesn't start without one; see %s" $guide) -}}
{{- end -}}
{{- /* Each variable as [name, value, key of the value] */ -}}
{{- $variables := list -}}
{{- $urls := dict -}}
{{- range $i, $issuer := $issuers -}}
{{- $key := printf "auth.issuers[%d]" $i -}}
{{- $prefix := printf "TESK_API_AUTH_ISSUERS_%d_" $i -}}
{{- $url := trim (include "tesk.text" (dict "value" $issuer.url "key" (printf "%s.url" $key))) -}}
{{- if not $url -}}
{{- fail (printf "%s.url must be set: the issuer, exactly as in the tokens' iss" $key) -}}
{{- end -}}
{{- if hasKey $urls $url -}}
{{- fail (printf "auth.issuers lists %s twice" $url) -}}
{{- end -}}
{{- $_ := set $urls $url true -}}
{{- $variables = append $variables (list (printf "%sURL" $prefix) $url (printf "%s.url" $key)) -}}
{{- range $name, $suffix := dict "jwksUri" "JWKSURI" "userinfoUri" "USERINFOURI" "clientClaim" "CLIENTCLAIM" -}}
{{- $valueKey := printf "%s.%s" $key $name -}}
{{- with trim (include "tesk.text" (dict "value" (get $issuer $name) "key" $valueKey)) -}}
{{- $variables = append $variables (list (printf "%s%s" $prefix $suffix) . $valueKey) -}}
{{- end -}}
{{- end -}}
{{- $audiences := default list $issuer.audiences -}}
{{- range $k, $audience := $audiences -}}
{{- $valueKey := printf "%s.audiences[%d]" $key $k -}}
{{- $text := trim (include "tesk.text" (dict "value" $audience "key" $valueKey)) -}}
{{- if not $text -}}
{{- fail (printf "%s.audiences has a blank value" $key) -}}
{{- end -}}
{{- $variables = append $variables (list (printf "%sAUDIENCES_%d" $prefix $k) $text $valueKey) -}}
{{- end -}}
{{- $clients := dict -}}
{{- range $j, $client := default list $issuer.serviceClients -}}
{{- $clientKey := printf "%s.serviceClients[%d]" $key $j -}}
{{- $client = default dict $client -}}
{{- $id := trim (include "tesk.text" (dict "value" $client.clientId "key" (printf "%s.clientId" $clientKey))) -}}
{{- if not $id -}}
{{- fail (printf "%s.clientId must be set" $clientKey) -}}
{{- end -}}
{{- if hasKey $clients $id -}}
{{- fail (printf "%s.serviceClients lists %q twice (after trimming)" $key $id) -}}
{{- end -}}
{{- $_ := set $clients $id true -}}
{{- $variables = append $variables (list (printf "%sSERVICECLIENTS_%d_CLIENTID" $prefix $j) $id (printf "%s.clientId" $clientKey)) -}}
{{- if eq (lower (toString $client.allowAnyAudience)) "true" -}}
{{- $variables = append $variables (list (printf "%sSERVICECLIENTS_%d_ALLOWANYAUDIENCE" $prefix $j) "true" (printf "%s.allowAnyAudience" $clientKey)) -}}
{{- end -}}
{{- end -}}
{{- if not (or $audiences $clients) -}}
{{- fail (printf "%s needs audiences (the client IDs of the front ends of users) or serviceClients, or both" $key) -}}
{{- end -}}
{{- end -}}
{{- range $k, $algorithm := default list $auth.algorithms -}}
{{- $variables = append $variables (list (printf "TESK_API_AUTH_ALGORITHMS_%d" $k) (toString $algorithm) (printf "auth.algorithms[%d]" $k)) -}}
{{- end -}}
{{- if not (kindIs "invalid" $auth.requireAccessTokenType) -}}
{{- $variables = append $variables (list "TESK_API_AUTH_REQUIRE_ACCESS_TOKEN_TYPE" (lower (toString $auth.requireAccessTokenType)) "auth.requireAccessTokenType") -}}
{{- end -}}
{{- range $setting := list
  (list "clockSkewSeconds" "TESK_API_AUTH_CLOCK_SKEW_SECONDS" 0 2147483647)
  (list "maxTokenAgeSeconds" "TESK_API_AUTH_MAX_TOKEN_AGE_SECONDS" 1 2147483647)
  (list "timeoutSeconds" "TESK_API_AUTH_TIMEOUT_SECONDS" 1 60) -}}
{{- $valueKey := printf "auth.%s" (index $setting 0) -}}
{{- with include "tesk.wholeNumber" (dict "value" (get $auth (index $setting 0)) "key" $valueKey "minimum" (index $setting 2) "maximum" (index $setting 3)) -}}
{{- $variables = append $variables (list (index $setting 1) . $valueKey) -}}
{{- end -}}
{{- end -}}
{{- with trim (toString (default "" $auth.tokenValidator)) -}}
{{- $variables = append $variables (list "TESK_API_AUTH_TOKEN_VALIDATOR" . "auth.tokenValidator") -}}
{{- end -}}
{{- $decisionUrl := trim (toString (default "" $decision.url)) -}}
{{- if include "tesk.authzDeploy" . -}}
{{- if $decisionUrl -}}
{{- fail (printf "authz.decisionService.url is set, but the chart runs tes-authz as a sidecar (authz.deploy.enabled), whose URL it sets: set authz.deploy.enabled false for an external decision service, or leave the URL empty; see %s" $guide) -}}
{{- end -}}
{{- if include "tesk.authzCredentialSecret" . -}}
{{- fail (printf "authz.decisionService.credentialSecret is set, but the chart runs tes-authz as a sidecar (authz.deploy.enabled), which only its own pod reaches and which takes no credential: leave the Secret's name empty, or set authz.deploy.enabled false for an external decision service; see %s" $guide) -}}
{{- end -}}
{{- $decisionUrl = include "tesk.authzSidecarUrl" . -}}
{{- else -}}
{{- if not $decisionUrl -}}
{{- fail (printf "auth.mode auth with authz.deploy.enabled false needs authz.decisionService.url: an external decision service (OpenID AuthZEN, e.g., tes-authz) decides who may create tasks, and tesk-api doesn't start without one; see %s" $guide) -}}
{{- end -}}
{{- $policy := default dict $authz.policy -}}
{{- range $key := list "createEntitlements" "imagePrefixes" -}}
{{- if get $policy $key -}}
{{- fail (printf "authz.policy.%s is set, but the chart runs no tes-authz sidecar (authz.deploy.enabled false): it is the sidecar's policy data; set the policy of your external decision service there instead" $key) -}}
{{- end -}}
{{- end -}}
{{- end -}}
{{- $variables = append $variables (list "TESK_API_AUTHZ_DECISIONSERVICE_URL" $decisionUrl "authz.decisionService.url") -}}
{{- with include "tesk.wholeNumber" (dict "value" $decision.timeoutSeconds "key" "authz.decisionService.timeoutSeconds" "minimum" 1 "maximum" 60) -}}
{{- $variables = append $variables (list "TESK_API_AUTHZ_DECISIONSERVICE_TIMEOUT" . "authz.decisionService.timeoutSeconds") -}}
{{- end -}}
{{- range $k, $claim := default list $decision.claims -}}
{{- $valueKey := printf "authz.decisionService.claims[%d]" $k -}}
{{- $text := trim (include "tesk.text" (dict "value" $claim "key" $valueKey)) -}}
{{- if not $text -}}
{{- fail "authz.decisionService.claims has a blank value" -}}
{{- end -}}
{{- $variables = append $variables (list (printf "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_%d" $k) $text $valueKey) -}}
{{- end -}}
{{- if include "tesk.authzCredentialSecret" . -}}
{{- $variables = append $variables (list "TESK_API_AUTHZ_DECISIONSERVICE_CREDENTIALFILE" (include "tesk.authzCredentialPath" .) "authz.decisionService.credentialSecret") -}}
{{- end -}}
{{- $operations := list -}}
{{- range $k, $operation := default list $authz.operations -}}
{{- $operations = append $operations (toString $operation) -}}
{{- $variables = append $variables (list (printf "TESK_API_AUTHZ_OPERATIONS_%d" $k) (toString $operation) (printf "authz.operations[%d]" $k)) -}}
{{- end -}}
{{- if and $operations (not (has "create" $operations)) -}}
{{- fail (printf "authz.operations must include create, not only %s: tesk-api has no rule of its own for who may create tasks" (join ", " $operations)) -}}
{{- end -}}
{{- range $operation, $failure := default dict $authz.failure -}}
{{- if include "tesk.isSet" $failure -}}
{{- $variables = append $variables (list (printf "TESK_API_AUTHZ_FAILURE_%s" (upper $operation)) (toString $failure) (printf "authz.failure.%s" $operation)) -}}
{{- end -}}
{{- end -}}
{{- range $variables }}
- name: {{ index . 0 }}
  value: {{ include "tesk.yamlText" (dict "value" (index . 1) "key" (index . 2)) }}
{{- end }}
{{- end -}}
{{- end -}}

{{/*
The path of the decision service's credential in the API's container, at
which the chart mounts it (`tesk.authzCredentialSecret`).
*/}}
{{- define "tesk.authzCredentialPath" -}}
/etc/tesk/authz/credential
{{- end -}}

{{/*
"true" if the chart runs tes-authz as a sidecar of the API's pod: with
mode auth and `authz.deploy.enabled` (true by default); empty otherwise.
*/}}
{{- define "tesk.authzDeploy" -}}
{{- if eq (toString .Values.auth.mode) "auth" -}}
{{- $deploy := default dict (default dict .Values.authz).deploy -}}
{{- if ne (toString (dig "enabled" true $deploy)) "false" -}}
true
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "tesk.authzPolicyName" -}}
{{- include "tesk.fullname" . }}-authz-policy
{{- end -}}

{{/*
The ports of the tes-authz sidecar (`authz.deploy.port` and `opaPort`), as
JSON (`port`, `opaPort`). Fails if they are the same, or one of them is
the API's port (`tesk.port`): the containers of a pod share its ports, so
the sidecar or the API wouldn't start.
*/}}
{{- define "tesk.authzPorts" -}}
{{- $deploy := default dict (default dict .Values.authz).deploy -}}
{{- $port := int64 (include "tesk.wholeNumber" (dict "value" (default 8090 $deploy.port) "key" "authz.deploy.port" "minimum" 1 "maximum" 65535)) -}}
{{- $opaPort := int64 (include "tesk.wholeNumber" (dict "value" (default 8181 $deploy.opaPort) "key" "authz.deploy.opaPort" "minimum" 1 "maximum" 65535)) -}}
{{- $apiPort := int64 .Values.tesk.port -}}
{{- if eq $port $opaPort -}}
{{- fail (printf "authz.deploy.port and authz.deploy.opaPort are both %d: the sidecar needs two ports" $port) -}}
{{- end -}}
{{- range $key, $value := dict "port" $port "opaPort" $opaPort -}}
{{- if eq $value $apiPort -}}
{{- fail (printf "authz.deploy.%s is %d, the API's port (tesk.port): the containers of a pod share its ports" $key $value) -}}
{{- end -}}
{{- end -}}
{{- toJson (dict "port" $port "opaPort" $opaPort) -}}
{{- end -}}

{{/*
The URL of the tes-authz sidecar's AuthZEN evaluation endpoint, on the
pod's loopback (127.0.0.1, where the sidecar listens; not `localhost`,
which may resolve to ::1 first).
*/}}
{{- define "tesk.authzSidecarUrl" -}}
{{- $ports := include "tesk.authzPorts" . | fromJson -}}
{{- printf "http://127.0.0.1:%d/access/v1/evaluation" (int64 $ports.port) -}}
{{- end -}}

{{/*
A value of `authz.policy` or of an issuer for the policy data of the
tes-authz sidecar, as text, trimmed: non-blank printable ASCII without
spaces, as tes-authz accepts in its policy data (it denies every request
for data with other identifiers, and exits for empty prefixes). Takes
`value` and `key`; fails on other values, naming the key.
*/}}
{{- define "tesk.authzPolicyText" -}}
{{- $text := trim (include "tesk.text" (dict "value" .value "key" .key)) -}}
{{- if not (regexMatch "^[!-~]+$" $text) -}}
{{- fail (printf "%s must be non-blank printable ASCII without spaces (for the policy data of tes-authz), not %q" .key $text) -}}
{{- end -}}
{{- $text -}}
{{- end -}}

{{/*
The policy data of the tes-authz sidecar, as JSON, in the format of
tes-authz's reference policy (`service/reference-policy.json` of tes-authz
0.1.0): the entitlements of `authz.policy.createEntitlements` as exact
`members.values` (no prefixes), the service clients of `auth.issuers`
(`service_clients`: each issuer's URL and client ID, trimmed as tesk-api
trims them), `authz.policy.imagePrefixes`, and the service info's ID
(`services`), which tesk-api sends as `service_id` (with
`serviceInfo.existingConfigMap`, `serviceInfo.id` must be the ID in that
ConfigMap). Fails on blank values, on spaces around `serviceInfo.id`
(which the service info keeps), and if `createEntitlements` is set but
its claim isn't one of `authz.decisionService.claims`, which are the only
claims that tesk-api sends.
*/}}
{{- define "tesk.authzPolicyData" -}}
{{- $authz := default dict .Values.authz -}}
{{- $policy := default dict $authz.policy -}}
{{- $claim := include "tesk.authzPolicyText" (dict "value" (default "eduperson_entitlement" $policy.entitlementClaim) "key" "authz.policy.entitlementClaim") -}}
{{- $entitlements := list -}}
{{- range $k, $value := default list $policy.createEntitlements -}}
{{- $entitlements = append $entitlements (include "tesk.authzPolicyText" (dict "value" $value "key" (printf "authz.policy.createEntitlements[%d]" $k))) -}}
{{- end -}}
{{- if $entitlements -}}
{{- $claims := list -}}
{{- range $c := default list (default dict $authz.decisionService).claims -}}
{{- $claims = append $claims (trim (toString $c)) -}}
{{- end -}}
{{- if not (has $claim $claims) -}}
{{- fail (printf "authz.policy.entitlementClaim %s must be one of authz.decisionService.claims (%s): tesk-api sends only those to the decision service, so no caller would have the entitlements of authz.policy.createEntitlements" $claim (join ", " $claims)) -}}
{{- end -}}
{{- end -}}
{{- $prefixes := list -}}
{{- range $k, $value := default list $policy.imagePrefixes -}}
{{- $prefixes = append $prefixes (include "tesk.authzPolicyText" (dict "value" $value "key" (printf "authz.policy.imagePrefixes[%d]" $k))) -}}
{{- end -}}
{{- $clients := list -}}
{{- range $i, $issuer := default list .Values.auth.issuers -}}
{{- range $j, $client := default list $issuer.serviceClients -}}
{{- $url := include "tesk.authzPolicyText" (dict "value" $issuer.url "key" (printf "auth.issuers[%d].url" $i)) -}}
{{- $id := include "tesk.authzPolicyText" (dict "value" (default dict $client).clientId "key" (printf "auth.issuers[%d].serviceClients[%d].clientId" $i $j)) -}}
{{- $clients = append $clients (dict "iss" $url "client_id" $id) -}}
{{- end -}}
{{- end -}}
{{- $serviceId := include "tesk.text" (dict "value" (default dict .Values.serviceInfo).id "key" "serviceInfo.id") -}}
{{- if ne $serviceId (trim $serviceId) -}}
{{- fail (printf "serviceInfo.id has spaces around it (%q), which the service info keeps and tesk-api sends as is, while the tes-authz sidecar's policy data would trim them: remove them" $serviceId) -}}
{{- end -}}
{{- $service := include "tesk.authzPolicyText" (dict "value" $serviceId "key" "serviceInfo.id") -}}
{{- toPrettyJson (dict
  "entitlement_claim" $claim
  "members" (dict "values" $entitlements "prefixes" list)
  "service_clients" $clients
  "image_prefixes" $prefixes
  "services" (list $service)) -}}
{{- end -}}

{{/*
The tes-authz sidecar's container, as YAML (an entry of `containers`), with
the sidecar only (`tesk.authzDeploy`); empty otherwise. It listens on the
pod's loopback only (`TES_AUTHZ_HOST`), where tesk-api reaches it and
nothing outside the pod does, so it needs no credential, Service or
NetworkPolicy. Kubelet's HTTP probes can't reach the loopback: the probes
run in the container and ask the front and OPA for their health with the
image's Python (as in tes-authz's docs, "As a sidecar"). An empty volume
hides the pod's service account token from the sidecar. It has no readiness probe, so that the
API's pod stays ready while the sidecar restarts (getting, listing and
cancelling tasks don't ask the decision service by default; creating tasks
gives 503 until it answers again). Its startup probe holds the pod's
readiness until it has started, so that `helm install --wait` waits for
it.
*/}}
{{- define "tesk.authzSidecar" -}}
{{- if include "tesk.authzDeploy" . -}}
{{- $deploy := default dict (default dict .Values.authz).deploy -}}
{{- $image := default dict $deploy.image -}}
{{- $tag := include "tesk.text" (dict "value" $image.tag "key" "authz.deploy.image.tag") | trim -}}
{{- if not $tag -}}
{{- fail "authz.deploy.image.tag must be set: a release of tes-authz" -}}
{{- end -}}
{{- $ports := include "tesk.authzPorts" . | fromJson -}}
{{- $port := int64 $ports.port -}}
{{- $opaPort := int64 $ports.opaPort -}}
{{- $health := printf "import urllib.request as u; [u.urlopen(f'http://127.0.0.1:{p}/health', timeout=2) for p in (%d, %d)]" $port $opaPort -}}
{{- $probe := dict "exec" (dict "command" (list "python" "-c" $health)) "timeoutSeconds" 5 -}}
- name: tes-authz
  image: {{ printf "%s:%s" (default "docker.io/elixircloud/tes-authz" $image.repository) $tag | quote }}
  {{- with $image.pullPolicy }}
  imagePullPolicy: {{ . }}
  {{- end }}
  env:
  - name: TES_AUTHZ_HOST
    value: 127.0.0.1
  - name: TES_AUTHZ_PORT
    value: {{ $port | quote }}
  - name: TES_AUTHZ_OPA_PORT
    value: {{ $opaPort | quote }}
  - name: SHIM_BASE_URL
    value: {{ printf "http://127.0.0.1:%d" $port | quote }}
  {{- with $deploy.resources }}
  resources:
    {{- toYaml . | nindent 4 }}
  {{- end }}
  {{- with $deploy.securityContext }}
  securityContext:
    {{- toYaml . | nindent 4 }}
  {{- end }}
  startupProbe:
    {{- toYaml (merge (dict "periodSeconds" 2 "failureThreshold" 30) $probe) | nindent 4 }}
  livenessProbe:
    {{- toYaml (merge (dict "periodSeconds" 20 "failureThreshold" 3) $probe) | nindent 4 }}
  volumeMounts:
  - name: authz-policy
    mountPath: /etc/tes-authz
    readOnly: true
  # Hides the pod's service account token (the taskmaster's, which may
  # create jobs): tes-authz doesn't use the Kubernetes API
  - name: authz-no-token
    mountPath: /var/run/secrets/kubernetes.io/serviceaccount
    readOnly: true
{{- end -}}
{{- end -}}

{{/*
A probe of the API's container, as YAML, or nothing if it is disabled
(`enabled: false`): the values of the probe (`tesk.startupProbe`,
`tesk.readinessProbe` or `tesk.livenessProbe`) on top of the defaults,
which are set here. The default action of the probe is
`GET <ingress.path><tesk.tesApiBasePath>/service-info`: the API answers it
from a local file, without a backend. It is a check of the port instead if
the endpoint needs a token (`auth.mode: auth` with
`auth.serviceInfoPublic: false`). A probe with an action of its own
(`httpGet`, `tcpSocket`, `exec` or `grpc`) keeps that one.

Takes the root context (`root`) and the key of the probe (`name`).
*/}}
{{- define "tesk.probe" -}}
{{- $root := .root -}}
{{- $defaults := dict
  "startupProbe" (dict "periodSeconds" 5 "timeoutSeconds" 5 "failureThreshold" 60)
  "readinessProbe" (dict "periodSeconds" 10 "timeoutSeconds" 5 "failureThreshold" 3)
  "livenessProbe" (dict "periodSeconds" 20 "timeoutSeconds" 5 "failureThreshold" 3)
-}}
{{- $user := deepCopy (dig .name dict $root.Values.tesk | default dict) -}}
{{- if ne (toString (dig "enabled" true $user)) "false" -}}
{{- $_ := unset $user "enabled" -}}
{{- $probe := mergeOverwrite (deepCopy (index $defaults .name)) $user -}}
{{- $port := $root.Values.tesk.port | int -}}
{{- $needsToken := and (eq (toString $root.Values.auth.mode) "auth") (eq (lower (toString $root.Values.auth.serviceInfoPublic)) "false") -}}
{{- $key := "httpGet" -}}
{{- $action := dict "path" (printf "%s%s/service-info" (trimSuffix "/" (toString $root.Values.ingress.path)) (trimSuffix "/" ($root.Values.tesk.tesApiBasePath | default "/ga4gh/tes/v1"))) "port" $port -}}
{{- if $needsToken -}}
{{- $key = "tcpSocket" -}}
{{- $action = dict "port" $port -}}
{{- end -}}
{{- $own := false -}}
{{- range $candidate := list "httpGet" "tcpSocket" "exec" "grpc" -}}
{{- if hasKey $user $candidate -}}
{{- $own = true -}}
{{- end -}}
{{- end -}}
{{- if not $own -}}
{{- $_ := set $probe $key $action -}}
{{- else if hasKey $user $key -}}
{{- $_ := set $probe $key (mergeOverwrite $action (index $user $key)) -}}
{{- end -}}
{{ .name }}:
  {{- toYaml $probe | nindent 2 }}
{{- end -}}
{{- end -}}
