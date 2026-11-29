"""Tests of the mock issuer of the auth chart install, `tests/smoke/auth/idp.py`.

The tokens must verify with the JWKS as tesk-api verifies them: the key in
the JWKS is the signing key, and the header and claims are those of RFC
9068 access tokens.
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tests/smoke/auth/idp.py"

# Skipped locally without openssl, but not in CI, where the tests must run
pytestmark = pytest.mark.skipif(
    shutil.which("openssl") is None and not os.environ.get("CI"),
    reason="needs openssl",
)


def _decode(part: str) -> bytes:
    """Decode base64url without padding.

    Args:
        part: The encoding.

    Returns:
        The bytes.
    """
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the script as a process.

    Args:
        args: Its arguments.

    Returns:
        The finished process.
    """
    return subprocess.run(  # noqa: S603 (the script under test)
        [sys.executable, "-I", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_key_and_token(tmp_path: Path) -> None:
    """A token verifies with the public key whose modulus is in the JWKS.

    Args:
        tmp_path: A directory for the key.
    """
    assert _run("key", str(tmp_path)).returncode == 0
    jwks = json.loads((tmp_path / "jwks.json").read_text())
    [key] = jwks["keys"]
    assert key["kty"] == "RSA"
    assert key["kid"] == "tesk-smoke"
    assert key["e"] == "AQAB"
    assert oct((tmp_path / "key.pem").stat().st_mode & 0o777) == "0o600"
    claims = {"iss": "http://localhost:9000/", "sub": "alice", "aud": "portal"}
    result = _run("token", str(tmp_path), json.dumps(claims))
    assert result.returncode == 0
    token = result.stdout.strip()
    header, payload, signature = token.split(".")
    assert json.loads(_decode(header)) == {
        "alg": "RS256",
        "typ": "at+jwt",
        "kid": "tesk-smoke",
    }
    decoded = json.loads(_decode(payload))
    assert decoded.items() >= claims.items()
    assert decoded["exp"] - decoded["iat"] == 3600
    # The JWKS's modulus is that of the key that signed the token
    modulus = subprocess.run(  # noqa: S603 (fixed arguments)
        ["openssl", "rsa", "-in", str(tmp_path / "key.pem"), "-noout", "-modulus"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert _decode(key["n"]) == bytes.fromhex(modulus.removeprefix("Modulus="))
    public = tmp_path / "public.pem"
    private = str(tmp_path / "key.pem")
    subprocess.run(  # noqa: S603 (fixed arguments)
        ["openssl", "rsa", "-in", private, "-pubout", "-out", str(public)],  # noqa: S607
        capture_output=True,
        check=True,
    )
    (tmp_path / "signature").write_bytes(_decode(signature))
    verified = subprocess.run(  # noqa: S603 (fixed arguments)
        [  # noqa: S607
            "openssl",
            "dgst",
            "-sha256",
            "-verify",
            str(public),
            "-signature",
            str(tmp_path / "signature"),
        ],
        input=f"{header}.{payload}".encode(),
        capture_output=True,
        check=False,
    )
    assert verified.returncode == 0, verified.stderr


def test_token_keeps_given_times(tmp_path: Path) -> None:
    """Claims `iat` and `exp` that are given are kept, e.g., expired tokens.

    Args:
        tmp_path: A directory for the key.
    """
    assert _run("key", str(tmp_path)).returncode == 0
    result = _run("token", str(tmp_path), '{"sub": "a", "iat": 1, "exp": 2}')
    payload = json.loads(_decode(result.stdout.strip().split(".")[1]))
    assert (payload["iat"], payload["exp"]) == (1, 2)


@pytest.mark.parametrize("args", [(), ("key",), ("token", "dir"), ("other", "a")])
def test_usage(args: tuple[str, ...]) -> None:
    """Other arguments print the usage and exit with 2.

    Args:
        args: The arguments.
    """
    result = _run(*args)
    assert result.returncode == 2
    assert "Usage:" in result.stderr
