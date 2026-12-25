"""Run once on a private host. Schedule with the host's task scheduler."""
import argparse
import os
from urllib.parse import urlsplit

import httpx

from . import connectors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("gateway")
    parser.add_argument("ref")
    parser.add_argument("kind", choices=connectors.KINDS)
    parser.add_argument("location")
    parser.add_argument("--token-env")
    args = parser.parse_args()
    url = urlsplit(args.gateway)
    if url.scheme != "https" and not (url.scheme == "http" and url.hostname == "127.0.0.1"):
        parser.error("Use HTTPS or loopback")
    rows = connectors.read(args.kind, args.location, args.token_env)
    result = httpx.post(args.gateway.rstrip("/") + "/api/data/publish",
                        headers={"Authorization":"Bearer " + os.environ["COGNIFORGE_AGENT_KEY"]},
                        json={"ref":args.ref, "rows":rows, "kind":args.kind}, trust_env=False)
    result.raise_for_status()
    print(result.json()["event"])


if __name__ == "__main__":
    try:
        main()
    except Exception:
        raise SystemExit("Agent failed. Check local configuration, TLS, permissions and endpoint availability.") from None
