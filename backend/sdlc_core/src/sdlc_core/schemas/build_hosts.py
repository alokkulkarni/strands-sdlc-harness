"""build-hosts: `governance/build-hosts.yaml` (SDD §6.5, REQ-RUN-005).

The macOS hosts the Strands SSH sandbox may use, each with its SSH host key pinned. No credential
belongs here: the worker holds the key it connects with (§10.1).
"""

from typing import Annotated

from pydantic import Field

from sdlc_core.schemas._base import Int, One, Opt, Strict

NAME = "build-hosts"

_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
# A host name (RFC 1123), which includes a dotted IPv4 address.
HOSTNAME = rf"^{_LABEL}(\.{_LABEL})*$"
# An OpenSSH public key line, `<type> <base64>`, of a type OpenSSH accepts for host keys.
HOST_KEY = r"^(ssh-ed25519|ecdsa-sha2-nistp256|ecdsa-sha2-nistp384|ecdsa-sha2-nistp521|ssh-rsa) [A-Za-z0-9+/]+={0,2}$"


class Host(Strict):
    address: Annotated[str, Field(pattern=HOSTNAME)]
    port: Opt[Annotated[Int, Field(ge=1, le=65535)]] = None
    host_key: Annotated[str, Field(pattern=HOST_KEY)]


class Model(Strict):
    version: One
    hosts: dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")], Host]
