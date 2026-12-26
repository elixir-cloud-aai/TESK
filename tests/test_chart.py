"""Tests of the Helm chart (`charts/tesk`), rendered with `helm template`.

They need `helm` on the `PATH` and are skipped without it, unless
`REQUIRE_HELM` is `1`, `true` or `yes` (as in CI's chart job,
`.github/actions/test-chart`), so that a missing `helm` can't skip them
unnoticed there. CI's test job leaves them out, so that they run with the
pinned Helm version only.
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from typing import Any

import pytest
import yaml

from tests.helm import (
    CHART,
    HELM,
    METADATA,
    NAMESPACE,
    VALUES,
    Manifest,
    container,
    copy_chart,
    deployment,
    env,
    find,
    get,
    notes,
    render,
    sidecar,
)

# The default tag of tesk-api's image: 2.1.1, pinned by the digest of its
# image index (verified with cosign and `gh attestation verify`: signed by
# tesk-api's release workflow at refs/tags/v2.1.1, commit ef09f5e)
API_TAG = (
    "2.1.1@sha256:b9a9c6868ec96408581fcffe8583a43995517827166500c24289a5957f236ae7"
)


# What replaces the values of the group model of tesk-api 2.0.0 and earlier,
# and the section of the upgrade notes that the error links to
NO_GROUPS = (
    "nothing (the group model is gone: a decision service decides who may"
    " create tasks, authz.decisionService)"
)
ACCESS_CONTROL_210 = (
    "https://tesk.readthedocs.io/en/latest/upgrading/#access-control-of-tesk-api-210"
)
NO_TASK_VISIBILITY = (
    "https://tesk.readthedocs.io/en/latest/upgrading/#no-task-visibility"
)
OWNER_ONLY = (
    "nothing (tesk-api 2.1.0 has no task visibility: every caller gets, lists"
    " and cancels only the tasks that it created, unless a decision service"
    " decides these operations too, authz.operations)"
)
# The keys that earlier versions of the chart had, as `--set` options, and
# what the chart's error names as their replacement
REMOVED: list[tuple[tuple[str, ...], str]] = [
    (("--set", "host_name=a.example.org"), "host_name: use hostName"),
    (
        ("--set", "tesk.image=example.org/api:2"),
        "tesk.image (a string): use tesk.image.repository and tesk.image.tag",
    ),
    (
        ("--set", "tesk.tes_api_base_path=/tes"),
        "tesk.tes_api_base_path: use tesk.tesApiBasePath",
    ),
    (
        ("--set", "tesk.taskmaster_image_name=t"),
        "tesk.taskmaster_image_name: use tesk.taskmaster.image.repository",
    ),
    (
        ("--set", "tesk.taskmaster_image_version=v1"),
        "tesk.taskmaster_image_version: use tesk.taskmaster.image.tag",
    ),
    (
        ("--set", "tesk.taskmaster_filer_image_name=f"),
        "tesk.taskmaster_filer_image_name: use tesk.filer.image.repository",
    ),
    (
        ("--set", "tesk.taskmaster_filer_image_version=v2"),
        "tesk.taskmaster_filer_image_version: use tesk.filer.image.tag",
    ),
    (
        ("--set", "tesk.executor_retries=5"),
        "tesk.executor_retries: use tesk.executorRetries",
    ),
    (("--set", "tesk.filer_retries=3"), "tesk.filer_retries: use tesk.filerRetries"),
    (("--set", "tesk.limitsCpu=2"), "tesk.limitsCpu: use tesk.resources.limits.cpu"),
    (
        ("--set", "tesk.limitsMemory=4Gi"),
        "tesk.limitsMemory: use tesk.resources.limits.memory",
    ),
    (
        ("--set", "tesk.requestsCpu=1"),
        "tesk.requestsCpu: use tesk.resources.requests.cpu",
    ),
    (
        ("--set", "tesk.requestsMemory=1Gi"),
        "tesk.requestsMemory: use tesk.resources.requests.memory",
    ),
    (
        ("--set", "transfer.wes_base_path=/data"),
        "transfer.wes_base_path: use transfer.wesBasePath",
    ),
    (
        ("--set", "transfer.tes_base_path=/t"),
        "transfer.tes_base_path: use transfer.tesBasePath",
    ),
    (
        ("--set", "transfer.pvc_name=shared"),
        "transfer.pvc_name: use transfer.pvcName",
    ),
    (("--set", "auth.env_subgroup=EBI"), f"auth.env_subgroup: use {NO_GROUPS}"),
    (("--set", "auth.env_basegroup=BASE"), f"auth.env_basegroup: use {NO_GROUPS}"),
    (
        ("--set", "auth.service_info_public=false"),
        "auth.service_info_public: use auth.serviceInfoPublic",
    ),
    (("--set", "auth.client_id=client"), "auth.client_id: use auth.clientId"),
    (
        ("--set", "auth.client_secret=s3cr3t"),
        "auth.client_secret: use nothing (auth.clientSecret",
    ),
    (("--set", "service.node_port=31567"), "service.node_port: use service.nodePort"),
    (
        ("--set", "ftp.classic_ftp_secret=other"),
        "ftp.classic_ftp_secret: use ftp.classicFtpSecret",
    ),
    (("--set", "ftp.netrc_secret=netrc"), "ftp.netrc_secret: use ftp.netrcSecret"),
    (
        ("--set", "ingress.tls_secret_name=tls"),
        "ingress.tls_secret_name: use ingress.tlsSecretName",
    ),
    (
        ("--set", "tesk.securityContext.enabled=false"),
        "tesk.securityContext.enabled: use tesk.podSecurityContext and"
        " tesk.securityContext",
    ),
    (("--set", "transfer.active=true"), "transfer.active: use transfer.enabled"),
    (("--set", "auth.envBasegroup=BASE"), f"auth.envBasegroup: use {NO_GROUPS}"),
    (("--set", "ftp.hostip=10.0.0.1"), "ftp.hostip: use ftp.hostIp"),
    (("--set", "ingress.rules=false"), "ingress.rules: use ingress.enabled"),
    (
        ("--set", "ingress.ingressClassName=nginx"),
        "ingress.ingressClassName: use ingress.className",
    ),
    # The values of tesk-api 2.0.0's access control (chart 0.4.0, and
    # `auth.tokenClients` of `dev` after it), which tesk-api 2.1.0 refuses
    (
        ("--set", "auth.userInfoUri=https://login.example.org/oidc/userinfo"),
        "auth.userInfoUri: use auth.issuers (tesk-api checks tokens against the"
        " issuers' keys; auth.issuers[].userinfoUri only serves claims for the"
        f" decision service) (see {ACCESS_CONTROL_210})",
    ),
    (
        ("--set-json", 'auth.groups={"prefix": "urn:"}'),
        f"auth.groups: use {NO_GROUPS} (see {ACCESS_CONTROL_210})",
    ),
    (("--set", "auth.envSubgroup=CSC"), f"auth.envSubgroup: use {NO_GROUPS}"),
    (("--set", "auth.envBaseGroup=ECP_CLN"), f"auth.envBaseGroup: use {NO_GROUPS}"),
    (
        ("--set", "auth.legacyUserLabels=true"),
        "auth.legacyUserLabels: use nothing (every caller has only the tasks it"
        " created; tasks from before tesk-api 2.1.0 belong to nobody)",
    ),
    (
        ("--set-json", 'auth.claim={"enabled": true}'),
        "auth.claim: use authz.decisionService.claims and the policy of the"
        " decision service",
    ),
    (
        ("--set-json", 'auth.tokenClients={"enabled": true}'),
        "auth.tokenClients: use auth.issuers[].serviceClients",
    ),
    # Chart 0.5.0 and 0.5.1: tesk-api 2.1.0 has no task visibility and
    # refuses its setting
    (
        ("--set", "auth.taskVisibility=owner"),
        f"auth.taskVisibility: use {OWNER_ONLY} (see {NO_TASK_VISIBILITY})",
    ),
]

# Removed keys set to null or empty fail too
REMOVED_EMPTY: list[tuple[tuple[str, ...], str]] = [
    (("--set", "tesk.limitsCpu=null"), "tesk.limitsCpu: use"),
    (("--set", "host_name="), "host_name: use hostName"),
    (("--set", "auth.taskVisibility="), f"auth.taskVisibility: use {OWNER_ONLY}"),
]

STANDARD_LABELS = {
    "app.kubernetes.io/name": "tesk",
    "app.kubernetes.io/instance": "tesk",
    "app.kubernetes.io/version": str(METADATA["appVersion"]),
    "app.kubernetes.io/managed-by": "Helm",
    "helm.sh/chart": f"tesk-{METADATA['version']}",
}

if HELM is None:
    if os.environ.get("REQUIRE_HELM", "").lower() in {"1", "true", "yes"}:
        raise RuntimeError("helm is required (REQUIRE_HELM is set) but not found")
    pytest.skip("helm is not installed", allow_module_level=True)


def test_defaults() -> None:
    """The default values render the API, its RBAC, service and ingress."""
    manifests = render()
    kinds = sorted((m["kind"], m["metadata"]["name"].strip()) for m in manifests)
    assert kinds == [
        ("ConfigMap", "tesk-service-info"),
        ("Deployment", "tesk-api"),
        ("Ingress", "tesk"),
        ("Role", "tesk-taskmaster"),
        ("RoleBinding", "tesk-taskmaster"),
        ("Service", "tesk-api"),
        ("ServiceAccount", "tesk-taskmaster"),
    ]
    variables = env(manifests)
    tesk = VALUES["tesk"]
    # The tag of the API's image is the chart's `appVersion`, pinned by the
    # digest of its image index (`test_api_image_pin`)
    assert tesk["image"]["tag"] == API_TAG
    assert container(manifests)["image"] == f"{tesk['image']['repository']}:{API_TAG}"
    assert "imagePullPolicy" not in container(manifests)
    assert (
        variables["TESK_API_TASKMASTER_IMAGE_NAME"]
        == tesk["taskmaster"]["image"]["repository"]
    )
    assert (
        variables["TESK_API_TASKMASTER_IMAGE_VERSION"]
        == tesk["taskmaster"]["image"]["tag"]
    )
    assert (
        variables["TESK_API_TASKMASTER_FILER_IMAGE_NAME"]
        == tesk["filer"]["image"]["repository"]
    )
    assert (
        variables["TESK_API_TASKMASTER_FILER_IMAGE_VERSION"]
        == tesk["filer"]["image"]["tag"]
    )
    assert variables["SERVER_SERVLET_CONTEXT_PATH"] == "/"
    assert variables["TESK_API_K8S_NAMESPACE"] == NAMESPACE
    assert variables["SPRING_PROFILES_ACTIVE"] == "noauth"
    assert variables["TESK_API_SERVICE_INFO_PUBLIC"] == "true"
    assert variables["OPENAPI_TASKEXECUTIONSERVICE_BASE_PATH"] == "/ga4gh/tes/v1"
    for name in (
        "TESK_API_TASKMASTER_FTP_SECRET_NAME",
        "TESK_API_TASKMASTER_ENVIRONMENT_NETRC_SECRET_NAME",
        "TESK_API_TASKMASTER_ENVIRONMENT_TESK_S3_SECRET_NAME",
        "TESK_API_TASKMASTER_ENVIRONMENT_TRANSFER_PVC_NAME",
        "TESK_API_TASKMASTER_ENVIRONMENT_STORAGE_CLASS_NAME",
    ):
        assert name not in variables
    service = get(manifests, "Service", "tesk-api")["spec"]
    assert service["type"] == "ClusterIP"
    assert service["ports"] == [{"port": 8080}]
    assert find(manifests, "Endpoints", "ftp") is None
    assert find(manifests, "Service", "ftp") is None


def test_taskmaster_role() -> None:
    """The taskmasters' role grants what they need, and no more.

    Taskmasters 0.13.0 and later list the `FailedCreate` events of their
    jobs to end a task whose pods Kubernetes refuses (tesk-core#169), so the
    role grants `list` on events, read-only (#343). The rules are compared
    as a whole, so that any further permission fails the test.
    """
    manifests = render()
    role = get(manifests, "Role", "tesk-taskmaster")
    assert role["rules"] == [
        {"apiGroups": [""], "resources": ["pods"], "verbs": ["list", "patch"]},
        {
            "apiGroups": [""],
            "resources": ["persistentvolumeclaims", "configmaps"],
            "verbs": ["create", "delete", "get"],
        },
        {
            "apiGroups": [""],
            "resources": ["pods/log", "pods/status"],
            "verbs": ["get", "list"],
        },
        {"apiGroups": [""], "resources": ["events"], "verbs": ["list"]},
        {
            "apiGroups": ["batch"],
            "resources": ["jobs"],
            "verbs": ["create", "delete", "get", "list", "patch"],
        },
    ]
    binding = get(manifests, "RoleBinding", "tesk-taskmaster")
    assert binding["roleRef"] == {
        "kind": "Role",
        "name": "tesk-taskmaster",
        "apiGroup": "rbac.authorization.k8s.io",
    }
    assert binding["subjects"] == [
        {"kind": "ServiceAccount", "name": "tesk-taskmaster"}
    ]


def test_default_images() -> None:
    """By default, the chart deploys tesk-api 2.1.1 with tesk-core 0.13.0.

    A matching pair: taskmasters from 0.12.0 on need tesk-api 2.0.0 or later
    (see docs/upgrading.md); tesk-api is pinned by digest.
    """
    manifests = render()
    variables = env(manifests)
    assert container(manifests)["image"].endswith(f":{API_TAG}")
    assert API_TAG.startswith("2.1.1@")
    assert variables["TESK_API_TASKMASTER_IMAGE_VERSION"] == "0.13.0"
    assert variables["TESK_API_TASKMASTER_FILER_IMAGE_VERSION"] == "0.13.0"


def test_port() -> None:
    """The API's port is used by its container, service and ingress."""
    manifests = render("--set", "tesk.port=9000")
    assert container(manifests)["ports"] == [{"containerPort": 9000}]
    service = get(manifests, "Service", "tesk-api")["spec"]
    assert service["ports"] == [{"port": 9000}]
    spec = get(manifests, "Ingress", "tesk")["spec"]
    port = spec["rules"][0]["http"]["paths"][0]["backend"]["service"]["port"]
    assert port == {"number": 9000}


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("--set", "tesk.tesApiBasePath=/tes"), "/tes"),
        (("--set", "tesk.tesApiBasePath="), None),
    ],
)
def test_base_path(args: tuple[str, ...], expected: str | None) -> None:
    """The TES API's base path is passed on, unless it is empty."""
    assert env(render(*args)).get("OPENAPI_TASKEXECUTIONSERVICE_BASE_PATH") == expected


# The endpoints and scopes of the Swagger UI's provider, by value under
# `auth`, and the variable of tesk-api that each sets
PROVIDER = {
    "swaggerOauth.authorizationEndpoint": (
        "TESK_API_SWAGGER_OAUTH_AUTHORIZATION_ENDPOINT"
    ),
    "swaggerOauth.tokenEndpoint": "TESK_API_SWAGGER_OAUTH_TOKEN_ENDPOINT",
    "swaggerOauth.scopes": "TESK_API_SWAGGER_OAUTH_SCOPES",
}
# Valid values of each
PROVIDER_VALUES = {
    "swaggerOauth.authorizationEndpoint": "https://login.example.org/oidc/authorize",
    "swaggerOauth.tokenEndpoint": "https://login.example.org/oidc/token",
    "swaggerOauth.scopes": "openid:Standard openid,entitlements:Groups",
}
ISSUER = "https://login.example.org/oidc/"
DECISION_SERVICE = "https://authz.example.org/access/v1/evaluation"
# tesk-api 2.1.0, the first release with issuers and a decision service,
# which mode auth needs (until it is the chart's `appVersion`)
API_2_1 = ("--set", "tesk.image.tag=2.1.0")
# Mode auth with the tes-authz sidecar (the default): tesk-api 2.1.0 and an
# issuer with an audience
AUTH_SIDECAR = (
    "--set",
    "auth.mode=auth",
    *API_2_1,
    "--set-json",
    f'auth.issuers=[{{"url": "{ISSUER}", "audiences": ["tesk-portal"]}}]',
)
# Mode auth with an external decision service: as `AUTH_SIDECAR`, without
# the sidecar and with the decision service's URL. Most tests of the access
# control's variables use it, as they set the URL
AUTH = (
    *AUTH_SIDECAR,
    "--set",
    "authz.deploy.enabled=false",
    "--set",
    f"authz.decisionService.url={DECISION_SERVICE}",
)
# The variables of the access control of tesk-api 2.1.0: those with these
# prefixes
ACCESS_CONTROL = ("TESK_API_AUTH_", "TESK_API_AUTHZ_")
# The prefixes of the variables of tesk-api 2.0.0 that 2.1.0 refuses
# (`TESK_API_AUTHORISATION_*`) or ignores (the user info endpoint)
OLD_ACCESS_CONTROL = ("TESK_API_AUTHORISATION_", "SECURITY_OAUTH2_")


def is_access_control(name: str) -> bool:
    """Tell whether a variable belongs to the access control of tesk-api 2.1.0.

    Args:
        name: The variable's name.

    Returns:
        Whether it has a prefix of `ACCESS_CONTROL`.
    """
    return name.startswith(ACCESS_CONTROL)


def access_control(variables: dict[str, Any]) -> dict[str, Any]:
    """Get the variables of the access control of tesk-api 2.1.0.

    Args:
        variables: The variables of the API's container.

    Returns:
        Those of `is_access_control`, by name.
    """
    return {name: value for name, value in variables.items() if is_access_control(name)}


# `AUTH` as values
AUTH_VALUES: dict[str, Any] = {
    "tesk": {"image": {"tag": "2.1.0"}},
    "auth": {
        "mode": "auth",
        "issuers": [{"url": ISSUER, "audiences": ["tesk-portal"]}],
    },
    "authz": {
        "deploy": {"enabled": False},
        "decisionService": {"url": DECISION_SERVICE},
    },
}


