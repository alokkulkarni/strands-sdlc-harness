"""The secret shapes deny-secrets knows (REQ-SEC-001). Every sample is built at runtime, so no key-shaped literal sits
in the source. Each case names the sdlc-harness `21adf8c` `packages/hooks-runtime/test` case it ports (`file:line`)."""

import base64
import json
from pathlib import Path

import pytest
from sdlc_policy.secret_shapes import find

REPO = Path(__file__).resolve().parents[3]
J = "".join


def samples() -> list[str]:
    """fixtures/secrets/shapes.json: prefix + base64(b64, padding dropped) + body * repeat + suffix."""
    table = json.loads((REPO / "fixtures/secrets/shapes.json").read_text())["samples"]
    built = []
    for s in table:
        encoded = base64.b64encode(s["b64"].encode()).decode().rstrip("=") if "b64" in s else ""
        built.append(s["prefix"] + encoded + s["body"] * s["repeat"] + s["suffix"])
    return built


@pytest.mark.parametrize("sample", samples())
def test_every_shared_shape_is_found(sample: str) -> None:
    """secret-shapes.test.ts:12."""
    assert find(f"value = {sample}\n") is not None


def minted(size: int, fill: int) -> str:
    return J(["s", "k-"]) + base64.urlsafe_b64encode(bytes([fill]) * size).decode().rstrip("=")


def test_a_gateway_key_minted_at_default_length_or_longer_is_found() -> None:
    """secmed.test.ts:90, :94."""
    urlsafe = J(["s", "k-"]) + base64.urlsafe_b64encode(bytes.fromhex("fbffbf123456789abcdef00ffeef0123")).decode()
    assert len(minted(16, 0x41)) == 3 + 22 and any(c in urlsafe for c in "-_")
    for key in (minted(16, 0x41), urlsafe, minted(32, 0x5A)):
        for text in (f"ANTHROPIC_AUTH_TOKEN={key}\n", f'{{"env": {{"T": "{key}"}}}}', f"Authorization: Bearer {key}"):
            assert find(text) == "a LiteLLM gateway key"


