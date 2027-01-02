# Deployment

TESK is deployed on Kubernetes with its Helm chart, `charts/tesk/`. The
chart installs the API (tesk-api) as a Deployment with a Service, the
service account and role that the API and the taskmasters use to manage
jobs and PVCs, the service info, and, depending on the values, an
Ingress or an OpenShift Route and the secrets of the storage backends. The
taskmasters, filers and executors are created by the API and the
taskmasters for each task (see [Architecture](architecture.md)).

This page covers the installation and the most common setups;
[Configuration](configuration.md) lists all values of the chart.

## Requirements

- **A Kubernetes cluster.** TESK needs access to one namespace only, and
  works in multi-tenant clusters such as OpenShift. The chart's default
  taskmaster and filer, 0.13.0, need Kubernetes 1.23 or later, and their
  end-to-end tests run on Kubernetes 1.37 (see the [upgrade notes of
  tesk-core](tesk-core/upgrading.md)). If you pin older images, set both
  tags to the same release; on Kubernetes 1.31 or later, it must be v0.10.6
  or later, which was tested on Kubernetes 1.30 and 1.36 (see
  [Upgrading](upgrading.md#taskmaster-and-filer-v0106)).
- **[Helm](https://helm.sh/) 3.**
- **A default storage class.** TESK creates a temporary PVC for each task
  with I/O, with the cluster's default storage class (or the one in
  `storageClass`). ReadWriteOnce is enough. The chart doesn't install a
  storage class.
- **A storage backend** to exchange inputs and outputs with the outside
  world, if tasks have I/O over anything but HTTP(S): an FTP account, a
  shared file system (a ReadWriteMany PVC), or S3 (see [Storage
  backends](#storage-backends)).

## Installation

Install the chart from a checkout of this repository, or from the chart
attached to a release (see [From a release](#from-a-release)), into a
namespace of its own:

```bash
git clone https://github.com/elixir-cloud-aai/TESK.git
cd TESK
helm upgrade --install tesk charts/tesk \
    --namespace tesk --create-namespace \
    -f my-values.yaml -f secrets.yaml
```

- `my-values.yaml` holds your settings (see [Configuration](configuration.md)),
  e.g., the host name and the Ingress.
- `secrets.yaml` holds the credentials that the chart puts into secrets: the
  FTP account (`ftp.username`, `ftp.password`) and the OIDC client of the
  Swagger UI (`auth.clientId`). Keep it out of version control. It is
  optional: leave out `-f secrets.yaml` if you need none of these.
- Describe your deployment in the service info that `GET /service-info`
  answers with (`serviceInfo` in `my-values.yaml`, see [Service
  info](configuration.md#service-info-serviceinfo)): at least its `id`,
  `organization`, `contactUrl` and `environment`.
- Some settings are files in the chart directory rather than values: the
  `.netrc` file (`charts/tesk/ftp/.netrc`) and the S3 configuration
  (`charts/tesk/s3-config/`). Edit or add them before installing.

The names of the objects start with the release name (e.g., `tesk-api` and
`tesk-taskmaster` for the release `tesk`, `prod-tesk-api` for the release
`prod`; see [Names of the objects](configuration.md#names-of-the-objects)),
and they have the standard labels of Helm charts (`app.kubernetes.io/name:
tesk`, `app.kubernetes.io/instance: <release>`, …), e.g., to list them with
`kubectl get all -n tesk -l app.kubernetes.io/instance=tesk`. Several
releases can share a namespace, but they then see each other's tasks:
install releases that must be kept apart into namespaces of their own. The
commands on this page assume the release `tesk` in the namespace `tesk`.

Each change of the API's pod (e.g., `helm upgrade` with a new image or new
settings) stops the old pod before the new one starts, so the API is down
until the new pod is ready, usually about a minute: the API's Deployment
uses the update strategy `Recreate` (`tesk.strategy`). See [API update
strategy Recreate](upgrading.md#api-update-strategy-recreate) for why, and
when `RollingUpdate` is safe.

### From a release

Each [release](https://github.com/elixir-cloud-aai/TESK/releases) from
chart version 0.3.0 on has the chart attached, with a GitHub artifact
attestation and a Sigstore bundle. Download the chart, check that TESK's
release workflow built and signed it from the release tag (with the
[GitHub CLI](https://cli.github.com/) and
[cosign](https://docs.sigstore.dev/cosign/system_config/installation/)),
and install it with your values; the files of the chart directory
mentioned above are inside the downloaded chart (`tar -xzf` it to edit
them):

```bash
set -e  # stop if a check fails (Bash; in Fish, run the commands one by one)
gh release download vX.Y.Z --repo elixir-cloud-aai/TESK --pattern 'tesk-*'
gh attestation verify tesk-X.Y.Z.tgz --repo elixir-cloud-aai/TESK \
    --signer-workflow elixir-cloud-aai/TESK/.github/workflows/release.yml \
    --source-ref refs/tags/vX.Y.Z
cosign verify-blob tesk-X.Y.Z.tgz --bundle tesk-X.Y.Z.tgz.sigstore.json \
    --certificate-identity https://github.com/elixir-cloud-aai/TESK/.github/workflows/release.yml@refs/tags/vX.Y.Z \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com
helm upgrade --install tesk tesk-X.Y.Z.tgz \
    --namespace tesk --create-namespace \
    -f my-values.yaml -f secrets.yaml
```

!!! note "Old Helm repository"

    The Helm repository at `https://elixir-cloud-aai.github.io/TESK/` is
    gone. Charts from 0.3.0 on are attached to the [GitHub
    releases](https://github.com/elixir-cloud-aai/TESK/releases): install
    them as shown above. The old charts 0.1.0 and 0.1.1 are attached to the
    releases `tesk-0.1.0` and `tesk-0.1.1`, without an attestation or a
    signature, and are installed from their URLs instead (see [The old Helm
    repository is gone](upgrading.md#the-old-helm-repository-is-gone)).

For a single machine, see [TESK on a single node with MicroK8s](microk8s.md).

Check the installation:

```bash
helm list -n tesk
kubectl get all -n tesk
kubectl port-forward -n tesk service/tesk-api 8080:8080 &
sleep 2
curl http://localhost:8080/ga4gh/tes/v1/service-info
kill %1  # stop the port forward
```

### Checking a deployment

Once the API is reachable (see [Exposing the API](#exposing-the-api)),
check the deployment from outside the cluster, e.g., after each
installation or upgrade, with
[`tests/smoke/deployment.sh`](https://github.com/elixir-cloud-aai/TESK/blob/dev/tests/smoke/deployment.sh)
from a checkout of this repository (the script isn't part of the
packaged chart). It needs Bash, curl and jq, and takes the base URL of the
TES API. It checks, in this order:

1. `GET /service-info` answers with the service info of a TES.
2. Access control: with an access token in `TOKEN`, requests to `/tasks`
   without a token and with an invalid one are refused (401), and requests
   with the token answer. Without `TOKEN`, these checks are skipped, for
   instances with `auth.mode: noauth`; the script then stops with a hint if
   the instance needs a token, and warns if an `https` URL serves the task
   list without one (see [Authentication and
   authorisation](#authentication-and-authorisation)).
3. A task that runs `echo` ends `COMPLETE`, with exit code 0 and its output
   in the executor's log (`GET /tasks/{id}?view=FULL`).
4. A task with an input ends `COMPLETE`, with the input's content in the
   executor's log. The input has its content inline (no URL), so it needs
   no network and no storage backend, but it gets a PVC (of
   `storageClass`, or the cluster's default class) and starts the inputs
   filer, a pod with the filer's security contexts (`tesk.filer.*`) that
   writes the input to the PVC. This is the check that filer pods are
   admitted and can write to the task's PVC, e.g., after changing the
   filer's security contexts or the taskmaster and filer images.
5. A task that runs `sleep` is cancelled once it is `RUNNING`, and the API
   reports it `CANCELED`. tesk-api 2.0.0 (TES 1.1) reports `CANCELING`
   until the task's jobs have stopped, and `CANCELED` after that; earlier
   versions report `CANCELED` as soon as they have marked the task's
   taskmaster job as cancelled, while its pods may still be stopping.
6. Only with `REFUSED_RAM_GB` (a whole number of GB): a task that asks
   for that much memory (`resources.ram_gb`) ends `SYSTEM_ERROR`, with
   Kubernetes' refusal (`... is forbidden: ...` or `... is invalid: ...`)
   in its system logs. Set it above what the namespace allows a container,
   e.g., above the memory maximum of its `LimitRange`, to check that the
   taskmasters end tasks whose pods Kubernetes refuses (see [Pods that
   Kubernetes refuses](#pods-that-kubernetes-refuses)). If the namespace
   doesn't refuse such a pod, the check fails: the task completes, waits
   until `TASK_TIMEOUT`, or ends `SYSTEM_ERROR` without Kubernetes'
   message (e.g., after `tesk.maxQueueSeconds`).

The tasks end in `COMPLETE`, `EXECUTOR_ERROR`, `SYSTEM_ERROR`, `CANCELED`
or `PREEMPTED`; any of them other than the expected one fails the check at
once. While it waits for a state, `SYSTEM_ERROR` only counts as the end of
a task once it has lasted 10 seconds, as tesk-api reports it for a moment
while Kubernetes updates the status of a task's jobs.

It prints one line per check and stops with a non-zero exit code at the
first check that fails, with the response that failed it. For an instance
with `auth.mode: auth`, put an access token of a user who may run tasks
into `TOKEN`, in the environment rather than on the command line, so that
it stays out of the shell history and the process list (`read -s` prompts
for it without showing it):

```bash
read -rs TOKEN && export TOKEN  # paste the token, then press Enter
tests/smoke/deployment.sh https://tes.example.org/ga4gh/tes/v1
unset TOKEN
```

For an instance without auth, e.g., through the port forward above:

```bash
tests/smoke/deployment.sh http://localhost:8080/ga4gh/tes/v1
```

- The script sends `TOKEN` over HTTPS only; set `ALLOW_HTTP=true` to send
  it to an `http` URL, e.g., through a port forward.
- It waits about `TASK_TIMEOUT` seconds (default 600) for each state of a
  task, polling every 2 s and once more after the last pause, even if that
  ends past the timeout; the first task on a node may wait for the images
  of the taskmaster and the executor (`alpine`) to be pulled, and the task
  with the input for the filer's image and its PVC.
- `IMAGE` replaces the executor image of the tasks (Alpine, pinned by
  digest), e.g., with an image of a non-root user if
  `tesk.executor.podSecurityContext` sets `runAsNonRoot` but no `runAsUser`,
  which Alpine's root user doesn't pass. It needs `echo`, `cat` and
  `sleep`.
- The tasks (named `deployment check: complete`, `deployment check:
  input`, `deployment check: cancel` and, with `REFUSED_RAM_GB`,
  `deployment check: refused`) stay in the namespace until
  `tesk.taskTtlSeconds` has passed (7 days by default), as the TES API
  can't delete tasks: see [Deleting finished
  tasks](#deleting-finished-tasks). If the script
  stops early, it cancels the task that hasn't ended yet (and warns if
  that fails). With a `tesk.taskTtlSeconds` of less than a few minutes,
  a task can be gone from the API before the script has read its final
  state and logs, and the check fails.

CI runs the script against the chart's default values on a kind cluster,
and checks that the inputs filer's job completed with the filer's default
security contexts; in the namespace with a `LimitRange` maximum of 4Gi
(see [Restricted namespaces and quotas](#restricted-namespaces-and-quotas)),
it also runs the refused task, with `REFUSED_RAM_GB=8` (see [Continuous
integration](development.md#continuous-integration)).

## Exposing the API

With the default values, the chart creates an Ingress (`ingress.enabled`)
without a host name (`hostName`), an Ingress class (`ingress.className`) or
TLS (`ingress.tlsSecretName`). An Ingress rule without a host matches every
host name: the Ingress controller that takes the Ingress serves the API at
`ingress.path` to every request that reaches it, under any host name or IP
address, without a TLS certificate of its own (over plain HTTP, or with the
controller's default certificate). The notes of `helm install` and `helm
upgrade` warn about an empty `hostName`. Without a class, the Ingress goes to
the cluster's default Ingress class; on a cluster without one, it depends on
the controller whether the Ingress is served at all (many ignore Ingresses
without a class). Set `hostName` (see [Ingress](#ingress)), or switch the
Ingress off and use one of the other options below.

`hostName` only routes requests: it doesn't keep anyone out. As the default
`auth.mode` is `noauth`, anyone who reaches an exposed API, under its host
name or otherwise, can run tasks. Set `auth.mode: auth` for an API that is
reachable from outside the cluster, or restrict who can reach it (see
[Authentication and authorisation](#authentication-and-authorisation)).

### Ingress

The recommended way to expose TESK. You need an [Ingress
controller](https://kubernetes.io/docs/concepts/services-networking/ingress-controllers/),
a host name (DNS entry) pointing to it, and a TLS certificate, e.g., from
[Let's Encrypt](https://letsencrypt.org/) with
[cert-manager](https://cert-manager.io/):

```yaml
hostName: tes.example.org
ingress:
  enabled: true
  className: nginx
  path: /
  # The secret that cert-manager creates; empty switches TLS off
  tlsSecretName: tesk-tls
  annotations:
    cert-manager.io/cluster-issuer: letsencrypt-production
```

The API is then served at `https://tes.example.org/ga4gh/tes/v1/`, e.g.,
`https://tes.example.org/ga4gh/tes/v1/tasks`.

### NodePort and LoadBalancer

On development clusters such as Minikube or kind, a NodePort Service is the
simplest option:

```yaml
ingress:
  enabled: false
service:
  type: NodePort
  # Any port in the range 30000-32767
  nodePort: 31567
```

The API is then served at port 31567 of every node, e.g.,
`http://<node IP>:31567/ga4gh/tes/v1/tasks` (`minikube ip` prints the IP on
Minikube). On clusters of cloud providers, `service.type: LoadBalancer` gets
an external IP (see the [Kubernetes
docs](https://kubernetes.io/docs/tasks/access-application-cluster/create-external-load-balancer/)).

### OpenShift and other restricted clusters

On OpenShift, set `ingress.enabled: false`: the chart then creates a Route
for `hostName`, with TLS terminated at the router. OpenShift assigns the
user of the API's pod, so remove the chart's fixed user (UID 1000) too:

```yaml
ingress:
  enabled: false
tesk:
  podSecurityContext:
    runAsUser: null
```

By default, the API's pod asks for the `RuntimeDefault` seccomp profile
(`tesk.podSecurityContext.seccompProfile`). Some clusters (e.g., CSC
Rahti) set their own seccomp profile for pods and reject pods that ask
for another one: there,
the API's Deployment gets no pod, and the events of its ReplicaSet
(`kubectl describe replicaset --namespace tesk -l
app.kubernetes.io/instance=tesk`) name the seccomp profile as the reason.
On such clusters, remove the profile, so that the cluster's own profile
applies:

```yaml
tesk:
  podSecurityContext:
    seccompProfile: null
```

Keep the fixed user unless the cluster assigns the user too: then (e.g., on
OpenShift) set `runAsUser: null` next to `seccompProfile: null`, as above.
The rest of the security contexts (non-root, no privilege escalation, no
capabilities) stays as it is. Before installing, check that the rendered
manifests ask for no seccomp profile: with your values, the following
commands print `0` (with the defaults, `1`); the count runs only if the
chart rendered:

```bash
helm template tesk charts/tesk --namespace tesk \
    -f my-values.yaml > rendered.yaml && grep -ci seccomp rendered.yaml
```

This covers the API's pod only. The filer pods of taskmaster and filer
0.12.0 and later (the chart's default is 0.13.0) ask for the
`RuntimeDefault` profile too (see the [filer's pod
security](tesk-core/filer.md#pod-security)); on such
clusters, e.g., CSC Rahti, replace the filer's pod security context:

```yaml
tesk:
  filer:
    podSecurityContext:
      runAsNonRoot: true
```

`tesk.filer.podSecurityContext` and `tesk.filer.securityContext` replace
the taskmaster's defaults for the filer's pod and container (repeat those
that you want to keep; `{}` leaves a context out; set each context in one
values file, as Helm merges maps of several). The chart passes them on as
they are; the taskmaster checks them for each task, and logs an invalid
one and uses its default instead. Otherwise, only tasks with inputs or
outputs fail (tasks without them start no filer). So check the deployment
after the upgrade (see [Checking a deployment](#checking-a-deployment)):
its task with an input starts a filer pod and must end `COMPLETE`.

## Storage backends

Inputs and outputs with `http://` and `https://` URLs need no backend. For
the others, set up one or more of the following.

### FTP

TESK reads and writes `ftp://` URLs with the credentials of an FTP account.
TLS is not supported by TESK; if you use it with cwl-tes, which requires TLS
for FTP, enable TLS on the FTP server without enforcing it. Provide the
credentials in one of two ways:

- **Username and password** (default): the chart creates the secret named in
  `ftp.classicFtpSecret` (by default `<prefix>-ftp`, e.g., `tesk-ftp`)
  from `ftp.username` and `ftp.password` (in `secrets.yaml`), if either
  is set; if neither is, it creates no FTP secret. List the
  hosts of the account in `ftp.hosts` (e.g., `[ftp.example.org]`): the
  filer sends the credentials only to them, and logs in anonymously
  elsewhere.
- **`.netrc` file**, which can hold credentials for several servers: set
  `ftp.netrcSecret` (e.g., `netrc-secret`) and `ftp.classicFtpSecret: ""`,
  and put the file at `charts/tesk/ftp/.netrc` (template:
  `charts/tesk/ftp/.netrc-TEMPLATE`). Don't use a `default` entry: any
  user who may create tasks could have it sent to a server of their own.
  The filer uses the file for `http://` and `https://` URLs, too: list the
  hosts that need it in `ftp.httpHosts`. Images up to 0.13.0, also the
  default ones, ignore the list and send the credentials to every host
  with an entry (see [FTP](configuration.md#ftp-ftp)).

With both names empty, FTP is off. For an FTP server on the host of a
development cluster, see [Local FTP server](local_ftp.md).

### Shared file system

TESK can read and write `file://` URLs on a PVC that a workflow engine
shares with it: e.g., a ReadWriteMany PVC that a workflow engine in the same
cluster mounts too, or a volume that is visible outside the cluster
(hostPath, NFS) for an engine outside of it. Create the PVC yourself, then
set:

```yaml
transfer:
  enabled: true
  # Where the workflow engine sees the shared volume
  wesBasePath: /data
  # Where the filer mounts it
  tesBasePath: /transfer
  pvcName: transfer-pvc
```

See [Integration with WES](integrated_wes_tes.md) for an example.

### S3

TESK reads and writes `s3://` URLs of S3-compatible object storage (AWS,
MinIO, …). Set `storage: s3` and put the AWS CLI's [`config` and
`credentials`
files](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-files.html)
into `charts/tesk/s3-config/` (templates: `config-TEMPLATE`,
`credentials-TEMPLATE`); the chart creates the secret `aws-secret` from them
and names it to the taskmasters, which mount it into the filer of every
task. To create the secret yourself (keys `config` and `credentials`), set
`s3.createSecret: false`:

```yaml
storage: s3
s3:
  createSecret: false
```

On a release that already uses `storage: s3` with the chart's secret, the
upgrade that sets `s3.createSecret: false` deletes the chart's `aws-secret`
(it drops out of the release), and the filers mount it as optional: tasks
started before you create your own `aws-secret` get no S3 credentials, and
their S3 inputs and outputs fail. Create your secret right after that
upgrade, at a time when no tasks are submitted.

The secret has the fixed name `aws-secret`, so only one release per
namespace can use S3. Taskmasters up to 0.13.0 mount a secret `aws-secret`
whenever it exists in the namespace, also without `storage: s3`, for example
one created for something else: keep the name `aws-secret` free in TESK's
namespace unless it holds the filers' S3 credentials. Without `storage: s3`,
the chart names no S3 secret to the taskmasters, so that a taskmaster that
reads the name ([#368](https://github.com/elixir-cloud-aai/TESK/issues/368))
mounts none.

!!! warning "Every task gets the same S3 credentials"
    The filer of every task gets the secret, so every user who may create
    tasks can read and write whatever its keys reach, also data of other
    users' tasks. Give the keys only the buckets and rights that all of
    them may have, and prefer presigned (or otherwise per-task) HTTPS URLs
    in the tasks' inputs and outputs to shared keys: they grant access to
    the objects of one task only, and TESK needs no S3 credentials for
    them.

## Authentication and authorisation

By default (`auth.mode: noauth`), all endpoints are open: use it only on
local or trusted networks, as anyone who reaches the API can run tasks in
the cluster. With `auth.mode: auth`, the API requires an OIDC access
token (`Authorization: Bearer`) for every endpoint except
`GET /service-info`, which stays public unless `auth.serviceInfoPublic` is
`false`, the API description (`GET /v3/api-docs`, and `/v2/api-docs`,
which serves the same OpenAPI 3 description), and the [Swagger
UI](#swagger-ui) if it is on.

`auth.mode: auth` needs tesk-api 2.1.0 or later (`tesk.image.tag`; with an
older version, the chart fails: keep chart 0.4.0 for tesk-api 2.0.0) and
two things, without which the chart fails:

- **Issuers** (`auth.issuers`): the OIDC providers whose JWT access tokens
  ([RFC 9068](https://datatracker.ietf.org/doc/html/rfc9068)) tesk-api
  accepts. tesk-api checks every token itself, against the keys of its
  issuer (signature, issuer, audience, type `at+jwt`, expiry and age), and
  no longer sends tokens to the provider's user info endpoint to validate
  them.
- **A decision service**: an [OpenID AuthZEN
  1.0](https://openid.net/specs/authorization-api-1_0.html) Access
  Evaluation endpoint, which decides who may create tasks. By default, the
  chart runs [tes-authz](https://github.com/elixir-cloud-aai/tes-authz) as
  a sidecar of the API, with the policy data of `authz.policy` (who may
  create tasks); with `authz.deploy.enabled: false`, you run one yourself
  and set its URL (`authz.decisionService.url`). tesk-api asks it for
  every task that a caller creates; without an answer in time, creating a
  task fails (`503`), never open.

By default, every caller, user or service, gets,
lists and cancels only the tasks that it created, unless you let the
decision service decide these too (`authz.operations`, see
[Further operations](#further-operations)). Admins see no more tasks
than other callers: tesk-api 2.1.0 and later have no other task
visibility, and the chart fails if your values set `auth.taskVisibility`
of charts 0.5.0 and 0.5.1 (see [Upgrading](upgrading.md#no-task-visibility)).
Tasks created before tesk-api 2.1.0 belong to nobody (see
[Upgrading](upgrading.md#access-control-of-tesk-api-210)). See [Access
control](tesk-api/access-control.md) in the docs of tesk-api for the
checks and rules, and [Configuration](configuration.md#authentication-auth)
for all values.

### LS Login and other providers

For [LS Login](https://lifescience-ri.eu/ls-login/), with a portal and the
Swagger UI through which users get tokens, a gateway that calls TESK with
tokens of its own, and the tes-authz sidecar, which lets the members of a
group create tasks, by their entitlements. The Swagger UI's endpoints are
in LS Login's
[discovery
document](https://login.aai.lifescience-ri.eu/oidc/.well-known/openid-configuration):

```yaml
auth:
  mode: auth
  issuers:
    # Exactly as in the tokens' iss, with the trailing slash
    - url: https://login.aai.lifescience-ri.eu/oidc/
      # Client IDs of the front ends through which users get tokens
      audiences: [my-portal, my-swagger-ui]
      # Clients whose own tokens (client credentials grant) are accepted
      serviceClients:
        - clientId: my-gateway
  swaggerOauth:
    authorizationEndpoint: https://login.aai.lifescience-ri.eu/oidc/authorize
    tokenEndpoint: https://login.aai.lifescience-ri.eu/oidc/token
authz:
  policy:
    # The members of this group may create tasks, and so may my-gateway
    createEntitlements:
      - "urn:geant:lifescience-ri.eu:group:my-vo#login.aai.lifescience-ri.eu"
```

A user's token is accepted if its `aud` is or contains one of the
issuer's `audiences`: register your front ends at the provider so that
their tokens for TESK carry their client IDs as audience (LS Login does by
default). The decision service gets the caller's claims listed in
`authz.decisionService.claims` (by default `eduperson_entitlement`), from
the token or else from the issuer's user info endpoint; LS Login releases
entitlements there only to clients with the scope `eduperson_entitlement`,
so your front ends need that scope when they get tokens for users. The
policy of the decision service then decides, e.g., that members of a group
named in `eduperson_entitlement` may create tasks (see [Decision
service](#decision-service)).

The defaults of tesk-api fit LS Login's tokens: signed with `RS256` (or
`ES256`; other asymmetric algorithms with `auth.algorithms`), with the
header type `at+jwt` (`auth.requireAccessTokenType: false` for providers
that don't set it), and with the client ID in `client_id`
(`auth.issuers[].clientClaim`, e.g., `azp` for other providers). The same
settings work for other providers: list each issuer whose tokens you
accept, exactly as in its tokens' `iss` (tesk-api compares it exactly, also
the trailing `/`). The keys and the user info endpoint come from the
issuer's discovery document (`<issuer>/.well-known/openid-configuration`),
unless you set `jwksUri` and `userinfoUri`. All URLs must be `https://`
(plain `http://` only to `localhost`, `127.0.0.1` or `[::1]`, e.g., for a
sidecar), as whoever controls them can sign tokens or decisions.

The Swagger UI offers the scopes of `auth.swaggerOauth.scopes`, a
comma-separated list of `<scope>:<description>`; by default, those of
tesk-api. To let users log in from the Swagger UI, register a public OIDC
client (without a secret; implicit grant, or authorisation code if your
provider allows it for public clients) with your provider, put its ID into
`auth.clientId` (in `secrets.yaml`) and list it in the issuer's
`audiences`. `auth.clientSecret` is deprecated: tesk-api ignores it (see
[Upgrading](upgrading.md#swagger-ui-client-secret-deprecated)).

### Decision service

tesk-api asks the decision service once for every task that a caller
creates, with the caller's issuer, subject, client ID, scopes and the
claims of `authz.decisionService.claims`, and a summary of the task (name,
tags, resources, images, and the URLs of inputs and outputs without
credentials or queries; never commands, environments or input contents),
and creates the task only if it allows it. The caller's token is never
sent to it. By default, the chart runs
[tes-authz](https://github.com/elixir-cloud-aai/tes-authz) as a sidecar of
the API, which decides with the policy data of your values; you can also
run a decision service yourself.

#### The tes-authz sidecar

With `auth.mode: auth` and `authz.deploy.enabled: true` (the default), the
API's pod has a second container, `tes-authz`: tes-authz's reference
decision service (OPA with its reference policy, behind an AuthZEN front),
from the image `docker.io/elixircloud/tes-authz` of a release
(`authz.deploy.image`). It listens on the pod's loopback only (port
`authz.deploy.port`, 8090, and its OPA on `authz.deploy.opaPort`, 8181),
where tesk-api reaches it at `http://127.0.0.1:8090/access/v1/evaluation`:
nothing outside the pod can ask or change it, so it needs no Service, no
NetworkPolicy and no credential, and the chart sets tesk-api's URL itself
(it fails if `authz.decisionService.url` or
`authz.decisionService.credentialSecret` is set). The ports must differ from
each other and from `tesk.port` (8080), as the containers of a pod share
its ports.

The chart renders the policy data into the ConfigMap `<prefix>-authz-policy`
(key `data.json`, in the format of tes-authz's `service/reference-policy.json`)
from these values:

| Policy data | From | Meaning |
| --- | --- | --- |
| `members.values` | `authz.policy.createEntitlements` | A caller with one of these values in its claim `authz.policy.entitlementClaim` (by default `eduperson_entitlement`) may create tasks; values are compared exactly. Empty (the default): no user may. |
| `entitlement_claim` | `authz.policy.entitlementClaim` | The claim with the entitlements; it must be one of `authz.decisionService.claims`, the claims that tesk-api sends (the chart fails otherwise). |
| `service_clients` | `auth.issuers[].serviceClients` | Each service client, with its issuer: its own tokens may create tasks without an entitlement (see [Tokens of services](#tokens-of-services)). The same list as for authentication, so the two stay in step. |
| `image_prefixes` | `authz.policy.imagePrefixes` | Every executor image of a task must start with one of these (e.g., `docker.io/library/`); empty (the default) allows any image. |
| `services` | `serviceInfo.id` | The ID that tesk-api sends as the service's: with `serviceInfo.existingConfigMap`, set `serviceInfo.id` to the ID in your ConfigMap, or the sidecar denies every request. |

With this policy, every caller gets, lists and cancels its own tasks,
also after its entitlement is revoked, and nobody else's; there are no
admins (see tes-authz's [reference
policy](https://github.com/elixir-cloud-aai/tes-authz/blob/dev/docs/operators.md#reference-policy)).
The values must be printable ASCII without spaces (the chart fails
otherwise, as tes-authz would deny every request); entitlements of LS Login
look like
`urn:geant:lifescience-ri.eu:group:my-vo#login.aai.lifescience-ri.eu`.
If neither entitlements nor service clients are set, nobody may create
tasks, and the notes of `helm install` warn. The sidecar reads the data at
startup: the chart restarts the API's pod when they change (a checksum
annotation), which interrupts the API briefly, as any rollout with the
update strategy `Recreate` does. With `tesk.strategy.type: RollingUpdate`,
the old pod keeps serving with the old data until the new one is ready, so
a revoked entitlement or image prefix still lets callers create tasks
there for that while; keep the default `Recreate` if changes must apply at
once.

```yaml
auth:
  mode: auth
  issuers:
    - url: https://login.aai.lifescience-ri.eu/oidc/
      audiences: [my-portal]
      serviceClients:
        - clientId: my-gateway
authz:
  policy:
    createEntitlements:
      - "urn:geant:lifescience-ri.eu:group:my-vo#login.aai.lifescience-ri.eu"
    imagePrefixes:
      - docker.io/library/
      - ghcr.io/my-org/
```

To decide by other rules (e.g., subgroups by prefix, or more than the owner
rule with [further operations](#further-operations)), run tes-authz with a
policy of your own as an external decision service (below).

The sidecar runs with the pod's security context
(`tesk.podSecurityContext`, e.g., its user, or none on OpenShift) and a
restricted container context of its own (`authz.deploy.securityContext`:
no privilege escalation, no capabilities, read-only root file system), so
it meets the `restricted` Pod Security Standard (see [Restricted namespaces
and quotas](#restricted-namespaces-and-quotas)); its resources
(`authz.deploy.resources`) have CPU and memory limits. Its startup and
liveness probes run in the container and ask the front and OPA for their
health with the image's Python, so an image of your own
(`authz.deploy.image`) needs `python` on its path. The sidecar doesn't get
the pod's service account token, which may create jobs: tes-authz doesn't
use the Kubernetes API. It has no readiness probe: if the sidecar restarts, the API's pod
stays ready, and getting, listing and cancelling tasks go on (they don't
ask the decision service by default), while creating tasks gives `503`
until it answers again. `kubectl logs deployment/<prefix>-api -c
tes-authz` shows its log.

The chart pins a release of tes-authz by digest (0.1.0 by default), and
its policy is that of the release. To use another release, set
`authz.deploy.image.tag` with the digest in the tag (e.g.,
`authz.deploy.image.tag: "0.2.0@sha256:<digest>"`), and verify it first as
in tes-authz's [image docs](https://github.com/elixir-cloud-aai/tes-authz/blob/dev/docs/image.md#verify-an-image).
For a mirror, copy the image with its digest kept (e.g., `crane copy`)
and set `authz.deploy.image.repository`.

#### An external decision service

With `authz.deploy.enabled: false`, the chart runs no sidecar and renders
no policy data (it fails if `authz.policy.createEntitlements` or
`imagePrefixes` is set then): deploy the decision service yourself, e.g.,
tes-authz with a policy of your own, and set its URL
(`authz.decisionService.url`), at an `https://` URL that the API's pod can
reach (e.g., a Service with TLS in the same namespace, or an Ingress):
plain `http://` is allowed only to `localhost`, `127.0.0.1` and `[::1]`,
so an in-cluster Service name with `http://` fails. List the service
clients of `auth.issuers` in its policy data too, if they may create
tasks.

If the decision service requires a credential, put it into a Secret in the
release's namespace and name it in `authz.decisionService.credentialSecret`
(the chart doesn't create it): the chart mounts its key `key` (by default
`credential`) as a file into the API's container, and tesk-api sends it as
`Authorization: Bearer <credential>` to the decision service. tesk-api
reads the file for every request, so you can rotate the Secret in place.

```bash
kubectl create secret generic tesk-authz-credential --namespace tesk \
  --from-file=credential=./decision-service-credential.txt
```

```yaml
authz:
  deploy:
    enabled: false
  decisionService:
    url: https://tes-authz.example.org/access/v1/evaluation
    credentialSecret:
      name: tesk-authz-credential
```

`authz.decisionService.timeoutSeconds` (1 to 60, tesk-api's default 2) is
the time that a decision may take, with the sidecar or an external
service. With `auth.mode: noauth`, the chart fails if
`authz.decisionService.url` is set, as tesk-api doesn't start with a
decision service but without authentication, and ignores the other values
of `authz` (it runs no sidecar).

### Further operations

By default, the decision service decides only who may create tasks, and
every caller gets, lists and cancels only its own tasks. `authz.operations`
lets it decide getting, listing and cancelling too, each on its own; it
must include `create`. Its policy then decides alone, and may allow more
(e.g., an admin view) or less than the owner rule. `authz.failure` sets per
operation what a failed decision does: `closed` (`503`, the default) or,
for `get`, `list` and `cancel`, `open` (the owner rule, never more):

```yaml
authz:
  operations: [create, list]
  failure:
    list: open
```

See [Access control](tesk-api/access-control.md) in the docs of tesk-api
for the requests and the answers that the decision service must give.

### Tokens of services

Gateways and other services call TESK with access tokens of their own,
obtained with the OAuth 2.0 client credentials grant (e.g., a TES gateway
in front of several TES instances). List such clients under their issuer,
in `auth.issuers[].serviceClients` (see [LS Login and other
providers](#ls-login-and-other-providers)). A token is a listed client's
own if both its client claim (`client_id`) and its `sub` are the client's
ID, and its `aud` is or contains the client's **own** ID: register each
service client at your provider so that its tokens for TESK name its own
client ID as audience. A token that the client got for another service,
or a token of one listed client for another, is then refused. Tokens of
users obtained through a listed client are users' tokens and need one of
the issuer's `audiences`.

A listed client is a caller like any user: whether it may create tasks is
up to the decision service, which gets its client ID, and it gets, lists
and cancels only the tasks that it created. The tes-authz sidecar lets
every listed client create tasks, as the chart lists them in its policy
data (see [The tes-authz sidecar](#the-tes-authz-sidecar)); an external
decision service needs them in its own policy data. A gateway that runs tasks for
its users runs all of them as its client, and decides itself which of its
users may see and cancel which task.

`allowAnyAudience: true` on a service client (opt-in, `false` by default)
accepts the client's own tokens whatever their `aud`. It is meant for
testing, and for setting up a federation while the audiences at the
identity provider are still being sorted out, e.g., if you don't run the
provider yourself and every change to a client's registration takes a
request and a wait. Its risk: every token that the issuer issues to that
client ID is accepted, also tokens meant for other services, so a token
that leaks from another service, or that another service that this client
calls replays, can run tasks here until it expires. tesk-api logs a warning
at startup for each such client, and the notes of `helm install` and `helm
upgrade` name them. In production, leave it off.

Every holder of a listed client's credentials can use TESK as that client:
list only clients that you trust, such as your own gateway, and keep their
secrets as safe as an admin's login. To revoke a client, remove it from
`serviceClients` and upgrade the release: tesk-api reads the clients at
startup, so the old pod keeps accepting the client's tokens until the
rollout has completed (`kubectl rollout status deployment/<prefix>-api`).
Also disable the client or rotate its secret at the provider: tesk-api
checks tokens locally, so tokens that the client already has stay valid
until they expire.

## Swagger UI

tesk-api can serve a Swagger UI, at the root path of the deployment (`/`
redirects to `/swagger-ui/index.html`). It is off by default
(`tesk.swaggerUi.enabled: false`); the API description (`/v3/api-docs`;
`/v2/api-docs` before tesk-api 2.0.0) is served either way, without a
token. Turning it on serves the Swagger UI publicly, also with `auth.mode: auth`; enable it only where needed:

```yaml
tesk:
  swaggerUi:
    enabled: true
```

The value must be `true` or `false`: anything else fails the installation,
as tesk-api wouldn't start with it (tools that set values only as strings
can use `"true"` and `"false"`). It needs tesk-api 1.2.0 or later
(`tesk.image.tag`); earlier versions ignore it and always serve the Swagger UI.
Users log in from the Swagger UI with the OIDC client of
`auth.clientId` (see [Authentication and
authorisation](#authentication-and-authorisation)), at the provider's
endpoints of `auth.swaggerOauth` (see [LS Login and other
providers](#ls-login-and-other-providers); ELIXIR AAI's by default).

## Browser clients (CORS)

Browsers let a web app call the API from another origin only if the API
allows it with CORS headers. tesk-api sends none by default, so clients
that call TESK from their servers, or through a gateway such as proTES,
need no setting. To let a browser app call TESK directly, list the app's
origins in `tesk.cors.allowedOrigins` (tesk-api 2.0.0 or later):

```yaml
tesk:
  cors:
    allowedOrigins:
      - https://client.example.org
      - http://localhost:3000
```

The chart passes them on to tesk-api, joined by commas
(`TESK_API_CORS_ALLOWED_ORIGINS`).

- **Origins:** list each one exactly as the browser sends it: the scheme,
  the host, and the port unless it is the default
  (`https://client.example.org`, not `https://client.example.org:443`),
  and every variant that you serve the app from (e.g., with and without
  `www.`): `http` or `https`, an ASCII host name (punycode for
  international ones, without `_`), an IPv4 address as four decimal
  numbers or an IPv6 address in brackets, and a port from 1 to 65535
  without leading zeros. Other origins (e.g., wildcards, paths, default
  ports) fail the installation, as tesk-api would stop at startup on them,
  and the API would be down after the upgrade. The chart is a little
  stricter than tesk-api: it also refuses IPv6 zone IDs, which browsers
  don't send, and single-label host names that start with a digit.
- **IPv6 addresses:** write them in the short, lower-case form that
  browsers send (`http://[::1]:3000`). tesk-api compares origins as text
  (ignoring case and a trailing `/`), so it accepts a long form such as
  `http://[0:0:0:0:0:0:0:1]:3000`, but no browser request ever matches
  it.
- **Tokens:** every request but the browsers' preflight requests still
  needs a token with `auth.mode: auth`; CORS only lets browsers read the
  answers. List only origins that you trust with your users' tokens.
- **Details:** what tesk-api answers to the listed and to other origins
  is in its [configuration
  reference](tesk-api/configuration.md#cross-origin-requests-cors).
- **Versions:** tesk-api before 2.0.0 ignores the setting; `helm install`
  and `helm upgrade` print a warning if it is set with such an image
  (`tesk.image.tag` as a version number, by default the chart's
  `appVersion`).

## Resources

The API's container gets the requests and limits of `tesk.resources`
(default: 1 CPU and 2048 MiB of memory, as both requests and limits):

```yaml
tesk:
  resources:
    requests:
      cpu: 500m
      memory: 1Gi
    limits:
      cpu: 1
      memory: 2Gi
```

The resources of the executors come from each task. With tesk-api 2.1.0
or later, `resources.cpu_cores` and `resources.ram_gb` are both requests
and limits, so a task that uses more memory than it asked for is killed
(OOM), and its CPU is throttled; executors of tasks without `cpu_cores`
get `tesk.executor.defaultCpu` (default: 1 CPU) as request and limit.
Before 2.1.0, the limits depended on the fields that a task set: the
taskmaster set the limits to the requests only for tasks without
`cpu_cores`, and executors of tasks with `cpu_cores` had no memory limit
(or a `LimitRange`'s default, which could be below the request, so that
they never started; see
[tesk-core#160](https://github.com/elixir-cloud-aai/tesk-core/issues/160)).
The disk space of a task (`resources.disk_gb`) sets the size of its PVC.

The taskmasters' and the filers' containers get `tesk.taskmaster.resources`
and `tesk.filer.resources` (see [Configuration](configuration.md#api-and-tasks-tesk)
for the defaults), e.g., for namespaces with quotas (see [Restricted
namespaces and quotas](#restricted-namespaces-and-quotas)).

## Restricted namespaces and quotas

Namespaces that enforce the `restricted` [Pod Security
Standard](https://kubernetes.io/docs/concepts/security/pod-security-standards/)
(label `pod-security.kubernetes.io/enforce: restricted`) refuse pods without
a non-root user, the `RuntimeDefault` (or `Localhost`) seccomp profile, no
privilege escalation and no capabilities. The API's pod meets the standard
with the chart's defaults, and so do the filers' pods of taskmaster 0.12.0
and later; the taskmasters' and the executors' pods need these values
(the tes-authz sidecar, with `auth.mode: auth`, meets the standard and has
CPU and memory limits by default). Without them,
the taskmaster's job is created but never gets a pod, and the task stays
`QUEUED` (the job's events name the reason). Namespaces with a
`ResourceQuota` on `limits.cpu` (or `requests.cpu`) refuse containers
without a CPU limit (or request) in the same way: tesk-api 2.1.0 gives the
taskmasters and the executors CPU limits by default, and the filers get
theirs from `tesk.filer.resources`. Such namespaces need tesk-api 2.1.0 or
later (`tesk.image.tag`) and taskmaster and filer 0.12.0 or later (the
chart's default is 0.13.0):

```yaml
tesk:
  taskmaster:
    podSecurityContext:
      runAsNonRoot: true
      seccompProfile:
        type: RuntimeDefault
    securityContext:
      allowPrivilegeEscalation: false
      capabilities:
        drop:
          - ALL
  filer:
    # The default of the taskmaster from 0.13.0 on (tesk-core#164), the
    # chart's default; 0.12.0 sets none
    resources:
      requests:
        cpu: 100m
        memory: 128Mi
      limits:
        cpu: 1
        memory: 512Mi
  executor:
    podSecurityContext:
      runAsNonRoot: true
      # The filer's user, which owns the files that it stages on the
      # task's volume
      runAsUser: 100
      seccompProfile:
        type: RuntimeDefault
    securityContext:
      allowPrivilegeEscalation: false
      capabilities:
        drop:
          - ALL
```

These are the values that CI installs into such a namespace on kind
(`tests/smoke/restricted/values.yaml`, with `quota.yaml` next to it), with
the [deployment checks](#checking-a-deployment) passing.

- **Executors' user:** the standard needs a non-root user. With `runAsUser:
  100`, the filer's user, executors can read the inputs and write the
  outputs that the filers stage on the task's volume; with another user,
  add an `fsGroup` (see [Executors as non-root
  users](#executors-as-non-root-users)). Images that need root don't run
  in such a namespace. On clusters that assign users themselves (e.g.,
  OpenShift), leave `runAsUser` out.
- **Volume ownership:** the values above are enough only where the root of
  a task's volume is writable for everyone, as with the `local-path`
  storage of kind that CI uses. On CSI volumes whose root belongs to root
  (e.g., CephFS, Ceph RBD or Cinder), the filer can't write the inputs
  (`PermissionError` in its log; the task ends with `SYSTEM_ERROR`), and
  executors can't write either: add `fsGroup: 100` to the pod contexts of
  the filer and of the executors, as below, so that Kubernetes gives the
  volume to that group. This needs a CSI driver that applies `fsGroup`
  (`fsGroupPolicy: File`, the default of Rook's CephFS driver, for
  example). Not on OpenShift with the `restricted-v2` SCC (e.g., CSC
  Rahti), which assigns the users and the `fsGroup` itself: leave them
  out there.
- **Seccomp:** on clusters that refuse pods asking for `RuntimeDefault` or
  set their own security contexts (e.g., CSC Rahti), leave these values
  out (see [OpenShift and other restricted
  clusters](#openshift-and-other-restricted-clusters)).

On root-owned CSI volumes, add to the values above (`tesk.filer.podSecurityContext`
replaces the filer's default pod context, so repeat its fields):

```yaml
tesk:
  filer:
    podSecurityContext:
      runAsNonRoot: true
      runAsUser: 100
      fsGroup: 100
      seccompProfile:
        type: RuntimeDefault
  executor:
    podSecurityContext:
      runAsNonRoot: true
      runAsUser: 100
      fsGroup: 100
      seccompProfile:
        type: RuntimeDefault
```
- **CPU and memory:** the executors of tasks without `resources.cpu_cores`
  get `tesk.executor.defaultCpu` (default: 1 CPU); lower it if the quota is
  small, as each running task takes that much of it. Tasks that ask for
  more than the quota leaves wait: their pods are never created; from
  taskmaster 0.13.0 on, `tesk.maxQueueSeconds` ends them, and tasks whose
  pods the namespace refuses for good (e.g., above a `LimitRange`'s
  maximum) end at once (see [Pods that Kubernetes
  refuses](#pods-that-kubernetes-refuses)). Memory limits come from the
  task's `resources.ram_gb`, or from a `LimitRange`'s default.
- **Older versions:** tesk-api before 2.1.0 ignores these values (but the
  executors' `runAsUser`, `runAsGroup`, `fsGroup` and `runAsNonRoot`), and
  the chart's notes warn; taskmasters before 0.12.0 ignore
  `tesk.filer.resources`, and the notes warn too.

## Deleting finished tasks

By default, Kubernetes deletes a task's jobs and pods 7 days after the
task finished (completed, failed, or cancelled once its taskmaster had
started): `tesk.taskTtlSeconds` is `604800`. Set another number of
seconds, or empty to keep finished tasks until you delete them:

```yaml
tesk:
  taskTtlSeconds: 86400  # a day
  # taskTtlSeconds: ""   # keep finished tasks
```

The TTL is what frees the storage of finished tasks. A task's PVC stays,
`Terminating` and counted against a storage quota, as long as the task's
finished pods exist, and they exist until their jobs are deleted. Without
a TTL, the PVCs of finished tasks pile up until you delete the tasks; in a
namespace with a storage quota, new tasks then fail to create their PVCs.
With taskmaster images that include
[tesk-core#178](https://github.com/elixir-cloud-aai/tesk-core/pull/178)
(releases after 0.13.0), the PVC is owned by the taskmaster's job and goes
with it, also a PVC that `tesk.keepFailedPvcs` keeps and the PVC of a
taskmaster that failed unexpectedly; with earlier ones, these stay until
you delete them.

TESK keeps no database: a task whose jobs are deleted is gone from the API
(`ListTasks` doesn't list it, `GetTask` doesn't find it), with its state
and the logs that the API reads from its pods (the executors' output and
the system logs). Outputs that the filer uploaded to their URLs stay.
Leave the clients of the API (e.g., workflow engines) and their users
enough time to read the final state and logs of their tasks: hours or days
rather than seconds or minutes, e.g., `86400` (a day) or the default of
7 days. With `0`, a task disappears as soon as it finishes. While
Kubernetes deletes a task's jobs, the API can briefly report a task that
completed as `SYSTEM_ERROR`; a long TTL makes it unlikely that clients
still read it then.

The TTL applies to tasks created after the API's pod restarted with it;
delete older tasks by hand (see [Finished tasks are deleted after 7
days](upgrading.md#finished-tasks-are-deleted-after-7-days)).
`kubectl delete job <task>` deletes a task's
other jobs with it only if its taskmaster image was newer than v0.10.6.
For tasks of older taskmasters, also delete the executors' jobs
(`kubectl delete job -l taskmaster-name=<task>`), the filers' jobs
(`<task>-inputs-filer`, `<task>-outputs-filer`) and the ConfigMap
(`<task>`). Some objects of a task stay: with taskmaster images up to
0.13.0, PVCs that `tesk.keepFailedPvcs` keeps, and, with tesk-api 1.1 and
older, the ConfigMap with the task's JSON; newer versions delete it with the task
([tesk-api#117](https://github.com/elixir-cloud-aai/tesk-api/issues/117)).
The value needs taskmaster images newer than v0.10.6; older ones ignore it,
and the chart's notes warn. See [Deleting finished
tasks](tesk-core/taskmaster.md#deleting-finished-tasks) in the docs of the
taskmaster.

## Tasks that can't be scheduled

By default, a pod that the scheduler can't place, e.g., one that requests
more CPU or memory than any node has, waits forever, and its task stays
`QUEUED`. With `tesk.maxQueueSeconds`, the task ends once such a pod has
waited that many seconds:

```yaml
tesk:
  maxQueueSeconds: 3600  # an hour
```

- An executor that never ran is deleted, and the task ends as
  `SYSTEM_ERROR`. An executor whose earlier attempt ran (a retry,
  `tesk.executorRetries`) ends as `EXECUTOR_ERROR`, a filer as
  `SYSTEM_ERROR`. The taskmaster's log names the job and the scheduler's
  message.
- **Only with tesk-api newer than 1.1** (`tesk.image.tag`), which derives
  the task's state from all of its jobs
  ([tesk-api#104](https://github.com/elixir-cloud-aai/tesk-api/issues/104)):
  tesk-api 1.1 and older report such a task as `COMPLETE`. The chart's notes
  warn about this.
- The taskmaster checks the pods about once a minute, so a task can end up
  to about a minute later than the max queue time.
- Not covered: the taskmaster's own pod. Pods that Kubernetes doesn't
  create at all (e.g., while a `ResourceQuota` is used up) are covered
  from taskmaster 0.13.0 on: their jobs end once they have had no pods
  for that long (see [Pods that Kubernetes
  refuses](#pods-that-kubernetes-refuses)); earlier taskmasters wait for
  them forever.
- Pick a time longer than nodes need to scale up, if the cluster has an
  autoscaler. The value needs taskmaster images newer than v0.10.6; older
  ones ignore it. It applies to tasks created after the API's pod restarted
  with it.

See [What it does](tesk-core/taskmaster.md#what-it-does) in the docs of the
taskmaster.

## Pods that Kubernetes refuses

Kubernetes may refuse to create the pod of a task's job at all: the pod
is invalid (e.g., it requests more memory than a `LimitRange`'s default
limit) or forbidden (e.g., above a `LimitRange`'s maximum, without the
limits that a `ResourceQuota` requires, or against the namespace's Pod
Security Standard). The job then has no pods, and only its events
(`FailedCreate`) tell why. From 0.13.0 on, the taskmaster reads them: if
Kubernetes refuses the pod for good, the task ends at once as
`SYSTEM_ERROR`, with Kubernetes' message in its system logs (`GET
/tasks/{id}?view=FULL`, `logs[].system_logs`). Refusals that can pass
(e.g., a quota that other tasks use up) keep the task waiting, until
`tesk.maxQueueSeconds`, if set.

Reading the events needs `list` on `events` in the namespace, which the
chart's role for the taskmasters (`<prefix>-taskmaster`) grants. It is
read-only and covers all events of the namespace, of which the taskmasters
read only those of their own jobs. The API's pod uses the same service
account (and so may list events too); the executors' pods don't. If you
manage that role yourself, add the rule:

```yaml
- apiGroups:
    - ""
  resources:
    - events
  verbs:
    - list
```

Without it, the taskmaster logs a warning once (`Can't read the events of
job '...' (403 Forbidden): ...`), and a task whose pods Kubernetes refuses ends only after
`tesk.maxQueueSeconds`, without Kubernetes' message (see [Tasks that can't
be scheduled](#tasks-that-cant-be-scheduled)); without both, it stays
`RUNNING` forever. Set `tesk.maxQueueSeconds` anyway, for the refusals that
can pass. To check it on a deployment, run the [deployment
checks](#checking-a-deployment) with `REFUSED_RAM_GB`. See [What it
does](tesk-core/taskmaster.md#what-it-does) in the docs of the taskmaster.

## Executors as non-root users

The executors run the tasks' commands with the user of their images, often
root. To run them as another user, set their pods' security context:

```yaml
tesk:
  executor:
    podSecurityContext:
      runAsUser: 1000
      runAsGroup: 1000
      # Group of the files on the task's PVC, so that the executors can
      # read and write those that the filer staged
      fsGroup: 1000
      # Refuse to start executors that would run as root
      runAsNonRoot: true
```

The chart puts these fields into a ConfigMap (`<prefix>-executor`), which
tesk-api reads at startup and applies to the pods of the executors it
creates; changing them restarts the API's pod, and applies to tasks created
afterwards. While the new pod starts, the old one keeps creating tasks with
the old settings. `runAsUser: 0` with `runAsNonRoot: true` fails the chart,
as Kubernetes wouldn't start such executors. All versions of tesk-api read
these four fields; the other fields of `tesk.executor.podSecurityContext`
and the container's context, `tesk.executor.securityContext`, need tesk-api
2.1.0 or later (see [Restricted namespaces and
quotas](#restricted-namespaces-and-quotas)). `runAsUser`, `runAsGroup` and
`runAsNonRoot` of the container's context go into the ConfigMap too, and
win over the pod's, as in Kubernetes. The taskmasters and the
filers aren't affected: their images run them as UID 100. The API's own
pod has separate security contexts (`tesk.podSecurityContext`,
`tesk.securityContext`).

- **`fsGroup`:** the filer writes the inputs to the task's PVC as UID
  100, readable but not writable for others. With `fsGroup`, Kubernetes
  makes the volume's files group-owned by that group and writable for it
  when it mounts the PVC into an executor, so
  executors that run as other users can read and write them (see
  [#113](https://github.com/elixir-cloud-aai/TESK/issues/113)). This works
  for volume types whose ownership Kubernetes manages, e.g., most block
  storage; not for NFS, hostPath, or CSI drivers that don't support it
  (`fsGroupPolicy: None`). With those, set the permissions on the storage
  side.
- **Images:** an executor image that needs root (e.g., to install packages
  at runtime) fails with `runAsUser`; with `runAsNonRoot: true` and no
  `runAsUser`, images whose user is root, or a name rather than a numeric
  ID, don't start; setting `runAsUser` as well avoids that. Set these
  values only if the tasks' images work as other users.
- **Running as root by default:** a non-root default is tracked in
  [#128](https://github.com/elixir-cloud-aai/TESK/issues/128).