def merge(base: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """Merge values into others, as Helm merges values files.

    Args:
        base: The values below.
        values: The values on top: maps are merged, anything else (also
            lists and null) replaces the value below.

    Returns:
        A new map with the merged values.
    """
    merged = dict(base)
    for key, value in values.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def auth_values_file(tmp_path: Path, values: dict[str, Any]) -> str:
    """Write a values file with mode auth (`AUTH_VALUES`) and more values.

    A values file rather than `--set` options, as those would replace the
    lists (e.g., `auth.issuers`) of a values file.

    Args:
        tmp_path: A directory for the values file.
        values: The values on top of `AUTH_VALUES` (`merge`).

    Returns:
        The path of the file.
    """
    path = tmp_path / "auth-values.yaml"
    path.write_text(yaml.safe_dump(merge(AUTH_VALUES, values)))
    return str(path)


def render_values(tmp_path: Path, values: dict[str, Any], *args: str) -> list[Manifest]:
    """Render the chart with a values file.

    Args:
        tmp_path: A directory for the values file.
        values: The values.
        args: Further `helm template` arguments.

    Returns:
        The rendered objects.
    """
    path = tmp_path / "values.yaml"
    path.write_text(yaml.safe_dump(values))
    return render("--values", str(path), *args)


def render_auth(tmp_path: Path, values: dict[str, Any], *args: str) -> list[Manifest]:
    """Render the chart with mode auth and more values (`auth_values_file`).

    Args:
        tmp_path: A directory for the values file.
        values: The values on top of `AUTH_VALUES`.
        args: Further `helm template` arguments.

    Returns:
        The rendered objects.
    """
    return render_values(tmp_path, merge(AUTH_VALUES, values), *args)


def test_auth_provider_defaults() -> None:
    """By default, the chart leaves tesk-api's settings of the Swagger UI.

    tesk-api's defaults (of ELIXIR AAI) apply then.
    """
    assert PROVIDER.keys() == PROVIDER_VALUES.keys()
    for args in (("--set", "auth.mode=noauth"), AUTH):
        variables = env(render(*args))
        for variable in PROVIDER.values():
            assert variable not in variables
    for key in PROVIDER:
        *maps, name = key.split(".")
        node = VALUES["auth"]
        for part in maps:
            node = node[part]
        assert node[name] == "", key


@pytest.mark.parametrize("mode", [("--set", "auth.mode=noauth"), AUTH])
@pytest.mark.parametrize("key", list(PROVIDER))
def test_auth_provider(key: str, mode: tuple[str, ...]) -> None:
    """Each setting of the Swagger UI is passed on as it is, when set.

    Args:
        key: The value under `auth`.
        mode: `helm template` arguments of `auth.mode`.
    """
    value = PROVIDER_VALUES[key]
    # `--set` separates values by commas
    escaped = value.replace(",", "\\,")
    variables = env(render(*mode, "--set-string", f"auth.{key}={escaped}"))
    assert variables[PROVIDER[key]] == value
    others = set(PROVIDER.values()) - {PROVIDER[key]}
    assert not others & set(variables)


def test_auth_provider_all(tmp_path: Path) -> None:
    """All settings of the Swagger UI together, from a values file.

    Args:
        tmp_path: A directory for the values file.
    """
    values: dict[str, Any] = {"auth": {}}
    for key, value in PROVIDER_VALUES.items():
        *maps, name = key.split(".")
        node = values["auth"]
        for part in maps:
            node = node.setdefault(part, {})
        node[name] = value
    variables = env(render_values(tmp_path, values))
    for key, variable in PROVIDER.items():
        assert variables[variable] == PROVIDER_VALUES[key]


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "auth.swaggerOauth=null"),
        ("--set", "auth.swaggerOauth.scopes=null"),
    ],
)
def test_auth_provider_null(args: tuple[str, ...]) -> None:
    """Null maps and values leave tesk-api's defaults too.

    Args:
        args: More `helm template` arguments.
    """
    variables = env(render(*args))
    for variable in PROVIDER.values():
        assert variable not in variables


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "auth.swaggerOauth.authorizationEndpoint=/oidc/authorize"),
        ("--set", "auth.swaggerOauth.tokenEndpoint=https://"),
        ("--set-json", "auth.swaggerOauth=true"),
        ("--set-json", 'auth.swaggerOauth.scopes=["openid"]'),
    ],
)
def test_auth_provider_invalid(args: tuple[str, ...]) -> None:
    """The schema rejects endpoints that aren't HTTP(S) URLs, and wrong types.

    Args:
        args: More `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "values don't meet the specifications of the schema" in error.value.stderr


def test_auth_defaults() -> None:
    """By default (mode noauth), no variable of the access control is set.

    Neither of tesk-api 2.1.0, which refuses the decision service's settings
    with noauth, nor of 2.0.0 (the group model), which 2.1.0 refuses in any
    mode. The decision service gets the claim `eduperson_entitlement` by
    default (TESK#345), which matters with mode auth only.
    """
    manifests = render()
    variables = env(manifests)
    assert variables["SPRING_PROFILES_ACTIVE"] == "noauth"
    assert not [name for name in variables if is_access_control(name)]
    assert not [
        name
        for name in variables
        if name.startswith(OLD_ACCESS_CONTROL) and not is_access_control(name)
    ]
    assert VALUES["auth"]["issuers"] == []
    assert VALUES["authz"]["decisionService"]["url"] == ""
    assert VALUES["authz"]["decisionService"]["claims"] == ["eduperson_entitlement"]
    mounts = container(manifests)["volumeMounts"]
    assert [mount["name"] for mount in mounts] == ["service-info"]


def test_auth_minimal() -> None:
    """With mode auth, an issuer with an audience and a decision service."""
    variables = env(render(*AUTH))
    assert variables["SPRING_PROFILES_ACTIVE"] == "auth"
    assert access_control(variables) == {
        "TESK_API_AUTH_ISSUERS_0_URL": ISSUER,
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_0": "tesk-portal",
        "TESK_API_AUTHZ_DECISIONSERVICE_URL": DECISION_SERVICE,
        "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_0": "eduperson_entitlement",
    }
    assert not [
        name
        for name in variables
        if name.startswith(OLD_ACCESS_CONTROL) and not is_access_control(name)
    ]


# Every value of the access control, each different from tesk-api's
# default, and the variables that they set
AUTH_ALL: dict[str, Any] = {
    "tesk": {"image": {"tag": "2.1.0"}},
    "auth": {
        "mode": "auth",
        "issuers": [
            {
                "url": "https://login.aai.lifescience-ri.eu/oidc/",
                "jwksUri": "https://login.aai.lifescience-ri.eu/oidc/jwk",
                "userinfoUri": "https://login.aai.lifescience-ri.eu/oidc/userinfo",
                "clientClaim": "azp",
                "audiences": ["my-portal", "my-swagger-ui"],
                "serviceClients": [
                    {"clientId": "my-gateway"},
                    {"clientId": "my-smoke-tests", "allowAnyAudience": True},
                    {"clientId": "other", "allowAnyAudience": False},
                ],
            },
            {
                "url": "http://localhost:8180/realms/tes",
                "serviceClients": [{"clientId": "local-gateway"}],
            },
        ],
        "algorithms": ["RS256", "PS256", "ES384"],
        "requireAccessTokenType": False,
        "clockSkewSeconds": 30,
        "maxTokenAgeSeconds": 3600,
        "timeoutSeconds": 5,
        "tokenValidator": "jwt",
    },
    "authz": {
        "deploy": {"enabled": False},
        "decisionService": {
            "url": "http://127.0.0.1:8181/access/v1/evaluation",
            "timeoutSeconds": 3,
            "claims": ["eduperson_entitlement", "groups"],
            "credentialSecret": {"name": "tes-authz-credential"},
        },
        "operations": ["create", "get"],
        "failure": {"get": "open", "list": "closed"},
    },
}
AUTH_ALL_VARIABLES = {
    "TESK_API_AUTH_ISSUERS_0_URL": "https://login.aai.lifescience-ri.eu/oidc/",
    "TESK_API_AUTH_ISSUERS_0_JWKSURI": "https://login.aai.lifescience-ri.eu/oidc/jwk",
    "TESK_API_AUTH_ISSUERS_0_USERINFOURI": (
        "https://login.aai.lifescience-ri.eu/oidc/userinfo"
    ),
    "TESK_API_AUTH_ISSUERS_0_CLIENTCLAIM": "azp",
    "TESK_API_AUTH_ISSUERS_0_AUDIENCES_0": "my-portal",
    "TESK_API_AUTH_ISSUERS_0_AUDIENCES_1": "my-swagger-ui",
    "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_0_CLIENTID": "my-gateway",
    "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_1_CLIENTID": "my-smoke-tests",
    "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_1_ALLOWANYAUDIENCE": "true",
    "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_2_CLIENTID": "other",
    "TESK_API_AUTH_ISSUERS_1_URL": "http://localhost:8180/realms/tes",
    "TESK_API_AUTH_ISSUERS_1_SERVICECLIENTS_0_CLIENTID": "local-gateway",
    "TESK_API_AUTH_ALGORITHMS_0": "RS256",
    "TESK_API_AUTH_ALGORITHMS_1": "PS256",
    "TESK_API_AUTH_ALGORITHMS_2": "ES384",
    "TESK_API_AUTH_REQUIRE_ACCESS_TOKEN_TYPE": "false",
    "TESK_API_AUTH_CLOCK_SKEW_SECONDS": "30",
    "TESK_API_AUTH_MAX_TOKEN_AGE_SECONDS": "3600",
    "TESK_API_AUTH_TIMEOUT_SECONDS": "5",
    "TESK_API_AUTH_TOKEN_VALIDATOR": "jwt",
    "TESK_API_AUTHZ_DECISIONSERVICE_URL": "http://127.0.0.1:8181/access/v1/evaluation",
    "TESK_API_AUTHZ_DECISIONSERVICE_TIMEOUT": "3",
    "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_0": "eduperson_entitlement",
    "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_1": "groups",
    "TESK_API_AUTHZ_DECISIONSERVICE_CREDENTIALFILE": "/etc/tesk/authz/credential",
    "TESK_API_AUTHZ_OPERATIONS_0": "create",
    "TESK_API_AUTHZ_OPERATIONS_1": "get",
    "TESK_API_AUTHZ_FAILURE_GET": "open",
    "TESK_API_AUTHZ_FAILURE_LIST": "closed",
}


def test_auth_all(tmp_path: Path) -> None:
    """Every value of the access control, from a values file.

    The same values started tesk-api `dev` (2.1.0) in a container (see the
    pull request of TESK#344), which checks them at startup.

    Args:
        tmp_path: A directory for the values file.
    """
    manifests = render_values(tmp_path, AUTH_ALL)
    variables = env(manifests)
    assert access_control(variables) == AUTH_ALL_VARIABLES
    # Rendered as strings, as Kubernetes requires
    for var in container(manifests)["env"]:
        if "value" in var:
            assert isinstance(var["value"], str), var
    assert {
        "name": "authz-credential",
        "mountPath": "/etc/tesk/authz",
        "readOnly": True,
    } in container(manifests)["volumeMounts"]
    volumes = deployment(manifests)["spec"]["template"]["spec"]["volumes"]
    assert {
        "name": "authz-credential",
        "secret": {
            "secretName": "tes-authz-credential",
            "items": [{"key": "credential", "path": "credential"}],
        },
    } in volumes


@pytest.mark.parametrize(
    ("secret", "key"),
    [
        ({"name": "authz", "key": "token"}, "token"),
        ({"name": " authz ", "key": None}, "credential"),
        ({"name": "authz", "key": ""}, "credential"),
    ],
)
def test_authz_credential(secret: dict[str, Any], key: str, tmp_path: Path) -> None:
    """The decision service's credential is mounted from the Secret's key.

    Never passed as a variable: tesk-api reads it from the file.

    Args:
        secret: `authz.decisionService.credentialSecret`.
        key: The key of the Secret that is mounted.
        tmp_path: A directory for the values file.
    """
    values = {"authz": {"decisionService": {"credentialSecret": secret}}}
    manifests = render_auth(tmp_path, values)
    variables = env(manifests)
    path = variables["TESK_API_AUTHZ_DECISIONSERVICE_CREDENTIALFILE"]
    assert path == "/etc/tesk/authz/credential"
    volumes = deployment(manifests)["spec"]["template"]["spec"]["volumes"]
    volume = next(v for v in volumes if v["name"] == "authz-credential")
    assert volume["secret"] == {
        "secretName": "authz",
        "items": [{"key": key, "path": "credential"}],
    }


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--set", "authz.decisionService.credentialSecret.name="),
        ("--set", "authz.decisionService.credentialSecret=null"),
    ],
)
def test_authz_credential_none(args: tuple[str, ...]) -> None:
    """Without a Secret, no credential, neither mounted nor as a file name.

    Args:
        args: More `helm template` arguments.
    """
    manifests = render(*AUTH, *args)
    assert "TESK_API_AUTHZ_DECISIONSERVICE_CREDENTIALFILE" not in env(manifests)
    names = [m["name"] for m in container(manifests)["volumeMounts"]]
    assert "authz-credential" not in names


def test_authz_credential_noauth() -> None:
    """With mode noauth, the credential isn't mounted."""
    manifests = render("--set", "authz.decisionService.credentialSecret.name=authz")
    names = [m["name"] for m in container(manifests)["volumeMounts"]]
    assert names == ["service-info"]
    assert not access_control(env(manifests))


# The tes-authz sidecar's URL, policy data and container with the defaults:
# the image is tes-authz 0.1.0, pinned by the digest of its image index
# (verified with cosign and `gh attestation verify` as in tes-authz's
# docs/image.md: signed by its release workflow at refs/tags/v0.1.0)
SIDECAR_TAG = (
    "0.1.0@sha256:ca01827d9861c9025d381cebc71fdcb105ee876502b1e1a4aaceb365e148fef0"
)
SIDECAR_URL = "http://127.0.0.1:8090/access/v1/evaluation"
SIDECAR_HEALTH = (
    "import urllib.request as u; [u.urlopen(f'http://127.0.0.1:{p}/health',"
    " timeout=2) for p in (8090, 8181)]"
)


def policy_data(manifests: list[Manifest]) -> Any:
    """Get the policy data of the tes-authz sidecar.

    Args:
        manifests: The rendered objects.

    Returns:
        The data, parsed from the ConfigMap's `data.json`.
    """
    configmap = get(manifests, "ConfigMap", "tesk-authz-policy")
    return json.loads(configmap["data"]["data.json"])


def test_authz_sidecar_defaults() -> None:
    """With mode auth, tes-authz runs as a sidecar of the API by default.

    tesk-api gets the sidecar's loopback URL; the sidecar listens on the
    loopback only, with its policy data from a ConfigMap, restricted
    security context, resources with limits and probes from inside the
    container (TESK#345).
    """
    assert VALUES["authz"]["deploy"]["enabled"] is True
    assert VALUES["authz"]["deploy"]["image"] == {
        "repository": "docker.io/elixircloud/tes-authz",
        "tag": SIDECAR_TAG,
        "pullPolicy": "",
    }
    assert VALUES["authz"]["policy"] == {
        "entitlementClaim": "eduperson_entitlement",
        "createEntitlements": [],
        "imagePrefixes": [],
    }
    manifests = render(*AUTH_SIDECAR)
    assert access_control(env(manifests)) == {
        "TESK_API_AUTH_ISSUERS_0_URL": ISSUER,
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_0": "tesk-portal",
        "TESK_API_AUTHZ_DECISIONSERVICE_URL": SIDECAR_URL,
        "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_0": "eduperson_entitlement",
    }
    probe = {"exec": {"command": ["python", "-c", SIDECAR_HEALTH]}, "timeoutSeconds": 5}
    assert sidecar(manifests) == {
        "name": "tes-authz",
        "image": f"docker.io/elixircloud/tes-authz:{SIDECAR_TAG}",
        "env": [
            {"name": "TES_AUTHZ_HOST", "value": "127.0.0.1"},
            {"name": "TES_AUTHZ_PORT", "value": "8090"},
            {"name": "TES_AUTHZ_OPA_PORT", "value": "8181"},
            {"name": "SHIM_BASE_URL", "value": "http://127.0.0.1:8090"},
        ],
        "resources": {
            "limits": {"cpu": "500m", "memory": "384Mi"},
            "requests": {"cpu": "100m", "memory": "128Mi"},
        },
        "securityContext": {
            "allowPrivilegeEscalation": False,
            "readOnlyRootFilesystem": True,
            "capabilities": {"drop": ["ALL"]},
        },
        "startupProbe": {**probe, "periodSeconds": 2, "failureThreshold": 30},
        "livenessProbe": {**probe, "periodSeconds": 20, "failureThreshold": 3},
        "volumeMounts": [
            {"name": "authz-policy", "mountPath": "/etc/tes-authz", "readOnly": True},
            {
                "name": "authz-no-token",
                "mountPath": "/var/run/secrets/kubernetes.io/serviceaccount",
                "readOnly": True,
            },
        ],
    }
    pod = deployment(manifests)["spec"]["template"]
    assert {
        "name": "authz-policy",
        "configMap": {"name": "tesk-authz-policy"},
    } in pod["spec"]["volumes"]
    assert {"name": "authz-no-token", "emptyDir": {}} in pod["spec"]["volumes"]
    configmap = get(manifests, "ConfigMap", "tesk-authz-policy")
    # Of the data as the template renders it, without the newline at the
    # end of the YAML block
    data = configmap["data"]["data.json"].removesuffix("\n")
    checksum = hashlib.sha256(data.encode()).hexdigest()
    assert pod["metadata"]["annotations"]["checksum/authz-policy"] == checksum
    assert policy_data(manifests) == {
        "entitlement_claim": "eduperson_entitlement",
        "members": {"values": [], "prefixes": []},
        "service_clients": [],
        "image_prefixes": [],
        "services": ["uk.ac.ebi.tsc.tesk"],
    }


@pytest.mark.parametrize("args", [(), ("--set", "auth.mode=noauth"), AUTH])
def test_authz_no_sidecar(args: tuple[str, ...]) -> None:
    """Without mode auth, or with an external decision service, no sidecar.

    Neither the container nor its policy data; with an external one,
    tesk-api gets its URL (which the chart requires then, see
    `test_auth_incomplete`).

    Args:
        args: `helm template` arguments.
    """
    manifests = render(*args)
    assert sidecar(manifests) is None
    assert find(manifests, "ConfigMap", "tesk-authz-policy") is None
    pod = deployment(manifests)["spec"]["template"]
    assert "checksum/authz-policy" not in pod["metadata"].get("annotations", {})
    assert "authz-policy" not in [v["name"] for v in pod["spec"]["volumes"]]
    url = env(manifests).get("TESK_API_AUTHZ_DECISIONSERVICE_URL")
    assert url == (DECISION_SERVICE if args == AUTH else None)


def test_authz_policy_data(tmp_path: Path) -> None:
    """The policy data come from `authz.policy`, the issuers and the service info.

    Entitlements are exact values (no prefixes); every service client of
    every issuer is listed with its issuer (tes-authz#36 format), trimmed
    as tesk-api trims them, also those that accept any audience; the
    service is the service info's ID, which tesk-api sends as `service_id`.

    Args:
        tmp_path: A directory for the values file.
    """
    values = {
        "auth": {
            "issuers": [
                {
                    "url": "https://login.aai.lifescience-ri.eu/oidc/",
                    "audiences": ["my-portal"],
                    "serviceClients": [
                        {"clientId": " my-gateway "},
                        {"clientId": 12345, "allowAnyAudience": True},
                    ],
                },
                {"url": ISSUER, "audiences": ["other-portal"]},
                {
                    "url": "http://localhost:8180/realms/tes",
                    "serviceClients": [{"clientId": "local-gateway"}],
                },
            ],
        },
        "authz": {
            "deploy": {"enabled": True},
            "decisionService": {"url": "", "claims": ["groups", "entitlements"]},
            "policy": {
                "entitlementClaim": "entitlements",
                "createEntitlements": [
                    "urn:geant:lifescience-ri.eu:group:my-vo#login.aai.lifescience-ri.eu",
                    " urn:other ",
                ],
                "imagePrefixes": ["docker.io/library/", "ghcr.io/my-org/"],
            },
        },
        "serviceInfo": {"id": "org.example.tes"},
    }
    manifests = render_auth(tmp_path, values)
    assert policy_data(manifests) == {
        "entitlement_claim": "entitlements",
        "members": {
            "values": [
                "urn:geant:lifescience-ri.eu:group:my-vo#login.aai.lifescience-ri.eu",
                "urn:other",
            ],
            "prefixes": [],
        },
        "service_clients": [
            {
                "iss": "https://login.aai.lifescience-ri.eu/oidc/",
                "client_id": "my-gateway",
            },
            {"iss": "https://login.aai.lifescience-ri.eu/oidc/", "client_id": "12345"},
            {"iss": "http://localhost:8180/realms/tes", "client_id": "local-gateway"},
        ],
        "image_prefixes": ["docker.io/library/", "ghcr.io/my-org/"],
        "services": ["org.example.tes"],
    }
    variables = env(manifests)
    assert variables["TESK_API_AUTHZ_DECISIONSERVICE_URL"] == SIDECAR_URL
    assert variables["TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_0_CLIENTID"] == (
        "my-gateway"
    )


def test_authz_policy_reference_format() -> None:
    """The policy data have the keys of tes-authz's reference policy data.

    The same keys as `service/reference-policy.json` of tes-authz 0.1.0
    (copied here), so that its policy reads them.
    """
    reference: dict[str, Any] = {
        "entitlement_claim": "eduperson_entitlement",
        "members": {
            "values": [
                "urn:geant:lifescience-ri.eu:group:example-vo#login.aai.lifescience-ri.eu"
            ],
            "prefixes": ["urn:geant:lifescience-ri.eu:group:example-vo:"],
        },
        "service_clients": [
            {"iss": "https://login.example.org/oidc/", "client_id": "example-client"}
        ],
        "image_prefixes": ["docker.io/library/", "ghcr.io/elixir-cloud-aai/"],
        "services": ["tes-authz-test"],
    }
    data = policy_data(
        render(
            *AUTH_SIDECAR,
            "--set-json",
            'auth.issuers[0].serviceClients=[{"clientId": "gw"}]',
        )
    )
    assert data.keys() == reference.keys()
    assert data["members"].keys() == reference["members"].keys()
    assert data["service_clients"][0].keys() == reference["service_clients"][0].keys()
    # Of the same types, down to the items of the lists
    for key, value in reference.items():
        assert type(data[key]) is type(value)
    for key in ("values", "prefixes"):
        assert isinstance(data["members"][key], list)
    for key in ("iss", "client_id"):
        assert isinstance(data["service_clients"][0][key], str)
    assert all(isinstance(s, str) for s in data["services"])


@pytest.mark.parametrize(
    ("args", "image", "pull_policy"),
    [
        (
            ("--set", "authz.deploy.image.tag=0.2.0@sha256:" + "b" * 64),
            "docker.io/elixircloud/tes-authz:0.2.0@sha256:" + "b" * 64,
            None,
        ),
        (
            (
                "--set",
                "authz.deploy.image.repository=registry.example.org/tes-authz",
                "--set",
                "authz.deploy.image.tag=ci",
                "--set",
                "authz.deploy.image.pullPolicy=Never",
            ),
            "registry.example.org/tes-authz:ci",
            "Never",
        ),
    ],
)
def test_authz_sidecar_image(
    args: tuple[str, ...], image: str, pull_policy: str | None
) -> None:
    """The sidecar's image comes from the values, also with a digest.

    Args:
        args: `helm template` arguments.
        image: The expected image.
        pull_policy: The expected pull policy, if any.
    """
    container_ = sidecar(render(*AUTH_SIDECAR, *args))
    assert container_ is not None
    assert container_["image"] == image
    assert container_.get("imagePullPolicy") == pull_policy


def test_authz_sidecar_ports() -> None:
    """Other ports change the sidecar's settings, URL and probes."""
    manifests = render(
        *AUTH_SIDECAR,
        "--set",
        "authz.deploy.port=9090",
        "--set-string",
        "authz.deploy.opaPort=9191",
    )
    container_ = sidecar(manifests)
    assert container_ is not None
    variables = {var["name"]: var["value"] for var in container_["env"]}
    assert variables["TES_AUTHZ_PORT"] == "9090"
    assert variables["TES_AUTHZ_OPA_PORT"] == "9191"
    assert variables["SHIM_BASE_URL"] == "http://127.0.0.1:9090"
    assert "for p in (9090, 9191)" in container_["livenessProbe"]["exec"]["command"][2]
    assert env(manifests)["TESK_API_AUTHZ_DECISIONSERVICE_URL"] == (
        "http://127.0.0.1:9090/access/v1/evaluation"
    )


def test_authz_sidecar_security_context_resources() -> None:
    """The sidecar's security context and resources merge with the defaults.

    null removes a field (e.g., on clusters that need a writable root file
    system), or the whole context.
    """
    container_ = sidecar(
        render(
            *AUTH_SIDECAR,
            "--set",
            "authz.deploy.securityContext.readOnlyRootFilesystem=null",
            "--set",
            "authz.deploy.securityContext.runAsUser=65534",
            "--set",
            "authz.deploy.resources.limits.cpu=1",
        )
    )
    assert container_ is not None
    assert container_["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
        "runAsUser": 65534,
    }
    assert container_["resources"]["limits"] == {"cpu": 1, "memory": "384Mi"}
    container_ = sidecar(
        render(
            *AUTH_SIDECAR,
            "--set",
            "authz.deploy.securityContext=null",
            "--set",
            "authz.deploy.resources=null",
        )
    )
    assert container_ is not None
    assert "securityContext" not in container_
    assert "resources" not in container_


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (
            {"authz": {"decisionService": {"url": DECISION_SERVICE}}},
            "authz.decisionService.url is set, but the chart runs tes-authz as a"
            " sidecar (authz.deploy.enabled)",
        ),
        (
            {"authz": {"decisionService": {"credentialSecret": {"name": "authz"}}}},
            "authz.decisionService.credentialSecret is set, but the chart runs"
            " tes-authz as a sidecar",
        ),
        (
            {"authz": {"deploy": {"port": 8080}}},
            "authz.deploy.port is 8080, the API's port (tesk.port)",
        ),
        (
            {"authz": {"deploy": {"opaPort": 8080}}},
            "authz.deploy.opaPort is 8080, the API's port (tesk.port)",
        ),
        (
            {"authz": {"deploy": {"port": 8181}}},
            "authz.deploy.port and authz.deploy.opaPort are both 8181",
        ),
        (
            {"authz": {"deploy": {"image": {"tag": ""}}}},
            "authz.deploy.image.tag must be set",
        ),
        (
            {"authz": {"policy": {"createEntitlements": ["urn:a b"]}}},
            "authz.policy.createEntitlements[0] must be non-blank printable ASCII"
            " without spaces",
        ),
        (
            {
                "auth": {
                    "issuers": [
                        {"url": ISSUER, "serviceClients": [{"clientId": "my gw"}]}
                    ]
                }
            },
            "auth.issuers[0].serviceClients[0].clientId must be non-blank"
            " printable ASCII without spaces",
        ),
        (
            {
                "authz": {
                    "decisionService": {"claims": ["groups"]},
                    "policy": {"createEntitlements": ["urn:a"]},
                }
            },
            "authz.policy.entitlementClaim eduperson_entitlement must be one of"
            " authz.decisionService.claims (groups)",
        ),
        (
            {
                "authz": {
                    "decisionService": {"claims": []},
                    "policy": {"createEntitlements": ["urn:a"]},
                }
            },
            "authz.policy.entitlementClaim eduperson_entitlement must be one of"
            " authz.decisionService.claims ()",
        ),
        (
            {"serviceInfo": {"id": " org.example.tes"}},
            "serviceInfo.id has spaces around it",
        ),
        # With a service info of the operator's own, the chart's isn't
        # rendered, so only the policy data check the ID
        (
            {"serviceInfo": {"existingConfigMap": "my-info", "id": None}},
            "serviceInfo.id must be non-blank printable ASCII",
        ),
        (
            {
                "serviceInfo": {
                    "existingConfigMap": "my-info",
                    "id": 12345678901234567890,
                }
            },
            "serviceInfo.id is a number too large to be exact",
        ),
    ],
)
def test_authz_sidecar_invalid(
    values: dict[str, Any], message: str, tmp_path: Path
) -> None:
    """The chart fails on values that the sidecar can't run with.

    The URL and credential of an external decision service, ports that the
    pod already uses, and policy data that tes-authz would refuse or that
    no caller could match.

    Args:
        values: Values on top of mode auth with the sidecar.
        message: The expected error.
        tmp_path: A directory for the values file.
    """
    sidecar_values = merge(
        AUTH_VALUES,
        {"authz": {"deploy": {"enabled": True}, "decisionService": {"url": ""}}},
    )
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_values(tmp_path, merge(sidecar_values, values))
    assert message in error.value.stderr


@pytest.mark.parametrize("key", ["createEntitlements", "imagePrefixes"])
def test_authz_policy_external(key: str, tmp_path: Path) -> None:
    """With an external decision service, the sidecar's policy data fail.

    They would have no effect; the external service has its own policy.

    Args:
        key: The key of `authz.policy`.
        tmp_path: A directory for the values file.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_auth(tmp_path, {"authz": {"policy": {key: ["urn:a"]}}})
    assert f"authz.policy.{key} is set, but the chart runs no tes-authz sidecar" in (
        error.value.stderr
    )


def test_authz_policy_noauth() -> None:
    """With mode noauth, the sidecar's values are ignored, as all of `authz`."""
    manifests = render(
        "--set-json",
        'authz.policy.createEntitlements=["urn:a"]',
        "--set",
        "authz.deploy.port=8080",
    )
    assert sidecar(manifests) is None
    assert find(manifests, "ConfigMap", "tesk-authz-policy") is None


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), True),
        (("--set-json", 'authz.policy.createEntitlements=["urn:a"]'), False),
        (
            ("--set-json", 'auth.issuers[0].serviceClients=[{"clientId": "gw"}]'),
            False,
        ),
        (
            (
                "--set",
                "authz.deploy.enabled=false",
                "--set",
                "authz.decisionService.url=" + DECISION_SERVICE,
            ),
            False,
        ),
    ],
)
def test_notes_authz_nobody(
    args: tuple[str, ...], warned: bool, tmp_path: Path
) -> None:
    """The notes warn if the sidecar's policy data let nobody create tasks.

    Args:
        args: `helm template` arguments on top of mode auth with the sidecar.
        warned: Whether the notes warn.
        tmp_path: A directory for a copy of the chart.
    """
    text = notes(*AUTH_SIDECAR, *args, tmp_path=tmp_path)
    assert ("lets nobody create\ntasks" in text) is warned


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), False),
        (("--set", "serviceInfo.existingConfigMap=my-info"), True),
        (
            (
                "--set",
                "serviceInfo.existingConfigMap=my-info",
                "--set",
                "serviceInfo.id=org.example.tes",
            ),
            False,
        ),
        (
            (
                "--set",
                "serviceInfo.existingConfigMap=my-info",
                "--set",
                "authz.deploy.enabled=false",
                "--set",
                "authz.decisionService.url=" + DECISION_SERVICE,
            ),
            False,
        ),
    ],
)
def test_notes_authz_existing_service_info(
    args: tuple[str, ...], warned: bool, tmp_path: Path
) -> None:
    """The notes warn if the sidecar may not know the service's ID.

    With a service info of the operator's own (`existingConfigMap`), the
    sidecar's policy data still take the ID from `serviceInfo.id`; while it
    is the chart's default, it is likely not the ID that tesk-api sends.

    Args:
        args: `helm template` arguments on top of mode auth with the sidecar.
        warned: Whether the notes warn.
        tmp_path: A directory for a copy of the chart.
    """
    text = notes(*AUTH_SIDECAR, *args, tmp_path=tmp_path)
    assert ("serviceInfo.id is the chart's default, but" in text) is warned


def test_authz_null(tmp_path: Path) -> None:
    """With `authz: null`, the chart fails with a message, not a crash.

    Helm then drops the chart's defaults of `authz` too, so the sidecar has
    no image; the templates must not fail on the missing maps first.

    Args:
        tmp_path: A directory for a copy of the chart.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*AUTH_SIDECAR, "--set", "authz=null")
    assert "authz.deploy.image.tag must be set" in error.value.stderr
    assert "nil pointer" not in error.value.stderr
    with pytest.raises(subprocess.CalledProcessError) as error:
        notes(*AUTH_SIDECAR, "--set", "authz=null", tmp_path=tmp_path)
    assert "nil pointer" not in error.value.stderr


def test_auth_values_as_text(tmp_path: Path) -> None:
    """IDs that YAML reads as numbers or booleans are passed on as text.

    Whole numbers from values files keep their digits, not scientific
    notation; trimmed; blank optional values are left out.

    Args:
        tmp_path: A directory for the values file.
    """
    path = tmp_path / "values.yaml"
    path.write_text(
        "tesk:\n"
        "  image:\n"
        "    tag: 2.1.0\n"
        "auth:\n"
        "  mode: auth\n"
        "  issuers:\n"
        "    - url: https://login.example.org/oidc/\n"
        "      jwksUri: ''\n"
        "      clientClaim: '  '\n"
        "      audiences: [12345678, ' portal ', 'yes']\n"
        "      serviceClients:\n"
        "        - clientId: 0\n"
        "        - clientId: true\n"
        "  tokenValidator: ''\n"
        "authz:\n"
        "  deploy:\n"
        "    enabled: false\n"
        "  decisionService:\n"
        f"    url: {DECISION_SERVICE}\n"
        "    claims: [' entitlements ']\n"
    )
    variables = access_control(env(render("--values", str(path))))
    assert variables == {
        "TESK_API_AUTH_ISSUERS_0_URL": ISSUER,
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_0": "12345678",
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_1": "portal",
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_2": "yes",
        "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_0_CLIENTID": "0",
        "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_1_CLIENTID": "true",
        "TESK_API_AUTHZ_DECISIONSERVICE_URL": DECISION_SERVICE,
        "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_0": "entitlements",
    }


def test_auth_number_too_large(tmp_path: Path) -> None:
    """A client ID that is a number too large to be exact fails.

    Args:
        tmp_path: A directory for the values file.
    """
    path = tmp_path / "values.yaml"
    path.write_text(
        "auth:\n"
        "  issuers:\n"
        "    - url: https://login.example.org/oidc/\n"
        "      serviceClients:\n"
        "        - clientId: 12345678901234567890\n"
    )
    # The values file replaces the issuers of `AUTH_VALUES`
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--values", auth_values_file(tmp_path, {}), "--values", str(path))
    assert "auth.issuers[0].serviceClients[0].clientId is a number too large" in (
        error.value.stderr
    )


@pytest.mark.parametrize(
    ("args", "variable", "expected"),
    [
        (
            ("--set", "auth.clockSkewSeconds=0"),
            "TESK_API_AUTH_CLOCK_SKEW_SECONDS",
            "0",
        ),
        (
            ("--set-string", "auth.clockSkewSeconds=030"),
            "TESK_API_AUTH_CLOCK_SKEW_SECONDS",
            "30",
        ),
        (
            ("--set", "auth.maxTokenAgeSeconds=2147483647"),
            "TESK_API_AUTH_MAX_TOKEN_AGE_SECONDS",
            "2147483647",
        ),
        (("--set", "auth.timeoutSeconds=60"), "TESK_API_AUTH_TIMEOUT_SECONDS", "60"),
        (
            ("--set-string", "authz.decisionService.timeoutSeconds=1"),
            "TESK_API_AUTHZ_DECISIONSERVICE_TIMEOUT",
            "1",
        ),
        (("--set", "auth.timeoutSeconds=null"), "TESK_API_AUTH_TIMEOUT_SECONDS", None),
        (
            ("--set-string", "auth.timeoutSeconds="),
            "TESK_API_AUTH_TIMEOUT_SECONDS",
            None,
        ),
        (
            ("--set", "auth.requireAccessTokenType=false"),
            "TESK_API_AUTH_REQUIRE_ACCESS_TOKEN_TYPE",
            "false",
        ),
        (
            ("--set-string", "auth.requireAccessTokenType=true"),
            "TESK_API_AUTH_REQUIRE_ACCESS_TOKEN_TYPE",
            "true",
        ),
        (
            ("--set", "auth.requireAccessTokenType=null"),
            "TESK_API_AUTH_REQUIRE_ACCESS_TOKEN_TYPE",
            None,
        ),
    ],
)
def test_auth_settings(
    args: tuple[str, ...], variable: str, expected: str | None
) -> None:
    """Settings of the token validation and the decision service.

    Whole numbers lose leading zeros; null and empty leave tesk-api's
    defaults.

    Args:
        args: More `helm template` arguments.
        variable: The variable of tesk-api.
        expected: Its value, or `None` if it isn't set.
    """
    assert env(render(*AUTH, *args)).get(variable) == expected


def test_auth_whole_numbers_values_file(tmp_path: Path) -> None:
    """Whole numbers from a values file (floats in Helm) are integers.

    Args:
        tmp_path: A directory for the values file.
    """
    values = {
        "auth": {"maxTokenAgeSeconds": 12345678, "timeoutSeconds": 10},
        "authz": {"decisionService": {"timeoutSeconds": 2}},
    }
    variables = env(render_auth(tmp_path, values))
    assert {
        name: variables[name]
        for name in (
            "TESK_API_AUTH_MAX_TOKEN_AGE_SECONDS",
            "TESK_API_AUTH_TIMEOUT_SECONDS",
            "TESK_API_AUTHZ_DECISIONSERVICE_TIMEOUT",
        )
    } == {
        "TESK_API_AUTH_MAX_TOKEN_AGE_SECONDS": "12345678",
        "TESK_API_AUTH_TIMEOUT_SECONDS": "10",
        "TESK_API_AUTHZ_DECISIONSERVICE_TIMEOUT": "2",
    }


@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        (
            "auth.timeoutSeconds",
            "61",
            "auth.timeoutSeconds must be a whole number from 1 to 60",
        ),
        ("auth.timeoutSeconds", "0", "from 1 to 60"),
        (
            "auth.maxTokenAgeSeconds",
            "0",
            "auth.maxTokenAgeSeconds must be a whole number from 1",
        ),
        ("auth.clockSkewSeconds", "2147483648", "from 0 to 2147483647"),
        ("auth.clockSkewSeconds", "99999999999", "from 0 to 2147483647"),
        (
            "authz.decisionService.timeoutSeconds",
            "61",
            "authz.decisionService.timeoutSeconds must be a whole number from 1 to 60",
        ),
    ],
)
def test_auth_whole_numbers_out_of_range(key: str, value: str, message: str) -> None:
    """Numbers out of tesk-api's range fail, also as strings of digits.

    Args:
        key: The value.
        value: Its value, as a string (which the schema lets through).
        message: Part of the error.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*AUTH, "--set-string", f"{key}={value}")
    assert message in error.value.stderr


@pytest.mark.parametrize(
    ("tag", "refused"),
    [
        ("2.0.0", True),
        ("v2.0.1", True),
        ("2.1.0-rc.1", False),
        ("2.1.0", False),
        ("2.2.0", False),
        ("sha-156724f2091d074b4c0e991e64ee02afd48206ee", False),
        ("dev", False),
    ],
)
def test_auth_needs_api_2_1(tag: str, refused: bool) -> None:
    """Mode auth needs tesk-api 2.1.0 or later.

    Earlier versions have the group model and don't read the issuers and the
    decision service; tags that aren't versions count as newer.

    Args:
        tag: `tesk.image.tag`.
        refused: Whether the chart fails.
    """
    args = (*AUTH, "--set", f"tesk.image.tag={tag}")
    if refused:
        with pytest.raises(subprocess.CalledProcessError) as error:
            render(*args)
        assert f"auth.mode auth needs tesk-api 2.1.0 or later, not {tag}" in (
            error.value.stderr
        )
    else:
        assert env(render(*args))["SPRING_PROFILES_ACTIVE"] == "auth"


def test_noauth_old_api() -> None:
    """Mode noauth works with tesk-api 2.0.0 too, which sets no new variable."""
    variables = env(render("--set", "tesk.image.tag=2.0.0"))
    assert variables["SPRING_PROFILES_ACTIVE"] == "noauth"
    assert not access_control(variables)


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"auth": {"issuers": []}}, "auth.mode auth needs at least one issuer"),
        ({"auth": {"issuers": None}}, "auth.mode auth needs at least one issuer"),
        (
            {"auth": {"issuers": [{"audiences": ["a"]}]}},
            "auth.issuers[0].url must be set",
        ),
        (
            {"auth": {"issuers": [{"url": ISSUER}]}},
            "auth.issuers[0] needs audiences",
        ),
        (
            {
                "auth": {
                    "issuers": [{"url": ISSUER, "audiences": [], "serviceClients": []}]
                }
            },
            "auth.issuers[0] needs audiences",
        ),
        (
            {"auth": {"issuers": [{"url": ISSUER, "audiences": ["a", " "]}]}},
            "at '/auth/issuers/0/audiences/1'",
        ),
        (
            {
                "auth": {
                    "issuers": [
                        {"url": ISSUER, "audiences": ["a"]},
                        {"url": ISSUER, "audiences": ["b"]},
                    ]
                }
            },
            f"auth.issuers lists {ISSUER} twice",
        ),
        (
            {
                "auth": {
                    "issuers": [
                        {"url": ISSUER, "serviceClients": [{"allowAnyAudience": True}]}
                    ]
                }
            },
            "auth.issuers[0].serviceClients[0].clientId must be set",
        ),
        (
            {
                "auth": {
                    "issuers": [
                        {
                            "url": ISSUER,
                            "serviceClients": [{"clientId": "gw"}, {"clientId": " gw"}],
                        }
                    ]
                }
            },
            'auth.issuers[0].serviceClients lists "gw" twice',
        ),
        (
            {"authz": {"decisionService": {"url": ""}}},
            "auth.mode auth with authz.deploy.enabled false needs"
            " authz.decisionService.url",
        ),
        (
            {"authz": {"decisionService": None}},
            "auth.mode auth with authz.deploy.enabled false needs"
            " authz.decisionService.url",
        ),
        (
            {"authz": {"decisionService": {"claims": ["a", " "]}}},
            "at '/authz/decisionService/claims/1'",
        ),
        (
            {"authz": {"operations": ["get", "list"]}},
            "authz.operations must include create, not only get, list",
        ),
    ],
)
def test_auth_incomplete(values: dict[str, Any], message: str, tmp_path: Path) -> None:
    """What tesk-api 2.1.0 wouldn't start with fails, naming the value.

    Args:
        values: Values on top of the least ones of mode auth (`AUTH`).
        message: Part of the error.
        tmp_path: A directory for the values file.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_auth(tmp_path, values)
    assert message in error.value.stderr


@pytest.mark.parametrize(
    ("values", "message"),
    [
        (
            {"auth": {"issuers": [{"url": ISSUER, "audiences": ["a", " "]}]}},
            "auth.issuers[0].audiences has a blank value",
        ),
        (
            {"authz": {"decisionService": {"claims": ["a", " "]}}},
            "authz.decisionService.claims has a blank value",
        ),
    ],
)
def test_auth_blank_without_schema(
    values: dict[str, Any], message: str, tmp_path: Path
) -> None:
    """Blank audiences and claims fail also without the schema.

    Args:
        values: Values on top of the least ones of mode auth (`AUTH`).
        message: Part of the error.
        tmp_path: A directory for the values file.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_auth(tmp_path, values, "--skip-schema-validation")
    assert message in error.value.stderr


