"""Starts the demo on Lambda: the tool server first, then the page that uses it.

Secrets live in AWS Parameter Store. They are loaded here, once per cold
start, so they never appear in GitHub, the image or the Lambda settings.
"""

import os
import socket
import subprocess
import threading
import time

import boto3
import uvicorn

TOOL_SERVER = ("127.0.0.1", 8000)  # reachable only from inside this container


def load_secrets(path: str) -> None:
    """Turn /invoice-agent/DATABASE_URL into the DATABASE_URL setting, and so on."""
    pages = boto3.client("ssm").get_paginator("get_parameters_by_path")
    for page in pages.paginate(Path=path, WithDecryption=True):
        for parameter in page["Parameters"]:
            name = parameter["Name"].rsplit("/", 1)[-1]
            if name == "ADMIN_DATABASE_URL":
                raise RuntimeError("the public page must not hold the database owner's login")
            os.environ[name] = parameter["Value"]


def start_tool_server() -> None:
    host, port = TOOL_SERVER
    server = subprocess.Popen(["invoice-agent", "serve", "--host", host, "--port", str(port)])

    def stop_with_the_server() -> None:
        server.wait()
        os._exit(1)  # Lambda then starts a fresh copy instead of escalating everything

    threading.Thread(target=stop_with_the_server, daemon=True).start()
    while True:
        try:
            socket.create_connection(TOOL_SERVER, timeout=1).close()
            return
        except OSError:
            time.sleep(0.05)


if __name__ == "__main__":
    if path := os.environ.get("SECRETS_PATH"):
        load_secrets(path)
    start_tool_server()
    uvicorn.run("invoice_agent.web:app", host="0.0.0.0", port=8080)
