"""The secret shapes deny-secrets denies (REQ-SEC-001), ported from sdlc-harness `21adf8c` hooks-runtime
`deny-secrets.ts`. A finding names its kind, never the match. One character of some prefixes is a class (`s[k]-`,
`AB[S]K`, `bedrock-api-key[-]`) so this source never reads as a key to a secret scanner."""

import re

_EDGE = r"(?<![A-Za-z0-9])"  # instead of \b: key_AKIA… and ghp_…_old are still tokens
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("an AWS access key ID", re.compile(_EDGE + r"(AKIA|ASIA)[0-9A-Z]{16}(?![A-Za-z0-9])")),
    (
        "an AWS secret access key",
        re.compile(
            r"(aws_secret_access_key|secret_?access_?key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])",
            re.IGNORECASE,
        ),
    ),
    ("a GitHub token", re.compile(_EDGE + r"(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    # a header alone (in docs) is not a key: a base64 body must follow it
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY( BLOCK)?-----[\s\S]{0,300}?[A-Za-z0-9+/]{24,}")),
    ("an Anthropic API key", re.compile(_EDGE + r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("an OpenAI API key", re.compile(_EDGE + r"sk-(proj|svcacct|admin)-[A-Za-z0-9_-]{20,}")),
    ("an OpenAI API key", re.compile(_EDGE + r"sk-[A-Za-z0-9]{48}(?![A-Za-z0-9])")),
    # LiteLLM's virtual keys: "sk-" + secrets.token_urlsafe(16), 22 base64url characters, or longer
    ("a LiteLLM gateway key", re.compile(_EDGE + r"s[k]-[A-Za-z0-9_-]{22,}(?![A-Za-z0-9_-])")),
    ("an npm token", re.compile(_EDGE + r"npm_[A-Za-z0-9]{36}(?![A-Za-z0-9])")),
    ("a Slack token", re.compile(_EDGE + r"xox[abprs]-[0-9A-Za-z-]{10,}")),
    ("a Slack webhook", re.compile(r"hooks\.slack\.com/services/T[0-9A-Z]+/B[0-9A-Z]+/[0-9A-Za-z]+")),
    ("a Google API key", re.compile(_EDGE + r"AIza[0-9A-Za-z\-_]{35}(?![A-Za-z0-9\-_])")),
    ("a Stripe key", re.compile(_EDGE + r"(sk|rk)_(live|test)_[0-9A-Za-z]{20,}")),
    # Amazon Bedrock API keys (D-42): long-term "ABSK" + base64("BedrockAPIKey-…"), short-term "bedrock-api-key-" +
    # base64("bedrock.amazonaws.com/?Action=…")
    ("an Amazon Bedrock API key", re.compile(_EDGE + r"AB[S]KQmVkcm9ja0FQSUtleS[A-Za-z0-9+/]{20,}={0,2}")),
    (
        "an Amazon Bedrock API key",
        re.compile(_EDGE + r"bedrock-api-key[-]YmVkcm9jay5hbWF6b25hd3MuY29t[A-Za-z0-9+/]{20,}={0,2}"),
    ),
)
# Placeholders and documented examples with a secret's shape (what .env.example files hold); a key body never holds
# one, so they never excuse a private key.
PLACEHOLDER = re.compile(
    r"(^|[^A-Za-z0-9])(your|replace|example|placeholder|changeme|redacted|dummy)|EXAMPLE(KEY)?$|[-_]x{6,}$|\.\.\.",
    re.IGNORECASE,
)


def find(text: str) -> str | None:
    """The kind of the first secret in `text`, or None."""
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            if kind != "a private key" and PLACEHOLDER.search(match.group()):
                continue
            return kind
    return None