@pytest.mark.parametrize(
    "values",
    [
        {
            "auth": {
                "issuers": [{"url": "http://login.example.org/", "audiences": ["a"]}]
            }
        },
        {
            "auth": {
                "issuers": [
                    {"url": "https://login.example.org/?a=b", "audiences": ["a"]}
                ]
            }
        },
        {
            "auth": {
                "issuers": [{"url": "https://login.example.org/#a", "audiences": ["a"]}]
            }
        },
        {"auth": {"issuers": [{"url": "login.example.org", "audiences": ["a"]}]}},
        {"auth": {"issuers": [{"url": "https://:443/", "audiences": ["a"]}]}},
        {"auth": {"issuers": [{"url": ISSUER, "jwksUri": "https://@keys/"}]}},
        {"authz": {"decisionService": {"url": "https://:443/evaluation"}}},
        {"auth": {"issuers": [{"url": ISSUER, "audience": "a"}]}},
        {"auth": {"issuers": [{"url": ISSUER, "audiences": "a"}]}},
        {"auth": {"issuers": [{"url": ISSUER, "audiences": [""]}]}},
        {"auth": {"issuers": [{"url": ISSUER, "jwksUri": "http://keys.example.org/"}]}},
        {"auth": {"issuers": [{"url": ISSUER, "userinfoUri": "ftp://x.example.org/"}]}},
        {"auth": {"issuers": [{"url": ISSUER, "serviceClients": ["gw"]}]}},
        {
            "auth": {
                "issuers": [
                    {
                        "url": ISSUER,
                        "serviceClients": [{"clientId": "gw", "audiences": ["a"]}],
                    }
                ]
            }
        },
        {
            "auth": {
                "issuers": [
                    {
                        "url": ISSUER,
                        "serviceClients": [
                            {"clientId": "gw", "allowAnyAudience": "yes"}
                        ],
                    }
                ]
            }
        },
        {"auth": {"issuers": {"url": ISSUER}}},
        {"auth": {"algorithms": ["HS256"]}},
        {"auth": {"algorithms": ["RS256", "RS256"]}},
        {"auth": {"algorithms": "RS256"}},
        {"auth": {"requireAccessTokenType": "yes"}},
        {"auth": {"clockSkewSeconds": -1}},
        {"auth": {"timeoutSeconds": 61}},
        {"auth": {"timeoutSeconds": "10s"}},
        {"auth": {"maxTokenAgeSeconds": 1.5}},
        {"auth": {"tokenValidator": "introspection"}},
        {"authz": {"decisionService": {"url": "http://authz.example.org/evaluation"}}},
        {"authz": {"decisionService": {"timeoutSeconds": 0}}},
        {"authz": {"decisionService": {"claims": "eduperson_entitlement"}}},
        {
            "authz": {
                "decisionService": {"credentialSecret": {"name": "a", "key": "a/b"}}
            }
        },
        {"authz": {"decisionService": {"credentialFile": "/etc/credential"}}},
        {"authz": {"operations": ["create", "delete"]}},
        {"authz": {"operations": ["create", "create"]}},
        {"authz": {"failure": {"create": "open"}}},
        {"authz": {"failure": {"get": "maybe"}}},
        {"authz": {"failure": {"delete": "open"}}},
        {"authz": {"sidecar": {}}},
        {"authz": {"deploy": {"enabled": "yes"}}},
        {"authz": {"deploy": {"image": {"digest": "sha256:0"}}}},
        {"authz": {"deploy": {"image": {"pullPolicy": "Sometimes"}}}},
        {"authz": {"deploy": {"port": 0}}},
        {"authz": {"deploy": {"opaPort": 65536}}},
        {"authz": {"deploy": {"port": "80a"}}},
        {"authz": {"deploy": {"probes": {}}}},
        {"authz": {"policy": {"createEntitlements": ["urn:a", " "]}}},
        {"authz": {"policy": {"imagePrefixes": "docker.io/"}}},
        {"authz": {"policy": {"imagePrefixes": [""]}}},
        {"authz": {"policy": {"entitlementClaim": ""}}},
        {"authz": {"policy": {"members": {"values": ["urn:a"]}}}},
    ],
)
def test_auth_schema_invalid(values: dict[str, Any], tmp_path: Path) -> None:
    """The schema rejects what tesk-api would refuse, and unknown keys.

    URLs must be https, or http to localhost (as tesk-api accepts); issuer
    URLs have no query or fragment.

    Args:
        values: Values on top of the least ones of mode auth (`AUTH`).
        tmp_path: A directory for the values file.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_auth(tmp_path, values)
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize(
    ("url", "decision"),
    [
        ("http://localhost:8180/realms/tes", "http://localhost:8181/evaluation"),
        ("http://127.0.0.1/", "http://[::1]:8181/access/v1/evaluation"),
        ("HTTPS://login.example.org", "https://authz.example.org/evaluation?a=b"),
    ],
)
def test_auth_urls_valid(url: str, decision: str, tmp_path: Path) -> None:
    """Plain http to localhost passes the schema, as tesk-api accepts it.

    Args:
        url: The issuer's URL.
        decision: The decision service's URL.
        tmp_path: A directory for the values file.
    """
    values = {
        "auth": {"issuers": [{"url": url, "audiences": ["a"]}]},
        "authz": {"decisionService": {"url": decision}},
    }
    variables = env(render_auth(tmp_path, values))
    assert variables["TESK_API_AUTH_ISSUERS_0_URL"] == url
    assert variables["TESK_API_AUTHZ_DECISIONSERVICE_URL"] == decision


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ("--set-json", f'auth.issuers=[{{"url": "{ISSUER}", "audiences": ["a"]}}]'),
            'auth.issuers needs auth.mode auth, not "noauth"',
        ),
        (
            ("--set", f"authz.decisionService.url={DECISION_SERVICE}"),
            'authz.decisionService.url needs auth.mode auth, not "noauth"',
        ),
    ],
)
def test_noauth_refuses_access_control(args: tuple[str, ...], message: str) -> None:
    """With mode noauth, issuers or a decision service fail.

    They suggest that mode auth is meant; tesk-api refuses the decision
    service's settings with noauth.

    Args:
        args: More `helm template` arguments.
        message: Part of the error.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert message in error.value.stderr


def test_noauth_ignores_authz_settings() -> None:
    """With mode noauth, the other settings of the decision service are left out.

    tesk-api refuses any of them with noauth, also the chart's default claims.
    """
    variables = env(
        render(
            "--set-json",
            'authz={"operations": ["create", "list"], "failure": {"list": "open"},'
            ' "decisionService": {"timeoutSeconds": 3, "claims": ["a"]}}',
            "--set",
            "auth.timeoutSeconds=5",
        )
    )
    assert not access_control(variables)


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"claims": []}, {}),
        ({"claims": None}, {}),
        (
            {"claims": ["eduperson_entitlement", "voperson_external_affiliation"]},
            {
                "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_0": "eduperson_entitlement",
                "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_1": (
                    "voperson_external_affiliation"
                ),
            },
        ),
    ],
)
def test_authz_claims(
    values: dict[str, Any], expected: dict[str, str], tmp_path: Path
) -> None:
    """The claims for the decision service; empty or null sends none.

    Args:
        values: `authz.decisionService` on top of `AUTH`.
        expected: The variables of the claims.
        tmp_path: A directory for the values file.
    """
    variables = env(render_auth(tmp_path, {"authz": {"decisionService": values}}))
    claims = {
        name: value
        for name, value in variables.items()
        if name.startswith("TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS")
    }
    assert claims == expected


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, {}),
        ({"operations": [], "failure": {}}, {}),
        ({"operations": None, "failure": None}, {}),
        ({"failure": {"cancel": None}}, {}),
        (
            {
                "operations": ["list", "create"],
                "failure": {"list": "open", "create": "closed"},
            },
            {
                "TESK_API_AUTHZ_OPERATIONS_0": "list",
                "TESK_API_AUTHZ_OPERATIONS_1": "create",
                "TESK_API_AUTHZ_FAILURE_LIST": "open",
                "TESK_API_AUTHZ_FAILURE_CREATE": "closed",
            },
        ),
    ],
)
def test_authz_operations(
    values: dict[str, Any], expected: dict[str, str], tmp_path: Path
) -> None:
    """The operations of the decision service and what failed decisions do.

    Empty or null leaves tesk-api's defaults (create only, closed).

    Args:
        values: `authz` on top of `AUTH`.
        expected: The variables of the operations and failure modes.
        tmp_path: A directory for the values file.
    """
    variables = env(render_auth(tmp_path, {"authz": values}))
    operations = {
        name: value
        for name, value in variables.items()
        if name.startswith(("TESK_API_AUTHZ_OPERATIONS", "TESK_API_AUTHZ_FAILURE"))
    }
    assert operations == expected


@pytest.mark.parametrize(
    ("clients", "warned"),
    [
        ([{"clientId": "gw"}], None),
        ([{"clientId": "gw", "allowAnyAudience": False}], None),
        ([{"clientId": "gw", "allowAnyAudience": True}, {"clientId": "b"}], "gw"),
        (
            [
                {"clientId": "gw", "allowAnyAudience": "true"},
                {"clientId": "tests", "allowAnyAudience": True},
            ],
            "gw, tests",
        ),
    ],
)
def test_notes_allow_any_audience(
    clients: list[dict[str, Any]], warned: str | None, tmp_path: Path
) -> None:
    """The notes warn about service clients accepted for any audience.

    Args:
        clients: `auth.issuers[0].serviceClients`.
        warned: The client IDs that the warning names, or `None`.
        tmp_path: A directory for the values file and the chart's copy.
    """
    values = {"auth": {"issuers": [{"url": ISSUER, "serviceClients": clients}]}}
    text = notes("--values", auth_values_file(tmp_path, values), tmp_path=tmp_path)
    if warned is None:
        assert "allowAnyAudience" not in text
    else:
        assert f"allowAnyAudience: true\n({warned})" in text


def _yaml_blocks(path: Path, heading: str) -> list[Any]:
    """Get the documents of the first YAML code block below a heading.

    Args:
        path: The Markdown file.
        heading: The heading, with its `#` signs.

    Returns:
        The documents of the block (separated by `---`), parsed.
    """
    text = path.read_text()
    assert f"\n{heading}\n" in text, heading
    section = text.split(f"\n{heading}\n", 1)[1]
    match = re.search(r"```yaml\n(.*?)```", section, re.DOTALL)
    assert match is not None, heading
    return list(yaml.safe_load_all(match[1]))


def _yaml_block(path: Path, heading: str) -> dict[str, Any]:
    """Get the first YAML code block below a heading of a Markdown file.

    Args:
        path: The Markdown file.
        heading: The heading, with its `#` signs.

    Returns:
        The block, parsed.
    """
    documents = _yaml_blocks(path, heading)
    assert len(documents) == 1, heading
    block: dict[str, Any] = documents[0]
    return block


def test_auth_ls_login_example(tmp_path: Path) -> None:
    """The LS Login example of the deployment guide renders as documented.

    Its endpoints are those of LS Login's discovery document
    (https://login.aai.lifescience-ri.eu/oidc/.well-known/openid-configuration).
    With tesk-api 2.1.0, until it is the chart's `appVersion`.

    Args:
        tmp_path: A directory for the values file.
    """
    values = _yaml_block(
        CHART.parents[1] / "docs" / "deployment.md", "### LS Login and other providers"
    )
    manifests = render_values(tmp_path, values, *API_2_1)
    variables = env(manifests)
    login = "https://login.aai.lifescience-ri.eu/oidc"
    assert variables["SPRING_PROFILES_ACTIVE"] == "auth"
    assert access_control(variables) == {
        "TESK_API_AUTH_ISSUERS_0_URL": f"{login}/",
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_0": "my-portal",
        "TESK_API_AUTH_ISSUERS_0_AUDIENCES_1": "my-swagger-ui",
        "TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_0_CLIENTID": "my-gateway",
        "TESK_API_AUTHZ_DECISIONSERVICE_URL": SIDECAR_URL,
        "TESK_API_AUTHZ_DECISIONSERVICE_CLAIMS_0": "eduperson_entitlement",
    }
    data = policy_data(manifests)
    assert data["members"]["values"] == [
        "urn:geant:lifescience-ri.eu:group:my-vo#login.aai.lifescience-ri.eu"
    ]
    assert data["service_clients"] == [{"iss": f"{login}/", "client_id": "my-gateway"}]
    assert (
        variables["TESK_API_SWAGGER_OAUTH_AUTHORIZATION_ENDPOINT"]
        == f"{login}/authorize"
    )
    assert variables["TESK_API_SWAGGER_OAUTH_TOKEN_ENDPOINT"] == f"{login}/token"


def test_authz_sidecar_example(tmp_path: Path) -> None:
    """The sidecar example of the deployment guide renders as documented.

    Args:
        tmp_path: A directory for the values file.
    """
    values = _yaml_block(
        CHART.parents[1] / "docs" / "deployment.md", "#### The tes-authz sidecar"
    )
    manifests = render_values(tmp_path, values, *API_2_1)
    assert sidecar(manifests) is not None
    data = policy_data(manifests)
    assert data["image_prefixes"] == ["docker.io/library/", "ghcr.io/my-org/"]
    assert data["service_clients"] == [
        {"iss": "https://login.aai.lifescience-ri.eu/oidc/", "client_id": "my-gateway"}
    ]


def test_authz_external_example(tmp_path: Path) -> None:
    """The external decision service example of the deployment guide renders.

    Args:
        tmp_path: A directory for the values file.
    """
    values = merge(
        {"auth": AUTH_VALUES["auth"]},
        _yaml_block(
            CHART.parents[1] / "docs" / "deployment.md",
            "#### An external decision service",
        ),
    )
    manifests = render_values(tmp_path, values, *API_2_1)
    assert sidecar(manifests) is None
    variables = env(manifests)
    assert variables["TESK_API_AUTHZ_DECISIONSERVICE_URL"] == (
        "https://tes-authz.example.org/access/v1/evaluation"
    )
    assert variables["TESK_API_AUTHZ_DECISIONSERVICE_CREDENTIALFILE"] == (
        "/etc/tesk/authz/credential"
    )


def test_auth_migration_example(tmp_path: Path) -> None:
    """The migration example of the upgrade notes fails before and renders after.

    The values of chart 0.4.0 (group model, claim, token clients) fail,
    naming each removed value; the converted values render.

    Args:
        tmp_path: A directory for the values files.
    """
    before, after = _yaml_blocks(
        CHART.parents[1] / "docs" / "upgrading.md",
        "### Access control of tesk-api 2.1.0",
    )
    with pytest.raises(subprocess.CalledProcessError) as error:
        render_values(tmp_path, before)
    for key in ("envBaseGroup", "claim", "tokenClients", "userInfoUri"):
        assert f"  - auth.{key}: use " in error.value.stderr
    variables = env(render_values(tmp_path, after, *API_2_1))
    assert variables["SPRING_PROFILES_ACTIVE"] == "auth"
    assert (
        variables["TESK_API_AUTH_ISSUERS_0_SERVICECLIENTS_0_CLIENTID"]
        == (before["auth"]["tokenClients"]["clients"][0])
    )
    assert not [
        name
        for name in variables
        if name.startswith(OLD_ACCESS_CONTROL) and not is_access_control(name)
    ]


def test_resources() -> None:
    """The API container's resources come from the values."""
    manifests = render(
        "--set",
        "tesk.resources.limits.cpu=2",
        "--set",
        "tesk.resources.limits.memory=4Gi",
        "--set",
        "tesk.resources.requests.cpu=500m",
        "--set",
        "tesk.resources.requests.memory=1Gi",
    )
    assert container(manifests)["resources"] == {
        "limits": {"cpu": 2, "memory": "4Gi"},
        "requests": {"cpu": "500m", "memory": "1Gi"},
    }


def test_resources_block() -> None:
    """The `resources` block is passed on as is, e.g., with further resources."""
    resources = {
        "limits": {"memory": "4Gi", "ephemeral-storage": "1Gi"},
        "requests": {"cpu": "250m"},
    }
    manifests = render("--set-json", f"tesk.resources={json.dumps(resources)}")
    # Maps are merged with the default resources
    assert container(manifests)["resources"] == {
        "limits": {"cpu": 1, "memory": "4Gi", "ephemeral-storage": "1Gi"},
        "requests": {"cpu": "250m", "memory": "2048Mi"},
    }


def test_image_block() -> None:
    """The API's image is built from repository and tag, with a pull policy."""
    manifests = render(
        "--set",
        "tesk.image.repository=example.org/api",
        "--set",
        "tesk.image.tag=2.0.0",
        "--set",
        "tesk.image.pullPolicy=Always",
    )
    assert container(manifests)["image"] == "example.org/api:2.0.0"
    assert container(manifests)["imagePullPolicy"] == "Always"


def test_image_tag_zero() -> None:
    """A tag that is falsy but set (0) is used, not the chart's `appVersion`."""
    manifests = render("--set", "tesk.image.tag=0")
    assert container(manifests)["image"].endswith(":0")


def test_images() -> None:
    """The images of the API, taskmaster and filer come from the values."""
    manifests = render(
        "--set",
        "tesk.image.repository=example.org/api",
        "--set",
        "tesk.image.tag=1",
        "--set",
        "tesk.taskmaster.image.repository=example.org/taskmaster",
        "--set",
        "tesk.taskmaster.image.tag=v1",
        "--set",
        "tesk.filer.image.repository=example.org/filer",
        "--set",
        "tesk.filer.image.tag=v2",
    )
    assert container(manifests)["image"] == "example.org/api:1"
    variables = env(manifests)
    assert variables["TESK_API_TASKMASTER_IMAGE_NAME"] == "example.org/taskmaster"
    assert variables["TESK_API_TASKMASTER_IMAGE_VERSION"] == "v1"
    assert variables["TESK_API_TASKMASTER_FILER_IMAGE_NAME"] == "example.org/filer"
    assert variables["TESK_API_TASKMASTER_FILER_IMAGE_VERSION"] == "v2"


def test_security_context() -> None:
    """The API runs as non-root without privileges by default."""
    manifests = render()
    pod = deployment(manifests)["spec"]["template"]["spec"]
    assert pod["securityContext"] == {
        "runAsUser": 1000,
        "runAsNonRoot": True,
        "seccompProfile": {"type": "RuntimeDefault"},
    }
    assert container(manifests)["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
    }


def test_security_context_values() -> None:
    """The security contexts are merged with the values; null removes a field."""
    manifests = render(
        "--set",
        "tesk.podSecurityContext.runAsUser=null",
        "--set",
        "tesk.podSecurityContext.fsGroup=2000",
        "--set",
        "tesk.securityContext.readOnlyRootFilesystem=true",
    )
    pod = deployment(manifests)["spec"]["template"]["spec"]
    # E.g., on OpenShift, which assigns the user
    assert pod["securityContext"] == {
        "fsGroup": 2000,
        "runAsNonRoot": True,
        "seccompProfile": {"type": "RuntimeDefault"},
    }
    assert container(manifests)["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
        "readOnlyRootFilesystem": True,
    }


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), {"runAsUser": 1000, "runAsNonRoot": True}),
        (
            ("--set", "tesk.podSecurityContext.runAsUser=null"),
            {"runAsNonRoot": True},
        ),
    ],
)
def test_security_context_own_seccomp(
    args: tuple[str, ...], expected: dict[str, Any]
) -> None:
    """Without the seccomp profile, the rest of the contexts is kept.

    As documented for clusters that set their own seccomp profile, and assign
    the user or not (`docs/deployment.md`).

    Args:
        args: More `helm template` arguments.
        expected: The expected security context of the pod.
    """
    manifests = render(*args, "--set", "tesk.podSecurityContext.seccompProfile=null")
    pod = deployment(manifests)["spec"]["template"]["spec"]
    assert pod["securityContext"] == expected
    assert container(manifests)["securityContext"] == {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
    }
    assert "seccomp" not in yaml.safe_dump_all(manifests).lower()


def test_security_context_null() -> None:
    """Null removes the security contexts of the API's pod and container."""
    manifests = render(
        "--set", "tesk.podSecurityContext=null", "--set", "tesk.securityContext=null"
    )
    pod = deployment(manifests)["spec"]["template"]["spec"]
    assert "securityContext" not in pod
    assert "securityContext" not in container(manifests)


def test_strategy() -> None:
    """The API's Deployment replaces its pod (`Recreate`) by default.

    So that no older API serves tasks of a newer taskmaster during an
    upgrade.
    """
    assert deployment(render())["spec"]["strategy"] == {"type": "Recreate"}


def test_strategy_empty(tmp_path: Path) -> None:
    """An empty map keeps the default, as Helm merges it with the default.

    Args:
        tmp_path: A directory for the values file.
    """
    path = tmp_path / "values.yaml"
    path.write_text(json.dumps({"tesk": {"strategy": {}}}))
    strategy = deployment(render("--values", str(path)))["spec"]["strategy"]
    assert strategy == {"type": "Recreate"}


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (
            ("--set", "tesk.strategy.type=RollingUpdate"),
            {"type": "RollingUpdate"},
        ),
        (
            (
                "--set",
                "tesk.strategy.type=RollingUpdate",
                "--set",
                "tesk.strategy.rollingUpdate.maxSurge=0",
                "--set-string",
                "tesk.strategy.rollingUpdate.maxUnavailable=100%",
            ),
            {
                "type": "RollingUpdate",
                "rollingUpdate": {"maxSurge": 0, "maxUnavailable": "100%"},
            },
        ),
        # Kubernetes' default type, `RollingUpdate`
        (
            (
                "--set",
                "tesk.strategy.type=null",
                "--set",
                "tesk.strategy.rollingUpdate.maxSurge=1",
            ),
            {"rollingUpdate": {"maxSurge": 1}},
        ),
        (
            (
                "--set",
                "tesk.strategy.type=RollingUpdate",
                "--set-json",
                "tesk.strategy.rollingUpdate=null",
            ),
            # Kubernetes takes null as unset
            {"type": "RollingUpdate", "rollingUpdate": None},
        ),
    ],
)
def test_strategy_values(args: tuple[str, ...], expected: dict[str, Any]) -> None:
    """The values replace the API's update strategy.

    Args:
        args: More `helm template` arguments.
        expected: The expected strategy of the Deployment.
    """
    assert deployment(render(*args))["spec"]["strategy"] == expected


@pytest.mark.parametrize(
    "args",
    [
        ("--set-json", "tesk.strategy=null"),
        ("--set-json", "tesk.strategy.type=null"),
    ],
)
def test_strategy_none(args: tuple[str, ...]) -> None:
    """Null leaves the strategy to Kubernetes, as charts up to 0.3.0 did.

    Args:
        args: More `helm template` arguments.
    """
    assert "strategy" not in deployment(render(*args))["spec"]


@pytest.mark.parametrize(
    "args",
    [
        # With the default type
        ("--set", "tesk.strategy.rollingUpdate.maxSurge=1"),
        (
            "--set",
            "tesk.strategy.type=Recreate",
            "--set",
            "tesk.strategy.rollingUpdate.maxUnavailable=1",
        ),
        # Kubernetes rejects an empty one too
        ("--set-json", "tesk.strategy.rollingUpdate={}"),
    ],
)
def test_strategy_recreate_with_rolling_update(args: tuple[str, ...]) -> None:
    """`rollingUpdate` with `Recreate` fails, as Kubernetes would reject it.

    Args:
        args: More `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert (
        "tesk.strategy.rollingUpdate needs tesk.strategy.type RollingUpdate"
        in error.value.stderr
    )


# The executors' security contexts: the pod's (`podSecurityContext`) and the
# container's (`securityContext`, the pod's up to chart 0.4.0)
EXECUTOR_POD = "tesk.executor.podSecurityContext"
EXECUTOR_CONTAINER = "tesk.executor.securityContext"


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--set-json", f"{EXECUTOR_POD}={{}}"),
        ("--set-json", f"{EXECUTOR_POD}=null"),
        ("--set-json", f"{EXECUTOR_CONTAINER}={{}}"),
        ("--set-json", f"{EXECUTOR_CONTAINER}=null"),
        ("--set-json", "tesk.executor=null"),
        # Null fields are left out, also a null fsGroup of the container's
        # context (e.g., to drop the one of an earlier release)
        ("--set-json", f'{EXECUTOR_POD}={{"runAsUser": null}}'),
        ("--set-json", f'{EXECUTOR_CONTAINER}={{"fsGroup": null}}'),
    ],
)
def test_executor_security_context_default(args: tuple[str, ...]) -> None:
    """Without a security context, executors run as before.

    No ConfigMap, no `CONFIGMAP`, and no checksum annotation of the
    executors.

    Args:
        args: The `helm template` arguments.
    """
    manifests = render(*args)
    assert find(manifests, "ConfigMap", "tesk-executor") is None
    assert "CONFIGMAP" not in env(manifests)
    metadata = deployment(manifests)["spec"]["template"]["metadata"]
    assert "checksum/executor-config" not in metadata.get("annotations", {})
    # Nor the container's variable of tesk-api 2.1.0, which refuses fsGroup
    # in a container's context, also a null one
    assert "TESK_API_TASKMASTER_EXECUTOR_SECURITY_CONTEXT" not in env(manifests)


def test_executor_container_context_null_fs_group() -> None:
    """A null fsGroup is left out of the container's context; others stay."""
    variables = env(
        render(
            "--set-json",
            f'{EXECUTOR_CONTAINER}={{"fsGroup": null, "privileged": false}}',
        )
    )
    context = json.loads(variables["TESK_API_TASKMASTER_EXECUTOR_SECURITY_CONTEXT"])
    assert context == {"privileged": False}


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (
            (
                "--set",
                f"{EXECUTOR_POD}.runAsUser=1000",
                "--set",
                f"{EXECUTOR_POD}.runAsGroup=3000",
                "--set",
                f"{EXECUTOR_POD}.fsGroup=2000",
                "--set",
                f"{EXECUTOR_POD}.runAsNonRoot=true",
            ),
            {"runAsUser": 1000, "runAsGroup": 3000, "fsGroup": 2000, "nonRoot": True},
        ),
        (("--set", f"{EXECUTOR_POD}.fsGroup=2000"), {"fsGroup": 2000}),
        (("--set", f"{EXECUTOR_POD}.runAsNonRoot=false"), {"nonRoot": False}),
        (("--set", f"{EXECUTOR_POD}.runAsUser=0"), {"runAsUser": 0}),
        # The container's runAs* fields reach older tesk-api too, as the
        # pod's
        (
            (
                "--set",
                f"{EXECUTOR_CONTAINER}.runAsUser=1000",
                "--set",
                f"{EXECUTOR_CONTAINER}.runAsGroup=3000",
                "--set",
                f"{EXECUTOR_CONTAINER}.runAsNonRoot=true",
            ),
            {"runAsUser": 1000, "runAsGroup": 3000, "nonRoot": True},
        ),
        # The container's fields win, as in Kubernetes; null ones don't
        (
            (
                "--set-json",
                f'{EXECUTOR_POD}={{"runAsUser": 1000, "runAsGroup": 1, '
                '"fsGroup": 2000}',
                "--set-json",
                f'{EXECUTOR_CONTAINER}={{"runAsUser": 2000, "runAsGroup": null}}',
            ),
            {"runAsUser": 2000, "runAsGroup": 1, "fsGroup": 2000},
        ),
        # Other fields go to the variables of tesk-api 2.1.0 only
        (
            (
                "--set-json",
                f'{EXECUTOR_POD}={{"fsGroup": 1, "seccompProfile": '
                '{"type": "RuntimeDefault"}}',
            ),
            {"fsGroup": 1},
        ),
    ],
)
def test_executor_security_context(
    args: tuple[str, ...], expected: dict[str, Any]
) -> None:
    """The executors' runAs* fields and fsGroup reach tesk-api via a ConfigMap.

    tesk-api reads the ConfigMap named in `CONFIGMAP` at startup (key
    `securityContext`, with `nonRoot` for `runAsNonRoot`); all versions of
    tesk-api read it.

    Args:
        args: The `helm template` arguments.
        expected: The fields that tesk-api reads.
    """
    manifests = render(*args, release="prod")
    config = get(manifests, "ConfigMap", "prod-tesk-executor")
    assert yaml.safe_load(config["data"]["securityContext"]) == expected
    assert env(manifests)["CONFIGMAP"] == "prod-tesk-executor"


def test_executor_security_context_checksum() -> None:
    """A checksum of the ConfigMap's data restarts the API's pod on changes.

    tesk-api reads the ConfigMap only at startup.
    """
    checksums = []
    for group in (1, 2):
        manifests = render("--set", f"{EXECUTOR_POD}.fsGroup={group}")
        data = get(manifests, "ConfigMap", "tesk-executor")["data"]["securityContext"]
        metadata = deployment(manifests)["spec"]["template"]["metadata"]
        checksum = metadata["annotations"]["checksum/executor-config"]
        # The block scalar adds a final newline that the checksum leaves out
        assert checksum == hashlib.sha256(data.rstrip("\n").encode()).hexdigest()
        checksums.append(checksum)
    assert checksums[0] != checksums[1]


def test_executor_security_context_values_file(tmp_path: Path) -> None:
    """Numbers in a values file (floats to Helm) are rendered as integers.

    Args:
        tmp_path: A directory for the values file.
    """
    values = tmp_path / "values.yaml"
    values.write_text(
        "tesk:\n  executor:\n    podSecurityContext:\n"
        "      runAsUser: 1000000\n      fsGroup: 2000\n"
        "    securityContext:\n      runAsGroup: 3000000\n"
    )
    config = get(render("-f", str(values)), "ConfigMap", "tesk-executor")
    # Without a conversion, Helm would render 1000000 as 1e+06
    assert yaml.safe_load(config["data"]["securityContext"]) == {
        "fsGroup": 2000,
        "runAsGroup": 3000000,
        "runAsUser": 1000000,
    }


