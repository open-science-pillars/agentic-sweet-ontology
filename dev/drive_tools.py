"""Call Auto Ontology's own ``retrieve`` and ``run_sql`` tools by hand.

The answering agent is a loop in which a reasoning model picks these tools.
With no model endpoint to hand, this plays the model's part from a script: each
argument is ``retrieve:<search text>`` or ``sql:<query>``, run in order against
one episode context, so ``run_sql`` enforces the same checks it would for the
model (unknown names, tables no ``retrieve`` showed).

Run with the Auto Ontology checkout as the working directory, in its environment.
"""

from __future__ import annotations

import sys

from auto_ontology.env import load_env

load_env()

from auto_ontology.connectors import get_connectors  # noqa: E402
from auto_ontology.retrieval.text_to_sql.react.catalog import retrieve  # noqa: E402
from auto_ontology.retrieval.text_to_sql.react.context import ToolContext  # noqa: E402
from auto_ontology.retrieval.text_to_sql.react.run_sql import run_sql  # noqa: E402


def main(steps: list[str]) -> None:
    ctx = ToolContext(connectors=list(get_connectors()), database_name="sweet")
    for step in steps:
        tool, _, argument = step.partition(":")
        print(f"\n>>> {tool}: {argument}")
        print(retrieve(ctx, argument) if tool == "retrieve" else run_sql(ctx, argument))


if __name__ == "__main__":
    main(sys.argv[1:])
