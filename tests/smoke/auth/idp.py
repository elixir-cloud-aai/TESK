"""A mock OIDC issuer for the chart install with `auth.mode: auth`.

Makes an RSA key and its JWKS (`key`), and signs JWT access tokens
(RFC 9068, `typ` `at+jwt`, `RS256`) with it (`token`), for the kind
install of CI (`.github/actions/install-chart`, case `auth`), where a
container in the API's pod serves the JWKS on the pod's loopback. Needs
`openssl`; the standard library otherwise. Never for real deployments:
the key is made for one test run and kept in a directory of its own.

Usage:
    python idp.py key <dir>
    python idp.py token <dir> <claims as JSON>

`token` prints the token; the claims are set as given, with `iat` and `exp`
(now and in ten minutes) unless the claims have them.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from typing import Any

# The ID of the key in the JWKS and in the tokens' header
KID = "tesk-smoke"
# Seconds that a token is valid: longer than the deployment check (four
# waits of up to TASK_TIMEOUT, 300 s, each)
LIFETIME = 3600


def _openssl() -> str:
    """Find `openssl`.

    Returns:
        Its path.

    Raises:
        SystemExit: If it isn't on the `PATH`.
    """
    path = shutil.which("openssl")
    if path is None:
        raise SystemExit("idp.py needs openssl")
    return path


def b64url(data: bytes) -> str:
    """Encode bytes as base64url without padding (RFC 7515).

    Args:
        data: The bytes.

    Returns:
        The encoding.
    """
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_key(directory: Path) -> dict[str, Any]:
    """Make an RSA key (`key.pem`) and its JWKS (`jwks.json`) in a directory.

    Args:
        directory: The directory, made if missing.

    Returns:
        The JWKS.
    """
    directory.mkdir(parents=True, exist_ok=True)
    key = directory / "key.pem"
    openssl = _openssl()
    subprocess.run(  # noqa: S603 (fixed executable and arguments)
        [openssl, "genrsa", "-out", str(key), "2048"],
        check=True,
        capture_output=True,
    )
    key.chmod(0o600)
    modulus = subprocess.run(  # noqa: S603 (fixed executable and arguments)
        [openssl, "rsa", "-in", str(key), "-noout", "-modulus"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    n = bytes.fromhex(modulus.removeprefix("Modulus="))
    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "use": "sig",
                "alg": "RS256",
                "kid": KID,
                "n": b64url(n),
                "e": b64url((65537).to_bytes(3, "big")),
            }
        ]
    }
    (directory / "jwks.json").write_text(json.dumps(jwks))
    return jwks


def make_token(directory: Path, claims: dict[str, Any], now: int | None = None) -> str:
    """Sign a JWT access token with the key of a directory (`make_key`).

    Args:
        directory: The directory with `key.pem`.
        claims: The claims; `iat` and `exp` are added unless set.
        now: The time of `iat`, in seconds since the epoch; the current
            time by default.

    Returns:
        The token, in compact form.
    """
    issued = int(time.time()) if now is None else now
    payload = {"iat": issued, "exp": issued + LIFETIME, **claims}
    header = {"alg": "RS256", "typ": "at+jwt", "kid": KID}
    signing_input = ".".join(
        b64url(json.dumps(part, separators=(",", ":")).encode())
        for part in (header, payload)
    )
    signature = subprocess.run(  # noqa: S603 (fixed executable and arguments)
        [_openssl(), "dgst", "-sha256", "-sign", str(directory / "key.pem")],
        input=signing_input.encode(),
        check=True,
        capture_output=True,
    ).stdout
    return f"{signing_input}.{b64url(signature)}"


def main(args: list[str]) -> int:
    """Run a command (see the module's docstring).

    Args:
        args: The command and its arguments.

    Returns:
        The exit code.
    """
    match args:
        case ["key", directory]:
            make_key(Path(directory))
        case ["token", directory, claims]:
            print(make_token(Path(directory), json.loads(claims)))
        case _:
            print(__doc__, file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