@pytest.mark.parametrize(
    "args",
    [
        ("--set-json", f'{EXECUTOR_POD}={{"runAsUser": 0, "runAsNonRoot": true}}'),
        ("--set-json", f'{EXECUTOR_POD}={{"runAsUser": 0.0, "runAsNonRoot": true}}'),
        (
            "--set-json",
            f'{EXECUTOR_CONTAINER}={{"runAsUser": 0, "runAsNonRoot": true}}',
        ),
        # Also across the two contexts
        (
            "--set-json",
            f'{EXECUTOR_POD}={{"runAsUser": 0}}',
            "--set-json",
            f'{EXECUTOR_CONTAINER}={{"runAsNonRoot": true}}',
        ),
    ],
)
def test_executor_security_context_root_and_non_root(args: tuple[str, ...]) -> None:
    """Root with `runAsNonRoot` fails, as Kubernetes wouldn't start executors.

    Args:
        args: The `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "runAsUser 0 contradicts runAsNonRoot" in error.value.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("--set", f"{EXECUTOR_CONTAINER}.fsGroup=2000"),
        # Also with the pod's fsGroup (a half-done move)
        (
            "--set",
            f"{EXECUTOR_POD}.fsGroup=2000",
            "--set",
            f"{EXECUTOR_CONTAINER}.fsGroup=2000",
        ),
    ],
)
def test_executor_security_context_fs_group_moved(args: tuple[str, ...]) -> None:
    """`fsGroup` in the container's context fails, with where it moved.

    Up to chart 0.4.0, `tesk.executor.securityContext` was the pod's
    context; a container's context has no `fsGroup`.

    Args:
        args: The `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "move fsGroup to tesk.executor.podSecurityContext" in error.value.stderr
    assert "upgrading/#security-contexts-and-resources-of-task-pods" in (
        error.value.stderr
    )


@pytest.mark.parametrize("key", [EXECUTOR_POD, EXECUTOR_CONTAINER])
@pytest.mark.parametrize(
    "value",
    [
        '{"runAsUser": -1}',
        '{"runAsUser": 2147483648}',
        '{"runAsGroup": 2147483648}',
        '{"runAsUser": 1.5}',
        '{"runAsUser": "1000"}',
        '{"runAsNonRoot": "yes"}',
        "[]",
        '"{}"',
    ],
)
def test_executor_security_context_invalid(key: str, value: str) -> None:
    """The schema checks the fields that reach the ConfigMap, as numbers.

    Args:
        key: The value's key.
        value: The security context, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"{key}={value}")
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize("value", ['{"fsGroup": 2147483648}', '{"fsGroup": -1}'])
def test_executor_pod_security_context_fs_group_invalid(value: str) -> None:
    """The pod's `fsGroup` is checked like the user and group IDs.

    Args:
        value: The security context, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"{EXECUTOR_POD}={value}")
    assert "values don't meet the specifications of the schema" in error.value.stderr


# The security contexts of the task pods, and the variables of tesk-api
# (2.1.0 and later) that get them as JSON
TASK_CONTEXTS = {
    "tesk.taskmaster.podSecurityContext": "TESK_API_TASKMASTER_POD_SECURITY_CONTEXT",
    "tesk.taskmaster.securityContext": "TESK_API_TASKMASTER_SECURITY_CONTEXT",
    EXECUTOR_POD: "TESK_API_TASKMASTER_EXECUTOR_POD_SECURITY_CONTEXT",
    EXECUTOR_CONTAINER: "TESK_API_TASKMASTER_EXECUTOR_SECURITY_CONTEXT",
}


@pytest.mark.parametrize("key", list(TASK_CONTEXTS))
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("null", None),
        # tesk-api sets none by default, so {} is the same as null
        ("{}", None),
        (
            '{"runAsNonRoot": true, "seccompProfile": {"type": "RuntimeDefault"}}',
            {"runAsNonRoot": True, "seccompProfile": {"type": "RuntimeDefault"}},
        ),
        (
            '{"allowPrivilegeEscalation": false, "capabilities": {"drop": ["ALL"]}}',
            {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
        ),
        # Null fields as written (tesk-api removes them)
        ('{"seccompProfile": null}', {"seccompProfile": None}),
    ],
)
def test_task_security_contexts(
    key: str, value: str | None, expected: dict[str, Any] | None
) -> None:
    """The task pods' security contexts go to tesk-api as JSON.

    Only contexts with fields are set; tesk-api checks them at startup.

    Args:
        key: The value's key.
        value: The value, as JSON; None leaves it unset.
        expected: The parsed variable, or None if it isn't set.
    """
    args = () if value is None else ("--set-json", f"{key}={value}")
    variables = env(render(*args))
    if expected is None:
        assert TASK_CONTEXTS[key] not in variables
    else:
        assert json.loads(variables[TASK_CONTEXTS[key]]) == expected


@pytest.mark.parametrize(
    "key", ["tesk.taskmaster.podSecurityContext", "tesk.taskmaster.securityContext"]
)
@pytest.mark.parametrize("value", ['"{}"', "[]", "1"])
def test_taskmaster_security_contexts_invalid(key: str, value: str) -> None:
    """Anything but a map or null fails the schema check.

    Args:
        key: The value's key.
        value: The value, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"{key}={value}")
    assert "values don't meet the specifications of the schema" in error.value.stderr


# The resources of the task pods, and the variables that get them as JSON
TASK_RESOURCES = {
    "tesk.taskmaster.resources": "TESK_API_TASKMASTER_RESOURCES",
    "tesk.filer.resources": "TESK_API_TASKMASTER_ENVIRONMENT_FILER_RESOURCES",
}


@pytest.mark.parametrize("key", list(TASK_RESOURCES))
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("null", None),
        # {} replaces the default with none
        ("{}", {}),
        (
            '{"requests": {"cpu": "100m", "memory": "128Mi"}, '
            '"limits": {"cpu": 1, "memory": 536870912}}',
            {
                "requests": {"cpu": "100m", "memory": "128Mi"},
                "limits": {"cpu": "1", "memory": "536870912"},
            },
        ),
        ('{"limits": {"cpu": 0.5}}', {"limits": {"cpu": "0.5"}}),
        ('{"requests": null}', {"requests": None}),
        ('{"claims": [{"name": "gpu"}]}', {"claims": [{"name": "gpu"}]}),
    ],
)
def test_task_resources(
    key: str, value: str | None, expected: dict[str, Any] | None
) -> None:
    """The taskmasters' and the filers' resources go as JSON, with strings.

    Unset or null keeps the default of tesk-api or the taskmaster; a map
    (also `{}`, which sets none) replaces it. The quantities are strings,
    which the taskmaster needs.

    Args:
        key: The value's key.
        value: The value, as JSON; None leaves it unset.
        expected: The parsed variable, or None if it isn't set.
    """
    args = () if value is None else ("--set-json", f"{key}={value}")
    variables = env(render(*args))
    if expected is None:
        assert TASK_RESOURCES[key] not in variables
    else:
        assert json.loads(variables[TASK_RESOURCES[key]]) == expected


@pytest.mark.parametrize("key", list(TASK_RESOURCES))
def test_task_resources_values_file(key: str, tmp_path: Path) -> None:
    """Whole numbers in a values file (floats to Helm) are written as such.

    Args:
        key: The value's key.
        tmp_path: A directory for the values file.
    """
    parent, component, _ = key.split(".")
    values = tmp_path / "values.yaml"
    values.write_text(
        f"{parent}:\n  {component}:\n    resources:\n"
        "      limits:\n        memory: 536870912\n        cpu: 2\n"
    )
    variables = env(render("-f", str(values)))
    assert json.loads(variables[TASK_RESOURCES[key]]) == {
        "limits": {"cpu": "2", "memory": "536870912"}
    }


@pytest.mark.parametrize("key", list(TASK_RESOURCES))
@pytest.mark.parametrize(
    ("value", "message"),
    [
        ('{"limits": {"memory": 1e17}}', "is a number too large to be exact"),
        ('{"limits": {"cpu": null}}', "has no value"),
        ('{"cpu": 1}', "values don't meet the specifications of the schema"),
        ('{"limits": []}', "values don't meet the specifications of the schema"),
        ('"{}"', "values don't meet the specifications of the schema"),
    ],
)
def test_task_resources_invalid(key: str, value: str, message: str) -> None:
    """Unknown fields, inexact numbers and empty quantities fail.

    Args:
        key: The value's key.
        value: The value, as JSON.
        message: What the error says.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"{key}={value}")
    assert message in error.value.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("--set-json", 'tesk.taskmaster.podSecurityContext={"seccompProfile":null}'),
        ("--set-json", 'tesk.taskmaster.securityContext={"privileged":null}'),
        ("--set-json", f'{EXECUTOR_POD}={{"fsGroup":1,"seccompProfile":null}}'),
        ("--set-json", f'{EXECUTOR_CONTAINER}={{"capabilities":null}}'),
    ],
)
def test_notes_task_pod_settings_null_fields(
    tmp_path: Path, args: tuple[str, ...]
) -> None:
    """Null fields ask for nothing, so the notes don't warn of them.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments.
    """
    text = notes(*args, "--set", "tesk.image.tag=2.0.0", tmp_path=tmp_path)
    assert "deployment/#restricted-namespaces-and-quotas" not in text


@pytest.mark.parametrize("key", list(TASK_RESOURCES))
@pytest.mark.parametrize("value", ["true", "false"])
def test_task_resources_boolean(key: str, value: str) -> None:
    """Booleans aren't quantities, and fail.

    Args:
        key: The value's key.
        value: The quantity, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f'{key}={{"limits":{{"cpu":{value}}}}}')
    assert "not a quantity" in error.value.stderr


DEFAULT_CPU = "TESK_API_TASKMASTER_EXECUTOR_DEFAULT_CPU"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), None),
        (("--set-json", "tesk.executor.defaultCpu=null"), None),
        (("--set-json", 'tesk.executor.defaultCpu=""'), ""),
        (("--set-json", "tesk.executor.defaultCpu=1"), "1"),
        (("--set-json", "tesk.executor.defaultCpu=0.5"), "0.5"),
        (("--set-string", "tesk.executor.defaultCpu=500m"), "500m"),
    ],
)
def test_executor_default_cpu(args: tuple[str, ...], expected: str | None) -> None:
    """The executors' default CPU goes to tesk-api as text.

    Null keeps tesk-api's default; empty sets none.

    Args:
        args: The `helm template` arguments.
        expected: The variable's value, or None if it isn't set.
    """
    variables = env(render(*args))
    if expected is None:
        assert DEFAULT_CPU not in variables
    else:
        assert variables[DEFAULT_CPU] == expected


@pytest.mark.parametrize("value", ['"abc"', '"1 CPU"', "-1", "[]", "{}"])
def test_executor_default_cpu_invalid(value: str) -> None:
    """Values that aren't Kubernetes quantities fail the schema check.

    Args:
        value: The value, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"tesk.executor.defaultCpu={value}")
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("--set-json", "tesk.executor.defaultCpu=0"),
        ("--set-json", "tesk.executor.defaultCpu=0.0"),
        ("--set-string", "tesk.executor.defaultCpu=0"),
        ("--set-string", "tesk.executor.defaultCpu=0m"),
        ("--set-string", "tesk.executor.defaultCpu=0.0"),
    ],
)
def test_executor_default_cpu_zero(args: tuple[str, ...]) -> None:
    """A zero default CPU fails, as tesk-api 2.1.0 wouldn't start with it.

    Args:
        args: The `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    # The schema (numbers) or the template (strings) refuses it
    assert "defaultCpu" in error.value.stderr


RESTRICTED_VALUES = CHART.parents[1] / "tests" / "smoke" / "restricted" / "values.yaml"


def test_restricted_values() -> None:
    """The smoke test's values for restricted namespaces render as expected.

    Every task pod gets security contexts that the `restricted` Pod
    Security Standard admits, and the filer gets resources with a CPU
    limit (for a quota on `limits.cpu`); the API's own defaults already
    meet the standard.
    """
    manifests = render("-f", str(RESTRICTED_VALUES))
    variables = env(manifests)
    restricted_pod = {
        "runAsNonRoot": True,
        "seccompProfile": {"type": "RuntimeDefault"},
    }
    restricted_container = {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
    }
    for key, variable in TASK_CONTEXTS.items():
        context = json.loads(variables[variable])
        expected = (
            restricted_pod
            if key.endswith("podSecurityContext")
            else (restricted_container)
        )
        assert context.items() >= expected.items(), key
    filer = json.loads(variables[TASK_RESOURCES["tesk.filer.resources"]])
    assert filer["limits"]["cpu"] == "1"
    config = get(manifests, "ConfigMap", "tesk-executor")
    assert yaml.safe_load(config["data"]["securityContext"]) == {
        "runAsUser": 100,
        "nonRoot": True,
    }
    pod = deployment(manifests)["spec"]["template"]["spec"]
    assert pod["securityContext"].items() >= restricted_pod.items()
    assert container(manifests)["securityContext"].items() >= (
        restricted_container.items()
    )


PROBES = ("startupProbe", "readinessProbe", "livenessProbe")
SERVICE_INFO = "/ga4gh/tes/v1/service-info"


def test_probes_defaults() -> None:
    """The API container has probes that wait for the API to answer."""
    api = container(render())
    http_get = {"path": SERVICE_INFO, "port": 8080}
    for name in PROBES:
        assert api[name]["httpGet"] == http_get
    # The slow start (about a minute) is covered by the startup probe, which
    # holds off the others
    timing = {"timeoutSeconds": 5}
    assert {k: v for k, v in api["startupProbe"].items() if k != "httpGet"} == {
        **timing,
        "periodSeconds": 5,
        "failureThreshold": 60,
    }
    assert {k: v for k, v in api["readinessProbe"].items() if k != "httpGet"} == {
        **timing,
        "periodSeconds": 10,
        "failureThreshold": 3,
    }
    assert {k: v for k, v in api["livenessProbe"].items() if k != "httpGet"} == {
        **timing,
        "periodSeconds": 20,
        "failureThreshold": 3,
    }


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("--set", "tesk.readinessProbe=null"), {"httpGet": {"path": SERVICE_INFO}}),
        (
            ("--set-string", "tesk.readinessProbe.enabled=false"),
            None,
        ),
        (
            ("--set", "tesk.readinessProbe.httpGet.port=9000"),
            {"httpGet": {"path": SERVICE_INFO, "port": 9000}},
        ),
        (
            (
                *AUTH,
                "--set",
                "auth.serviceInfoPublic=false",
                "--set",
                "tesk.readinessProbe.tcpSocket.host=h",
            ),
            {"tcpSocket": {"port": 8080, "host": "h"}},
        ),
    ],
)
def test_probes_edge_cases(
    args: tuple[str, ...], expected: dict[str, Any] | None
) -> None:
    """Null probes, string flags and partial actions are handled."""
    probe = container(render(*args)).get("readinessProbe")
    if expected is None:
        assert probe is None
    else:
        assert probe is not None
        for key, value in expected.items():
            assert value.items() <= probe[key].items()


@pytest.mark.parametrize(
    ("args", "path"),
    [
        (("--set", "ingress.path=/tesk"), "/tesk" + SERVICE_INFO),
        (("--set", "ingress.path=/tesk/"), "/tesk" + SERVICE_INFO),
        (("--set", "tesk.tesApiBasePath=/tes"), "/tes/service-info"),
        (("--set", "tesk.tesApiBasePath=/tes/"), "/tes/service-info"),
        (("--set", "tesk.tesApiBasePath="), SERVICE_INFO),
        (
            ("--set", "ingress.path=/tesk", "--set", "tesk.tesApiBasePath=/tes"),
            "/tesk/tes/service-info",
        ),
    ],
)
def test_probes_path(args: tuple[str, ...], path: str) -> None:
    """The probes follow the context path and the base path of the API."""
    api = container(render(*args))
    for name in PROBES:
        assert api[name]["httpGet"]["path"] == path


def test_probes_port() -> None:
    """The probes use the API's port."""
    api = container(render("--set", "tesk.port=9000"))
    for name in PROBES:
        assert api[name]["httpGet"]["port"] == 9000


@pytest.mark.parametrize(
    ("args", "http"),
    [
        ((), True),
        (AUTH, True),
        ((*AUTH, "--set", "auth.serviceInfoPublic=null"), True),
        (("--set", "auth.mode=noauth", "--set", "auth.serviceInfoPublic=false"), True),
        ((*AUTH, "--set", "auth.serviceInfoPublic=false"), False),
        (
            (*AUTH, "--set-string", "auth.serviceInfoPublic=false"),
            False,
        ),
    ],
)
def test_probes_auth(args: tuple[str, ...], http: bool) -> None:
    """The probes check the port if the service info needs a token."""
    api = container(render(*args))
    for name in PROBES:
        if http:
            assert "httpGet" in api[name]
            assert "tcpSocket" not in api[name]
        else:
            assert api[name]["tcpSocket"] == {"port": 8080}
            assert "httpGet" not in api[name]


def test_probes_values() -> None:
    """Values of a probe are merged with its defaults."""
    default = container(render())
    api = container(
        render(
            "--set",
            "tesk.readinessProbe.periodSeconds=3",
            "--set",
            "tesk.livenessProbe.initialDelaySeconds=30",
            "--set",
            "tesk.startupProbe.failureThreshold=7",
        )
    )
    assert api["readinessProbe"]["periodSeconds"] == 3
    assert (
        api["readinessProbe"]["timeoutSeconds"]
        == (default["readinessProbe"]["timeoutSeconds"])
    )
    assert api["livenessProbe"]["initialDelaySeconds"] == 30
    assert api["startupProbe"]["failureThreshold"] == 7
    assert (
        api["startupProbe"]["periodSeconds"]
        == (default["startupProbe"]["periodSeconds"])
    )
    assert api["readinessProbe"]["httpGet"] == default["readinessProbe"]["httpGet"]


def test_probes_action() -> None:
    """A probe's own action replaces the default one."""
    api = container(
        render(
            "--set-json",
            'tesk.livenessProbe.exec={"command": ["true"]}',
            "--set",
            "tesk.readinessProbe.tcpSocket.port=8080",
        )
    )
    assert api["livenessProbe"]["exec"] == {"command": ["true"]}
    assert "httpGet" not in api["livenessProbe"]
    assert api["readinessProbe"]["tcpSocket"] == {"port": 8080}
    assert "httpGet" not in api["readinessProbe"]
    assert api["startupProbe"]["httpGet"]["path"] == SERVICE_INFO


@pytest.mark.parametrize("name", PROBES)
def test_probes_disabled(name: str) -> None:
    """Each probe can be disabled."""
    api = container(render("--set", f"tesk.{name}.enabled=false"))
    assert name not in api
    assert {other for other in PROBES if other in api} == set(PROBES) - {name}


@pytest.mark.parametrize("name", PROBES)
def test_probes_schema_invalid(name: str) -> None:
    """The schema rejects probes of the wrong type."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"tesk.{name}=[]")
    assert "values don't meet the specifications of the schema" in error.value.stderr


def test_auth() -> None:
    """With authentication, the OAuth client secret is rendered."""
    manifests = render(
        *AUTH,
        "--set",
        "auth.clientId=client",
        "--set",
        "auth.clientSecret=secret",
    )
    assert env(manifests)["SPRING_PROFILES_ACTIVE"] == "auth"
    secret = get(manifests, "Secret", "tesk-oauth-client")
    assert secret["stringData"] == {"id": "client", "secret": "secret"}
    assert find(render(), "Secret", "tesk-oauth-client") is None


@pytest.mark.parametrize(
    "args", [(), ("--set", "auth.clientSecret="), ("--set", "auth.clientSecret=null")]
)
def test_auth_without_client_secret(args: tuple[str, ...]) -> None:
    """Without `auth.clientSecret` (deprecated), the secret's `secret` is empty.

    Empty, not left out, so that an upgrade also clears a value set before.

    Args:
        args: More `helm template` arguments.
    """
    manifests = render(*AUTH, "--set", "auth.clientId=client", *args)
    secret = get(manifests, "Secret", "tesk-oauth-client")
    assert secret["stringData"] == {"id": "client", "secret": ""}


@pytest.mark.parametrize(
    "args", [(), ("--set", "auth.clientId="), ("--set", "auth.clientId=null")]
)
def test_auth_without_client_id(args: tuple[str, ...]) -> None:
    """Without `auth.clientId`, the secret's `id` is empty, not null.

    The API server refuses a null value in `stringData` (a server-side dry
    run or apply fails with "unknown object type nil"), although Helm
    accepts it; empty, as `secret`, also clears a value set before.

    Args:
        args: More `helm template` arguments.
    """
    manifests = render(*AUTH, *args)
    secret = get(manifests, "Secret", "tesk-oauth-client")
    assert secret["stringData"] == {"id": "", "secret": ""}


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), "true"),
        (("--set", "auth.serviceInfoPublic=false"), "false"),
        (("--set", "auth.serviceInfoPublic=null"), None),
    ],
)
def test_service_info_public(args: tuple[str, ...], expected: str | None) -> None:
    """`auth.serviceInfoPublic` is passed on, unless it is null."""
    assert env(render(*args)).get("TESK_API_SERVICE_INFO_PUBLIC") == expected


@pytest.mark.parametrize("mode", ["auth", "noauth"])
@pytest.mark.parametrize(
    "args",
    [
        ("--set", "auth.taskVisibility=owner"),
        ("--set", "auth.taskVisibility=group"),
        ("--set-string", "auth.taskVisibility=everyone"),
        ("--set", "auth.taskVisibility="),
        ("--set", "auth.taskVisibility=null"),
    ],
)
def test_task_visibility_removed(mode: str, args: tuple[str, ...]) -> None:
    """`auth.taskVisibility` fails with either mode, as tesk-api refuses it.

    tesk-api 2.1.0 and later have no task visibility (tasks are owner-only
    unless a decision service decides, `authz.operations`) and refuse every
    setting under `tesk.api.authorisation` at startup, so the chart fails
    instead of rendering `TESK_API_AUTHORISATION_TASK_VISIBILITY`; the
    schema lets any value through, for the template's message.

    Args:
        mode: The value of `auth.mode`.
        args: The `helm template` arguments that set the task visibility.
    """
    mode_args = AUTH if mode == "auth" else ()
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*mode_args, *args)
    assert "no longer reads" in error.value.stderr
    assert f"  - auth.taskVisibility: use {OWNER_ONLY}" in error.value.stderr
    assert "specifications of the schema" not in error.value.stderr


def test_task_visibility_section() -> None:
    """The upgrade notes have the section that the error links to."""
    upgrading = (CHART.parents[1] / "docs" / "upgrading.md").read_text()
    assert "\n### No task visibility\n" in upgrading


CORS = "TESK_API_CORS_ALLOWED_ORIGINS"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), None),
        (("--set-json", "tesk.cors.allowedOrigins=[]"), None),
        (("--set-json", "tesk.cors.allowedOrigins=null"), None),
        (("--set-json", "tesk.cors=null"), None),
        (
            ("--set-json", 'tesk.cors.allowedOrigins=["https://client.example.org"]'),
            "https://client.example.org",
        ),
        (
            (
                "--set-json",
                'tesk.cors.allowedOrigins=["https://a.example.org",'
                ' "http://localhost:3000", "https://b.example.org/"]',
            ),
            "https://a.example.org,http://localhost:3000,https://b.example.org/",
        ),
        (
            (
                "--set-json",
                'tesk.cors.allowedOrigins=["http://127.0.0.1:8080", "http://[::1]:3000",'
                ' "https://xn--exmple-cua.org", "https://example.org:65535"]',
            ),
            "http://127.0.0.1:8080,http://[::1]:3000,https://xn--exmple-cua.org,"
            "https://example.org:65535",
        ),
        (
            (
                "--set-json",
                'tesk.cors.allowedOrigins=["HTTPS://Example.ORG", "https://example.org.",'
                ' "http://[0:0:0:0:0:0:0:1]", "http://[::ffff:1.2.3.4]",'
                ' "http://example.org:443"]',
            ),
            "HTTPS://Example.ORG,https://example.org.,http://[0:0:0:0:0:0:0:1],"
            "http://[::ffff:1.2.3.4],http://example.org:443",
        ),
    ],
)
def test_cors_allowed_origins(args: tuple[str, ...], expected: str | None) -> None:
    """`tesk.cors.allowedOrigins` is passed on, joined by commas, unless empty.

    Without origins, tesk-api sends no CORS headers (its default).

    Args:
        args: The `helm template` arguments.
        expected: The variable, or None if it isn't set.
    """
    assert env(render(*args)).get(CORS) == expected


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://*.example.org",
        "https://a.example.org,https://b.example.org",
        "https://example.org/path",
        "example.org",
        "https://user@example.org",
        "https://example.org ",
        "",
        "https://example.org:443",
        "http://example.org:80",
        "https://example.org:0080",
        "https://example.org:99999",
        "https://example.org:",
        "https://a_b.example.org",
        "http://127.1",
        "http://0x7f000001",
        "http://256.0.0.1",
        "ftp://example.org",
        "https://:443",
        "https://example.org;x",
        "https://example.org%2F",
        "https://ex\u00e4mple.org",
        "https://example.org\u00a0",
        "http://[1]",
        "http://[:::]",
        "http://[::1::2]",
        "http://[1.2.3.4]",
        "http://[12345::]",
        "http://[::1]:80",
        "HTTPS://example.org:443",
    ],
)
def test_cors_allowed_origins_invalid(origin: str) -> None:
    """Origins that tesk-api would refuse at startup fail the schema check.

    Wildcards, commas (the separator), paths, user info, blanks, values
    without a scheme or with another one than http(s), default ports and
    ports out of range or with leading zeros, host names that aren't ASCII
    or have `_`, and IPv4 addresses in other forms than four decimal
    numbers, and malformed IPv6 addresses. tesk-api would stop at startup on
    them, with the API down after an upgrade (the update strategy
    `Recreate`).

    Args:
        origin: The origin.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"tesk.cors.allowedOrigins={json.dumps([origin])}")
    assert "allowedOrigins" in error.value.stderr


def test_cors_unknown_key() -> None:
    """Keys of `tesk.cors` other than `allowedOrigins` fail the schema check."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", 'tesk.cors.origins=["https://example.org"]')
    assert "origins" in error.value.stderr


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        (("--set", "tesk.image.tag=1.2.0"), True),
        (("--set", "tesk.image.tag=v1.2.0"), True),
        (("--set", "tesk.image.tag=2.0.0-rc.1"), False),
        (("--set", "tesk.image.tag=2.0.0"), False),
        (("--set", "tesk.image.tag=dev"), False),
        ((), False),
    ],
)
def test_notes_cors_old_api(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn if CORS origins are set with tesk-api before 2.0.0.

    Those versions ignore the setting and send no CORS headers.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: Further `helm template` arguments (the image tag).
        warned: Whether the notes warn.
    """
    origins = ("--set-json", 'tesk.cors.allowedOrigins=["https://client.example.org"]')
    text = notes(*origins, *CORE_0_11, *args, tmp_path=tmp_path)
    assert ("tesk.cors.allowedOrigins is set, but tesk-api" in text) is warned


def test_notes_cors_unset_old_api(tmp_path: Path) -> None:
    """Without origins, the notes don't warn, also with tesk-api before 2.0.0.

    Args:
        tmp_path: A directory for a copy of the chart.
    """
    text = notes("--set", "tesk.image.tag=1.2.0", *CORE_0_11, tmp_path=tmp_path)
    assert "tesk.cors.allowedOrigins is set" not in text


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), "false"),
        (("--set", "tesk.swaggerUi.enabled=true"), "true"),
        (("--set", "tesk.swaggerUi.enabled=false"), "false"),
        (("--set", "tesk.swaggerUi.enabled=null"), None),
        (("--set", "tesk.swaggerUi=null"), None),
        (("--set-string", "tesk.swaggerUi.enabled=TRUE"), "true"),
        (("--set-string", "tesk.swaggerUi.enabled=False"), "false"),
    ],
)
def test_swagger_ui(args: tuple[str, ...], expected: str | None) -> None:
    """`tesk.swaggerUi.enabled` is passed on, unless it is null."""
    assert env(render(*args)).get("TESK_API_SWAGGER_UI_ENABLED") == expected


