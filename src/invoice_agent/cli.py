"""Command line entry point."""

import argparse

from invoice_agent import db, settings


def main() -> None:
    parser = argparse.ArgumentParser(prog="invoice-agent")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("setup-db", help="create the tables and the limited app account")
    parser.parse_args()

    db.set_up(settings.admin_database_url(), settings.app_database_url())
    print("Database is ready.")
