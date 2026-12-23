"""Checks the Lambda image the way AWS runs it, on this machine and for free.

Usage: check_image.py IMAGE EMULATOR, with DATABASE_URL set. The emulator is
AWS's own program that stands in for Lambda around a container.
"""

import base64
import json
import os
import subprocess
import sys
import time
import urllib.request
from typing import Any

PORT = 9000
SETTINGS = {
    "DAILY_UPLOAD_LIMIT": "1",
    "INTAKE_TOKEN": "intake-token-for-this-check-only",
    "MATCHER_TOKEN": "matcher-token-for-this-check-only",
    "GATE_TOKEN": "gate-token-for-this-check-only-123",
    # Nothing listens at this address, so the check never calls or pays for Claude.
    "ANTHROPIC_API_KEY": "not-a-real-key",
    "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
}


def request(method: str, path: str, body: bytes = b"", content_type: str = "") -> dict[str, Any]:
    """Send the event a Lambda web address would send, and return the page's answer."""
    event = {
        "version": "2.0",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"content-type": content_type, "host": "check.example"},
        "requestContext": {
            "accountId": "anonymous",
            "apiId": "check",
            "domainName": "check.example",
            "domainPrefix": "check",
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "127.0.0.1",
                "userAgent": "check",
            },
            "requestId": "check",
            "routeKey": "$default",
            "stage": "$default",
            "time": "01/Jan/2027:00:00:00 +0000",
            "timeEpoch": 1798761600000,
        },
        "body": base64.b64encode(body).decode(),
        "isBase64Encoded": True,
    }
    url = f"http://127.0.0.1:{PORT}/2015-03-31/functions/function/invocations"
    with urllib.request.urlopen(url, json.dumps(event).encode(), timeout=60) as reply:
        answer: dict[str, Any] = json.load(reply)
    return answer


def wait_until_up() -> None:
    for _ in range(30):
        try:
            return print("health:", request("GET", "/health")["statusCode"])
        except OSError:
            time.sleep(1)
    raise SystemExit("The image never started.")


def main(image: str, emulator: str) -> None:
    command = ["docker", "run", "--detach", "--network=host", "--read-only", "--tmpfs=/tmp"]
    command += ["--volume", f"{os.path.abspath(emulator)}:/rie:ro", "--entrypoint=/rie"]
    command += ["--env=DATABASE_URL", *(f"--env={k}={v}" for k, v in SETTINGS.items()), image]
    # Lambda runs the image's own command, so pass the same one to the emulator.
    inspect = ["docker", "inspect", "--format={{json .Config.Cmd}}", image]
    command += ["--runtime-interface-emulator-address", f"127.0.0.1:{PORT}"]
    command += json.loads(subprocess.check_output(inspect))
    container = subprocess.check_output(command, text=True).strip()
    try:
        wait_until_up()
        page = request("GET", "/")
        assert page["statusCode"] == 200, page
        assert "Invoice approval agent" in page["body"], page
        first = request("POST", "/invoices", b"%PDF-1.7 check", "application/pdf")
        assert first["statusCode"] == 200, first
        assert json.loads(first["body"])["outcome"] == "escalate", first
        second = request("POST", "/invoices", b"%PDF-1.7 check", "application/pdf")
        assert second["statusCode"] == 429, second
        print("The image works, and the daily limit holds.")
    finally:
        subprocess.run(["docker", "logs", container], check=False)
        subprocess.run(["docker", "rm", "--force", container], check=False)


if __name__ == "__main__":
    main(*sys.argv[1:])