@pytest.mark.parametrize(
    "args",
    [
        ("--set-string", "tesk.swaggerUi.enabled=yes"),
        ("--set-string", "tesk.swaggerUi.enabled=off"),
        ("--set-string", "tesk.swaggerUi.enabled="),
        ("--set", "tesk.swaggerUi.enabled=1"),
        ("--set-json", "tesk.swaggerUi.enabled=[true]"),
        ("--set-json", "tesk.swaggerUi=true"),
        ("--set-json", "tesk.swaggerUi=false"),
    ],
)
def test_swagger_ui_invalid(args: tuple[str, ...]) -> None:
    """Anything but true or false (or null) fails, as it would stop tesk-api."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "tesk.swaggerUi.enabled must be true or false" in error.value.stderr


def test_service_info() -> None:
    """The service info is rendered from the values into a ConfigMap."""
    manifests = render()
    config = get(manifests, "ConfigMap", "tesk-service-info")
    assert list(config["data"]) == ["service-info.yaml"]
    assert container(manifests)["volumeMounts"] == [
        {"name": "service-info", "mountPath": "/etc/tesk/service-info"}
    ]
    volumes = deployment(manifests)["spec"]["template"]["spec"]["volumes"]
    assert volumes == [
        {"name": "service-info", "configMap": {"name": "tesk-service-info"}}
    ]
    assert (
        env(manifests)["TESK_API_SERVICE_INFO_LOCATION"]
        == "file:///etc/tesk/service-info/service-info.yaml"
    )


def _service_info(*args: str) -> tuple[dict[str, Any], str]:
    """Render the service info.

    Args:
        args: More `helm template` arguments.

    Returns:
        The service info, parsed, and its text.
    """
    config = get(render(*args), "ConfigMap", "tesk-service-info")
    text: str = config["data"]["service-info.yaml"]
    info: dict[str, Any] = yaml.safe_load(text)
    return info, text


def test_service_info_defaults() -> None:
    """The defaults describe EMBL-EBI's deployment, as the file of 0.1.x did.

    Except for the contact and documentation URLs, which point to this
    repository and its docs, and `type` and `version`, which the chart sets
    (`version` to the tag of the API's image).
    """
    manifests = render()
    assert container(manifests)["image"].endswith(f":{API_TAG}")
    info, text = _service_info()
    assert info == {
        "id": "uk.ac.ebi.tsc.tesk",
        "name": "TESK",
        "type": {"group": "org.ga4gh", "artifact": "TES", "version": "1.1.0"},
        "description": "GA4GH TES Server implementation for Kubernetes",
        "organization": {"name": "EMBL-EBI", "url": "https://www.ebi.ac.uk/"},
        "contactUrl": "https://github.com/elixir-cloud-aai/TESK/issues",
        "documentationUrl": "https://tesk.readthedocs.io/",
        "createdAt": datetime.date(2021, 4, 6),
        "environment": "dev",
        "version": str(METADATA["appVersion"]),
        "storage": ["ftp://ftp-private.ebi.ac.uk"],
        "tesResources_backend_parameters": [],
    }
    # A YAML timestamp, as tesk-api reads `createdAt` (a quoted string fails)
    assert "\ncreatedAt: 2021-04-06\n" in text


def test_service_info_type_artifact() -> None:
    """The artifact of the service info's type is `TES`, in capitals.

    The TES specification and clients use `tes`, but `TES` is right here:
    tesk-api reads `service-info.yaml` with SnakeYAML, which matches the
    name of the Java enum constant `TES`, and serves `"artifact": "tes"`.
    With `tes` in the file, tesk-api (1.2.0) can't read the service info
    and serves an empty body (elixir-cloud-aai/TESK#290).
    """
    info, _ = _service_info()
    assert info["type"] == {"group": "org.ga4gh", "artifact": "TES", "version": "1.1.0"}


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("1.1.0", "1.0.0"),
        ("1.2.0", "1.0.0"),
        ("v1.2.0", "1.0.0"),
        ("1.2.1", "1.0.0"),
        ("1.3.0-rc.1", "1.0.0"),
        # tesk-api 2.0.0 implements TES 1.1 (tesk-api#137), so do its
        # pre-releases
        ("2.0.0-rc.1", "1.1.0"),
        ("2.0.0", "1.1.0"),
        ("v2.0.0", "1.1.0"),
        ("2.1.0", "1.1.0"),
        # Tags that aren't versions are assumed to be newer
        ("dev", "1.1.0"),
        ("0", "1.1.0"),
    ],
)
def test_service_info_type_version(tag: str, expected: str) -> None:
    """The TES version of the service info's type follows the API's image.

    tesk-api 2.0.0 implements TES 1.1.0, earlier releases TES 1.0.0. The
    taskmaster's tag isn't a version here, so it counts as new enough
    (`test_service_info_type_version_tags` checks older taskmasters).

    Args:
        tag: `tesk.image.tag`.
        expected: The expected `type.version`.
    """
    info, _ = _service_info("--set-string", f"tesk.image.tag={tag}", *CORE_DEV)
    assert info["type"]["version"] == expected


@pytest.mark.parametrize(
    ("tag", "expected"),
    [
        ("1.2.0", False),
        ("v1.2.1", False),
        ("2.0.0-rc.1", True),
        ("2.0.0", True),
        ("v2.0.0", True),
        ("2.1.0", True),
        ("dev", True),
    ],
)
def test_service_info_backend_parameters(tag: str, expected: bool) -> None:
    """The service info lists no backend parameters from tesk-api 2.0.0 on.

    TES 1.1 adds `tesResources_backend_parameters`; TESK supports none
    (elixir-cloud-aai/TESK#289). tesk-api before 2.0.0 can't read the
    service info with the field, so it is left out for them.

    Args:
        tag: `tesk.image.tag`.
        expected: Whether the field is rendered.
    """
    info, text = _service_info("--set-string", f"tesk.image.tag={tag}", *CORE_0_11)
    if expected:
        assert info["tesResources_backend_parameters"] == []
        assert "\ntesResources_backend_parameters: []\n" in f"{text}\n"
    else:
        assert "tesResources_backend_parameters" not in text


@pytest.mark.parametrize("tag", ["1.2.1", "dev", "0"])
def test_service_info_version(tag: str) -> None:
    """The version of the service info is the tag of the API's image.

    Args:
        tag: `tesk.image.tag`.
    """
    manifests = render("--set-string", f"tesk.image.tag={tag}", *CORE_0_11)
    assert container(manifests)["image"].endswith(f":{tag}")
    config = get(manifests, "ConfigMap", "tesk-service-info")
    assert yaml.safe_load(config["data"]["service-info.yaml"])["version"] == tag


@pytest.mark.parametrize(
    ("tag", "version"),
    [
        (API_TAG, "2.1.1"),
        ("2.0.0@sha256:" + "a" * 64, "2.0.0"),
        ("sha-156724f@sha256:" + "b" * 64, "sha-156724f"),
    ],
)
def test_service_info_version_digest(tag: str, version: str) -> None:
    """A digest of the API's image tag is left out of the service info's version.

    Args:
        tag: `tesk.image.tag`, with a digest.
        version: The version of the service info.
    """
    manifests = render("--set-string", f"tesk.image.tag={tag}")
    assert container(manifests)["image"].endswith(f":{tag}")
    config = get(manifests, "ConfigMap", "tesk-service-info")
    assert yaml.safe_load(config["data"]["service-info.yaml"])["version"] == version


def test_service_info_version_number(tmp_path: Path) -> None:
    """A numeric tag from a values file is the image's tag and version as written.

    Args:
        tmp_path: A directory for the values file.
    """
    path = tmp_path / "values.yaml"
    path.write_text("tesk:\n  image:\n    tag: 20261110\n")
    manifests = render("--values", str(path))
    assert container(manifests)["image"].endswith(":20261110")
    config = get(manifests, "ConfigMap", "tesk-service-info")
    info = yaml.safe_load(config["data"]["service-info.yaml"])
    assert info["version"] == "20261110"


@pytest.mark.parametrize(
    "tag",
    ["2.1.2", "2.1.2-rc.1", "v2.2.0", "3.0.0@sha256:" + "c" * 64],
)
def test_service_info_version_from_api(tag: str) -> None:
    """From tesk-api 2.1.2 on, the service info leaves `version` out.

    tesk-api then reports the version of its build, which stays right
    when only the image changes, e.g., after an automatic patch upgrade
    (elixir-cloud-aai/TESK#354, elixir-cloud-aai/tesk-api#246).

    Args:
        tag: `tesk.image.tag`.
    """
    info, text = _service_info("--set-string", f"tesk.image.tag={tag}")
    assert "version" not in info
    assert "\nversion:" not in f"\n{text}"
    # The TES version is still set
    assert info["type"]["version"] == "1.1.0"


@pytest.mark.parametrize(
    ("tag", "version"),
    [
        ("2.1.1", "2.1.1"),
        ("2.1.1@sha256:" + "d" * 64, "2.1.1"),
        ("2.1", "2.1"),
        ("2.1.2rc1", "2.1.2rc1"),
        ("sha-156724f", "sha-156724f"),
    ],
)
def test_service_info_version_before_api(tag: str, version: str) -> None:
    """Before tesk-api 2.1.2, and for tags that aren't versions, the chart sets the tag.

    tesk-api 2.1.1 and earlier report only the version of the file; tags
    that aren't SemVer versions (e.g., tesk-api's pre-releases `X.Y.ZrcN`
    and dev builds) say more than the version of their build.

    Args:
        tag: `tesk.image.tag`.
        version: The version of the service info.
    """
    info, _ = _service_info("--set-string", f"tesk.image.tag={tag}")
    assert info["version"] == version


def test_service_info_version_value_text() -> None:
    """`serviceInfo.version` stays text as written, also if it looks like a number."""
    info, text = _service_info("--set-string", "serviceInfo.version=1.10")
    assert info["version"] == "1.10"
    assert '\nversion: "1.10"' in text


@pytest.mark.parametrize("tag", [API_TAG, "2.2.0", "dev"])
def test_service_info_version_value(tag: str) -> None:
    """`serviceInfo.version` overrides the version, for every tesk-api.

    Args:
        tag: `tesk.image.tag`.
    """
    info, _ = _service_info(
        "--set-string",
        f"tesk.image.tag={tag}",
        "--set-string",
        "serviceInfo.version=1.0.0-site",
    )
    assert info["version"] == "1.0.0-site"


def test_service_info_version_value_empty() -> None:
    """An empty `serviceInfo.version` (the default) leaves the version to the chart."""
    info, _ = _service_info(
        "--set-string", "tesk.image.tag=2.1.1", "--set-string", "serviceInfo.version="
    )
    assert info["version"] == "2.1.1"


def test_image_tag_number_too_large(tmp_path: Path) -> None:
    """A numeric tag that a float can't hold exactly fails with its key.

    Helm would otherwise render a rounded tag, for the image and the
    version of the service info.

    Args:
        tmp_path: A directory for the values file.
    """
    path = tmp_path / "values.yaml"
    path.write_text("tesk:\n  image:\n    tag: 12345678901234567890\n")
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--values", str(path))
    assert "tesk.image.tag is a number too large" in error.value.stderr


@pytest.mark.parametrize("character", ["\\u0081", "\\u009f", "\\ufffe"])
def test_service_info_control_characters(character: str) -> None:
    """Characters that YAML doesn't allow, and JSON doesn't escape, fail.

    Args:
        character: The character, as a JSON escape.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f'serviceInfo.description="a{character}b"')
    assert "serviceInfo.description has a control character" in error.value.stderr


def test_service_info_values(tmp_path: Path) -> None:
    """All fields of the service info come from the values.

    Args:
        tmp_path: A directory for the values file.
    """
    service_info: dict[str, Any] = {
        "id": "org.example.tes",
        "name": "Example TES",
        "description": 'Text with "quotes", # and: colons',
        "organization": {"name": "Example", "url": "https://example.org/"},
        "contactUrl": "mailto:tes@example.org",
        "documentationUrl": "https://example.org/docs",
        "createdAt": "2026-11-10T12:00:00Z",
        "updatedAt": "2026-11-11",
        "environment": "prod",
        "storage": ["s3://bucket", "ftp://ftp.example.org"],
    }
    values = {
        "tesk": {
            "image": {"tag": "1.2.1"},
            "taskmaster": {"image": {"tag": "0.11.0"}},
            "filer": {"image": {"tag": "0.11.0"}},
        },
        "serviceInfo": service_info,
    }
    path = tmp_path / "values.yaml"
    path.write_text(yaml.safe_dump(values))
    info, text = _service_info("--values", str(path))
    expected = dict(service_info)
    expected["createdAt"] = datetime.datetime(2026, 11, 10, 12, tzinfo=datetime.UTC)
    expected["updatedAt"] = datetime.date(2026, 11, 11)
    expected["type"] = {"group": "org.ga4gh", "artifact": "TES", "version": "1.0.0"}
    expected["version"] = "1.2.1"
    assert info == expected
    assert "\ncreatedAt: 2026-11-10T12:00:00Z\n" in text


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "serviceInfo.description="),
        ("--set", "serviceInfo.description=null"),
    ],
)
def test_service_info_optional(args: tuple[str, ...]) -> None:
    """Optional fields that are empty or null are left out.

    Args:
        args: More `helm template` arguments.
    """
    info, _ = _service_info(
        *args,
        "--set",
        "serviceInfo.contactUrl=",
        "--set",
        "serviceInfo.documentationUrl=null",
        "--set",
        "serviceInfo.createdAt=",
        "--set",
        "serviceInfo.environment=",
        "--set-json",
        "serviceInfo.storage=[]",
    )
    for field in (
        "description",
        "contactUrl",
        "documentationUrl",
        "createdAt",
        "updatedAt",
        "environment",
        "storage",
    ):
        assert field not in info, field
    # `tesResources_backend_parameters` is set by the chart, not optional
    assert set(info) == {
        "id",
        "name",
        "type",
        "organization",
        "version",
        "tesResources_backend_parameters",
    }


@pytest.mark.parametrize(
    ("field", "args", "value"),
    [
        ("id", ("--set", "serviceInfo.id=12345"), "12345"),
        ("name", ("--set", "serviceInfo.name=true"), "true"),
        (
            "environment",
            ("--set-string", "serviceInfo.environment=2026-11-10"),
            "2026-11-10",
        ),
        ("name", ("--set-json", 'serviceInfo.name="a\\u007fb\\u0085c"'), "a\x7fb\x85c"),
        ("description", ("--set-json", 'serviceInfo.description="a\\nb"'), "a\nb"),
    ],
)
def test_service_info_strings(field: str, args: tuple[str, ...], value: str) -> None:
    """Text fields stay strings, also if YAML would read them otherwise.

    tesk-api reads them as strings; a date would fail as one. Characters that
    YAML doesn't allow as they are (DEL, NEL) are escaped.

    Args:
        field: The field of the service info.
        args: More `helm template` arguments.
        value: The expected text.
    """
    info, _ = _service_info(*args)
    assert isinstance(info[field], str)
    assert info[field] == value


def test_service_info_numbers_values_file(tmp_path: Path) -> None:
    """Whole numbers from a values file are rendered as written, up to 2^53.

    Args:
        tmp_path: A directory for the values files.
    """
    path = tmp_path / "values.yaml"
    path.write_text("serviceInfo:\n  id: 12345678\n")
    info, _ = _service_info("--values", str(path))
    assert info["id"] == "12345678"
    path.write_text("serviceInfo:\n  id: 12345678901234567890\n")
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--values", str(path))
    assert "serviceInfo.id is a number too large" in error.value.stderr


@pytest.mark.parametrize(
    "field",
    ["id", "name", "organization.name", "organization.url"],
)
def test_service_info_required(field: str) -> None:
    """The fields that the service info specification requires must be set.

    Args:
        field: The field under `serviceInfo`.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set", f"serviceInfo.{field}=")
    assert f"serviceInfo.{field} must be set" in error.value.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "serviceInfo.createdAt=yesterday"),
        ("--set", "serviceInfo.updatedAt=2026-13-01x"),
        ("--set", "serviceInfo.createdAt=10.11.2026"),
        # YAML 1.1 reads dates with one-digit months or days as text
        ("--set", "serviceInfo.createdAt=2026-1-5"),
        ("--set", "serviceInfo.updatedAt=2026-11-1"),
        ("--set", "serviceInfo.existingConfigMap=false"),
        ("--set-json", "serviceInfo.storage=[1]"),
        ("--set-json", "serviceInfo.organization=[]"),
        ("--set-json", "serviceInfo.storage={}"),
        ("--set", "serviceInfo.organization.email=a@example.org"),
        ("--set", "serviceInfo.type.group=org.example"),
        ("--set-json", "serviceInfo.version={}"),
    ],
)
def test_service_info_invalid(args: tuple[str, ...]) -> None:
    """The schema rejects dates that aren't YAML timestamps, and unknown keys.

    tesk-api can't read the file otherwise, and answers without service
    info; `type` is set by the chart.

    Args:
        args: More `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize("value", ["today", "2026-1-5"])
def test_service_info_invalid_without_schema(value: str) -> None:
    """The templates check the dates too, also without the schema.

    Args:
        value: `serviceInfo.createdAt`.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--skip-schema-validation", "--set", f"serviceInfo.createdAt={value}")
    assert "serviceInfo.createdAt must be a date" in error.value.stderr


@pytest.mark.parametrize(
    "value",
    [
        "2021-02-30",
        "2021-13-01",
        "2021-2-30T12:00:00Z",
        "2021-04-06T24:00:00Z",
        "2021-04-06T12:60:00Z",
        "2021-04-06T12:00:60Z",
    ],
)
def test_service_info_impossible_dates(value: str) -> None:
    """Dates and times that don't exist fail, though they look like timestamps.

    SnakeYAML would read them as other dates (e.g., 2021-02-30 as
    2021-03-02).

    Args:
        value: `serviceInfo.createdAt`.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-string", f"serviceInfo.createdAt={value}")
    assert "serviceInfo.createdAt must be a date" in error.value.stderr


def test_service_info_existing_config_map_schema() -> None:
    """With an existing ConfigMap, the other fields are still checked."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(
            "--set",
            "serviceInfo.existingConfigMap=my-service-info",
            "--set",
            "serviceInfo.createdAt=today",
        )
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-11-10", datetime.date(2026, 11, 10)),
        (
            "2026-1-5T1:00:00Z",
            datetime.datetime(2026, 1, 5, 1, tzinfo=datetime.UTC),
        ),
        (
            "2026-11-10 12:00:00.5 +01:00",
            datetime.datetime(
                2026,
                11,
                10,
                12,
                0,
                0,
                500000,
                tzinfo=datetime.timezone(datetime.timedelta(hours=1)),
            ),
        ),
    ],
)
def test_service_info_timestamps(value: str, expected: datetime.date) -> None:
    """Dates that pass the checks are YAML 1.1 timestamps.

    PyYAML resolves timestamps as SnakeYAML, which tesk-api uses, does.

    Args:
        value: `serviceInfo.createdAt`.
        expected: The timestamp that YAML reads.
    """
    info, _ = _service_info("--set-string", f"serviceInfo.createdAt={value}")
    assert info["createdAt"] == expected


def test_service_info_existing_config_map_unset() -> None:
    """Without the schema, `existingConfigMap: false` is set, consistently."""
    manifests = render(
        "--skip-schema-validation", "--set", "serviceInfo.existingConfigMap=false"
    )
    assert find(manifests, "ConfigMap", "tesk-service-info") is None
    volumes = deployment(manifests)["spec"]["template"]["spec"]["volumes"]
    assert volumes[0]["configMap"] == {"name": "false"}


def test_service_info_existing_config_map() -> None:
    """An existing ConfigMap replaces the chart's."""
    manifests = render("--set", "serviceInfo.existingConfigMap=my-service-info")
    assert find(manifests, "ConfigMap", "tesk-service-info") is None
    volumes = deployment(manifests)["spec"]["template"]["spec"]["volumes"]
    assert volumes == [
        {"name": "service-info", "configMap": {"name": "my-service-info"}}
    ]
    annotations = deployment(manifests)["spec"]["template"]["metadata"].get(
        "annotations", {}
    )
    assert "checksum/service-info" not in annotations


def test_service_info_checksum() -> None:
    """A change of the service info restarts the API's pod.

    tesk-api reads the file at startup, and then only every hour.
    """

    def checksum(*args: str) -> str:
        meta = deployment(render(*args))["spec"]["template"]["metadata"]
        value: str = meta["annotations"]["checksum/service-info"]
        return value

    assert checksum() == checksum()
    assert checksum() != checksum("--set", "serviceInfo.environment=prod")
    # Together with the executors' checksum
    meta = deployment(
        render("--set-json", 'tesk.executor.securityContext={"runAsUser": 1000}')
    )["spec"]["template"]["metadata"]
    assert set(meta["annotations"]) == {
        "checksum/service-info",
        "checksum/executor-config",
    }


@pytest.mark.parametrize(
    ("args", "noted"),
    [
        ((), True),
        (("--set", "serviceInfo.id=org.example.tes"), False),
        (("--set", "serviceInfo.existingConfigMap=mine"), False),
    ],
)
def test_notes_service_info(tmp_path: Path, args: tuple[str, ...], noted: bool) -> None:
    """The notes remind operators to describe their deployment.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: More `helm template` arguments.
        noted: Whether the notes have the reminder.
    """
    # The notes compare the ID with the default of `values.yaml`
    assert VALUES["serviceInfo"]["id"] == "uk.ac.ebi.tsc.tesk"
    text = notes(*args, tmp_path=tmp_path)
    assert ("NOTE: serviceInfo.id is the chart's default" in text) == noted


def test_service_info_file_removed() -> None:
    """The service info no longer comes from a file of the chart."""
    assert not (CHART / "service-info").exists()


def test_ingress() -> None:
    """The ingress routes the host to the API, with TLS if a secret is set."""
    manifests = render(
        "--set",
        "hostName=tes.example.org",
        "--set",
        "ingress.className=nginx",
    )
    spec = get(manifests, "Ingress", "tesk")["spec"]
    assert spec["ingressClassName"] == "nginx"
    # Also a class that YAML reads as 0; empty uses the cluster's default
    zero = get(render("--set", "ingress.className=0"), "Ingress", "tesk")["spec"]
    assert zero["ingressClassName"] == "0"
    assert "ingressClassName" not in get(render(), "Ingress", "tesk")["spec"]
    assert "tls" not in spec
    assert spec["rules"][0]["host"] == "tes.example.org"
    backend = spec["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend == {"name": "tesk-api", "port": {"number": 8080}}
    manifests = render(
        "--set",
        "hostName=tes.example.org",
        "--set",
        "ingress.tlsSecretName=tls",
    )
    spec = get(manifests, "Ingress", "tesk")["spec"]
    assert spec["tls"] == [{"hosts": ["tes.example.org"], "secretName": "tls"}]


def test_ingress_path_and_annotations() -> None:
    """The ingress path is the API's context path; annotations are optional."""
    manifests = render(
        "--set",
        "ingress.path=/tesk",
        "--set-json",
        'ingress.annotations={"a.example.org/b":"c"}',
    )
    ingress = get(manifests, "Ingress", "tesk")
    # Maps are merged with the default annotations
    assert ingress["metadata"]["annotations"]["a.example.org/b"] == "c"
    assert ingress["spec"]["rules"][0]["http"]["paths"][0]["path"] == "/tesk"
    assert env(manifests)["SERVER_SERVLET_CONTEXT_PATH"] == "/tesk"
    manifests = render("--set", "ingress.annotations=null")
    ingress = get(manifests, "Ingress", "tesk")
    assert "annotations" not in ingress["metadata"]


def test_ingress_disabled() -> None:
    """Without the ingress, there is no route either outside OpenShift."""
    manifests = render("--set", "ingress.enabled=false")
    assert find(manifests, "Ingress", "tesk") is None
    assert find(manifests, "Route", "tesk") is None


def test_openshift_route() -> None:
    """On OpenShift, a route replaces the ingress, if that is disabled."""
    openshift = ("--api-versions", "route.openshift.io/v1")
    manifests = render(
        *openshift,
        "--set",
        "ingress.enabled=false",
        "--set",
        "hostName=tes.example.org",
    )
    route = get(manifests, "Route", "tesk")
    assert route["spec"]["host"] == "tes.example.org"
    assert route["spec"]["to"]["name"] == "tesk-api"
    assert route["spec"]["tls"]["termination"] == "edge"
    assert find(render(*openshift), "Route", "tesk") is None
    # Only false creates a route, not a missing switch
    manifests = render(*openshift, "--set", "ingress.enabled=null")
    assert find(manifests, "Route", "tesk") is None


def test_node_port() -> None:
    """A NodePort service gets its port from the values."""
    manifests = render(
        "--set", "service.type=NodePort", "--set", "service.nodePort=31567"
    )
    service = get(manifests, "Service", "tesk-api")["spec"]
    assert service["type"] == "NodePort"
    assert service["ports"] == [{"port": 8080, "nodePort": 31567}]


# The taskmasters' variable with the name of the secret that the filers
# mount for S3 (#368): only with `storage: s3`, so that taskmasters that
# read it mount no secret otherwise
S3_SECRET_VARIABLE = "TESK_API_TASKMASTER_ENVIRONMENT_TESK_S3_SECRET_NAME"  # noqa: S105


def _s3_chart(tmp_path: Path) -> Path:
    """Copy the chart with S3 configuration files.

    Args:
        tmp_path: A directory for the copy.

    Returns:
        The copy.
    """
    chart = copy_chart(tmp_path)
    for name in ("config", "credentials"):
        (chart / "s3-config" / name).write_text("[default]\n")
    return chart


def test_storage_s3(tmp_path: Path) -> None:
    """S3 storage renders the secret from the files in `s3-config/`."""
    chart = tmp_path / "tesk"
    shutil.copytree(CHART, chart)
    files = {
        "config": "[default]\nregion = eu-north-1\n",
        "credentials": "[default]\naws_access_key_id = test\n",
    }
    for name, content in files.items():
        (chart / "s3-config" / name).write_text(content)
    manifests = render("--set", "storage=s3", chart=chart)
    data = get(manifests, "Secret", "aws-secret")["data"]
    assert {name: base64.b64decode(value).decode() for name, value in data.items()} == (
        files
    )
    # The taskmasters get the secret's name (#368); taskmasters up to 0.13.0
    # ignore the variable and mount `aws-secret` by name
    assert env(manifests)[S3_SECRET_VARIABLE] == "aws-secret"
    assert find(render(chart=chart), "Secret", "aws-secret") is None


@pytest.mark.parametrize(
    "args",
    [
        (),
        ("--set", "storage=none"),
        ("--set", "storage=openstack"),
        ("--set", "storage=S3"),
        ("--set", "s3.createSecret=true"),
        ("--set", "s3.createSecret=false"),
    ],
)
def test_storage_without_s3(args: tuple[str, ...], tmp_path: Path) -> None:
    """Without `storage: s3`, the chart names no S3 secret (#368).

    It creates no secret and names none to the taskmasters, also when the S3
    values are set, so that taskmasters that read the name mount no secret
    that exists in the namespace for another reason.

    Args:
        args: Values without `storage: s3`.
        tmp_path: A directory for a copy of the chart with S3 files.
    """
    manifests = render(*args, chart=_s3_chart(tmp_path))
    assert S3_SECRET_VARIABLE not in env(manifests)
    assert not [m for m in manifests if m["kind"] == "Secret"]


@pytest.mark.parametrize(
    ("args", "created"),
    [
        ((), True),
        (("--set", "s3=null"), True),
        (("--set", "s3.createSecret=null"), True),
        (("--set", "s3.createSecret=false"), False),
    ],
)
def test_storage_s3_create_secret(
    args: tuple[str, ...], created: bool, tmp_path: Path
) -> None:
    """`s3.createSecret: false` mounts a secret `aws-secret` of the operator.

    Args:
        args: Values of `s3`.
        created: Whether the chart creates the secret.
        tmp_path: A directory for a copy of the chart with S3 files.
    """
    manifests = render("--set", "storage=s3", *args, chart=_s3_chart(tmp_path))
    assert env(manifests)[S3_SECRET_VARIABLE] == "aws-secret"
    secrets = [m["metadata"]["name"] for m in manifests if m["kind"] == "Secret"]
    assert secrets == (["aws-secret"] if created else [])


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ("--set", "s3.secretName=tesk-s3"),
            "at '/s3': additional properties 'secretName' not allowed",
        ),
        (("--set", "s3.createSecret=yes"), "at '/s3/createSecret': got string, want"),
    ],
)
def test_storage_s3_invalid(
    args: tuple[str, ...], message: str, tmp_path: Path
) -> None:
    """The schema refuses unknown keys and non-booleans under `s3`.

    The secret's name isn't a value yet: no taskmaster release reads it.

    Args:
        args: Invalid S3 values.
        message: Part of the expected error.
        tmp_path: A directory for a copy of the chart with S3 files.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set", "storage=s3", *args, chart=_s3_chart(tmp_path))
    assert message in error.value.stderr


def test_storage_openstack() -> None:
    """OpenStack storage renders a default Cinder storage class."""
    manifests = render("--set", "storage=openstack")
    storage_class = get(manifests, "StorageClass", "tesk-gold")
    assert storage_class["provisioner"] == "kubernetes.io/cinder"


def test_storage_class() -> None:
    """A storage class for the tasks' volumes is passed on."""
    manifests = render("--set", "storageClass=fast")
    variables = env(manifests)
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_STORAGE_CLASS_NAME"] == "fast"


def test_ftp() -> None:
    """FTP credentials, a netrc secret and a host FTP server are optional."""
    manifests = render(
        "--set",
        "ftp.classicFtpSecret=",
        "--set",
        "ftp.netrcSecret=netrc",
        "--set",
        "ftp.hostIp=10.0.0.1",
    )
    assert find(manifests, "Secret", "tesk-ftp") is None
    assert ".netrc" in get(manifests, "Secret", "netrc")["stringData"]
    variables = env(manifests)
    assert "TESK_API_TASKMASTER_FTP_SECRET_NAME" not in variables
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_NETRC_SECRET_NAME"] == "netrc"  # noqa: S105
    endpoints = get(manifests, "Endpoints", "ftp")
    assert endpoints["subsets"][0]["addresses"] == [{"ip": "10.0.0.1"}]
    assert get(manifests, "Service", "ftp")["spec"]["ports"][0]["port"] == 21


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), None),
        (("--set-json", "ftp.hosts=[]"), None),
        (("--set", "ftp.hosts=null"), None),
        (("--set", "ftp.hosts={ftp.example.org}"), "ftp.example.org"),
        (
            ("--set", "ftp.hosts={ftp.example.org,data.example.org:2121}"),
            "ftp.example.org,data.example.org:2121",
        ),
        (("--set-json", 'ftp.hosts=["[2001:db8::1]:21"]'), "[2001:db8::1]:21"),
    ],
)
def test_ftp_hosts(args: tuple[str, ...], expected: str | None) -> None:
    """`ftp.hosts` reaches the taskmaster as `TESK_FTP_HOSTS`, if not empty.

    Args:
        args: The `helm template` arguments.
        expected: The value of the variable, or `None` if it is not set.
    """
    variables = env(render(*args))
    assert variables.get("TESK_API_TASKMASTER_ENVIRONMENT_TESK_FTP_HOSTS") == expected


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "ftp.hosts=ftp.example.org"),
        ("--set-json", "ftp.hosts=[1]"),
        ("--set-json", 'ftp.hosts=["a,b"]'),
        ("--set-json", 'ftp.hosts=[""]'),
        ("--set-json", 'ftp.hosts=["ftp://ftp.example.org"]'),
        ("--set-json", 'ftp.hosts=["user@ftp.example.org"]'),
        ("--set-json", 'ftp.hosts=["ftp.example.org/"]'),
        ("--set-json", 'ftp.hosts=[" ftp.example.org"]'),
        ("--set-json", 'ftp.hosts=["ftp.example.org:"]'),
        ("--set-json", 'ftp.hosts=["2001:db8::1"]'),
        ("--set-json", 'ftp.hosts=["[::1"]'),
        ("--set-json", 'ftp.hosts=[":21"]'),
        ("--set-json", 'ftp.hosts=["ftp.example.org:abc"]'),
        ("--set-json", 'ftp.hosts=["ftp.example.org:0"]'),
        ("--set-json", 'ftp.hosts=["ftp.example.org\\u000b"]'),
        ("--set-json", 'ftp.hosts=["*.example.org"]'),
        ("--set-json", 'ftp.hosts=["ftp.example.org:65536"]'),
    ],
)
def test_ftp_hosts_invalid(args: tuple[str, ...]) -> None:
    """`ftp.hosts` entries are hosts, with a port or not, and nothing else.

    Args:
        args: The `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError):
        render(*args)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), None),
        (("--set-json", "ftp.httpHosts=[]"), None),
        (("--set", "ftp.httpHosts=null"), None),
        (("--set", "ftp.netrcSecret=netrc"), None),
        (("--set", "ftp.httpHosts={data.example.org}"), "data.example.org"),
        (
            (
                "--set-json",
                'ftp.httpHosts=["data.example.org:8443","http://files.internal:8080",'
                '"https://store.example.org","[2001:db8::1]:443"]',
            ),
            "data.example.org:8443,http://files.internal:8080,"
            "https://store.example.org,[2001:db8::1]:443",
        ),
    ],
)
def test_http_hosts(args: tuple[str, ...], expected: str | None) -> None:
    """`ftp.httpHosts` reaches the taskmaster as `TESK_HTTP_HOSTS`, if not empty.

    Args:
        args: The `helm template` arguments.
        expected: The value of the variable, or `None` if it is not set.
    """
    variables = env(render(*args))
    name = "TESK_API_TASKMASTER_ENVIRONMENT_TESK_HTTP_HOSTS"
    if expected is None:
        assert name not in variables
    else:
        assert variables[name] == expected
    assert "TESK_API_TASKMASTER_ENVIRONMENT_TESK_FTP_HOSTS" not in variables


