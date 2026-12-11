"""Store the owner's Anthropic API key in the AgentCore token vault (M01, D-29). Run by the owner, not by Claude.

The key is read with getpass (no echo), sent once to CreateApiKeyCredentialProvider (or UpdateApiKeyCredentialProvider
when the provider exists), and never written to disk, argv, the environment, or this repo. AgentCore keeps it in a
Secrets Manager secret that only the model router's role may read. The script prints the provider and secret ARNs only.

Use an admin profile, not sdlc-harness-dev: that identity's keys are mounted in the gateway containers and must not be
able to create or read credentials.

    uv run --project spikes python spikes/gateway/anthropic_key.py --profile <admin-profile>
"""

from __future__ import annotations

import argparse
import getpass
import sys

import boto3

REFUSED_PROFILES = {"sdlc-harness-dev"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--profile", required=True, help="an admin AWS profile (not sdlc-harness-dev)")
    parser.add_argument("--region", default="eu-west-2")
    parser.add_argument("--name", default="m01-anthropic")
    args = parser.parse_args()
    if args.profile in REFUSED_PROFILES:
        print(f"refused: {args.profile} is the gateway's own identity; use an admin profile", file=sys.stderr)
        return 2

    key = getpass.getpass("Anthropic API key (not echoed): ").strip()
    if not key:
        print("no key entered; nothing changed", file=sys.stderr)
        return 1
    if not key.startswith("sk-ant-"):
        print("warning: the key does not start with sk-ant-; storing it anyway", file=sys.stderr)

    control = boto3.Session(profile_name=args.profile, region_name=args.region).client("bedrock-agentcore-control")
    existing = {p["name"] for p in control.list_api_key_credential_providers().get("credentialProviders", [])}
    call = control.update_api_key_credential_provider if args.name in existing else control.create_api_key_credential_provider
    response = call(name=args.name, apiKey=key)
    del key

    print("action:", "updated" if args.name in existing else "created")
    print("name:", response.get("name", args.name))
    print("credentialProviderArn:", response.get("credentialProviderArn"))
    print("secretArn:", (response.get("apiKeySecretArn") or {}).get("secretArn"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
