"""
GitHub → Argo CD Webhook Proxy

Receives GitHub webhook events, rewrites repository URLs from GitHub format
to AWS CodeConnections format, and forwards them to the Argo CD webhook endpoint.

This bridges the URL mismatch when Argo CD Applications use CodeConnections
repo URLs (https://codeconnections.<region>.amazonaws.com/git-http/...)
but GitHub sends webhooks with standard GitHub URLs (https://github.com/...).
"""

import hashlib
import hmac
import json
import logging
import os
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# Required environment variables
ARGOCD_WEBHOOK_URL = os.environ["ARGOCD_WEBHOOK_URL"]
CODECONNECTIONS_PREFIX = os.environ["CODECONNECTIONS_PREFIX"]
# e.g. https://codeconnections.us-east-1.amazonaws.com/git-http/123456789012/us-east-1/abcd-1234-efgh

# Optional secrets — if not set, signature validation/generation is skipped
GITHUB_WEBHOOK_SECRET = os.environ.get("GITHUB_WEBHOOK_SECRET", "")
ARGOCD_WEBHOOK_SECRET = os.environ.get("ARGOCD_WEBHOOK_SECRET", "")


def verify_github_signature(body: bytes, signature_header: str | None) -> bool:
    """Validate the GitHub webhook HMAC-SHA256 signature."""
    if not GITHUB_WEBHOOK_SECRET:
        logger.warning("GITHUB_WEBHOOK_SECRET not set — skipping inbound signature verification")
        return True

    if not signature_header or not signature_header.startswith("sha256="):
        logger.error("Missing or malformed X-Hub-Signature-256 header")
        return False

    expected = hmac.new(
        GITHUB_WEBHOOK_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()

    received = signature_header.removeprefix("sha256=")
    return hmac.compare_digest(expected, received)


def compute_argocd_signature(body: bytes) -> str | None:
    """Compute the HMAC-SHA256 signature for forwarding to Argo CD."""
    if not ARGOCD_WEBHOOK_SECRET:
        return None
    return "sha256=" + hmac.new(
        ARGOCD_WEBHOOK_SECRET.encode("utf-8"),
        body,
        hashlib.sha256,
    ).hexdigest()


def rewrite_url(url: str) -> str:
    """
    Rewrite a GitHub URL to its CodeConnections equivalent.

    Handles:
      https://github.com/owner/repo.git  → <prefix>/owner/repo.git
      https://github.com/owner/repo      → <prefix>/owner/repo.git
      git@github.com:owner/repo.git      → <prefix>/owner/repo.git
      git://github.com/owner/repo.git    → <prefix>/owner/repo.git
    """
    prefix = CODECONNECTIONS_PREFIX.rstrip("/")

    # SSH format: git@github.com:owner/repo.git
    if url.startswith("git@github.com:"):
        path = url.removeprefix("git@github.com:")
        if not path.endswith(".git"):
            path += ".git"
        return f"{prefix}/{path}"

    # HTTPS or git:// — strip scheme and github.com
    for scheme in ("https://github.com/", "http://github.com/", "git://github.com/"):
        if url.startswith(scheme):
            path = url.removeprefix(scheme)
            if not path.endswith(".git"):
                path += ".git"
            return f"{prefix}/{path}"

    # Not a GitHub URL — return as-is
    return url


# Keys in the GitHub push event payload that contain repository URLs
REPO_URL_KEYS = ("clone_url", "git_url", "ssh_url", "html_url", "url", "svn_url")


def rewrite_payload(payload: dict) -> dict:
    """
    Deep-rewrite repository URL fields in the GitHub webhook payload.
    Argo CD's webhook handler inspects the 'repository' object to match
    the incoming event to known Applications.
    """
    repo = payload.get("repository")
    if not repo or not isinstance(repo, dict):
        return payload

    for key in REPO_URL_KEYS:
        if key in repo and isinstance(repo[key], str):
            original = repo[key]
            rewritten = rewrite_url(original)
            if original != rewritten:
                logger.debug("Rewrote %s: %s → %s", key, original, rewritten)
                repo[key] = rewritten

    return payload


def forward_to_argocd(body: bytes, github_event: str) -> dict:
    """POST the rewritten payload to the Argo CD webhook endpoint."""
    headers = {
        "Content-Type": "application/json",
        "X-GitHub-Event": github_event,
    }

    sig = compute_argocd_signature(body)
    if sig:
        headers["X-Hub-Signature-256"] = sig

    req = Request(
        ARGOCD_WEBHOOK_URL,
        data=body,
        headers=headers,
        method="POST",
    )

    try:
        with urlopen(req, timeout=10) as resp:
            resp_body = resp.read().decode("utf-8", errors="replace")
            logger.info("Argo CD responded %d: %s", resp.status, resp_body[:200])
            return {"statusCode": resp.status, "body": resp_body[:200]}
    except HTTPError as exc:
        resp_body = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        logger.error("Argo CD returned %d: %s", exc.code, resp_body[:500])
        return {"statusCode": exc.code, "body": resp_body[:200]}
    except URLError as exc:
        logger.error("Failed to reach Argo CD: %s", exc.reason)
        return {"statusCode": 502, "body": str(exc.reason)}


def handler(event, context):  # noqa: ARG001 — context unused
    """Lambda entry point for Function URL invocations."""
    # Lambda Function URL delivers the body as a string
    raw_body: str = event.get("body", "")
    is_base64 = event.get("isBase64Encoded", False)

    if is_base64:
        import base64
        body_bytes = base64.b64decode(raw_body)
    else:
        body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body

    # Extract headers (Function URL lowercases them)
    headers = event.get("headers", {})
    github_event = headers.get("x-github-event", "")
    github_signature = headers.get("x-hub-signature-256", "")

    logger.info("Received GitHub event: %s", github_event)

    # --- Validate inbound signature ---
    if not verify_github_signature(body_bytes, github_signature):
        return {
            "statusCode": 401,
            "body": json.dumps({"error": "Invalid signature"}),
        }

    # --- Ping event: just acknowledge ---
    if github_event == "ping":
        logger.info("Ping event received — responding OK")
        return {"statusCode": 200, "body": json.dumps({"message": "pong"})}

    # --- Parse and rewrite ---
    try:
        payload = json.loads(body_bytes)
    except json.JSONDecodeError:
        logger.error("Invalid JSON payload")
        return {"statusCode": 400, "body": json.dumps({"error": "Invalid JSON"})}

    rewritten = rewrite_payload(payload)
    rewritten_body = json.dumps(rewritten).encode("utf-8")

    logger.info(
        "Forwarding %s event for repo %s",
        github_event,
        rewritten.get("repository", {}).get("clone_url", "unknown"),
    )

    # --- Forward ---
    result = forward_to_argocd(rewritten_body, github_event)

    return {
        "statusCode": result["statusCode"],
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "forwarded": True,
            "argocd_status": result["statusCode"],
            "detail": result.get("body", ""),
        }),
    }