@pytest.mark.parametrize(
    "value",
    [
        '"data.example.org"',
        "[1]",
        '["a,b"]',
        '[""]',
        '["ftp://data.example.org"]',
        '["http://"]',
        '["https://user@data.example.org"]',
        '["https://data.example.org/"]',
        '["https://data.example.org/path"]',
        '[" data.example.org"]',
        '["data.example.org:"]',
        '["data.example.org:0"]',
        '["data.example.org:65536"]',
        '["2001:db8::1"]',
        '["[1]"]',
        '["https://[:]:443"]',
        '["*.example.org"]',
        '["b\\u00fccher.example"]',
    ],
)
def test_http_hosts_invalid(value: str) -> None:
    """Other `ftp.httpHosts` entries, which the filer would ignore, fail.

    Args:
        value: The value, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError):
        render("--set-json", f"ftp.httpHosts={value}")


# Filer tags for cases with a taskmaster of another tag: `dev` isn't a
# release version, so the chart doesn't check that it is of the
# taskmaster's release
FILER_DEV = ("--set", "tesk.filer.image.tag=dev")
# Taskmaster and filer before 0.12.0, which tesk-api before 2.0.0 needs
CORE_0_11 = (
    *("--set", "tesk.taskmaster.image.tag=0.11.0"),
    *("--set", "tesk.filer.image.tag=0.11.0"),
)
# Taskmaster and filer tags that aren't versions, which the chart doesn't
# compare with the API's
CORE_DEV = (
    *("--set", "tesk.taskmaster.image.tag=dev"),
    *("--set", "tesk.filer.image.tag=dev"),
)
# The last release that ignores `ftp.httpHosts`, and one after it
CORE_0_13 = (
    *("--set", "tesk.taskmaster.image.tag=0.13.0"),
    *("--set", "tesk.filer.image.tag=0.13.0"),
)
CORE_0_14 = (
    *("--set", "tesk.taskmaster.image.tag=0.14.0"),
    *("--set", "tesk.filer.image.tag=0.14.0"),
)
FILER_OLD = ("--set", "tesk.filer.image.tag=v0.10.6")
FILER_OLD_BARE = ("--set", "tesk.filer.image.tag=0.10.6")
# The filer of the release before the chart's default, for pinned taskmasters
FILER_0_12 = ("--set", "tesk.filer.image.tag=0.12.0")
USER = ("--set", "ftp.username=user")
PASSWORD = ("--set", "ftp.password=s3cr3t")


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((*USER, *PASSWORD), True),
        (USER, True),
        (("--set", "ftp.username=0", *PASSWORD), True),
        (("--set", "ftp.username=false", *PASSWORD), True),
        (PASSWORD, False),
        ((), False),
        ((*USER, *PASSWORD, "--set", "ftp.hosts={ftp.example.org}"), False),
        ((*USER, *PASSWORD, "--set", "ftp.classicFtpSecret="), False),
        ((*USER, *PASSWORD, "--set", "ftp.netrcSecret=netrc"), False),
    ],
)
def test_notes_ftp_hosts(tmp_path: Path, args: tuple[str, ...], warned: bool) -> None:
    """The notes warn about an FTP user name without `ftp.hosts`.

    Any user name, also one that YAML reads as 0 or false, but only if the
    credentials are used: with `ftp.classicFtpSecret` and without `.netrc`.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: The `helm template` arguments.
        warned: Whether the notes warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert f"release tesk in namespace {NAMESPACE}" in text
    assert ("ftp.hosts is empty" in text) is warned
    assert "s3cr3t" not in text


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        (("--set", "ftp.classicFtpSecret=ftp-secret"), True),
        ((), False),
        (("--set", "ftp.classicFtpSecret="), False),
        (("--set", "ftp.classicFtpSecret=false"), False),
        (("--set", "ftp.classicFtpSecret=ftp-secret", *USER), False),
        (("--set", "ftp.classicFtpSecret=ftp-secret", *PASSWORD), False),
    ],
)
def test_notes_ftp_secret_without_credentials(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn about a named FTP secret without credentials.

    The chart creates and passes on no FTP secret then, also not one of that
    name made outside the chart; an unset or empty name needs no warning.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: The `helm template` arguments.
        warned: Whether the notes warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("ftp.classicFtpSecret is set" in text) is warned
    # The section of the upgrade notes that the warning links
    anchor = "#no-ftp-secret-without-credentials"
    assert (anchor in text) is warned
    heading = "### No FTP secret without credentials"
    assert heading in (CHART.parents[1] / "docs" / "upgrading.md").read_text()
    assert "s3cr3t" not in text


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), False),
        (("--set", "auth.clientSecret="), False),
        (("--set", "auth.clientSecret=s3cr3t"), True),
        (("--set", "auth.clientSecret=0"), True),
        ((*AUTH, "--set", "auth.clientSecret=s3cr3t"), True),
    ],
)
def test_notes_client_secret(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn that `auth.clientSecret` is deprecated, if it is set.

    With any value, also one that YAML reads as 0.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: The `helm template` arguments.
        warned: Whether the notes warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("auth.clientSecret is deprecated" in text) is warned
    assert "s3cr3t" not in text


@pytest.mark.parametrize(
    ("args", "keys"),
    [
        ((), []),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=v0.10.6",
                "--set",
                "tesk.filer.image.tag=v0.10.6",
            ),
            ["tesk.taskmaster.image.tag", "tesk.filer.image.tag"],
        ),
        (
            ("--set", "tesk.taskmaster.image.tag=v0.10.6", *FILER_DEV),
            ["tesk.taskmaster.image.tag"],
        ),
        (
            ("--set", "tesk.taskmaster.image.tag=dev", *FILER_OLD),
            ["tesk.filer.image.tag"],
        ),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=0.9.0",
                "--set",
                "tesk.filer.image.tag=0.10.6",
            ),
            ["tesk.taskmaster.image.tag", "tesk.filer.image.tag"],
        ),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=0.11.0",
                "--set",
                "tesk.filer.image.tag=0.11.0",
            ),
            [],
        ),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=v0.10.7",
                "--set",
                "tesk.filer.image.tag=dev",
            ),
            [],
        ),
    ],
)
def test_notes_ftp_hosts_old_images(
    tmp_path: Path, args: tuple[str, ...], keys: list[str]
) -> None:
    """The notes warn if `ftp.hosts` is set, but images are too old for it.

    Release tags up to v0.10.6 (with or without the `v`) ignore `ftp.hosts`;
    other tags (e.g., `0.11.0` or `dev`) are assumed to support it.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: Further `helm template` arguments (image tags).
        keys: The keys of the old image tags that the warning names.
    """
    hosts = ("--set", "ftp.hosts={ftp.example.org}")
    text = notes(*hosts, *args, tmp_path=tmp_path)
    if keys:
        assert f"WARNING: ftp.hosts is set, but {' and '.join(keys)} " in text
    else:
        assert "ftp.hosts is set" not in text
    assert "ftp.hosts is set" not in notes(*args, tmp_path=tmp_path)


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), False),
        (("--set", "ftp.netrcSecret=netrc"), True),
        (("--set", "ftp.netrcSecret=netrc", *CORE_DEV), True),
        (
            (
                *("--set", "ftp.netrcSecret=netrc"),
                *("--set", "ftp.httpHosts={data.example.org}"),
            ),
            False,
        ),
    ],
)
def test_notes_http_hosts(tmp_path: Path, args: tuple[str, ...], warned: bool) -> None:
    """The notes warn about a `.netrc` secret without `ftp.httpHosts`.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: The `helm template` arguments.
        warned: Whether the notes warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("ftp.httpHosts is empty" in text) is warned


@pytest.mark.parametrize(
    ("args", "keys", "sent_to"),
    [
        (
            CORE_0_13,
            ["tesk.taskmaster.image.tag", "tesk.filer.image.tag"],
            "to every host with an entry",
        ),
        (
            (
                *("--set", "tesk.taskmaster.image.tag=dev"),
                *("--set", "tesk.filer.image.tag=0.13.0"),
            ),
            ["tesk.filer.image.tag"],
            "to every host with an entry",
        ),
        (
            ("--set", "tesk.taskmaster.image.tag=v0.13.0@sha256:ab", *FILER_DEV),
            ["tesk.taskmaster.image.tag"],
            "to no host",
        ),
        (CORE_DEV, [], ""),
        (CORE_0_14, [], ""),
    ],
)
def test_notes_http_hosts_old_images(
    tmp_path: Path, args: tuple[str, ...], keys: list[str], sent_to: str
) -> None:
    """The notes warn if `ftp.httpHosts` is set, but images are too old for it.

    Releases up to 0.13.0 ignore it; other tags are assumed to support it. An
    old filer sends the credentials everywhere, a newer one with an old
    taskmaster, which doesn't pass on the hosts, nowhere.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: Further `helm template` arguments (image tags).
        keys: The keys of the old image tags that the warning names.
        sent_to: Where the filer sends the credentials, as the warning says.
    """
    hosts = ("--set", "ftp.httpHosts={data.example.org}")
    netrc = ("--set", "ftp.netrcSecret=netrc")
    text = notes(*hosts, *netrc, *args, tmp_path=tmp_path)
    if keys:
        assert f"WARNING: ftp.httpHosts is set, but {' and '.join(keys)} " in text
        assert sent_to in " ".join(text.split())
    else:
        assert "ftp.httpHosts is set" not in text
    # Without the hosts, or without a `.netrc` file, there is nothing to say
    assert "ftp.httpHosts is set" not in notes(*netrc, *args, tmp_path=tmp_path)
    assert "ftp.httpHosts is set" not in notes(*hosts, *args, tmp_path=tmp_path)


@pytest.mark.parametrize(
    ("tag", "old"),
    [
        # Pre-releases, as tesk-core tags them, and as SemVer
        ("0.13.0rc1", True),
        ("v0.13.0b2", True),
        ("0.13.0-rc.1", True),
        ("0.13.0-alpha.1@sha256:ab", True),
        ("0.12.0a1", True),
        ("0.14.0rc1", False),
        ("0.14.0-rc.1", False),
        # Builds of later commits
        ("dev", False),
        ("latest", False),
        ("sha-a92d1aba131810b25b8caaed8b57cf47c89e84f4", False),
        ("0.13.0-5-ga92d1ab", False),
        ("0.13.0-dev", False),
        ("0.13.0-custom", False),
    ],
)
def test_notes_http_hosts_tags(tmp_path: Path, tag: str, old: bool) -> None:
    """Pre-releases count as their release, builds after a release as newer.

    Args:
        tmp_path: A directory for a copy of the chart.
        tag: The tag of the taskmaster and filer images.
        old: Whether the images ignore `ftp.httpHosts`.
    """
    text = notes(
        *("--set", "ftp.httpHosts={data.example.org}"),
        *("--set", "ftp.netrcSecret=netrc"),
        *("--set", f"tesk.taskmaster.image.tag={tag}"),
        *("--set", f"tesk.filer.image.tag={tag}"),
        tmp_path=tmp_path,
    )
    assert ("WARNING: ftp.httpHosts is set, but" in text) is old


def test_ftp_secret() -> None:
    """The FTP secret holds the credentials from the values."""
    manifests = render("--set", "ftp.username=user", "--set", "ftp.password=pass")
    secret = get(manifests, "Secret", "tesk-ftp")
    assert secret["stringData"] == {"username": "user", "password": "pass"}
    assert env(manifests)["TESK_API_TASKMASTER_FTP_SECRET_NAME"] == "tesk-ftp"  # noqa: S105 (a name)


@pytest.mark.parametrize(
    ("args", "created"),
    [
        ((), False),
        (USER, True),
        (PASSWORD, True),
        (("--set", "ftp.username=0"), True),
        (("--set", "ftp.username=false"), True),
        (("--set", "ftp.username=", "--set", "ftp.password="), False),
        (("--set", "ftp.username=null", "--set", "ftp.password=null"), False),
        (("--set", "ftp.netrcSecret=netrc"), False),
        (("--set", "ftp.hosts={ftp.example.org}"), False),
        (("--set", "ftp.classicFtpSecret=ftp-secret"), False),
    ],
)
def test_ftp_secret_credentials(args: tuple[str, ...], created: bool) -> None:
    """The FTP secret is created only with credentials, and passed on then.

    A user name or a password counts, also one that YAML reads as 0 or false;
    null or empty ones don't. Without them, the API gets no FTP secret, as with
    an empty `ftp.classicFtpSecret`. The taskmasters get its name too
    (`TESK_FTP_SECRET_NAME`), so that the filer jobs of taskmasters 0.12.0
    and later reference the secret instead of holding the credentials.

    Args:
        args: The `helm template` arguments.
        created: Whether the secret is created.
    """
    manifests = render(*args)
    # The secrets but the `.netrc` one (`ftp.netrcSecret`)
    secrets = {
        m["metadata"]["name"]
        for m in manifests
        if m["kind"] == "Secret" and m["metadata"]["name"] != "netrc"
    }
    variables = env(manifests)
    variable = variables.get("TESK_API_TASKMASTER_FTP_SECRET_NAME")
    reference = variables.get("TESK_API_TASKMASTER_ENVIRONMENT_TESK_FTP_SECRET_NAME")
    if created:
        assert secrets == {"tesk-ftp"}
        assert variable == "tesk-ftp"
        assert reference == "tesk-ftp"
    else:
        # Also none of a name of its own (`ftp.classicFtpSecret`)
        assert not secrets
        assert variable is None
        assert reference is None


FILER_CONTEXTS = {
    "podSecurityContext": "TESK_API_TASKMASTER_ENVIRONMENT_FILER_POD_SECURITY_CONTEXT",
    "securityContext": "TESK_API_TASKMASTER_ENVIRONMENT_FILER_SECURITY_CONTEXT",
}


@pytest.mark.parametrize("key", list(FILER_CONTEXTS))
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("null", None),
        ("{}", {}),
        ('{"runAsNonRoot":true,"runAsUser":0}', {"runAsNonRoot": True, "runAsUser": 0}),
        ('{"seccompProfile":null}', {"seccompProfile": None}),
    ],
)
def test_filer_security_contexts(
    key: str, value: str | None, expected: dict[str, Any] | None
) -> None:
    """The filer's security contexts go to the taskmasters as JSON.

    Unset or null leaves the taskmaster's defaults; a map (also `{}`, which
    leaves the context out) replaces them, as written.

    Args:
        key: The value under `tesk.filer`.
        value: The value, as JSON; None leaves it unset.
        expected: The parsed variable, or None if it isn't set.
    """
    args = () if value is None else ("--set-json", f"tesk.filer.{key}={value}")
    variables = env(render(*args))
    if expected is None:
        assert FILER_CONTEXTS[key] not in variables
    else:
        assert json.loads(variables[FILER_CONTEXTS[key]]) == expected


@pytest.mark.parametrize("key", list(FILER_CONTEXTS))
@pytest.mark.parametrize("value", ['"{}"', "[]", "1"])
def test_filer_security_contexts_invalid(key: str, value: str) -> None:
    """Anything but a map or null fails the schema check.

    Args:
        key: The value under `tesk.filer`.
        value: The value, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"tesk.filer.{key}={value}")
    assert key in error.value.stderr


TRICKY_VALUES = [
    "pa#ss",
    "a: b",
    "123456",
    "-",
    "true",
    "null",
    "0123",
    '"quoted" \\ back',
    "{braces}",
    "x #y: z",
]


@pytest.mark.parametrize("value", TRICKY_VALUES)
def test_ftp_secret_quoting(value: str, tmp_path: Path) -> None:
    """The FTP credentials are strings, whatever they contain."""
    values = tmp_path / "secrets.yaml"
    values.write_text(yaml.safe_dump({"ftp": {"username": value, "password": value}}))
    manifests = render("-f", str(values))
    secret = get(manifests, "Secret", "tesk-ftp")
    assert secret["stringData"] == {"username": value, "password": value}


def test_ftp_secret_numeric() -> None:
    """Numbers set with `--set` are rendered as strings."""
    manifests = render("--set", "ftp.username=123", "--set", "ftp.password=456")
    secret = get(manifests, "Secret", "tesk-ftp")
    assert secret["stringData"] == {"username": "123", "password": "456"}


@pytest.mark.parametrize("value", TRICKY_VALUES)
def test_auth_quoting(value: str, tmp_path: Path) -> None:
    """The OAuth client ID and secret are strings."""
    values = tmp_path / "secrets.yaml"
    values.write_text(
        yaml.safe_dump(
            {
                "auth": {
                    "mode": "auth",
                    "clientId": value,
                    "clientSecret": value,
                }
            }
        )
    )
    manifests = render("-f", str(values), *AUTH)
    secret = get(manifests, "Secret", "tesk-oauth-client")
    assert secret["stringData"] == {"id": value, "secret": value}


def test_auth_numeric() -> None:
    """Numbers set with `--set` are strings."""
    manifests = render(
        *AUTH,
        "--set",
        "auth.clientId=123",
        "--set",
        "auth.clientSecret=456",
    )
    secret = get(manifests, "Secret", "tesk-oauth-client")
    assert secret["stringData"] == {"id": "123", "secret": "456"}


@pytest.mark.parametrize(
    ("number", "expected"),
    [(123456789012, "123456789012"), (1000000, "1000000"), (1.5, "1.5")],
)
def test_secret_numbers_values_file(
    number: float, expected: str, tmp_path: Path
) -> None:
    """Numbers in a values file are rendered as written, not as floats."""
    values = tmp_path / "secrets.yaml"
    values.write_text(
        yaml.safe_dump(
            {
                "ftp": {"username": number, "password": number},
                "auth": {"mode": "auth", "clientId": number, "clientSecret": number},
            }
        )
    )
    manifests = render("-f", str(values), *AUTH)
    expected_data = {"username": expected, "password": expected}
    assert get(manifests, "Secret", "tesk-ftp")["stringData"] == expected_data
    assert get(manifests, "Secret", "tesk-oauth-client")["stringData"] == {
        "id": expected,
        "secret": expected,
    }


def test_oauth_client_checksum() -> None:
    """A checksum of the OAuth client's data restarts the API's pod on changes.

    tesk-api reads the client ID from the Secret into a variable at startup
    only. The checksum is of the Secret's data only, so that the chart's
    version or labels don't restart the pod.
    """

    def checksum(*args: str) -> str | None:
        manifests = render(*args)
        metadata = get(manifests, "Deployment", "tesk-api")["spec"]["template"]
        return metadata["metadata"].get("annotations", {}).get("checksum/oauth-client")

    assert checksum() is None
    unset = checksum(*AUTH)
    first = checksum(*AUTH, "--set", "auth.clientId=first")
    second = checksum(*AUTH, "--set", "auth.clientId=second")
    secret = checksum(
        *AUTH, "--set", "auth.clientId=first", "--set", "auth.clientSecret=s"
    )
    assert len({unset, first, second, secret}) == 4
    # Of the Secret's data only
    data = 'id: "first"\nsecret: ""'
    assert first == hashlib.sha256(data.encode()).hexdigest()


def test_secret_unset() -> None:
    """Unset credentials render empty, not null.

    Without FTP credentials, there is no FTP secret (see
    `test_ftp_secret_credentials`). The client ID and the deprecated client
    secret are empty strings: the API server refuses null in `stringData`
    (see `test_auth_without_client_id`), and an upgrade clears them.
    """
    manifests = render(*AUTH)
    assert find(manifests, "Secret", "tesk-ftp") is None
    assert get(manifests, "Secret", "tesk-oauth-client")["stringData"] == {
        "id": "",
        "secret": "",
    }


def test_secret_number_too_large(tmp_path: Path) -> None:
    """A number that a float can't hold exactly fails with a hint."""
    values = tmp_path / "secrets.yaml"
    values.write_text("ftp:\n  username: 12345678901234567890\n")
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("-f", str(values))
    assert "too large" in error.value.stderr
    assert "--set-string" in error.value.stderr
    assert "12345678901234567890" not in error.value.stderr
    assert "1.2345678901234567e+19" not in error.value.stderr


def test_transfer() -> None:
    """A shared file system for transfers is passed on."""
    manifests = render(
        "--set",
        "transfer.enabled=true",
        "--set",
        "transfer.pvcName=shared",
    )
    variables = env(manifests)
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_TRANSFER_PVC_NAME"] == "shared"
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_HOST_BASE_PATH"] == "/tmp"  # noqa: S108
    assert (
        variables["TESK_API_TASKMASTER_ENVIRONMENT_CONTAINER_BASE_PATH"] == "/transfer"
    )


def test_retries_and_debug() -> None:
    """Retries and debugging are passed on as strings."""
    manifests = render(
        "--set",
        "tesk.executorRetries=5",
        "--set",
        "tesk.filerRetries=3",
        "--set",
        "tesk.debug=true",
    )
    variables = env(manifests)
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_EXECUTOR_BACKOFF_LIMIT"] == "5"
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_FILER_BACKOFF_LIMIT"] == "3"
    assert variables["TESK_API_TASKMASTER_DEBUG"] == "true"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), None),
        (("--set", "tesk.filerHttpTimeout="), None),
        (("--set", "tesk.filerHttpTimeout=null"), None),
        (("--set", "tesk.filerHttpTimeout=600"), "600"),
        (("--set", "tesk.filerHttpTimeout=0.5"), "0.5"),
        (("--set-string", "tesk.filerHttpTimeout=120"), "120"),
    ],
)
def test_filer_http_timeout(args: tuple[str, ...], expected: str | None) -> None:
    """The filer's HTTP timeout is passed on as a string, if it is set.

    Args:
        args: The `helm template` arguments.
        expected: The value of the environment variable; `None` if unset.
    """
    variables = env(render(*args))
    key = "TESK_API_TASKMASTER_ENVIRONMENT_FILER_HTTP_TIMEOUT"
    if expected is None:
        assert key not in variables
    else:
        assert variables[key] == expected


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "tesk.filerHttpTimeout=0"),
        ("--set", "tesk.filerHttpTimeout=-5"),
        ("--set-string", "tesk.filerHttpTimeout=0"),
        ("--set-string", "tesk.filerHttpTimeout=abc"),
        ("--set-string", "tesk.filerHttpTimeout=1e3"),
        ("--set-json", "tesk.filerHttpTimeout=[]"),
        ("--set", "tesk.filerHttpTimeout=1000001"),
        ("--set-string", "tesk.filerHttpTimeout=1000000.5"),
        ("--set-json", "tesk.filerHttpTimeout=1e10"),
    ],
)
def test_filer_http_timeout_invalid(args: tuple[str, ...]) -> None:
    """The schema rejects timeouts that aren't positive numbers.

    Args:
        args: The `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), False),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=v0.10.6",
                "--set",
                "tesk.filer.image.tag=v0.10.6",
            ),
            True,
        ),
        (("--set", "tesk.taskmaster.image.tag=dev", *FILER_OLD), True),
        (("--set", "tesk.taskmaster.image.tag=dev", *FILER_OLD_BARE), True),
        (("--set", "tesk.taskmaster.image.tag=0.10.6", *FILER_DEV), True),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=0.11.0",
                "--set",
                "tesk.filer.image.tag=0.11.0",
            ),
            False,
        ),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=v0.11.0",
                "--set",
                "tesk.filer.image.tag=dev",
            ),
            False,
        ),
    ],
)
def test_notes_filer_http_timeout_old_images(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn if the timeout is set, but images are too old for it.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: Further `helm template` arguments (image tags).
        warned: Whether the notes warn.
    """
    text = notes("--set", "tesk.filerHttpTimeout=600", *args, tmp_path=tmp_path)
    assert ("tesk.filerHttpTimeout is set" in text) is warned
    assert "tesk.filerHttpTimeout is set" not in notes(tmp_path=tmp_path)


def test_filer_http_timeout_values_file(tmp_path: Path) -> None:
    """Numbers in a values file are passed on in a form the filer reads.

    Helm reads them as floats, which Go renders in scientific notation from
    1e6 on; the filer parses that as a number too.

    Args:
        tmp_path: A directory for the values file.
    """
    values = tmp_path / "values.yaml"
    values.write_text("tesk:\n  filerHttpTimeout: 1000000\n")
    variables = env(render("-f", str(values)))
    value = variables["TESK_API_TASKMASTER_ENVIRONMENT_FILER_HTTP_TIMEOUT"]
    assert float(value) == 1_000_000


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((), None),
        (("--set", "tesk.keepFailedPvcs=false"), None),
        (("--set", "tesk.keepFailedPvcs=null"), None),
        (("--set", "tesk.keepFailedPvcs=true"), "true"),
        (("--set-string", "tesk.keepFailedPvcs=true"), "true"),
        (("--set-string", "tesk.keepFailedPvcs=false"), None),
        (("--set-string", "tesk.keepFailedPvcs="), None),
    ],
)
def test_keep_failed_pvcs(args: tuple[str, ...], expected: str | None) -> None:
    """Keeping the PVCs of failed tasks sets the taskmaster's setting.

    Unset or false leaves the setting out, so that the taskmaster deletes
    them (its default). Strings are accepted for tools that set only
    strings.

    Args:
        args: The `helm template` arguments.
        expected: The value of the environment variable; `None` if unset.
    """
    variables = env(render(*args))
    key = "TESK_API_TASKMASTER_ENVIRONMENT_KEEP_FAILED_PVC"
    if expected is None:
        assert key not in variables
    else:
        assert variables[key] == expected


