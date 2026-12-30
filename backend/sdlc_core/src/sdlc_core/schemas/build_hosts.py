"""build-hosts: `governance/build-hosts.yaml` (SDD §6.5, REQ-RUN-005).

The macOS hosts the Strands SSH sandbox may use, each with its SSH host key pinned and the admin account
the worker creates and removes run users with: a narrow admin whose sudo runs only the host's helper, never
root (owner 2026-12-30, D-100). No credential belongs here: the worker holds the keys it connects with (§10.1).
"""

from typing import Annotated

from pydantic import Field, field_validator

from sdlc_core.schemas._base import Int, One, Opt, Strict

NAME = "build-hosts"

_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# A host name (RFC 1123), which includes a dotted IPv4 address.
HOSTNAME = rf"^{_LABEL}(\.{_LABEL})*$"
# An OpenSSH public key line, `<type> <base64>`, of a type OpenSSH accepts for host keys.
# A POSIX portable user name, as `useradd` takes it by default.
USER = r"^[a-z_][a-z0-9_-]{0,31}$"
HOST_KEY = r"^(ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384|ecdsa-sha2-nistp521|ssh-rsa) [A-Za-z0-9+/]+={0,2}$"


class Host(Strict):
    address: Annotated[str, Field(pattern=HOSTNAME)]
    port: Opt[Annotated[Int, Field(ge=1, le=65535)]] = None
    host_key: Annotated[str, Field(pattern=HOST_KEY)]
    admin_user: Annotated[str, Field(pattern=USER)]

    @field_validator("admin_user")
    @classmethod
    def _not_root(cls, value: str) -> str:
        if value == "root":
            raise ValueError("the admin user is a narrow admin, never root (D-100)")
        return value


class Model(Strict):
    version: One
    hosts: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")], Host]
