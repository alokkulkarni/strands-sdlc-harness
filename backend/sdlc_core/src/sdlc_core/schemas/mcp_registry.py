"""mcp-registry: `governance/mcp-registry.yaml`, the platform team's MCP server registry (SDD 13)."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator
from pydantic_core import PydanticCustomError

from sdlc_core.schemas._base import JS_NON_SPACE, Date, One, Opt, Strict, present, require

NAME = "mcp-registry"

SERVER_ID = r"^[a-z][a-z0-9-]{1,40}$"


class Gateway(Strict):
    url: Annotated[str, Field(pattern=r"^https://")]
    local_url: Opt[str] = None
    mode: Opt[Literal["gateway", "direct"]] = None


class ImageSigner(Strict):
    issuer: Annotated[str, Field(pattern=f"^https://{JS_NON_SPACE}+$")]
    identity: Annotated[str, Field(pattern=f"^{JS_NON_SPACE}+$")]


class Remote(Strict):
    type: Literal["streamable-http", "sse"]
    url: str


class Transport(Strict):
    type: Literal["stdio", "streamable-http", "sse"]


class Package(Strict):
    registry_type: Literal["npm", "pypi", "oci", "nuget", "mcpb"]
    identifier: str
    version: str
    transport: Opt[Transport] = None


class ServerJson(Strict):
    name: str
    version: str
    remotes: Opt[list[Remote]] = None
    packages: Opt[list[Package]] = None


class Tool(Strict):
    name: str
    risk: Literal["read", "write", "destructive"]


class Identity(Strict):
    interactive: Literal["person-oauth", "person-obo", "person-source-identity", "none", "person-token"]
    headless: Literal[
        "squad-service-account",
        "squad-oidc-role",
        "squad-workload-identity",
        "github-app",
        "org-service-token",
        "none",
        "not-used",
    ]


class CloudAgent(Strict):
    supported: Opt[bool] = None
    secret_prefix: Opt[Literal["COPILOT_MCP_"]] = None


class Server(Strict):
    """`$defs/server`."""

    description: Annotated[str, Field(max_length=200)]
    server_json: ServerJson
    source: Literal["published", "internal", "harness"]
    hosting: Literal["gateway-hosted", "remote-via-gateway", "local-stdio"]
    local_exception: Opt[str] = None
    command: Opt[list[str]] = None
    pin: str
    tools: Annotated[list[Tool], Field(min_length=1)]
    identity: Identity
    env: Opt[dict[str, str]] = None
    data_classifications: Annotated[
        list[Literal["public", "internal", "confidential", "restricted"]], Field(min_length=1)
    ]
    residency: Opt[str] = None
    environments: Opt[list[Literal["dev", "test", "staging", "prod"]]] = None
    cloud_agent: Opt[CloudAgent] = None
    owner: str
    status: Literal["proposed", "approved", "deprecated", "blocked"]
    requested_by: Opt[str] = None
    evidence: Opt[str] = None
    approved_by: Opt[str] = None
    approved_at: Opt[Date] = None
    review_by: Opt[Date] = None
    definitions_file: Opt[str] = None
    definitions_hash: Opt[Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]] = None
    scope_dimensions: Opt[
        list[Literal["projects", "confluenceSpaces", "repos", "accounts", "subscriptions"]]
    ] = None

    @model_validator(mode="after")
    def _conditionals(self) -> Self:
        if self.status == "approved":
            require(
                self,
                "approved_by",
                "approved_at",
                "review_by",
                "definitions_file",
                "definitions_hash",
                "requested_by",
                "evidence",
                because="for an approved server",
            )
        if self.hosting == "local-stdio":
            require(self, "command", because="for a local-stdio server")
            if present(self, "env"):
                require(self, "local_exception", because="for a local-stdio server with env")
        if self.pin == "snapshot":
            if self.hosting != "remote-via-gateway":
                raise PydanticCustomError(
                    "const",
                    "hosting must be equal to constant 'remote-via-gateway' for a snapshot pin",
                )
            require(self, "definitions_file", "definitions_hash", because="for a snapshot pin")
        return self


class Model(Strict):
    version: One
    gateway: Gateway
    approvers: Opt[list[Annotated[str, Field(pattern=r"^@[A-Za-z0-9][A-Za-z0-9-]*$")]]] = None
    image_signers: Opt[Annotated[list[ImageSigner], Field(max_length=50)]] = None
    servers: dict[Annotated[str, Field(pattern=SERVER_ID)], Server]