@pytest.mark.parametrize("value", ['"yes"', '"True"', "1", "[]"])
def test_keep_failed_pvcs_invalid(value: str) -> None:
    """The schema rejects values other than true, false, empty or null.

    The strings "true" and "false" pass too, in lowercase only.

    Args:
        value: The value, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", f"tesk.keepFailedPvcs={value}")
    assert "values don't meet the specifications of the schema" in error.value.stderr


def test_keep_failed_pvcs_values_file(tmp_path: Path) -> None:
    """A YAML boolean in a values file keeps the PVCs too.

    Args:
        tmp_path: A directory for the values file.
    """
    values = tmp_path / "values.yaml"
    values.write_text("tesk:\n  keepFailedPvcs: true\n")
    variables = env(render("-f", str(values)))
    assert variables["TESK_API_TASKMASTER_ENVIRONMENT_KEEP_FAILED_PVC"] == "true"


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("--set-json", "tesk.resources=null"), {}),
        (
            ("--set-json", "tesk.resources.limits=null"),
            {"requests": {"cpu": 1, "memory": "2048Mi"}},
        ),
    ],
)
def test_resources_null(args: tuple[str, ...], expected: dict[str, Any]) -> None:
    """Null resources (or limits) render without them."""
    assert container(render(*args))["resources"] == expected


@pytest.mark.parametrize(
    ("args", "variable"),
    [
        (("--set-json", "tesk.taskmaster=null"), "TESK_API_TASKMASTER_IMAGE_NAME"),
        (
            ("--set-json", "tesk.filer.image=null"),
            "TESK_API_TASKMASTER_FILER_IMAGE_NAME",
        ),
    ],
)
def test_images_null(args: tuple[str, ...], variable: str) -> None:
    """A null taskmaster or filer image renders an empty image name."""
    assert env(render(*args))[variable] is None


# Values that render every object of the chart (but the OpenShift Route)
ALL_OBJECTS = (
    "--set",
    "ftp.username=user",
    "--set",
    "ftp.hostIp=10.0.0.1",
    "--set",
    "ftp.netrcSecret=netrc",
    "--set",
    "storage=openstack",
    *AUTH,
    "--set",
    "tesk.executor.podSecurityContext.fsGroup=1",
)


def test_labels() -> None:
    """All objects have the standard labels; selectors use name and instance."""
    manifests = render(*ALL_OBJECTS)
    for manifest in manifests:
        labels = manifest["metadata"]["labels"]
        assert labels.items() >= STANDARD_LABELS.items(), manifest["kind"]
        assert "app" not in labels
    selector = {
        "app.kubernetes.io/name": "tesk",
        "app.kubernetes.io/instance": "tesk",
    }
    spec = deployment(manifests)["spec"]
    assert spec["selector"] == {"matchLabels": selector}
    assert spec["template"]["metadata"]["labels"] == selector
    service = get(manifests, "Service", "tesk-api")
    assert service["spec"]["selector"] == selector


def _names(manifests: list[Manifest]) -> set[tuple[str, str]]:
    """Get the kinds and names of rendered objects.

    Args:
        manifests: The rendered objects.

    Returns:
        The kinds and names.
    """
    return {(m["kind"], m["metadata"]["name"]) for m in manifests}


# Objects whose names are fixed, as others read them by name: taskmasters
# mount the secret `aws-secret` into the filers (#368), and tasks reach the
# host's FTP server as `ftp`
FIXED_NAMES = {("Secret", "aws-secret"), ("Service", "ftp"), ("Endpoints", "ftp")}


def test_names_from_release(tmp_path: Path) -> None:
    """The objects' names start with the release's name (`tesk.fullname`).

    Args:
        tmp_path: A directory for a copy of the chart with S3 files.
    """
    chart = copy_chart(tmp_path)
    for name in ("config", "credentials"):
        (chart / "s3-config" / name).write_text("[default]\n")
    manifests = render(*ALL_OBJECTS, "--set", "storage=s3", chart=chart)
    manifests += render(*ALL_OBJECTS, chart=chart)
    manifests += render(
        "--api-versions", "route.openshift.io/v1", "--set", "ingress.enabled=false"
    )
    assert _names(manifests) == {
        ("ConfigMap", "tesk-executor"),
        ("ConfigMap", "tesk-service-info"),
        ("Deployment", "tesk-api"),
        ("Endpoints", "ftp"),
        ("Ingress", "tesk"),
        ("Role", "tesk-taskmaster"),
        ("RoleBinding", "tesk-taskmaster"),
        ("Route", "tesk"),
        ("Secret", "aws-secret"),
        ("Secret", "netrc"),
        ("Secret", "tesk-ftp"),
        ("Secret", "tesk-oauth-client"),
        ("Service", "ftp"),
        ("Service", "tesk-api"),
        ("ServiceAccount", "tesk-taskmaster"),
        ("StorageClass", "tesk-gold"),
    }


@pytest.mark.parametrize(
    ("release", "args", "prefix", "name"),
    [
        ("tesk", (), "tesk", "tesk"),
        ("prod", (), "prod-tesk", "tesk"),
        ("tesk-prod", (), "tesk-prod", "tesk"),
        ("prod", ("--set", "nameOverride=tes"), "prod-tes", "tes"),
        ("prod", ("--set", "fullnameOverride=tes"), "tes", "tesk"),
        ("x" * 53, (), "x" * 50, "tesk"),
        ("prod", ("--set", "fullnameOverride=" + "y" * 49 + "-z"), "y" * 49, "tesk"),
        ("prod", ("--set", "fullnameOverride=" + "y" * 48 + "--z"), "y" * 48, "tesk"),
    ],
)
def test_fullname(release: str, args: tuple[str, ...], prefix: str, name: str) -> None:
    """The prefix of the names follows `helm create` (`tesk.fullname`).

    It is cut to 50 characters, without a trailing dash, so that the longest
    name (`-service-info`) has at most 63.

    Args:
        release: The release name.
        args: More `helm template` arguments.
        prefix: The expected prefix.
        name: The expected label `app.kubernetes.io/name`.
    """
    manifests = render(*ALL_OBJECTS, *args, release=release)
    names = _names(manifests) - FIXED_NAMES
    assert ("Deployment", f"{prefix}-api") in names
    assert ("ConfigMap", f"{prefix}-service-info") in names
    for _, object_name in names:
        assert len(object_name) <= 63
    labels = deployment(manifests)["spec"]["selector"]["matchLabels"]
    assert labels == {
        "app.kubernetes.io/name": name,
        "app.kubernetes.io/instance": release,
    }


def test_two_releases() -> None:
    """Two releases in one namespace have objects and selectors of their own.

    Apart from the objects with fixed names (`aws-secret`, `ftp`), and those
    named in the values (here, the `.netrc` secret).
    """
    first = render(*ALL_OBJECTS, "--set", "ftp.netrcSecret=netrc-one", release="one")
    second = render(*ALL_OBJECTS, "--set", "ftp.netrcSecret=netrc-two", release="two")
    assert not (_names(first) & _names(second)) - FIXED_NAMES
    assert (
        deployment(first)["spec"]["selector"] != deployment(second)["spec"]["selector"]
    )


def test_names_passed_on() -> None:
    """References between the objects use the derived names.

    tesk-api gets the names of the taskmasters' service account and of the
    FTP secret from its environment.
    """
    manifests = render(*ALL_OBJECTS, release="prod")
    pod = deployment(manifests)["spec"]["template"]["spec"]
    variables = env(manifests)
    account = get(manifests, "ServiceAccount", "prod-tesk-taskmaster")
    name = account["metadata"]["name"]
    assert pod["serviceAccountName"] == name
    assert variables["TESK_API_TASKMASTER_SERVICE_ACCOUNT_NAME"] == name
    binding = get(manifests, "RoleBinding", "prod-tesk-taskmaster")
    assert binding["subjects"] == [{"kind": "ServiceAccount", "name": name}]
    assert binding["roleRef"]["name"] == "prod-tesk-taskmaster"
    get(manifests, "Role", "prod-tesk-taskmaster")
    get(manifests, "Secret", "prod-tesk-ftp")
    assert variables["TESK_API_TASKMASTER_FTP_SECRET_NAME"] == "prod-tesk-ftp"  # noqa: S105
    get(manifests, "Secret", "prod-tesk-oauth-client")
    for key in (
        "TESK_API_SWAGGER_OAUTH_CLIENT_ID",
        "TESK_API_SWAGGER_OAUTH_CLIENT_SECRET",
    ):
        assert variables[key]["secretKeyRef"]["name"] == "prod-tesk-oauth-client"
    get(manifests, "ConfigMap", "prod-tesk-service-info")
    assert pod["volumes"][0]["configMap"]["name"] == "prod-tesk-service-info"
    get(manifests, "Service", "prod-tesk-api")
    ingress = get(manifests, "Ingress", "prod-tesk")["spec"]
    backend = ingress["rules"][0]["http"]["paths"][0]["backend"]["service"]
    assert backend["name"] == "prod-tesk-api"
    route = get(
        render(
            "--api-versions",
            "route.openshift.io/v1",
            "--set",
            "ingress.enabled=false",
            release="prod",
        ),
        "Route",
        "prod-tesk",
    )
    assert route["spec"]["to"]["name"] == "prod-tesk-api"


@pytest.mark.parametrize(
    ("args", "name"),
    [
        ((), "tesk-ftp"),
        (("--set", "ftp.classicFtpSecret=null"), "tesk-ftp"),
        (("--set", "ftp.classicFtpSecret=ftp-secret"), "ftp-secret"),
        (("--set", "ftp.classicFtpSecret="), None),
        (("--set", "ftp.classicFtpSecret=false"), None),
        (("--values", "null"), "tesk-ftp"),
    ],
)
def test_ftp_secret_name(
    args: tuple[str, ...], name: str | None, tmp_path: Path
) -> None:
    """The FTP secret is `<fullname>-ftp`, unless named; empty creates none.

    False (as in earlier versions of the chart) creates none too. Rendered
    with `USER`, as there is no FTP secret without credentials (see
    `test_ftp_secret_credentials`).

    Args:
        args: The `helm template` arguments; `--values null` stands for a
            values file that sets `ftp.classicFtpSecret` to null.
        name: The name of the secret, or `None` if there is none.
        tmp_path: A directory for the values file.
    """
    if args == ("--values", "null"):
        values = tmp_path / "values.yaml"
        values.write_text("ftp:\n  classicFtpSecret: null\n")
        args = ("--values", str(values))
    manifests = render(*args, *USER)
    secrets = {m["metadata"]["name"] for m in manifests if m["kind"] == "Secret"}
    variable = env(manifests).get("TESK_API_TASKMASTER_FTP_SECRET_NAME")
    assert variable == name
    assert secrets == ({name} if name else set())


@pytest.mark.parametrize(("args", "message"), REMOVED + REMOVED_EMPTY)
def test_removed_keys(args: tuple[str, ...], message: str) -> None:
    """Keys of earlier versions of the chart fail, naming their replacements.

    Args:
        args: The `helm template` arguments.
        message: Part of the line of the error that names the key.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "no longer reads" in error.value.stderr
    assert f"  - {message}" in error.value.stderr
    assert "s3cr3t" not in error.value.stderr


def test_removed_keys_all() -> None:
    """The error lists all the removed keys in use at once."""
    args = [arg for options, _ in REMOVED for arg in options]
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    listed = [
        line for line in error.value.stderr.splitlines() if line.startswith("  - ")
    ]
    assert len(listed) == len(REMOVED)
    for _, message in REMOVED:
        assert f"  - {message}" in error.value.stderr


def _removed_keys_of_chart() -> set[str]:
    """Get the removed keys that the chart checks (`tesk.removedValues`).

    Returns:
        The keys, with the maps that hold them (e.g., `tesk.limitsCpu`).
    """
    text = (CHART / "templates" / "_helpers.tpl").read_text()
    start = text.index('{{- define "tesk.removedValues" -}}')
    block = text[start : text.index("{{- end -}}", start)].splitlines()[1:]
    entries = yaml.safe_load("\n".join(block))
    return {".".join(part for part in entry[:2] if part) for entry in entries}


def test_removed_keys_lists() -> None:
    """The chart, these tests and the upgrade notes list the same keys."""
    keys = {args[-1].split("=")[0] for args, _ in REMOVED}
    keys.discard("tesk.image")
    assert keys == _removed_keys_of_chart()
    upgrading = (CHART.parents[1] / "docs" / "upgrading.md").read_text()
    documented = {
        line.split("`")[1]
        for header in ("| Old name | New name |", "| Removed value | Replaced by |")
        for table in upgrading.split(header)[1:]
        for line in table.split("\n\n")[0].splitlines()[2:]
    }
    documented.discard("tesk.image")
    assert documented == keys


def test_removed_keys_link() -> None:
    """The error links to the section of the upgrade notes that exists."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set", "host_name=x")
    anchor = "resource-names-from-the-release-name"
    assert f"upgrading/#{anchor}" in error.value.stderr
    upgrading = (CHART.parents[1] / "docs" / "upgrading.md").read_text()
    assert "\n### Resource names from the release name\n" in upgrading


def test_removed_keys_own_links() -> None:
    """Removed values with a section of their own link only to it."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set-json", 'auth.tokenClients={"enabled": true}')
    assert "resource-names-from-the-release-name" not in error.value.stderr
    assert "Rename or remove them as each line says:" in error.value.stderr
    assert "upgrading/#access-control-of-tesk-api-210" in error.value.stderr


def test_removed_keys_mixed_links() -> None:
    """With a removed value without a section, the heading links the renames."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(
            "--set",
            "host_name=x",
            "--set-json",
            'auth.tokenClients={"enabled": true}',
        )
    assert "upgrading/#resource-names-from-the-release-name" in error.value.stderr
    assert "upgrading/#access-control-of-tesk-api-210" in error.value.stderr


def test_auth_number_too_large_key(tmp_path: Path) -> None:
    """A client ID too large to be exact is named by its full key.

    Args:
        tmp_path: A directory for the values files.
    """
    path = tmp_path / "clients.yaml"
    path.write_text(
        "auth:\n"
        "  issuers:\n"
        "    - url: https://login.example.org/oidc/\n"
        "      audiences: [portal]\n"
        "    - url: https://login.example.net/oidc/\n"
        "      serviceClients:\n"
        "        - clientId: gw\n"
        "        - clientId: 12345678901234567890\n"
        "          allowAnyAudience: true\n"
    )
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(
            "--skip-schema-validation",
            "--values",
            auth_values_file(tmp_path, {}),
            "--values",
            str(path),
        )
    assert "auth.issuers[1].serviceClients[1].clientId is a number too large" in (
        error.value.stderr
    )


@pytest.mark.parametrize(
    ("value", "label"),
    [("tes--", "tes"), ("TESK", "TESK"), ("a_b.c", "a_b.c")],
)
def test_name_override_label(value: str, label: str) -> None:
    """`nameOverride` becomes the label, without trailing dashes.

    Args:
        value: The value of `nameOverride`.
        label: The expected label `app.kubernetes.io/name`.
    """
    manifests = render("--set", f"nameOverride={value}", "--set", "fullnameOverride=t")
    selector = deployment(manifests)["spec"]["selector"]["matchLabels"]
    assert selector["app.kubernetes.io/name"] == label


@pytest.mark.parametrize("value", ["a/b", "-a", "a b"])
def test_name_override_invalid(value: str) -> None:
    """A `nameOverride` that isn't a valid label value fails, with a hint.

    Args:
        value: The value of `nameOverride`.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set", f"nameOverride={value}", "--set", "fullnameOverride=t")
    assert "isn't a valid label value" in error.value.stderr


def test_labels_numeric_release() -> None:
    """A release name or `nameOverride` that looks like a number is a string."""
    manifests = render(
        "--set", "fullnameOverride=tesk", "--set", "nameOverride=456", release="123"
    )
    for manifest in manifests:
        labels = manifest["metadata"]["labels"]
        assert labels["app.kubernetes.io/instance"] == "123"
        assert labels["app.kubernetes.io/name"] == "456"


@pytest.mark.parametrize(
    ("release", "args"),
    [
        ("123", ()),
        ("tesk.prod", ()),
        ("prod", ("--set", "fullnameOverride=Prod")),
        ("prod", ("--set", "nameOverride=TESK")),
    ],
)
def test_invalid_prefix(release: str, args: tuple[str, ...]) -> None:
    """A prefix that isn't a valid Service name fails, with a hint.

    Helm accepts release names that start with a digit or contain dots,
    which Service names can't.

    Args:
        release: The release name.
        args: More `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args, release=release)
    assert "isn't a valid Service name" in error.value.stderr
    assert "fullnameOverride" in error.value.stderr


def test_labels_openshift() -> None:
    """The OpenShift route has the standard labels too."""
    manifests = render(
        "--api-versions", "route.openshift.io/v1", "--set", "ingress.enabled=false"
    )
    labels = get(manifests, "Route", "tesk")["metadata"]["labels"]
    assert labels.items() >= STANDARD_LABELS.items()


def test_notes_template() -> None:
    """`NOTES.txt` only includes the template that `notes` renders."""
    text = (CHART / "templates" / "NOTES.txt").read_text()
    assert text.strip() == '{{- include "tesk.notes" . -}}'


def test_notes(tmp_path: Path) -> None:
    """The notes name the release, and warn only about the default exposure.

    The defaults leave the API open (noauth) behind an Ingress without a
    host name.
    """
    text = notes(tmp_path=tmp_path)
    assert f"release tesk in namespace {NAMESPACE}" in text
    assert "deprecated" not in text
    warnings = [line for line in text.splitlines() if line.startswith("WARNING")]
    assert len(warnings) == 2, warnings
    assert "WARNING: auth.mode is noauth" in text
    assert "WARNING: hostName is empty, so the Ingress matches" in text


def test_chart_metadata() -> None:
    """`Chart.yaml` has the metadata that Helm recommends."""
    assert "EXILIR" not in METADATA["description"]
    assert METADATA["home"] == "https://tesk.readthedocs.io/"
    assert METADATA["sources"]
    assert METADATA["maintainers"]
    assert METADATA["keywords"]
    assert METADATA["icon"].startswith("https://")
    assert METADATA["appVersion"] != "dev"


@pytest.mark.parametrize(
    "args",
    [
        ("--set-json", "tesk=[]"),
        ("--set-json", "tesk.resources=[]"),
        ("--set-json", "tesk.image=[]"),
        ("--set-json", "tesk.port=[]"),
        ("--set-json", "hostName={}"),
        ("--set-json", "auth.serviceInfoPublic=[]"),
        ("--set", "tesk.image.pullPolicy=Sometimes"),
        ("--set-json", "tesk.strategy=[]"),
        ("--set", "tesk.strategy.type=BlueGreen"),
        ("--set-json", "tesk.strategy.rollingUpdate=[]"),
        ("--set-json", "tesk.strategy.rollingUpdate.maxSurge=[]"),
    ],
)
def test_schema_invalid(args: tuple[str, ...]) -> None:
    """The schema rejects values of the wrong type."""
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize(
    "values",
    [
        {"tesk": {"port": "8080", "debug": "true", "executorRetries": "2"}},
        {"service": {"nodePort": "31567", "type": "NodePort"}},
        {
            "tesk": {
                "image": {"tag": 1.2},
                "taskmaster": {"image": {"tag": "0.11.0"}},
                "filer": {"image": {"tag": "0.11.0"}},
            }
        },
        {"auth": {"serviceInfoPublic": "false"}},
        {"auth": {"requireAccessTokenType": "false"}},
        {"authz": {"decisionService": {"timeoutSeconds": "5"}}},
        {"global": {"anything": True}},
        {"ingress": {"className": 123}},
        {"tesk": {"resources": {"limits": {"nvidia.com/gpu": 1}}}},
        {"tesk": {"podSecurityContext": {"fsGroup": 2000}}},
        {"tesk": {"securityContext": {"readOnlyRootFilesystem": True}}},
        {"tesk": {"readinessProbe": {"initialDelaySeconds": 5}}},
        {"ingress": {"annotations": {"a.example.org/b": "c"}}},
    ],
)
def test_schema_permissive(values: dict[str, Any], tmp_path: Path) -> None:
    """The schema accepts strings for scalars, and keys of open maps.

    Open maps are those with Kubernetes' keys (e.g., resources, security
    contexts, probes, annotations), and `global`, which Helm passes on to
    all charts.

    Args:
        values: The values.
        tmp_path: A directory for the values file.
    """
    path = tmp_path / "values.yaml"
    path.write_text(json.dumps(values))
    assert render("--values", str(path))


@pytest.mark.parametrize(
    "key",
    [
        "hostname",
        "tesk.imagePullPolicy",
        "tesk.image.digest",
        "tesk.taskmaster.tag",
        "tesk.filer.image.pullPolicy",
        "tesk.executor.retries",
        "tesk.swaggerUi.enable",
        "tesk.strategy.maxSurge",
        "tesk.strategy.rollingUpdate.surge",
        "transfer.pvc",
        "auth.envSubGroup",
        "auth.issuer",
        "authz.decisionService.uri",
        "authz.decisionService.credentialFile",
        "authz.operation",
        "auth.swaggerOauth.implicit",
        "auth.userInfoURI",
        "service.port",
        "ftp.hostIP",
        "ingress.tls",
    ],
)
def test_schema_unknown_keys(key: str) -> None:
    """The schema rejects unknown keys (e.g., typos) of the chart's own maps.

    Args:
        key: The unknown key.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--set", f"{key}=x")
    assert "values don't meet the specifications of the schema" in error.value.stderr
    assert "additional properties" in error.value.stderr.lower()


def test_schema_removed_keys() -> None:
    """The schema lets the removed keys through, for the chart's hints.

    The templates fail on them with their replacements (`test_removed_keys`);
    the schema describes them as removed.
    """
    schema = json.loads((CHART / "values.schema.json").read_text())
    for key in _removed_keys_of_chart():
        *maps, name = key.split(".")
        node = schema
        for part in maps:
            node = node["properties"][part]
        assert node["properties"][name] == {"$ref": "#/$defs/removed"}, key


def test_dependency(tmp_path: Path) -> None:
    """The chart renders as a dependency switched on by `condition: tesk.enabled`.

    Parent charts set `tesk.enabled`, and Helm passes it on to the chart,
    whose schema must accept it.

    Args:
        tmp_path: A directory for the parent chart.
    """
    parent = tmp_path / "parent"
    (parent / "charts").mkdir(parents=True)
    shutil.copytree(CHART, parent / "charts" / "tesk")
    (parent / "Chart.yaml").write_text(
        "apiVersion: v2\nname: parent\nversion: 0.1.0\n"
        "dependencies:\n  - name: tesk\n"
        f"    version: {METADATA['version']}\n    condition: tesk.enabled\n"
    )
    (parent / "values.yaml").write_text("tesk:\n  enabled: true\n")
    manifests = render(chart=parent)
    assert find(manifests, "Deployment", "tesk-api") is not None
    (parent / "values.yaml").write_text("tesk:\n  enabled: false\n")
    assert render(chart=parent) == []


def test_file_names() -> None:
    """The chart's files have dashed names and the extension `.yaml`.

    Helm's conventions; the names of the partials (`_helpers.tpl`) start with
    an underscore.
    """
    for path in CHART.rglob("*"):
        if path.is_dir():
            continue
        name = path.name.removeprefix("_") if path.suffix == ".tpl" else path.name
        assert "_" not in name, path
        assert ".yml" not in name, path
    template = yaml.safe_load((CHART / "tls-secret.yaml-TEMPLATE").read_text())
    assert re.fullmatch(r"[a-z]([-a-z0-9]*[a-z0-9])?", template["metadata"]["name"])


# Without a tag, tesk-api's version is the chart's appVersion (major and
# minor; (0, 0) if it isn't a version)
_APP_VERSION = re.match(r"v?(\d+)\.(\d+)", str(METADATA["appVersion"]))
APP_VERSION = (int(_APP_VERSION[1]), int(_APP_VERSION[2])) if _APP_VERSION else (0, 0)
SECONDS = {
    "taskTtlSeconds": "TESK_API_TASKMASTER_ENVIRONMENT_TASK_TTL_SECONDS",
    "maxQueueSeconds": "TESK_API_TASKMASTER_ENVIRONMENT_TESK_MAX_QUEUE_SECONDS",
}


@pytest.mark.parametrize("key", list(SECONDS))
@pytest.mark.parametrize(
    "args",
    [("--set", "{}="), ("--set", "{}=null"), ("--set-string", "{}=")],
)
def test_seconds_unset(key: str, args: tuple[str, ...]) -> None:
    """Unset or empty, the taskmasters get no variable (keep, wait forever).

    Args:
        key: The value under `tesk`.
        args: The `helm template` arguments, with `{}` for the value's path.
    """
    variables = env(render(*(arg.format(f"tesk.{key}") for arg in args)))
    assert SECONDS[key] not in variables


def test_max_queue_seconds_default() -> None:
    """By default, pods wait forever for a node: the taskmasters get no limit."""
    assert SECONDS["maxQueueSeconds"] not in env(render())


def test_task_ttl_default() -> None:
    """By default, finished tasks are deleted after 7 days (#366).

    Without a TTL, nothing deletes the jobs of finished tasks, and their
    pods and PVCs fill the namespace's storage.
    """
    assert VALUES["tesk"]["taskTtlSeconds"] == 7 * 24 * 60 * 60
    assert env(render())[SECONDS["taskTtlSeconds"]] == "604800"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # An upgrade with values files that don't set the TTL gets the default
        ("tesk:\n  maxQueueSeconds: 3600\n", "604800"),
        # Empty or null in a values file keeps finished tasks, as before
        ('tesk:\n  taskTtlSeconds: ""\n', None),
        ("tesk:\n  taskTtlSeconds: null\n", None),
        ("tesk:\n  taskTtlSeconds:\n", None),
    ],
)
def test_task_ttl_values_file(tmp_path: Path, text: str, expected: str | None) -> None:
    """A values file without the TTL gets the default; empty or null disables it.

    Args:
        tmp_path: A directory for the values file.
        text: The values file.
        expected: The value of the variable; None if the variable is unset.
    """
    values = tmp_path / "values.yaml"
    values.write_text(text)
    variables = env(render("-f", str(values)))
    assert variables.get(SECONDS["taskTtlSeconds"]) == expected


@pytest.mark.parametrize(
    ("key", "args", "expected"),
    [
        ("taskTtlSeconds", ("--set", "tesk.taskTtlSeconds=86400"), "86400"),
        ("taskTtlSeconds", ("--set", "tesk.taskTtlSeconds=0"), "0"),
        ("taskTtlSeconds", ("--set-string", "tesk.taskTtlSeconds=3600"), "3600"),
        (
            "taskTtlSeconds",
            ("--set", "tesk.taskTtlSeconds=2147483647"),
            "2147483647",
        ),
        ("maxQueueSeconds", ("--set", "tesk.maxQueueSeconds=3600"), "3600"),
        ("maxQueueSeconds", ("--set", "tesk.maxQueueSeconds=1"), "1"),
        ("maxQueueSeconds", ("--set-string", "tesk.maxQueueSeconds=0600"), "600"),
        (
            "taskTtlSeconds",
            ("--set-string", "tesk.taskTtlSeconds=0000000000086400"),
            "86400",
        ),
        ("taskTtlSeconds", ("--set-string", "tesk.taskTtlSeconds=000"), "0"),
    ],
)
def test_seconds(key: str, args: tuple[str, ...], expected: str) -> None:
    """Set, the value is passed on to the taskmasters as whole seconds.

    Args:
        key: The value under `tesk`.
        args: The `helm template` arguments.
        expected: The value of the environment variable.
    """
    assert env(render(*args))[SECONDS[key]] == expected


def test_seconds_values_file(tmp_path: Path) -> None:
    """Numbers in a values file (floats to Helm) are passed on as integers.

    Args:
        tmp_path: A directory for the values file.
    """
    values = tmp_path / "values.yaml"
    values.write_text(
        "tesk:\n  taskTtlSeconds: 2592000\n  maxQueueSeconds: 2147483647\n"
    )
    variables = env(render("-f", str(values)))
    assert variables[SECONDS["taskTtlSeconds"]] == "2592000"
    assert variables[SECONDS["maxQueueSeconds"]] == "2147483647"


@pytest.mark.parametrize(
    "value",
    ["true", "1.5", "-0.5", '{"a": 1}', "[1]"],
)
def test_seconds_invalid_without_schema(value: str) -> None:
    """Without the schema, the chart still fails on values that aren't seconds.

    Otherwise, e.g., `-0.5` would become a TTL of 0, which deletes every task
    as soon as it finishes.

    Args:
        value: The TTL, as JSON.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("--skip-schema-validation", "--set-json", f"tesk.taskTtlSeconds={value}")
    assert "tesk.taskTtlSeconds must be whole seconds" in error.value.stderr


@pytest.mark.parametrize(
    "args",
    [
        ("--set", "tesk.taskTtlSeconds=-1"),
        ("--set", "tesk.taskTtlSeconds=1.5"),
        ("--set", "tesk.taskTtlSeconds=2147483648"),
        ("--set-string", "tesk.taskTtlSeconds=1h"),
        ("--set-string", "tesk.taskTtlSeconds=-1"),
        ("--set-json", "tesk.taskTtlSeconds=[]"),
        ("--set", "tesk.taskTtlSeconds=true"),
        ("--set", "tesk.maxQueueSeconds=0"),
        ("--set", "tesk.maxQueueSeconds=2147483648"),
        ("--set-string", "tesk.maxQueueSeconds=3600s"),
    ],
)
def test_seconds_invalid_schema(args: tuple[str, ...]) -> None:
    """The schema rejects values that aren't whole seconds in range.

    Args:
        args: The `helm template` arguments.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert "values don't meet the specifications of the schema" in error.value.stderr


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (
            ("--set-string", "tesk.taskTtlSeconds=2147483648"),
            "tesk.taskTtlSeconds must be whole seconds from 0 to 2147483647",
        ),
        (
            ("--set-string", "tesk.maxQueueSeconds=0"),
            "tesk.maxQueueSeconds must be whole seconds from 1 to 2147483647",
        ),
        (
            ("--set-string", "tesk.maxQueueSeconds=9999999999"),
            "tesk.maxQueueSeconds must be whole seconds from 1 to 2147483647",
        ),
        (
            ("--set-string", "tesk.taskTtlSeconds=99999999999999999999"),
            "tesk.taskTtlSeconds must be whole seconds from 0 to 2147483647",
        ),
        (
            ("--set-string", "tesk.maxQueueSeconds=0000"),
            "tesk.maxQueueSeconds must be whole seconds from 1 to 2147483647",
        ),
    ],
)
def test_seconds_invalid_range(args: tuple[str, ...], message: str) -> None:
    """Strings of digits out of range fail, as the taskmaster would ignore them.

    Args:
        args: The `helm template` arguments.
        message: The expected error.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert message in error.value.stderr


@pytest.mark.parametrize("key", list(SECONDS))
@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), False),
        (("--set", "tesk.taskmaster.image.tag=v0.10.6", *FILER_DEV), True),
        (("--set", "tesk.taskmaster.image.tag=0.10.6", *FILER_DEV), True),
        (("--set", "tesk.taskmaster.image.tag=v0.12.0", *FILER_0_12), False),
        (("--set", "tesk.taskmaster.image.tag=0.12.0", *FILER_0_12), False),
        (("--set", "tesk.taskmaster.image.tag=dev", *FILER_OLD), False),
        (("--set", "tesk.taskmaster.image.tag=dev"), False),
    ],
)
def test_notes_seconds_old_taskmaster(
    tmp_path: Path, key: str, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn if a value is set, but the taskmaster ignores it.

    Args:
        tmp_path: A directory for a copy of the chart.
        key: The value under `tesk`.
        args: Further `helm template` arguments (image tags).
        warned: Whether the notes warn.
    """
    text = notes("--set", f"tesk.{key}=3600", *args, tmp_path=tmp_path)
    assert (f"tesk.{key} is set, but tesk.taskmaster.image.tag" in text) is warned
    # Only the max queue time depends on the version of tesk-api
    if key == "taskTtlSeconds":
        assert "but tesk-api" not in text
    assert f"tesk.{key} is set" not in notes(tmp_path=tmp_path)


