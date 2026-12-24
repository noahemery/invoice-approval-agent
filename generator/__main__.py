"""Command line for the test data. Run `uv run python -m generator --help`."""

import argparse

from generator import (
    dev2_catalog,
    dev_catalog,
    final_catalog,
    heldout_catalog,
    practice_catalog,
    review,
    train_catalog,
)
from generator.files import DATA, start_hand_made, write_set

CATALOGS = {
    "practice": practice_catalog.CATALOG,
    "heldout": heldout_catalog.CATALOG,
    "dev": dev_catalog.CATALOG,
    "dev2": dev2_catalog.CATALOG,
    "final": final_catalog.CATALOG,
}


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m generator")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("practice", help="write data/practice again")
    commands.add_parser("heldout", help="write data/heldout again, with any hand-made invoices")
    commands.add_parser(
        "dev", help="write data/dev again, for scoring small models as they improve"
    )
    commands.add_parser("dev2", help="write data/dev2 again, whose misses never shape training")
    commands.add_parser("final", help="write data/final again, scored once per finished model")
    train = commands.add_parser("train", help="write a training set to data/train (not committed)")
    train.add_argument("--count", type=int, default=5000)
    train.add_argument("--seed", type=int, default=1)
    look = commands.add_parser("review", help="write a page for checking answers by hand")
    look.add_argument("set", choices=CATALOGS)
    hand = commands.add_parser("hand", help="start the answer file for a hand-made invoice")
    hand.add_argument("id", help="a stand-in to replace, h-051 to h-060")
    args = parser.parse_args()

    if args.command == "train":
        write_set(train_catalog.catalog(args.count, args.seed), DATA / "train")
        print(f"Wrote {args.count} cases to {DATA / 'train'}")
    elif args.command == "review":
        print(f"Open {review.write_page(DATA / args.set)} in a browser")
    elif args.command == "hand":
        path = start_hand_made(CATALOGS["heldout"], DATA / "heldout", args.id)
        print(f"Edit {path} and save your invoice next to it as {args.id}.pdf")
    else:
        write_set(CATALOGS[args.command], DATA / args.command)
        print(f"Wrote {DATA / args.command}")


if __name__ == "__main__":
    main()
