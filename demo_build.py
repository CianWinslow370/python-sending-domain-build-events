"""Submit a build event to a running local service."""

import json
import os
import sys

import httpx


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python demo_build.py BUILD_ID DOMAIN")
    build_id, domain = sys.argv[1:]
    payload = {
        "build_id": build_id,
        "domain": domain,
        "spf_content": os.environ["SPF_CONTENT"],
        "dkim_name": os.environ["DKIM_NAME"],
        "dkim_content": os.environ["DKIM_CONTENT"],
        "dmarc_content": os.environ["DMARC_CONTENT"],
    }
    response = httpx.request("POST", "http://127.0.0.1:8000/build-events", json=payload)
    response.raise_for_status()
    print(json.dumps(response.json(), indent=2))


if __name__ == "__main__":
    main()