def test_notes_task_ttl_default_old_taskmaster(tmp_path: Path) -> None:
    """The default TTL warns with old taskmasters too, which ignore it.

    Args:
        tmp_path: A directory for a copy of the chart.
    """
    text = notes(
        "--set", "tesk.taskmaster.image.tag=v0.10.6", *FILER_DEV, tmp_path=tmp_path
    )
    assert "tesk.taskTtlSeconds is set, but tesk.taskmaster.image.tag" in text
    assert "tesk.maxQueueSeconds is set" not in text


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), APP_VERSION < (1, 2)),
        (("--set", "tesk.image.tag=1.1.0"), True),
        (("--set", "tesk.image.tag=v1.1"), True),
        (("--set", "tesk.image.tag=1.1.1-rc.1"), True),
        (("--set", "tesk.image.tag=1.2.0-rc.1"), False),
        (("--set", "tesk.image.tag=1.2.0"), False),
        (("--set", "tesk.image.tag=dev"), False),
    ],
)
def test_notes_max_queue_old_api(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn if the max queue time is set with tesk-api 1.1 or older.

    These report a task whose executor was deleted as `COMPLETE`.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: Further `helm template` arguments (image tags).
        warned: Whether the notes warn.
    """
    new_taskmaster = CORE_0_11
    text = notes(
        "--set", "tesk.maxQueueSeconds=3600", *new_taskmaster, *args, tmp_path=tmp_path
    )
    assert ("tesk.maxQueueSeconds is set, but tesk-api" in text) is warned


def _tags(api: str, taskmaster: str) -> tuple[str, ...]:
    """`helm template` arguments with the tags of the API and of tesk-core.

    Args:
        api: The tag of tesk-api's image.
        taskmaster: The tag of the taskmaster's and the filer's images.

    Returns:
        The arguments.
    """
    return (
        *("--set", f"tesk.image.tag={api}"),
        *("--set", f"tesk.taskmaster.image.tag={taskmaster}"),
        *("--set", f"tesk.filer.image.tag={taskmaster}"),
    )


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (("--set-string", "tesk.image.tag=1.2.3-"), "1.1.0"),
        (("--set-string", "tesk.image.tag=1.2.3+"), "1.1.0"),
        (("--set-string", "tesk.image.tag=1.2.3-foo..bar"), "1.1.0"),
        (_tags("1.2.0", "0.12.0-"), "1.0.0"),
        (_tags("1.2.0", "0.12.0+"), "1.0.0"),
        (_tags("1.2.0", "0.12.0-foo..bar"), "1.0.0"),
        (("--set-string", "tesk.image.tag=01.2.3"), "1.1.0"),
        (("--set-string", "tesk.image.tag=1.2.3-01"), "1.1.0"),
        (_tags("1.2.0", "00.12.0"), "1.0.0"),
        (_tags("1.2.0", "0.12.0-01"), "1.0.0"),
    ],
)
def test_malformed_version_tags(
    tmp_path: Path, args: tuple[str, ...], expected: str
) -> None:
    """Tags that look like versions but aren't SemVer render, unchecked.

    They aren't compared, as tags that aren't versions aren't, instead of
    failing the version comparison: such an API tag counts as new, such a
    taskmaster tag isn't checked against the API.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments (image tags).
        expected: The TES version of the service info.
    """
    info, _ = _service_info(*args)
    assert info["type"]["version"] == expected
    # Without the Ingress, whose defaults have warnings of their own
    text = notes(*args, "--set", "ingress.enabled=false", tmp_path=tmp_path)
    assert "WARNING" not in text


@pytest.mark.parametrize(
    ("args", "fails"),
    [
        (("--set", "tesk.image.tag=1.2.0"), True),
        (("--set", "tesk.image.tag=v1.2.0"), True),
        (_tags("1.2.0", "v0.12.0"), True),
        (_tags("1.2.0", "0.13.0"), True),
        (_tags("1.2.0", "0.11.0"), False),
        (_tags("1.2.0", "dev"), False),
        (_tags("1.2.0", "0.12.0-rc.1"), True),
        (_tags("1.9.0-rc.1", "0.12.0"), True),
        (_tags("2.0.0-rc.1", "0.12.0"), False),
        (_tags("2.0.0", "0.11.0"), False),
        (("--set", "tesk.image.tag=2.0.0-rc.1"), False),
        (("--set", "tesk.image.tag=2.0.0"), False),
        (("--set", "tesk.image.tag=dev"), False),
        ((), False),
    ],
)
def test_new_taskmaster_old_api(args: tuple[str, ...], fails: bool) -> None:
    """Taskmaster 0.12.0 or later with tesk-api before 2.0.0 fails.

    Such taskmasters label filer jobs so that older APIs take them for
    executor jobs, and report wrong task states; e.g., values that pin an
    older `tesk.image.tag` but not the taskmaster's.

    Args:
        args: `helm template` arguments (the image tags).
        fails: Whether the installation fails.
    """
    if fails:
        with pytest.raises(subprocess.CalledProcessError) as error:
            render(*args)
        assert "needs tesk-api 2.0.0 or later" in error.value.stderr
    else:
        render(*args)


@pytest.mark.parametrize(
    ("group", "resource", "verbs"),
    [
        ("batch", "jobs", {"create", "delete", "get", "list", "patch"}),
        ("", "configmaps", {"create", "delete", "get"}),
        ("", "events", {"list"}),
    ],
)
def test_role_rights(group: str, resource: str, verbs: set[str]) -> None:
    """The API and the taskmasters (one service account) may manage their objects.

    tesk-api creates a task's job and then its ConfigMap, owned by the job,
    and deletes the job if the ConfigMap fails (tesk-api#117); deleting the
    ConfigMap needs `delete` where OwnerReferencesPermissionEnforcement is
    on. The taskmaster patches its own job with the TTL.

    Args:
        group: The API group.
        resource: The resource.
        verbs: The verbs that the role must grant.
    """
    manifests = render()
    assert (
        deployment(manifests)["spec"]["template"]["spec"]["serviceAccountName"]
        == "tesk-taskmaster"
    )
    granted = {
        verb
        for rule in get(manifests, "Role", "tesk-taskmaster")["rules"]
        if group in rule["apiGroups"] and resource in rule["resources"]
        for verb in rule["verbs"]
    }
    assert verbs <= granted


@pytest.mark.parametrize(
    ("taskmaster", "filer"),
    [
        ("0.11.0", "0.11.0"),
        ("v0.11.0", "0.11.0"),
        ("v0.10.6", "v0.10.6"),
        ("v0.10.2", "v0.10.6"),
        ("0.10.6", "v0.10.2"),
        ("dev", "0.11.0"),
        ("v0.10.6", "latest"),
    ],
)
def test_image_releases_match(taskmaster: str, filer: str) -> None:
    """Taskmaster and filer of the same release, or tags that aren't releases.

    Releases up to v0.10.6 could be mixed; tags that aren't release
    versions (e.g., `dev`) are not checked.

    Args:
        taskmaster: The tag of the taskmaster image.
        filer: The tag of the filer image.
    """
    variables = env(
        render(
            "--set",
            f"tesk.taskmaster.image.tag={taskmaster}",
            "--set",
            f"tesk.filer.image.tag={filer}",
        )
    )
    assert variables["TESK_API_TASKMASTER_IMAGE_VERSION"] == taskmaster
    assert variables["TESK_API_TASKMASTER_FILER_IMAGE_VERSION"] == filer


@pytest.mark.parametrize(
    ("args", "taskmaster", "filer"),
    [
        (("--set", "tesk.taskmaster.image.tag=v0.10.6"), "v0.10.6", "0.13.0"),
        (("--set", "tesk.filer.image.tag=0.10.6"), "0.13.0", "0.10.6"),
        (
            (
                "--set",
                "tesk.taskmaster.image.tag=0.12.0",
                "--set",
                "tesk.filer.image.tag=v0.11.0",
            ),
            "0.12.0",
            "v0.11.0",
        ),
    ],
)
def test_image_releases_mismatch(
    args: tuple[str, ...], taskmaster: str, filer: str
) -> None:
    """Taskmaster and filer of different releases from 0.11.0 on fail.

    The filer of 0.11.0 and later must be of the taskmaster's release.

    Args:
        args: Further `helm template` arguments (image tags).
        taskmaster: The taskmaster's tag that the message names.
        filer: The filer's tag that the message names.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(*args)
    assert (
        f"tesk.taskmaster.image.tag ({taskmaster}) and tesk.filer.image.tag "
        f"({filer}) must be the same release" in error.value.stderr
    )


# A digest suffix of an image tag (`<tag>@sha256:<hex>`), as operators pin
# images by digest
DIGEST = "@sha256:" + "0" * 64


@pytest.mark.parametrize(
    ("args", "fails"),
    [
        (("--set-string", f"tesk.image.tag=1.2.0{DIGEST}"), True),
        (("--set-string", f"tesk.image.tag=v1.2.0{DIGEST}"), True),
        (_tags(f"1.2.0{DIGEST}", "0.11.0"), False),
        (_tags("1.2.0", f"0.12.0{DIGEST}"), True),
        (_tags("1.2.0", f"v0.12.0{DIGEST}"), True),
        (_tags("1.2.0", f"0.11.0{DIGEST}"), False),
        # An unquoted X.Y tag, which Helm reads as a number
        (_tags("1.2.0", "0.12"), True),
        (_tags("1.2.0", "v0.12"), True),
        (_tags("1.2.0", "0.11"), False),
        (_tags(f"2.0.0{DIGEST}", f"0.12.0{DIGEST}"), False),
    ],
)
def test_new_taskmaster_old_api_normalised_tags(
    args: tuple[str, ...], fails: bool
) -> None:
    """The version guard also compares tags with a digest, a `v` or no patch.

    Tags pinned by digest (`1.2.0@sha256:...`) and X.Y tags (`0.12`) are
    compared by their version, instead of skipping the guard.

    Args:
        args: `helm template` arguments (the image tags).
        fails: Whether the installation fails.
    """
    if fails:
        with pytest.raises(subprocess.CalledProcessError) as error:
            render(*args)
        assert "needs tesk-api 2.0.0 or later" in error.value.stderr
    else:
        render(*args)


@pytest.mark.parametrize(
    ("taskmaster", "filer", "fails"),
    [
        (f"0.12.0{DIGEST}", "0.11.0", True),
        (f"0.12.0{DIGEST}", "0.12.0", False),
        (f"0.12.0{DIGEST}", f"v0.12.0@sha256:{'1' * 64}", False),
        ("0.12", "0.12.0", False),
        ("0.12", "0.11.0", True),
    ],
)
def test_image_releases_normalised_tags(
    taskmaster: str, filer: str, fails: bool
) -> None:
    """Taskmaster and filer tags are compared without a digest, as X.Y.Z.

    `--set` keeps `0.12` as text, as a quoted value in a values file
    (`test_image_tag_numbers` covers numbers).

    Args:
        taskmaster: The tag of the taskmaster image.
        filer: The tag of the filer image.
        fails: Whether the installation fails.
    """
    args = (
        *("--set", f"tesk.taskmaster.image.tag={taskmaster}"),
        *("--set", f"tesk.filer.image.tag={filer}"),
    )
    if fails:
        with pytest.raises(subprocess.CalledProcessError) as error:
            render(*args)
        assert "must be the same release" in error.value.stderr
    else:
        variables = env(render(*args))
        assert variables["TESK_API_TASKMASTER_IMAGE_VERSION"] == taskmaster
        assert variables["TESK_API_TASKMASTER_FILER_IMAGE_VERSION"] == filer


@pytest.mark.parametrize(
    ("args", "expected", "parameters"),
    [
        (
            (*CORE_0_11, "--set-string", f"tesk.image.tag=1.2.0{DIGEST}"),
            "1.0.0",
            False,
        ),
        (("--set-string", f"tesk.image.tag=2.0.0{DIGEST}"), "1.1.0", True),
        ((), "1.1.0", True),
        # tesk-api 2.0.0 with a taskmaster before 0.12.0 can't run TES 1.1
        # tasks as asked
        (_tags("2.0.0", "0.11.0"), "1.0.0", True),
        (_tags("2.0.0", f"0.11.0{DIGEST}"), "1.0.0", True),
        (_tags("2.0.0", "v0.10.6"), "1.0.0", True),
        (_tags("2.0.0", "0.12.0-rc.1"), "1.1.0", True),
        (_tags("2.0.0", "dev"), "1.1.0", True),
        (_tags("dev", "0.11.0"), "1.0.0", True),
    ],
)
def test_service_info_type_version_tags(
    args: tuple[str, ...], expected: str, parameters: bool
) -> None:
    """The service info's TES version follows the API and the taskmaster.

    TES 1.1.0 needs tesk-api 2.0.0 and taskmaster 0.12.0 or later (or tags
    that aren't versions); tags pinned by digest count by their version.
    The backend parameters follow the API only, which reads them.

    Args:
        args: `helm template` arguments (the image tags).
        expected: The expected `type.version`.
        parameters: Whether `tesResources_backend_parameters` is rendered.
    """
    info, _ = _service_info(*args)
    assert info["type"]["version"] == expected
    assert ("tesResources_backend_parameters" in info) is parameters


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((), False),
        (_tags("2.0.0", "0.11.0"), True),
        (_tags("v2.0.0", "v0.11.0"), True),
        (_tags("2.1.0", f"0.11.0{DIGEST}"), True),
        (_tags("dev", "0.11.0"), True),
        (_tags("2.0.0-rc.1", "0.11.0"), True),
        (_tags("2.0.0", "0.12.0-rc.1"), False),
        (_tags("2.0.0", "dev"), False),
        (_tags("1.2.0", "0.11.0"), False),
        (_tags("2.0.0", "0.12.0"), False),
    ],
)
def test_notes_new_api_old_taskmaster(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn about tesk-api 2.0.0 with a taskmaster before 0.12.0.

    E.g., after `helm upgrade --reuse-values` from chart 0.3.0: such tasks
    can't use TES 1.1 features as asked.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments (the image tags).
        warned: Whether the notes warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("before 0.12.0, which runs TES 1.1 features" in text) is warned
    anchor = "upgrading/#tesk-api-200-taskmaster-and-filer-0120"
    assert (anchor in text) is warned
    assert ("--reuse-values" in text) is warned
    assert ("GET /service-info reports TES 1.0.0" in " ".join(text.split())) is warned


def test_notes_new_api_old_taskmaster_existing_config_map(tmp_path: Path) -> None:
    """With its own service info, the warning asks to set the TES version.

    The chart doesn't render the service info then.

    Args:
        tmp_path: A directory for a copy of the chart.
    """
    args = (*_tags("2.0.0", "0.11.0"), "--set", "serviceInfo.existingConfigMap=own")
    text = notes(*args, tmp_path=tmp_path)
    assert "Set type.version to 1.0.0 in your service info" in " ".join(text.split())
    assert "reports TES 1.0.0" not in text


@pytest.mark.parametrize("component", ["taskmaster", "filer"])
@pytest.mark.parametrize(
    ("option", "value"),
    [
        ("--set-json", "0.10"),
        # An integer, as `--set` reads it
        ("--set", "12"),
        ("--set", "true"),
    ],
)
def test_image_tag_numbers(component: str, option: str, value: str) -> None:
    """Taskmaster and filer tags that aren't text fail, asking for quotes.

    YAML reads an unquoted 0.10 as 0.1 (and 010 as 8), which would name
    another image.

    Args:
        component: `taskmaster` or `filer`.
        option: The `helm template` option that sets the tag.
        value: The tag.
    """
    with pytest.raises(subprocess.CalledProcessError) as error:
        render(option, f"tesk.{component}.image.tag={value}")
    assert (
        f"tesk.{component}.image.tag is a number or another non-text value: quote it"
        in error.value.stderr
    )


def test_image_tag_octal_values_file(tmp_path: Path) -> None:
    """An unquoted octal-looking tag in a values file fails too.

    Args:
        tmp_path: A directory for the values file.
    """
    values = tmp_path / "values.yaml"
    values.write_text("tesk:\n  taskmaster:\n    image:\n      tag: 010\n")
    with pytest.raises(subprocess.CalledProcessError) as error:
        render("-f", str(values))
    assert "tesk.taskmaster.image.tag is a number" in error.value.stderr


@pytest.mark.parametrize(
    ("args", "warned"),
    [
        ((*USER, *PASSWORD, *CORE_0_11), True),
        ((*PASSWORD, *_tags("1.2.0", "v0.10.6")), True),
        ((*USER, *PASSWORD, *_tags("1.2.0", f"0.11.0{DIGEST}")), True),
        ((*USER, *PASSWORD), False),
        ((*USER, *PASSWORD, *_tags("2.0.0", "dev")), False),
        (CORE_0_11, False),
        ((*USER, *PASSWORD, "--set", "ftp.classicFtpSecret=", *CORE_0_11), False),
    ],
)
def test_notes_ftp_secret_old_taskmaster(
    tmp_path: Path, args: tuple[str, ...], warned: bool
) -> None:
    """The notes warn if FTP credentials go to a taskmaster before 0.12.0.

    Such filer jobs hold the credentials as values, instead of referencing
    the secret.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments.
        warned: Whether the notes warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("hold the FTP credentials as values" in text) is warned
    assert "s3cr3t" not in text


@pytest.mark.parametrize("key", list(FILER_CONTEXTS))
@pytest.mark.parametrize(
    ("value", "tags", "warned"),
    [
        ('{"runAsNonRoot":true}', CORE_0_11, True),
        ("{}", CORE_0_11, True),
        ('{"runAsNonRoot":true}', _tags("1.2.0", "v0.10.6"), True),
        ("null", CORE_0_11, False),
        (None, CORE_0_11, False),
        ('{"runAsNonRoot":true}', (), False),
        ('{"runAsNonRoot":true}', _tags("2.0.0", "dev"), False),
    ],
)
def test_notes_filer_contexts_old_taskmaster(
    tmp_path: Path,
    key: str,
    value: str | None,
    tags: tuple[str, ...],
    warned: bool,
) -> None:
    """The notes warn if filer contexts are set for a taskmaster before 0.12.0.

    Such taskmasters ignore them.

    Args:
        tmp_path: A directory for a copy of the chart.
        key: The value under `tesk.filer`.
        value: The value, as JSON; None leaves it unset.
        tags: `helm template` arguments (the image tags).
        warned: Whether the notes warn.
    """
    args = () if value is None else ("--set-json", f"tesk.filer.{key}={value}")
    text = notes(*args, *tags, tmp_path=tmp_path)
    assert (f"tesk.filer.{key} is set, but" in text) is warned


def test_restricted_values_documented() -> None:
    """The deployment guide's values for restricted namespaces are CI's.

    The smoke test's values (`tests/smoke/restricted/values.yaml`) are the
    guide's, but for the pinned tesk-api tag, so that the documented values
    are those that the restricted chart install proves.
    """
    documented = _yaml_block(
        CHART.parents[1] / "docs" / "deployment.md",
        "## Restricted namespaces and quotas",
    )
    smoke = yaml.safe_load(RESTRICTED_VALUES.read_text())
    smoke["tesk"].pop("image", None)
    assert documented == smoke


def test_api_image_pin() -> None:
    """The default tag of tesk-api is the chart's `appVersion` with a digest.

    A release prep that changes `appVersion` must pin the new release's
    digest too; an empty tag would deploy `appVersion` without one.
    """
    tag = VALUES["tesk"]["image"]["tag"]
    assert re.fullmatch(r"[^@]+@sha256:[0-9a-f]{64}", tag)
    assert tag.split("@")[0] == METADATA["appVersion"]


def test_restricted_values_pin() -> None:
    """The smoke tests don't pin tesk-api once the chart deploys 2.1.0.

    Their pins of dev builds of tesk-api went with the release prep that
    set `appVersion` 2.1.0; the check guards against new ones.
    """
    major, minor, *_ = (int(part) for part in METADATA["appVersion"].split("."))
    for path in (RESTRICTED_VALUES, AUTH_SMOKE_VALUES):
        smoke = yaml.safe_load(path.read_text())
        if (major, minor) >= (2, 1):
            assert "image" not in smoke.get("tesk", {}), (
                f"remove the tesk-api pin of {path}"
            )


AUTH_SMOKE_VALUES = CHART.parents[1] / "tests" / "smoke" / "auth" / "values.yaml"


def test_auth_smoke_values() -> None:
    """The auth smoke test's values render with the sidecar, restricted-ready.

    On top of the restricted case's values, as in the `auth` case of
    `.github/actions/install-chart`: the sidecar meets the `restricted` Pod
    Security Standard with the pod's context and has a CPU limit (for the
    quota), and the policy data have the identities of
    `tests/smoke/auth/matrix.sh`.
    """
    manifests = render("-f", str(RESTRICTED_VALUES), "-f", str(AUTH_SMOKE_VALUES))
    container_ = sidecar(manifests)
    assert container_ is not None
    assert (
        container_["securityContext"].items()
        >= {
            "allowPrivilegeEscalation": False,
            "capabilities": {"drop": ["ALL"]},
        }.items()
    )
    assert container_["resources"]["limits"]["cpu"] == "500m"
    pod = deployment(manifests)["spec"]["template"]["spec"]
    assert (
        pod["securityContext"].items()
        >= {
            "runAsNonRoot": True,
            "seccompProfile": {"type": "RuntimeDefault"},
        }.items()
    )
    assert policy_data(manifests) == {
        "entitlement_claim": "eduperson_entitlement",
        "members": {"values": ["urn:example:tesk-smoke:members"], "prefixes": []},
        "service_clients": [
            {"iss": "http://localhost:9000/", "client_id": "tesk-smoke-gateway"}
        ],
        "image_prefixes": ["alpine:"],
        "services": ["uk.ac.ebi.tsc.tesk"],
    }
    variables = env(manifests)
    assert variables["TESK_API_AUTH_ISSUERS_0_JWKSURI"] == (
        "http://localhost:9000/jwks.json"
    )
    assert variables["TESK_API_AUTHZ_DECISIONSERVICE_URL"] == SIDECAR_URL


@pytest.mark.parametrize(
    ("value", "tags", "warned"),
    [
        ('{"limits":{"cpu":1}}', CORE_0_11, True),
        ("{}", CORE_0_11, True),
        ("null", CORE_0_11, False),
        ('{"limits":{"cpu":1}}', (), False),
    ],
)
def test_notes_filer_resources_old_taskmaster(
    tmp_path: Path, value: str, tags: tuple[str, ...], warned: bool
) -> None:
    """The notes warn if filer resources are set for a taskmaster before 0.12.0.

    Args:
        tmp_path: A directory for a copy of the chart.
        value: The value, as JSON.
        tags: `helm template` arguments (the image tags).
        warned: Whether the notes warn.
    """
    args = ("--set-json", f"tesk.filer.resources={value}")
    text = notes(*args, *tags, tmp_path=tmp_path)
    assert ("tesk.filer.resources is set, but" in text) is warned


@pytest.mark.parametrize(
    ("args", "ignored"),
    [
        ((), None),
        (
            ("--set-json", 'tesk.taskmaster.podSecurityContext={"runAsNonRoot":true}'),
            "tesk.taskmaster.podSecurityContext is set",
        ),
        (
            ("--set-json", 'tesk.taskmaster.securityContext={"privileged":false}'),
            "tesk.taskmaster.securityContext is set",
        ),
        (("--set-json", "tesk.taskmaster.podSecurityContext={}"), None),
        # Settings that ask for nothing, as older ones do anyway
        (("--set-json", "tesk.taskmaster.resources={}"), None),
        (("--set-json", 'tesk.executor.defaultCpu=""'), None),
        (
            ("--set-json", 'tesk.taskmaster.resources={"limits":{"cpu":1}}'),
            "tesk.taskmaster.resources is set",
        ),
        # The fields of the ConfigMap reach all versions
        (("--set-json", f'{EXECUTOR_POD}={{"fsGroup":1,"runAsUser":2}}'), None),
        (("--set-json", f'{EXECUTOR_CONTAINER}={{"runAsNonRoot":true}}'), None),
        (
            (
                "--set-json",
                f'{EXECUTOR_POD}={{"fsGroup":1,"seccompProfile":{{}},"sysctls":[]}}',
            ),
            "tesk.executor.podSecurityContext (seccompProfile, sysctls) is set",
        ),
        (
            ("--set-json", f'{EXECUTOR_CONTAINER}={{"capabilities":{{}}}}'),
            "tesk.executor.securityContext (capabilities) is set",
        ),
        (("--set-string", "tesk.executor.defaultCpu=500m"), "tesk.executor.defaultCpu"),
        (
            (
                "--set-json",
                'tesk.taskmaster.resources={"requests":{"cpu":1}}',
                "--set-json",
                "tesk.executor.defaultCpu=1",
            ),
            "tesk.taskmaster.resources, tesk.executor.defaultCpu are set",
        ),
    ],
)
@pytest.mark.parametrize(
    ("tag", "old"),
    [
        # The chart's default, appVersion
        (None, tuple(int(n) for n in METADATA["appVersion"].split(".")[:2]) < (2, 1)),
        ("v2.0.1", True),
        ("2.1.0", False),
        ("2.1.0-rc.1", False),
        ("dev", False),
    ],
)
def test_notes_task_pod_settings_old_api(
    tmp_path: Path,
    args: tuple[str, ...],
    ignored: str | None,
    tag: str | None,
    old: bool,
) -> None:
    """The notes warn of task pod settings that tesk-api before 2.1.0 ignores.

    The executors' runAs* fields and `fsGroup` reach older versions through
    the ConfigMap, and aren't warned of.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments.
        ignored: The start of the warning, or None if the notes don't warn.
        tag: The tag of tesk-api's image; None keeps the chart's default.
        old: Whether the tag is before 2.1.0.
    """
    tags = () if tag is None else ("--set", f"tesk.image.tag={tag}")
    text = notes(*args, *tags, tmp_path=tmp_path)
    warned = ignored is not None and old
    assert ("deployment/#restricted-namespaces-and-quotas" in text) is warned
    if warned:
        assert f"WARNING: {ignored}" in text


def test_notes_restricted_values_old_api(tmp_path: Path) -> None:
    """With the smoke test's values but tesk-api 2.0.0, the notes warn.

    Args:
        tmp_path: A directory for a copy of the chart.
    """
    text = notes(
        "-f", str(RESTRICTED_VALUES), "--set", "tesk.image.tag=2.0.0", tmp_path=tmp_path
    )
    assert "tesk.taskmaster.podSecurityContext, tesk.taskmaster.securityContext" in text
    assert "tesk.executor.podSecurityContext (seccompProfile)" in text
    assert "tesk.executor.securityContext (allowPrivilegeEscalation, capabilities)" in (
        text
    )
    assert "tesk-api 2.0.0 (tesk.image.tag) ignores them" in text


OPENSHIFT = ("--api-versions", "route.openshift.io/v1")
NO_INGRESS = ("--set", "ingress.enabled=false")
HOST = ("--set", "hostName=tes.example.org")


@pytest.mark.parametrize(
    ("args", "exposure"),
    [
        ((), "an Ingress"),
        (HOST, "an Ingress"),
        ((*NO_INGRESS, *OPENSHIFT), "an OpenShift Route"),
        ((*NO_INGRESS, "--set", "service.type=NodePort"), "a NodePort Service"),
        (
            (*NO_INGRESS, "--set", "service.type=LoadBalancer"),
            "a LoadBalancer Service",
        ),
        (NO_INGRESS, None),
        ((*NO_INGRESS, "--set", "service.type=ClusterIP"), None),
        (("--set", "service.type=NodePort"), "an Ingress and a NodePort Service"),
        (OPENSHIFT, "an Ingress"),
        ((*AUTH, "--set", "auth.clientId=client"), None),
        ((*NO_INGRESS, *OPENSHIFT, *AUTH), None),
    ],
)
def test_notes_noauth_exposed(
    tmp_path: Path, args: tuple[str, ...], exposure: str | None
) -> None:
    """The notes warn if the API is open (noauth) and exposed.

    Exposed: by an Ingress, an OpenShift Route, or a NodePort or
    LoadBalancer Service.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments.
        exposure: What the warning names, or None if the notes don't warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("auth.mode is noauth" in text) is (exposure is not None)
    if exposure:
        assert f"exposed by {exposure}" in text
        assert "deployment/#authentication-and-authorisation" in text


@pytest.mark.parametrize(
    ("args", "effect"),
    [
        ((), "the Ingress matches requests for every host"),
        (("--set", "hostName="), "the Ingress matches requests for every host"),
        (HOST, None),
        (NO_INGRESS, None),
        ((*NO_INGRESS, *OPENSHIFT), "OpenShift gives the Route a generated host"),
        ((*NO_INGRESS, *OPENSHIFT, *HOST), None),
    ],
)
def test_notes_empty_host_name(
    tmp_path: Path, args: tuple[str, ...], effect: str | None
) -> None:
    """The notes warn if an Ingress or a Route gets an empty host name.

    An Ingress rule without a host matches every host; OpenShift generates
    a host name for a Route without one.

    Args:
        tmp_path: A directory for a copy of the chart.
        args: `helm template` arguments.
        effect: What the warning says happens, or None if the notes don't
            warn.
    """
    text = notes(*args, tmp_path=tmp_path)
    assert ("hostName is empty" in text) is (effect is not None)
    assert ("deployment/#exposing-the-api" in text) is (effect is not None)
    if effect:
        assert f"hostName is empty, so {effect}" in text


@pytest.mark.parametrize(
    ("document", "heading", "anchor"),
    [
        (
            "upgrading.md",
            "### tesk-api 2.0.0, taskmaster and filer 0.12.0",
            "upgrading/#tesk-api-200-taskmaster-and-filer-0120",
        ),
        (
            "deployment.md",
            "## Authentication and authorisation",
            "deployment/#authentication-and-authorisation",
        ),
        ("deployment.md", "## Exposing the API", "deployment/#exposing-the-api"),
        (
            "deployment.md",
            "## Restricted namespaces and quotas",
            "deployment/#restricted-namespaces-and-quotas",
        ),
        (
            "upgrading.md",
            "### Security contexts and resources of task pods",
            "upgrading/#security-contexts-and-resources-of-task-pods",
        ),
    ],
)
def test_notes_doc_anchors(document: str, heading: str, anchor: str) -> None:
    """The sections that the new warnings link exist, under those anchors.

    Args:
        document: The file in `docs/`.
        heading: The section's heading.
        anchor: The link's path and anchor, as the notes have it.
    """
    text = (CHART.parents[1] / "docs" / document).read_text()
    assert f"\n{heading}\n" in text
    slug = re.sub(r"[^a-z0-9 -]", "", heading.lstrip("# ").lower()).replace(" ", "-")
    assert anchor.endswith(f"#{slug}")
    helpers = (CHART / "templates" / "_helpers.tpl").read_text()
    assert f"https://tesk.readthedocs.io/en/latest/{anchor}" in helpers


def test_package_leaves_out_secrets(tmp_path: Path) -> None:
    """`helm package` leaves out credentials that the chart doesn't read.

    `secrets.yaml` is passed with `-f`, and `tls-secret.yaml` (from
    `tls-secret.yaml-TEMPLATE`) is applied with kubectl.

    Args:
        tmp_path: A directory for a copy of the chart and the package.
    """
    assert HELM
    chart = copy_chart(tmp_path)
    (chart / "secrets.yaml").write_text("ftp:\n  password: s3cr3t\n")
    (chart / "tls-secret.yaml").write_text("kind: Secret\n")
    subprocess.run(  # noqa: S603 (fixed executable and arguments)
        [HELM, "package", str(chart), "-d", str(tmp_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    (package,) = tmp_path.glob("tesk-*.tgz")
    with tarfile.open(package) as archive:
        names = archive.getnames()
    assert "tesk/values.yaml" in names
    assert "tesk/secrets.yaml" not in names
    assert "tesk/tls-secret.yaml" not in names
