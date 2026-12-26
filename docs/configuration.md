# Configuration

TESK is configured with the values of its Helm chart
([`charts/tesk/values.yaml`](https://github.com/elixir-cloud-aai/TESK/blob/dev/charts/tesk/values.yaml)
has the defaults) and with a few files in the chart directory. See
[Deployment](deployment.md) for the common setups.

!!! note "Names of values of earlier versions"
    The values follow Helm's conventions (camelCase, `enabled` switches,
    `image`, `resources` and security context blocks). The names of earlier
    versions of the chart (e.g., `host_name` or `ingress.rules`) fail the
    installation, with a list of those in use and their new names; see
    [Upgrading](upgrading.md#resource-names-from-the-release-name) for all
    of them.

The chart checks the values with a JSON schema
(`charts/tesk/values.schema.json`): maps where the chart expects maps,
scalars where it expects scalars (mostly of any type, as tools may set
strings; `true` or `false` for `ingress.enabled` and `transfer.enabled`),
the pull policy of the image, and the ranges of some values. Unknown keys
(e.g., typos) in the chart's own maps fail the installation; maps with
Kubernetes' fields (the security contexts of the API, the taskmasters,
the filers and the executors, the probes, the `limits` and `requests` of
the resources, `ingress.annotations`) take any keys.

## Values

### General