@pytest.mark.parametrize(
    "text",
    [
        J(["K=", "s", "k-", "A" * 21]),  # secmed.test.ts:111: shorter bodies
        "task-" + "a" * 30,
        "disk-" + "a" * 30,
        J(["T=", "s", "k-", "your-gateway-key-goes-here"]),
        J(["T=", "s", "k-", "x" * 24]),
        J(["ANTHROPIC_API_KEY=", "sk-ant-", "api03-REPLACE_WITH_YOUR_KEY"]),  # segments.test.ts:159
        J(["SLACK_BOT_TOKEN=", "xox", "b-your-bot-token-here"]),
        J(["Paste the key that starts with ", "-----BEGIN ", "PRIVATE KEY-----", " into the vault."]),
        J(["aws_secret_access_key = ", "wJalrXUtnFEMI/K7MDENG/", "bPxRfiCYEXAMPLEKEY"]),
        J(["K=", "AKIA", "IOSFODNN7EXAMPLE"]),  # round8.test.ts:165, review.test.ts:162
        J(["K=", "sk-ant-", "api03-", "x" * 24]),  # round10.test.ts:150: an x-run as the whole placeholder
        J(["OPENAI_API_KEY=", "sk-", "proj-your-key-here"]),  # round5.test.ts:100
        "export AWS_BEARER_TOKEN_BEDROCK=your-bedrock-api-key",  # bedrock-keys.test.ts:50
        "AWS_BEARER_TOKEN_BEDROCK=${AWS_BEARER_TOKEN_BEDROCK}",
        J(["Long-term keys start with AB", "SK; short-term keys with bedrock-api-key-."]),
        J(["bedrock-api-key", "-REPLACE_WITH_YOUR_KEY"]),
        J(["AB", "SK-placeholder"]),
        "const a = process.env.API_KEY;\n",  # guards.test.ts:102: ordinary code
    ],
)
def test_placeholders_examples_and_ordinary_text_are_not_secrets(text: str) -> None:
    assert find(text) is None


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (J(["key_", "AKIA", "Z7QWERTYUIOPASDF"]), "an AWS access key ID"),  # round10.test.ts:150
        (J(["ghp", "_", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8", "_old"]), "a GitHub token"),
        (J(["K=", "sk-ant-", "api03-", "Ab3Xq7Lm2Pz9", "xxxxxxx", "Rt4Vb8Nc1Kd6Hf3Jg5"]), "an Anthropic API key"),
        (J(["K=", "sk-", "Xq7Lm2Pz9Rt4Vb8Nc1Kd6Hf3Jg5Ws0YeAu7Io2Pq9Lr4Mn8B"]), "an OpenAI API key"),  # round8:165
        (J(["K=", "sk-ant-api03-", "Ab3your", "Xq7Lm2Pz9Rt4Vb8Nc1Kd6Hf3Jg5Ws0YeAu7Io2"]), "an Anthropic API key"),
        (
            J(['{"SecretAccessKey": "', "wJalrXUtnFEMI", "K7MDENGbPxRfiCY", "Zq8Lm3Nc5Vb7", '"}']),
            "an AWS secret access key",
        ),
        (J(["secret_access_key: ", "wJalrXUtnFEMI", "K7MDENGbPxRfiCY", "Zq8Lm3Nc5Vb7"]), "an AWS secret access key"),
        (J(["STRIPE=", "sk_", "test_", "4eC39HqLyjWDarjtT1zdp7dc"]), "a Stripe key"),  # round9.test.ts:150
        (
            J(["K=", "sk-ant-", "api03-", "Xq7Lm2Pz9Rt4Vb8Nc1Kd6Hf3Jg5Ws0Ye", "Au7Io2Pq9Lr4Mn8Bv1Cx6Zt3"]),
            "an Anthropic API key",
        ),
        (J(["T=", "xox", "b-", "123456789012-123456789012-", "Ab3dEf6hIj9lMn2pQr5tUv8x"]), "a Slack token"),
        (J(["-----BEGIN ", "PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n"]), "a private key"),
        (J(["-----BEGIN PGP ", "PRIVATE KEY BLOCK-----\n\nlQOYBF8xY2EBCADJ3p9Kq8Rv7nT2mWzLx4"]), "a private key"),
        (J(["sk-ant-", "api03-", "a" * 80]), "an Anthropic API key"),  # review.test.ts:162
        (
            J(["OPENAI_API_KEY=", "sk-", "proj-", "Xq7Lm2Pz9Rt4Vb8Nc1Kd6Hf3Jg5Ws0YeAu7Io2Pq9Lr4Mn8Bv1Cx6"]),
            "an OpenAI API key",
        ),
        (J(["NPM_TOKEN=", "npm", "_", "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"]), "an npm token"),  # round5.test.ts:100
    ],
)
def test_real_shaped_secrets_are_found_by_kind(text: str, kind: str) -> None:
    assert find(text) == kind


def test_both_bedrock_key_forms_are_found_in_each_setting() -> None:
    """bedrock-keys.test.ts:31."""
    long_term = J(["AB", "SK"]) + base64.b64encode(b"BedrockAPIKey-" + b"a" * 30).decode()
    short_term = J(["bedrock-api-key", "-"]) + base64.b64encode(b"bedrock.amazonaws.com/?Action=x" * 2).decode()
    for key in (long_term, short_term):
        for text in (f"AWS_BEARER_TOKEN_BEDROCK={key}\n", f'{{"env": {{"T": "{key}"}}}}', f"export T='{key}'"):
            assert find(text) == "an Amazon Bedrock API key"


def test_a_private_key_body_holding_a_placeholder_word_is_still_a_key() -> None:
    """deny-secrets.ts: a key body never holds placeholder words, so they do not excuse one."""
    assert find(J(["-----BEGIN ", "PRIVATE KEY-----\n", "yourEXAMPLEkey", "A" * 30])) == "a private key"
