# TESK Helm chart

Helm chart that deploys [TESK](https://github.com/elixir-cloud-aai/TESK), the
GA4GH Task Execution Service on Kubernetes.

The documentation is on [Read the Docs](https://tesk.readthedocs.io/):

- [Deployment](https://tesk.readthedocs.io/en/latest/deployment/): requirements
  (including the tested Kubernetes versions), installation, exposing the API,
  storage backends and authentication.
- [Configuration](https://tesk.readthedocs.io/en/latest/configuration/): all
  values of this chart, the service info, and the files and secrets it reads.
- [Upgrading](https://tesk.readthedocs.io/en/latest/upgrading/): changes that
  affect existing deployments (e.g., the names of the objects derive from
  the release name, so releases of earlier charts must be installed again;
  since taskmaster v0.10.6, a task that uses more memory than it requested
  is killed; the API's Deployment uses the update strategy `Recreate`, so
  the API is down briefly on every rollout).

With `auth.mode: auth`, every caller gets, lists and cancels only the
tasks that it created, unless a decision service decides these operations
too (`authz.operations`): tesk-api 2.1.0 and later have no task
visibility, and the chart fails if the values set `auth.taskVisibility` of
charts 0.5.0 and 0.5.1 (see
[Upgrading](https://tesk.readthedocs.io/en/latest/upgrading/#no-task-visibility)).

With `storage: s3`, the filer of every task mounts the S3 credentials of
the secret `s3.secretName` (default `aws-secret`), so every user who may
create tasks can use whatever they grant: prefer presigned URLs in the
tasks to shared keys (see
[S3](https://tesk.readthedocs.io/en/latest/deployment/#s3)). Without
`storage: s3`, the chart names no S3 secret to the taskmasters.

The default values are in [`values.yaml`](values.yaml). In short, from a
checkout of the repository:

```bash
helm upgrade --install tesk charts/tesk \
    --namespace tesk --create-namespace \
    -f my-values.yaml
```
