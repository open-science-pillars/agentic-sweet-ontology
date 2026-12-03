"""Command line: ``sweet-ao load`` fills a database, ``sweet-ao model`` writes the model document."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sweet_ao.extract import extract
from sweet_ao.load import counts, load_postgres, load_sqlite


def _load(args: argparse.Namespace) -> int:
    rows = extract(args.sweet)
    if args.postgres:
        load_postgres(rows, args.postgres)
    if args.sqlite:
        load_sqlite(rows, args.sqlite)
    for table, count in counts(rows).items():
        print(f"{table:22}{count:>8}")
    return 0


def _model(args: argparse.Namespace) -> int:
    from sweet_ao.model import build_model, dump_model, merge_catalog_ids

    rows = extract(args.sweet)
    document = build_model(rows, database=args.database)
    if args.catalog:
        document = merge_catalog_ids(document, args.catalog.read_text())
    args.output.write_text(dump_model(document))
    semantic = document["semantic_layer"]
    print(
        f"wrote {args.output}: {len(semantic['terms'])} terms, "
        f"{sum(len(t['columns_attributes']) for t in semantic['terms'])} column attributes, "
        f"{len(semantic['sql_attributes']['manual'])} SQL attributes, "
        f"{len(semantic['custom_analyses'])} analyses"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sweet-ao", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    load = commands.add_parser("load", help="flatten SWEET into relational tables")
    load.add_argument("--sweet", type=Path, required=True, help="checkout of esipfed/sweet")
    load.add_argument("--postgres", help="connection string; the sweet schema is replaced")
    load.add_argument("--sqlite", type=Path, help="SQLite file to write; replaced if present")
    load.set_defaults(run=_load)

    model = commands.add_parser("model", help="write the Auto Ontology model document")
    model.add_argument("--sweet", type=Path, required=True, help="checkout of esipfed/sweet")
    model.add_argument("--database", default="sweet", help="catalog database name in Auto Ontology")
    model.add_argument(
        "--catalog",
        type=Path,
        help="native export of the target instance; its catalog ids replace the generated ones",
    )
    model.add_argument("-o", "--output", type=Path, required=True)
    model.set_defaults(run=_model)

    args = parser.parse_args(argv)
    if args.command == "load" and not (args.postgres or args.sqlite):
        parser.error("load needs --postgres or --sqlite")
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
