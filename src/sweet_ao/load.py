"""Create the ``sweet`` tables and fill them, in Postgres or SQLite."""

from __future__ import annotations

import sqlite3
from dataclasses import fields
from pathlib import Path

from sweet_ao.extract import Rows
from sweet_ao.schema import SCHEMA, TABLES, Table


def _ddl(table: Table, qualified: str, prefix: str) -> str:
    lines = []
    for column in table.columns:
        line = f"  {column.name} {column.type}"
        if not column.nullable:
            line += " NOT NULL"
        if column.unique and table.pk != (column.name,):
            line += " UNIQUE"
        if column.references:
            target_table, target_column = column.references.split(".")
            line += f" REFERENCES {prefix}{target_table} ({target_column})"
        lines.append(line)
    lines.append(f"  PRIMARY KEY ({', '.join(table.pk)})")
    return f"CREATE TABLE {qualified} (\n" + ",\n".join(lines) + "\n)"


def _indexes(table: Table, qualified: str) -> list[str]:
    """One index per foreign key that the primary key does not already lead with."""
    return [
        f"CREATE INDEX {table.name}_{c.name}_idx ON {qualified} ({c.name})"
        for c in table.columns
        if c.references and table.pk[0] != c.name
    ]


def counts(rows: Rows) -> dict[str, int]:
    return {f.name: len(getattr(rows, f.name)) for f in fields(rows)}


def load_postgres(rows: Rows, dsn: str) -> None:
    """Replace the ``sweet`` schema in the database at ``dsn`` with ``rows``."""
    import psycopg
    from psycopg import sql

    prefix = f"{SCHEMA}."
    with psycopg.connect(dsn) as connection, connection.cursor() as cursor:
        cursor.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        cursor.execute(f"CREATE SCHEMA {SCHEMA}")
        for table in TABLES:
            qualified = prefix + table.name
            cursor.execute(_ddl(table, qualified, prefix))
            # Comments are what a catalog crawler reads, Auto Ontology's included.
            comment = sql.SQL("COMMENT ON {} {} IS {}")  # COMMENT takes no bound parameters
            cursor.execute(comment.format(sql.SQL("TABLE"), sql.SQL(qualified), table.description))
            for column in table.columns:
                target = sql.SQL(f"{qualified}.{column.name}")
                cursor.execute(comment.format(sql.SQL("COLUMN"), target, column.description))
            names = ", ".join(c.name for c in table.columns)
            with cursor.copy(f"COPY {qualified} ({names}) FROM STDIN") as copy:
                for row in getattr(rows, table.name):
                    copy.write_row(row)
            for statement in _indexes(table, qualified):
                cursor.execute(statement)
        cursor.execute("ANALYZE")


def load_sqlite(rows: Rows, path: Path) -> None:
    """Write ``rows`` to a new SQLite file at ``path``, replacing any file there."""
    path.unlink(missing_ok=True)
    with sqlite3.connect(path) as connection:
        for table in TABLES:
            connection.execute(_ddl(table, table.name, ""))
            marks = ", ".join("?" for _ in table.columns)
            connection.executemany(
                f"INSERT INTO {table.name} VALUES ({marks})", getattr(rows, table.name)
            )
            for statement in _indexes(table, table.name):
                connection.execute(statement)
