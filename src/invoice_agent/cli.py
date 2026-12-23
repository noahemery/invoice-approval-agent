"""Command line entry point."""

import argparse

from invoice_agent import db, settings
from invoice_agent.policy import load_policy
from invoice_agent.server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(prog="invoice-agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup-db", help="create the tables and the limited app account")
    serve = commands.add_parser("serve", help="run the MCP server at /mcp")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.command == "setup-db":
        db.set_up(settings.admin_database_url(), settings.app_database_url())
        print("Database is ready.")
    elif args.command == "serve":
        server = build_server(
            settings.app_database_url(),
            settings.caller_tokens(),
            load_policy(settings.policy_path()),
        )
        server.run("streamable-http", host=args.host, port=args.port, stateless_http=True)