| Value | Default | Description |
| --- | --- | --- |
| `nameOverride` | `""` | Replaces the chart's name (`tesk`) in the names of the objects and in the label `app.kubernetes.io/name` (see [Names of the objects](#names-of-the-objects)). |
| `fullnameOverride` | `""` | Replaces the prefix of the names of the objects (see [Names of the objects](#names-of-the-objects)). |
| `hostName` | `""` | Host name (FQDN) of the API, for the Ingress or the OpenShift Route. Empty gives the Ingress a rule for every host name, and the Route a generated one: the notes warn. |
| `storageClass` | empty | Storage class of the tasks' PVCs; empty uses the cluster's default storage class. |
| `storage` | `none` | `s3` creates the secret `aws-secret` from `charts/tesk/s3-config/` and names it to the taskmasters, which mount it into the filer of every task (see [S3](deployment.md#s3)); `openstack` creates a default storage class `<prefix>-gold` for OpenStack Cinder (one release per cluster may do so). Anything else adds nothing, and names no S3 secret to the taskmasters (taskmasters up to 0.13.0 still mount a secret `aws-secret` that exists in the namespace, see [S3](deployment.md#s3)). |
| `s3.createSecret` | `true` | Whether the chart creates the secret `aws-secret` from `charts/tesk/s3-config/`; `false` mounts a secret `aws-secret` that you create in the release's namespace (keys `config` and `credentials`). Only with `storage: s3`. |

### API and tasks (`tesk`)

| Value | Default | Description |
| --- | --- | --- |
| `tesk.image.repository` | `docker.io/elixircloud/tesk-api` | Image of the API (tesk-api), without its tag. |
| `tesk.image.tag` | `2.1.1@sha256:b9a9c6868ec96408581fcffe8583a43995517827166500c24289a5957f236ae7` | Tag of the API's image, also with a digest (`<tag>@sha256:<digest>`): by default the chart's `appVersion` (`2.1.1`), pinned by digest; empty uses `appVersion` without a digest. |
| `tesk.image.pullPolicy` | `""` | Pull policy of the API's image: `Always`, `IfNotPresent` or `Never` (anything else fails the installation); empty leaves Kubernetes' default. |
| `tesk.port` | `8080` | Port of the API's container and Service. |
| `tesk.tesApiBasePath` | `/ga4gh/tes/v1` | Base path of the TES API; empty uses tesk-api's default. |
| `tesk.taskmaster.image.repository` | `docker.io/elixircloud/tesk-core-taskmaster` | Image of the taskmaster (tesk-core), without its tag. |
| `tesk.taskmaster.image.tag` | `0.13.0` | Tag of the taskmaster image (quote X.Y tags, e.g., `"0.12"`: a number fails the installation, as YAML reads 0.10 as 0.1). 0.12.0 and later need tesk-api 2.0.0 or later (`tesk.image.tag`): the installation fails with an older one (see [Upgrading](upgrading.md#tesk-api-200-taskmaster-and-filer-0120)). |
| `tesk.taskmaster.podSecurityContext` | `null` | Security context of the taskmasters' pods (fields of a Kubernetes `PodSecurityContext`), e.g., for namespaces that enforce the `restricted` Pod Security Standard (see [Restricted namespaces and quotas](deployment.md#restricted-namespaces-and-quotas)). Null or `{}` sets none, as before. tesk-api checks it at startup and doesn't start with an invalid one. Needs tesk-api 2.1.0 or later; older ones ignore it, and the notes warn. |
| `tesk.taskmaster.securityContext` | `null` | Security context of the taskmasters' container (fields of a Kubernetes `SecurityContext`), like `tesk.taskmaster.podSecurityContext`. |
| `tesk.taskmaster.resources` | `null` | Resources of the taskmasters' container (`requests` and `limits`, as in Kubernetes). Null keeps tesk-api's default (from 2.1.0 on: requests of 100m CPU and 128Mi memory, limits of 500m CPU and 256Mi memory); `{}` sets none. The chart passes the quantities on as strings (whole numbers as written, up to 2^53; quote larger ones). Needs tesk-api 2.1.0 or later; older ones ignore it, and the notes warn. |
| `tesk.filer.image.repository` | `docker.io/elixircloud/tesk-core-filer` | Image of the filer (tesk-core), without its tag. |
| `tesk.filer.image.tag` | `0.13.0` | Tag of the filer image (quoted, as the taskmaster's); the same release as the taskmaster's (with or without `v`). Different releases fail the installation if one of them is 0.11.0 or later; tags that aren't release versions (e.g., `dev`) aren't checked. |
| `tesk.filer.podSecurityContext` | `null` | Security context of the filer's pods (fields of a Kubernetes `PodSecurityContext`), which replaces the taskmaster's default (from 0.12.0 on: `runAsNonRoot: true` and the `RuntimeDefault` seccomp profile); `{}` leaves it out, null keeps the default. E.g., `runAsNonRoot: true` alone on clusters that refuse pods asking for `RuntimeDefault` (see [Deployment](deployment.md#openshift-and-other-restricted-clusters)). Needs taskmaster 0.12.0 or later; older ones ignore it, and the notes warn. Merged with the same map of earlier values files or of `--reuse-values`, as all maps are: set the whole context in one place. |
| `tesk.filer.securityContext` | `null` | Security context of the filer's container (fields of a Kubernetes `SecurityContext`), which replaces the taskmaster's default (from 0.12.0 on: no privilege escalation and capabilities, a read-only root filesystem); `{}` leaves it out, null keeps the default. Needs taskmaster 0.12.0 or later; older ones ignore it, and the notes warn. Merged with the same map of earlier values files or of `--reuse-values`, as all maps are: set the whole context in one place. |
| `tesk.executor.podSecurityContext` | `{}` | Security context of the executors' pods (fields of a Kubernetes `PodSecurityContext`). `runAsUser`, `runAsGroup`, `fsGroup` (integers from 0 to 2147483647) and `runAsNonRoot` (`true` or `false`) work with all versions of tesk-api (through the ConfigMap `<prefix>-executor`); the other fields (e.g., `seccompProfile`) need tesk-api 2.1.0 or later: older ones ignore them, and the notes warn. Empty leaves the executors as their images say. Applies only to the executors, not to the API (`tesk.podSecurityContext`, `tesk.securityContext`), the taskmasters or the filers. See [Executors as non-root users](deployment.md#executors-as-non-root-users) and [Restricted namespaces and quotas](deployment.md#restricted-namespaces-and-quotas). |
| `tesk.executor.securityContext` | `{}` | Security context of the executors' container (fields of a Kubernetes `SecurityContext`), e.g., `allowPrivilegeEscalation: false` and `capabilities.drop: [ALL]`. Needs tesk-api 2.1.0 or later, apart from `runAsUser`, `runAsGroup` and `runAsNonRoot`, which the chart also puts into the ConfigMap of the pod's context for older ones (the container's fields win, as in Kubernetes). Up to chart 0.4.0, this was the pod's context: `fsGroup` here fails the installation (move it to `tesk.executor.podSecurityContext`, see [Upgrading](upgrading.md#security-contexts-and-resources-of-task-pods)). |
| `tesk.executor.defaultCpu` | `null` | CPU of the executors of tasks that set no `resources.cpu_cores`, as both request and limit (a Kubernetes quantity, e.g., `1`, `0.5` or `"500m"`), e.g., for namespaces with a quota on `limits.cpu`. Null keeps tesk-api's default (1 CPU); empty (`""`) sets none. Zero fails the installation, as tesk-api wouldn't start with it. Needs tesk-api 2.1.0 or later; older ones ignore it, and the notes warn. |
| `tesk.filer.resources` | `null` | Resources of the filer's container (`requests` and `limits`, as in Kubernetes), which replace the taskmaster's default (from 0.13.0 on: requests of 100m CPU and 128Mi memory, limits of 1 CPU and 512Mi memory; 0.12.0 has none); `{}` sets none, null keeps the default. Quantities as for `tesk.taskmaster.resources`. Needs taskmaster 0.12.0 or later; older ones ignore it, and the notes warn. |
| `tesk.debug` | `false` | Debug logging in the taskmasters. |
| `tesk.executorRetries` | `2` | Retries of an executor's job on errors (its `backoffLimit`). |
| `tesk.filerRetries` | `2` | Retries of a filer's job on errors, while staging inputs or outputs. |
| `tesk.filerHttpTimeout` | empty | Timeout of the filer's HTTP(S) requests, in seconds, a positive number up to 1000000 (strings as plain decimals, e.g. `"600"`): for connecting and for each read, not for the whole transfer. Empty uses the filer's default, 300 seconds. Takes effect with taskmaster and filer images newer than v0.10.6 (see [Filer](tesk-core/filer.md#https)). |
| `tesk.keepFailedPvcs` | `false` (the taskmaster's default) | `true` keeps the PVCs of tasks that fail or are cancelled, e.g. to inspect their files; delete them by hand then. `false` lets the taskmaster delete them. Applies to tasks created after the API pod restarted with it (tasks keep the settings of the pod that created them). Takes effect with taskmaster images newer than v0.10.6; older ones always keep them (see [Upgrading](upgrading.md#newer-taskmaster-images-delete-the-pvcs-of-failed-tasks)). Also as the strings `"true"` and `"false"`, or empty (false); other values fail the schema check. |
| `tesk.taskTtlSeconds` | `604800` (7 days) | Seconds (0 to 2147483647) after which Kubernetes deletes a finished task's jobs and pods, which frees the storage of its PVC; the task is then gone from the API, with its state and logs. Empty (`""`) or null keeps finished tasks, and their storage, until you delete them. Applies to tasks created after the API's pod restarted with it. Use hours or days, e.g., `86400` (a day). Needs taskmaster images newer than v0.10.6. See [Deleting finished tasks](deployment.md#deleting-finished-tasks). |
| `tesk.maxQueueSeconds` | empty | Seconds (1 to 2147483647) that a pod of a task may wait for a node (or, from taskmaster 0.13.0 on, a job of a task may go without a pod that Kubernetes creates, e.g., while a quota is used up) before the task fails with `SYSTEM_ERROR`. Empty waits forever. Pods that Kubernetes refuses for good end the task at once (see [Pods that Kubernetes refuses](deployment.md#pods-that-kubernetes-refuses)). Applies to tasks created after the API's pod restarted with it. Needs taskmaster images newer than v0.10.6 and tesk-api newer than 1.1. See [Tasks that can't be scheduled](deployment.md#tasks-that-cant-be-scheduled). |
| `tesk.strategy` | `type: Recreate` | Update strategy of the API's Deployment (`type` and `rollingUpdate` of a Kubernetes `DeploymentStrategy`; other keys fail the schema check). `Recreate` stops the old API pod before the new one starts, a short downtime of the API on every rollout, so that no older API serves tasks of a newer taskmaster; one upgrade to tesk-api 2.0.0 and taskmaster 0.12.0 needs it (see [Upgrading](upgrading.md#api-update-strategy-recreate)). `type: RollingUpdate` (optionally with `rollingUpdate.maxSurge` and `maxUnavailable`) keeps the API available, e.g. once the API and the taskmaster are upgraded; `rollingUpdate` with `Recreate` fails the installation. Null leaves Kubernetes' default (`RollingUpdate`), as charts up to 0.3.0 did. |
| `tesk.resources` | 1 CPU and `2048Mi` memory, as requests and limits | Resources of the API's container (`requests` and `limits`, as in Kubernetes; further resources, e.g., `ephemeral-storage`, are passed on too). |
| `tesk.startupProbe` | every 5 s, 5 s timeout, up to 60 failures (5 minutes) | Startup probe of the API's container: it holds off the other probes while the API starts, which takes about a minute (see [Probes](#probes)). |
| `tesk.readinessProbe` | every 10 s, 5 s timeout, 3 failures | Readiness probe: the Service and Ingress send requests to the pod, and `helm install --wait` returns, once it succeeds (see [Probes](#probes)). |
| `tesk.livenessProbe` | every 20 s, 5 s timeout, 3 failures | Liveness probe: Kubernetes restarts the container if it fails (see [Probes](#probes)). |
| `tesk.podSecurityContext` | `runAsUser: 1000`, `runAsNonRoot: true`, `seccompProfile` `RuntimeDefault` | Security context of the API's pod (fields of a Kubernetes `PodSecurityContext`). Your values are merged with the defaults; null removes a field (e.g., `runAsUser: null` on OpenShift, which assigns the user, and `seccompProfile: null` on clusters that set their own seccomp profile, see [OpenShift and other restricted clusters](deployment.md#openshift-and-other-restricted-clusters)) or, for `tesk.podSecurityContext: null`, the whole context. Applies only to the API's pod; for the task pods, see `tesk.taskmaster.*`, `tesk.filer.*` and `tesk.executor.*`. |
| `tesk.securityContext` | `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]` | Security context of the API's container (fields of a Kubernetes `SecurityContext`), merged with the defaults like `tesk.podSecurityContext`. |
| `tesk.swaggerUi.enabled` | `false` | `true` serves the Swagger UI (at the root path of the deployment, `ingress.path`, see [Swagger UI](deployment.md#swagger-ui)). Turning it on serves the Swagger UI publicly; enable it only where needed. `true` or `false` only (also as strings, in any case; anything else fails the installation); null leaves tesk-api's default (off). Needs tesk-api 1.2.0 or later; earlier versions ignore it and always serve the Swagger UI. |
| `tesk.cors.allowedOrigins` | `[]` | Origins of browser clients that may call the API directly (CORS), each exactly as the browser sends it: scheme, host, and port unless the default, e.g., `https://client.example.org`; wildcards, paths, user info, default ports, other schemes than `http` and `https`, and commas fail the installation (see the link for the rules). Empty: tesk-api sends no CORS headers. Needs tesk-api 2.0.0 or later. See [Browser clients (CORS)](deployment.md#browser-clients-cors). |

#### Probes

`tesk.startupProbe`, `tesk.readinessProbe` and `tesk.livenessProbe` take the
fields of a [Kubernetes
probe](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)
(e.g., `periodSeconds`, `timeoutSeconds`, `failureThreshold`,
`initialDelaySeconds`), which are merged with the defaults listed above.
`enabled: false` leaves a probe out:

```yaml
tesk:
  readinessProbe:
    periodSeconds: 5
  livenessProbe:
    enabled: false
```

By default, the probes request `GET <ingress.path><tesk.tesApiBasePath>/service-info`
on the API's port (`/ga4gh/tes/v1/service-info` with the default values). The
API answers it from a local file, so it doesn't need the Kubernetes API or a
token. If you set `auth.mode: auth` and `auth.serviceInfoPublic: false`, the
endpoint needs a token, so the probes check that the port accepts connections
instead. An `exec` or `grpc` field (or a `tcpSocket` where the default is
`httpGet`, and the reverse) of your own replaces the default request; `httpGet`
fields (or `tcpSocket` fields, where that is the default) are merged with it,
e.g., `httpGet.httpHeaders` keeps the default path and port.

The startup probe gives the API 5 minutes to start (5 s times 60 failures);
the container is restarted after that. Raise `tesk.startupProbe.failureThreshold`
on slow nodes.

As the readiness probe fails until the API answers, `helm install --wait`
(and `helm upgrade --wait`) returns only then, and the Ingress doesn't send
requests to a pod that isn't ready.

### Shared file system (`transfer`)

| Value | Default | Description |
| --- | --- | --- |
| `transfer.enabled` | `false` | Enables `file://` inputs and outputs on a shared PVC (see [Shared file system](deployment.md#shared-file-system)). |
| `transfer.wesBasePath` | `/tmp` | Path where the workflow engine sees the shared volume; `file://` URLs must be below it. |
| `transfer.tesBasePath` | `/transfer` | Path where the filer mounts the shared PVC. |
| `transfer.pvcName` | `transfer-pvc` | Name of the shared PVC (not created by the chart). |

### Authentication (`auth`)

| Value | Default | Description |
| --- | --- | --- |
| `auth.mode` | `noauth` | `auth` requires OIDC access tokens (see [Authentication and authorisation](deployment.md#authentication-and-authorisation)); `noauth` leaves all endpoints open: use it only on local or trusted networks, as anyone who reaches the API can run tasks in the cluster (the notes warn if the API is exposed outside the cluster with it). `auth` needs tesk-api 2.1.0 or later (`tesk.image.tag`), at least one issuer and a decision service (the tes-authz sidecar by default, `authz.deploy`, else `authz.decisionService.url`); the chart fails without them. |
| `auth.issuers` | `[]` | The issuers (OIDC providers) whose JWT access tokens tesk-api accepts, each with the fields below; at least one with `auth.mode: auth`, none with `noauth` (the chart fails otherwise). See [LS Login and other providers](deployment.md#ls-login-and-other-providers). |
| `auth.issuers[].url` | none | The issuer, exactly as in the tokens' `iss` (also a trailing `/`), e.g., `https://login.aai.lifescience-ri.eu/oidc/`; `https://` (plain `http://` only to `localhost`, `127.0.0.1` or `[::1]`), without query or fragment. Required; each issuer once. |
| `auth.issuers[].audiences` | none | Audiences of users' tokens: the client IDs of the front ends through which users get tokens for TESK (e.g., a portal, the Swagger UI). A user's token needs one of them in its `aud`. Required unless the issuer has `serviceClients` (then its users' tokens are all refused); non-blank. |
| `auth.issuers[].serviceClients` | none | Clients of the issuer whose own tokens (client credentials grant) are accepted, each with `clientId` (non-blank, each once after trimming) and `allowAnyAudience` (see [Tokens of services](deployment.md#tokens-of-services)). |
| `auth.issuers[].serviceClients[].allowAnyAudience` | `false` | `true` accepts the client's own tokens whatever their `aud`, also tokens meant for other services, so a token leaked from or replayed by another service works here too. Meant for testing and for setting up a federation; otherwise its tokens need its own client ID in `aud`. tesk-api logs a warning at startup, and the notes name such clients. |
| `auth.issuers[].jwksUri` | none | JWKS URI of the issuer, with the keys that sign its tokens; unset uses the one of the issuer's discovery document. |
| `auth.issuers[].userinfoUri` | none | User info endpoint of the issuer, which tesk-api asks only for claims of `authz.decisionService.claims` that a user's token lacks, on create; unset uses the one of the discovery document. |
| `auth.issuers[].clientClaim` | none | Claim of the tokens with the client ID; unset uses tesk-api's default, `client_id` (some providers use `azp`). |
| `auth.algorithms` | `[]` | Accepted signature algorithms (`RS256`, `RS384`, `RS512`, `PS256`, `PS384`, `PS512`, `ES256`, `ES384`, `ES512`); empty uses tesk-api's default, `RS256` and `ES256`. |
| `auth.requireAccessTokenType` | `null` | Whether a token's header must have the type `at+jwt` (RFC 9068), so that ID tokens aren't accepted as access tokens; `false` only for providers that don't set it. Null uses tesk-api's default, `true`. |
| `auth.clockSkewSeconds` | `null` | Leeway for the times of the tokens (`exp`, `nbf`, `iat`), in seconds (0 or more); null uses tesk-api's default, 60. |
| `auth.maxTokenAgeSeconds` | `null` | Maximum age of a token since its `iat`, in seconds (1 or more); null uses tesk-api's default, 86400 (a day). |
| `auth.timeoutSeconds` | `null` | Timeouts of the requests to the issuers (discovery, keys, user info), 1 to 60 seconds; null uses tesk-api's default, 10. |
| `auth.tokenValidator` | `""` | How tesk-api checks tokens: `jwt`, the only one; empty uses tesk-api's default, `jwt`. |
| `auth.serviceInfoPublic` | `true` | With `auth.mode: auth`: `true` lets `GET /service-info` answer without a token, `false` requires a valid token for it. No effect with `noauth`. |
| `auth.clientId` | none | ID of the OIDC client of the Swagger UI (with `auth.mode: auth`; put it into `secrets.yaml`, and list it in the `audiences` of its issuer). A change restarts the API's pod. |
| `auth.clientSecret` | none | Deprecated: the Swagger UI is a public client, which needs no secret, and tesk-api 1.2.0 and later ignore it; register its client as a public client and leave this unset (see [Upgrading](upgrading.md#swagger-ui-client-secret-deprecated)). |
| `auth.swaggerOauth.authorizationEndpoint` | `""` | Authorisation endpoint of the OIDC provider for the Swagger UI's login (an HTTP(S) URL); empty uses tesk-api's default, ELIXIR AAI's. |
| `auth.swaggerOauth.tokenEndpoint` | `""` | Token endpoint of the provider for the Swagger UI (an HTTP(S) URL), used only with the authorisation code grant; empty uses tesk-api's default, ELIXIR AAI's. |
| `auth.swaggerOauth.scopes` | `""` | Scopes that the Swagger UI offers, comma-separated, each as `<scope>:<description>`; empty uses tesk-api's default: `openid`, `profile` and `email`. |

The values of `auth.swaggerOauth` are passed on to tesk-api as they are,
also with `auth.mode: noauth` (where tesk-api doesn't use them), and only
if they are set. The other values of `auth` and `authz` are passed on only
with `auth.mode: auth`, and only if they are set: empty or null values
leave tesk-api's defaults (see [Access control](tesk-api/access-control.md)
of tesk-api). Whole numbers may be given as strings (e.g., `"60"`), for
tools that set values only as strings. The values of the group model of
earlier charts (`auth.userInfoUri`, `auth.groups`, `auth.envBaseGroup`,
`auth.envSubgroup`, `auth.legacyUserLabels`, `auth.claim`,
`auth.tokenClients`) fail the installation, naming what replaces them (see
[Upgrading](upgrading.md#access-control-of-tesk-api-210)).

### Authorisation (`authz`)

Only with `auth.mode: auth` (see [Decision
service](deployment.md#decision-service)). With `noauth`, the chart fails
if `authz.decisionService.url` is set and ignores the other values (it
runs no sidecar).

| Value | Default | Description |
| --- | --- | --- |
| `authz.deploy.enabled` | `true` | Runs [tes-authz](https://github.com/elixir-cloud-aai/tes-authz) as a sidecar of the API, on the pod's loopback, with the policy data of `authz.policy` (see [The tes-authz sidecar](deployment.md#the-tes-authz-sidecar)); `false` for an external decision service (`authz.decisionService.url`). |
| `authz.deploy.image.repository` | `docker.io/elixircloud/tes-authz` | Image repository of tes-authz. |
| `authz.deploy.image.tag` | `0.1.0@sha256:ca01827d9861c9025d381cebc71fdcb105ee876502b1e1a4aaceb365e148fef0` | Release of tes-authz, also with a digest (e.g., `0.1.0@sha256:<digest>`); its policy is that of the release. The default is 0.1.0, pinned by its digest. |
| `authz.deploy.image.pullPolicy` | `""` | `Always`, `IfNotPresent` or `Never`; empty leaves Kubernetes' default. |
| `authz.deploy.port` | `8090` | Port of the sidecar's AuthZEN front on the pod's loopback, which tesk-api calls; not `tesk.port` or `authz.deploy.opaPort`. |
| `authz.deploy.opaPort` | `8181` | Port of the sidecar's OPA on the pod's loopback; not `tesk.port` or `authz.deploy.port`. |
| `authz.deploy.resources` | requests 100m CPU, 128Mi memory; limits 500m CPU, 384Mi memory | Resources of the sidecar's container; the limits stay within a limit-to-request ratio of 5, which LimitRanges of OpenShift clusters often enforce. |
| `authz.deploy.securityContext` | no privilege escalation, no capabilities, read-only root file system | Security context of the sidecar's container, merged with the defaults (null removes a field or the whole context); the pod's context (`tesk.podSecurityContext`) applies too. |
| `authz.policy.entitlementClaim` | `eduperson_entitlement` | The claim with the caller's entitlements; with `createEntitlements`, one of `authz.decisionService.claims`. |
| `authz.policy.createEntitlements` | `[]` | Entitlements that let a caller create tasks with the sidecar, compared exactly; empty: no user may (only the service clients of `auth.issuers`). Not allowed with `authz.deploy.enabled: false`. |
| `authz.policy.imagePrefixes` | `[]` | Prefixes of the executor images that tasks may use with the sidecar; empty allows any image. Not allowed with `authz.deploy.enabled: false`. |
| `authz.decisionService.url` | `""` | The OpenID AuthZEN Access Evaluation endpoint of an external decision service, e.g., `https://tes-authz.example.org/access/v1/evaluation`; `https://` (plain `http://` only to `localhost`, `127.0.0.1` or `[::1]`). Required with `authz.deploy.enabled: false`; empty with the sidecar, whose URL the chart sets. |
| `authz.decisionService.timeoutSeconds` | `null` | Time that a decision may take, 1 to 60 seconds; without one in time, creating a task gives `503`. Null uses tesk-api's default, 2. |
| `authz.decisionService.claims` | `[eduperson_entitlement]` | Claims of the caller that the decision service gets, from the token or else from the issuer's user info endpoint (on create only); non-blank. Empty sends none. |
| `authz.decisionService.credentialSecret.name` | `""` | Secret in the release's namespace (not created by the chart) with a bearer credential for an external decision service, mounted into the API's container; empty: no credential. Not allowed with the sidecar, which takes none. |
| `authz.decisionService.credentialSecret.key` | `credential` | Key of the credential in that Secret: one line of printable ASCII without spaces. |
| `authz.operations` | `[]` | Operations that the decision service decides: `create` and any of `get`, `list`, `cancel` (see [Further operations](deployment.md#further-operations)); must include `create`. Empty uses tesk-api's default, `create` only. |
| `authz.failure` | `{}` | What a failed decision does, per operation (`create`, `get`, `list`, `cancel`): `closed` (`503`, the default) or `open` (the owner rule; not for `create`). |

### Service info (`serviceInfo`)

`GET /service-info` answers with the service info of the deployment, in
the format of the [GA4GH service-info
specification](https://github.com/ga4gh-discovery/ga4gh-service-info),
which registries and clients read to find out what the service is and who
runs it. The chart renders it from these values into a ConfigMap (see
[Names of the objects](#names-of-the-objects)), which it mounts into the
API. The defaults describe no particular deployment, so set at least `id`,
`organization`, `contactUrl` and `environment` for yours; the notes of
`helm install` remind you while `id` is the default.

| Value | Default | Description |
| --- | --- | --- |
| `serviceInfo.id` | `uk.ac.ebi.tsc.tesk` | Unique ID of the deployment, in reverse domain notation, e.g., `org.example.tes`. Required. |
| `serviceInfo.name` | `TESK` | Name of the service. Required. |
| `serviceInfo.description` | `GA4GH TES Server implementation for Kubernetes` | Description of the service. |
| `serviceInfo.organization.name` | `EMBL-EBI` | Name of the organisation that runs the service. Required. |
| `serviceInfo.organization.url` | `https://www.ebi.ac.uk/` | URL of the organisation. Required. |
| `serviceInfo.contactUrl` | `https://github.com/elixir-cloud-aai/TESK/issues` | Where users get support, e.g., `mailto:tes@example.org`. |
| `serviceInfo.documentationUrl` | `https://tesk.readthedocs.io/` | Documentation for users of the service. |
| `serviceInfo.createdAt` | `"2021-04-06"` | When the service was created: a date (`2026-11-10`, with two-digit month and day) or a date and time (`2026-11-10T12:00:00Z`), as YAML timestamps; other text fails the installation, as tesk-api couldn't read it. |
| `serviceInfo.updatedAt` | `""` | When the service was last updated, in the same form. |
| `serviceInfo.environment` | `dev` | Environment of the service, e.g., `test`, `staging` or `prod`. |
| `serviceInfo.version` | `""` | Version of the service. Leave it empty: tesk-api 2.1.2 and later report the version of the running image themselves, and the chart sets the tag of tesk-api's image for earlier releases and tags that aren't versions (see below). Set it only to override both. |
| `serviceInfo.storage` | `[ftp://ftp-private.ebi.ac.uk]` | Storage locations that tasks can use, e.g., `[s3://bucket]`. |
| `serviceInfo.existingConfigMap` | `""` | Name of a ConfigMap of your own, in the release's namespace, with the key `service-info.yaml`, instead of the chart's; the fields above are then not used, but still checked against the schema, except `serviceInfo.id` with the [tes-authz sidecar](deployment.md#the-tes-authz-sidecar), whose policy data take it: set it to the ID in your ConfigMap (the notes warn while it is the chart's default). |

Empty optional fields are left out of the service info; the required ones
fail the installation if they are empty. The chart passes text on as text,
but YAML reads unquoted numbers in values files as numbers first: quote
text that looks like a number (e.g., `id: "1.10"`, which would otherwise
become `1.1`). The chart sets two fields itself, the second unless you set it:
`type` (group `org.ga4gh`, artifact `tes`, and the TES version that
TESK runs: `1.1.0` from tesk-api 2.0.0 and taskmaster 0.12.0 on, also for
tags that aren't versions, e.g., `dev`, and `1.0.0` before, also for
tesk-api 2.0.0 with an older taskmaster, which can't run TES 1.1 tasks as
asked; tags pinned by digest, e.g., `2.0.0@sha256:…`, count by their
version; the ConfigMap holds the
artifact as `TES`, the form that tesk-api reads, and tesk-api serves it as
`tes`) and
`version`, unless `serviceInfo.version` is set: from tesk-api 2.1.2 on
(also pre-releases of it and tags pinned by digest), the chart leaves it
out, and tesk-api reports the version of its running image, which stays
right when only the image changes (e.g., after an automatic patch upgrade
by a [Pubgrade](https://github.com/elixir-cloud-aai/Pubgrade) sidecar, or
`kubectl set image`); for earlier releases and tags that aren't SemVer
versions (e.g., `dev`, `sha-156724f`, or tesk-api's pre-releases such as
`2.1.2rc1`), it sets the tag of tesk-api's image, `tesk.image.tag`,
without a digest (`<tag>@sha256:…`), by default the chart's `appVersion`,
which stays at that tag until the next `helm upgrade`. From tesk-api 2.0.0 on, it also sets
`tesResources_backend_parameters: []` (TES 1.1): TESK supports no backend
parameters, and tesk-api serves `[]` whatever the file lists; earlier
tesk-api releases can't read the service info with this field, so it is
left out for them. Tags that aren't versions (e.g., `dev`) count as tesk-api
2.0.0 or later: use them only with tesk-api images built after
[tesk-api#147](https://github.com/elixir-cloud-aai/tesk-api/pull/147)
(2026-11-12), or set `serviceInfo.existingConfigMap` without the field, as
older images serve an empty service info otherwise. A change of the service info restarts the API's pod
(tesk-api reads the file at startup, and then only every hour); with
`serviceInfo.existingConfigMap`, changes of your ConfigMap take effect within
an hour, or when you restart the pod. Service info is public by default,
also with `auth.mode: auth` (see `auth.serviceInfoPublic`).

```yaml
serviceInfo:
  id: org.example.tes
  name: Example TES
  description: TES of Example for the members of its research groups
  organization:
    name: Example
    url: https://example.org/
  contactUrl: mailto:tes@example.org
  documentationUrl: https://example.org/tes/
  createdAt: "2026-11-10"
  environment: prod
  storage:
    - s3://example-tes
```

### Service (`service`)

| Value | Default | Description |
| --- | --- | --- |
| `service.type` | `""` | Type of the API's Service: `NodePort`, `LoadBalancer`, or empty for `ClusterIP`. |
| `service.nodePort` | `""` | Node port with `service.type: NodePort` (30000-32767). |

### FTP (`ftp`)

| Value | Default | Description |
| --- | --- | --- |
| `ftp.classicFtpSecret` | null | Name of the secret with the FTP username and password, created from `ftp.username` and `ftp.password` if one of them is set (none without credentials); null uses `<prefix>-ftp`, empty or `false` creates none. Taskmasters before 0.12.0 give the filer jobs the credentials as values instead of referencing the secret: the notes warn. |
| `ftp.netrcSecret` | empty | Name of the secret with a `.netrc` file, created from `charts/tesk/ftp/.netrc`; empty creates none. |
| `ftp.hosts` | `[]` | Hosts that the filer sends the credentials of `ftp.classicFtpSecret` to, e.g. `[ftp.example.org]` (see below); empty sends them to no host. Not needed for `.netrc`, except for hosts in `ftp.httpHosts` that tasks also use over FTP (see below). |
| `ftp.httpHosts` | `[]` | Hosts that the filer sends their credentials from the `.netrc` file to over HTTP(S), for example `[data.example.org]` (see below); empty sends them to no host. Ignored by taskmaster and filer images up to 0.13.0, also the default ones. |
| `ftp.username` | none | FTP username (put it into `secrets.yaml`). If neither a username nor a password is set, the chart creates no FTP secret, and tesk-api gets none; either one creates it. |
| `ftp.password` | none | FTP password (put it into `secrets.yaml`). |
| `ftp.hostIp` | empty | IP of an FTP server outside the cluster, as pods see the host; creates a Service `ftp` for it, so that tasks can use `ftp://ftp/...` (see [Local FTP server](local_ftp.md)). |

Each entry of `ftp.hosts` is `host` or `host:port`, with IPv6 addresses in
brackets. Hosts match exactly, ignoring case, without wildcards; an entry
without a port matches port 21 only (and URLs without a port), so list other
ports explicitly, e.g. `data.example.org:2121`. With `ftp.hosts` empty, the
filer sends the credentials of `ftp.classicFtpSecret` to no host, and logs
in anonymously unless a `.netrc` file has credentials for the host (see
[Filer](tesk-core/filer.md#ftp)). `ftp.hosts` takes effect with taskmaster
and filer images newer than v0.10.6 (`tesk.taskmaster.image.tag`,
`tesk.filer.image.tag`); earlier ones ignore it and send the credentials to
every FTP host.

Each entry of `ftp.httpHosts` is `host` or `host:port` and stands for HTTPS,
without a port for port 443. For plain HTTP, put `http://` before it (port
80 without one), for example `http://files.internal:8080`: the credentials
then cross the network unencrypted. Hosts match as in `ftp.hosts`, but the
`.netrc` file must have them in lower case; write internationalized names in
their ASCII form (`xn--...`). Every user who may create tasks can use the
credentials on these hosts.

`ftp.httpHosts` takes effect with taskmaster and filer images newer than
0.13.0. With these, the filer

- sends credentials over HTTP(S) only to hosts in `ftp.httpHosts` that have
  an entry of their own in the `.netrc` file (see
  [Credentials](https://github.com/elixir-cloud-aai/tesk-core/blob/a92d1aba131810b25b8caaed8b57cf47c89e84f4/docs/filer.md#credentials)
  in the filer's docs);
- uses the entry of a host in `ftp.httpHosts` for FTP only if `ftp.hosts`
  lists the host, too (with the port if it isn't 21), because FTP is
  unencrypted;
- never uses the file's `default` entry.

With these images, an entry for a host that isn't in `ftp.httpHosts` can
still be sent over FTP, to a task's `ftp://` URL for that host. Remove
entries that you don't need, and give an entry that is only for HTTPS its
port (`machine data.example.org:443`). An invalid entry in `ftp.httpHosts`
that the chart doesn't refuse, such as a mistyped IPv6 address, makes FTP
logins with the file anonymous for all servers that aren't in `ftp.hosts`.

Earlier images, also the chart's default ones, ignore `ftp.httpHosts`. Over
HTTP(S), they use only entries without a port, for every port of the host,
so don't add ports to entries for HTTPS yet, and send the credentials of a
`default` entry to every other host that a task names. Over FTP, they send
an entry without a port also if it is meant for HTTPS.

### Ingress (`ingress`)

| Value | Default | Description |
| --- | --- | --- |
| `ingress.enabled` | `true` | Creates an Ingress for `hostName`; `false` creates an OpenShift Route instead, on OpenShift. |
| `ingress.className` | `""` | Ingress class (`ingressClassName` of the Ingress); empty uses the cluster's default class. |
| `ingress.path` | `/` | Path of the Ingress, and the context path of the API: the TES API is served at `<path>` + `tesk.tesApiBasePath`. |
| `ingress.tlsSecretName` | empty | Secret with the TLS certificate of `hostName`; empty switches TLS off. With cert-manager, the secret is created automatically. |
| `ingress.annotations` | cert-manager annotations | Annotations of the Ingress, e.g., for cert-manager. |

## Names of the objects

The names of the chart's objects start with a prefix derived from the
release name, as in charts made with `helm create`: the release name, if it
contains the chart's name (`tesk`), else `<release>-tesk`.
`fullnameOverride` replaces the whole prefix, `nameOverride` the chart's
name in it. The prefix is cut to 50 characters, so that all names fit the
63 characters that Kubernetes allows. It must be a valid start of a Service
name (a lowercase letter first, then lowercase letters, digits and dashes):
release names that start with a digit or contain dots, which Helm accepts,
and a `nameOverride` with capital letters, fail the installation unless
`fullnameOverride` is set.

| Object | Name | Release `tesk` | Release `prod` |
| --- | --- | --- | --- |
| Deployment and Service of the API | `<prefix>-api` | `tesk-api` | `prod-tesk-api` |
| ServiceAccount, Role and RoleBinding of the API and the taskmasters | `<prefix>-taskmaster` | `tesk-taskmaster` | `prod-tesk-taskmaster` |
| ConfigMap with the service info (none with `serviceInfo.existingConfigMap`) | `<prefix>-service-info` | `tesk-service-info` | `prod-tesk-service-info` |
| ConfigMap with the executors' pod security context (`runAsUser`, `runAsGroup`, `fsGroup` and `runAsNonRoot` of `tesk.executor.podSecurityContext` and `tesk.executor.securityContext`) | `<prefix>-executor` | `tesk-executor` | `prod-tesk-executor` |
| ConfigMap with the policy data of the tes-authz sidecar (`auth.mode: auth` with `authz.deploy.enabled`) | `<prefix>-authz-policy` | `tesk-authz-policy` | `prod-tesk-authz-policy` |
| Secret with the OIDC client (`auth.mode: auth`) | `<prefix>-oauth-client` | `tesk-oauth-client` | `prod-tesk-oauth-client` |
| Secret with the FTP credentials (`ftp.username`, `ftp.password`) | `ftp.classicFtpSecret`, or `<prefix>-ftp` if it is null (none if it is empty or `false`) | `tesk-ftp` | `prod-tesk-ftp` |
| Ingress, or OpenShift Route | `<prefix>` | `tesk` | `prod-tesk` |
| StorageClass (`storage: openstack`) | `<prefix>-gold` | `tesk-gold` | `prod-tesk-gold` |
| Secret with the `.netrc` file | `ftp.netrcSecret` | | |
| Secret with the S3 configuration (`storage: s3`; none with `s3.createSecret: false`) | `aws-secret` (fixed) | | |
| Service and Endpoints of a local FTP server (`ftp.hostIp`) | `ftp` (fixed) | | |

The chart passes the names that the taskmasters need (service account, FTP
secret, `.netrc` secret, S3 secret) on to tesk-api. Two names are fixed,
because others read them by name: the taskmasters mount the secret
`aws-secret` into the filers, and tasks reach a local FTP server as
`ftp://ftp/`. So several releases can share a namespace, but only one of
them can use `storage: s3` or `ftp.hostIp`, and the secrets named in the
values (`ftp.classicFtpSecret`, `ftp.netrcSecret`) need names of their own
in each release. `storage: openstack` creates a
default storage class for the whole cluster: use it in one release only.
Each release also needs a `hostName` (or `ingress.path`) of its own, as
Ingresses with the same host and path clash, and a release name that gives
a prefix of its own: e.g., the releases `prod` and `prod-tesk` both get the
prefix `prod-tesk`, so Helm refuses to install the second one.

The API's pods have the labels `app.kubernetes.io/name` and
`app.kubernetes.io/instance` (the release name), which the Deployment and
the Service select them by; all objects also have the other standard labels
of Helm charts (`app.kubernetes.io/version`, `app.kubernetes.io/managed-by`,
`helm.sh/chart`). List the objects of a release with, e.g.,
`kubectl get all -n tesk -l app.kubernetes.io/instance=tesk`.

!!! warning "Releases in one namespace share their tasks"
    tesk-api lists, reads and cancels the tasks (jobs) of its namespace,
    not only those that it created. Releases in one namespace therefore
    see each other's tasks, and users of one release can read and cancel
    tasks of another, within the limits of authentication (`auth.mode`).
    Install releases that must be kept apart in namespaces of their own.

## Files

### Secrets

| File | For |
| --- | --- |
| `secrets.yaml` (passed with `-f`) | `ftp.username`, `ftp.password`, `auth.clientId`. |
| `charts/tesk/ftp/.netrc` | FTP and HTTP(S) credentials as a `.netrc` file, with `ftp.netrcSecret`. |
| `charts/tesk/s3-config/config`, `credentials` | S3 configuration and credentials, with `storage: s3` (unless `s3.createSecret` is `false`). |
| Secret of `authz.decisionService.credentialSecret` | Bearer credential for the decision service, created by you in the release's namespace (see [Decision service](deployment.md#decision-service)). |
| `charts/tesk/tls-secret.yaml-TEMPLATE` | Template of a TLS secret, if you create it yourself: copy it to `charts/tesk/tls-secret.yaml`, which Git and `helm package` leave out, and apply it with kubectl. |

The chart quotes the four `secrets.yaml` values, so any character is allowed and a numeric value (e.g., a numeric client ID) becomes a string. Numbers of 2^53 or more can't be read exactly from a values file: quote them (`"12345678901234567890"`) or use `--set-string`. Quote IDs with leading zeros or in hex or exponent form too, because YAML reads them as other numbers. The files are used as they are.

## Environment variables

The chart configures tesk-api through environment variables of its
container (`charts/tesk/templates/common/tesk-deployment.yaml`); the API
passes some on to the taskmasters. See the [tesk-api
section](tesk-api/index.md) for options of the API that the chart doesn't
expose yet.
