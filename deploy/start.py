"""Starts the demo page on Lambda.

Secrets live in AWS Parameter Store. They are loaded here, once per cold
start, so they never appear in GitHub, the image or the Lambda settings.
"""

import os

import boto3
import uvicorn


def load_secrets(path: str) -> None:
    """Turn /invoice-agent/DATABASE_URL into the DATABASE_URL setting, and so on."""
    pages = boto3.client("ssm").get_paginator("get_parameters_by_path")
    for page in pages.paginate(Path=path, WithDecryption=True):
        for parameter in page["Parameters"]:
            name = parameter["Name"].rsplit("/", 1)[-1]
            if name == "ADMIN_DATABASE_URL":
                raise RuntimeError("the public page must not hold the database owner's login")
            os.environ[name] = parameter["Value"]


if __name__ == "__main__":
    if path := os.environ.get("SECRETS_PATH"):
        load_secrets(path)
    uvicorn.run("invoice_agent.web:app", host="0.0.0.0", port=8080)
