"""Build the Auto Ontology model document for the ``sweet`` database.

Auto Ontology normally drafts its semantic layer with a model. This writes the
same thing by hand, from ``sweet_ao.schema``: a term per table, an attribute per
column, the joins, and the reusable SQL the hierarchy questions need. The result
imports through ``POST /api/model/import`` with no model call.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

import yaml

from sweet_ao.extract import Rows
from sweet_ao.schema import SCHEMA, TABLE_BY_NAME, TABLES, Table

_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://github.com/open-science-pillars/agentic-sweet-ontology")
_MAX_ENUM_VALUES = 12
_SAMPLE_VALUES = 5


def _id(*path: str) -> str:
    return str(uuid.uuid5(_NAMESPACE, "/".join(path)))


@dataclass(frozen=True)
class SqlAttribute:
    """A reusable expression under a term: one value per row of the term's table."""

    term: str  # table name
    name: str
    description: str
    expression: str  # over alias ``c``; {t} expands to a qualified table name
    columns: tuple[str, ...]  # "table.column" the expression reads


@dataclass(frozen=True)
class Analysis:
    name: str
    description: str
    sql: str
    columns: tuple[str, ...]


SQL_ATTRIBUTES: tuple[SqlAttribute, ...] = (
    SqlAttribute(
        "concept",
        "direct_child_count",
        "Number of direct children of the concept: subclasses, instances or subproperties one step below it.",
        "(SELECT COUNT(*) FROM {concept_parent} AS p WHERE p.parent_id = c.concept_id)",
        ("concept.concept_id", "concept_parent.parent_id"),
    ),
    SqlAttribute(
        "concept",
        "descendant_count",
        "Number of concepts anywhere below the concept in the hierarchy. The size of its subtree, not counting itself.",
        "(SELECT COUNT(*) FROM {concept_ancestor} AS a WHERE a.ancestor_id = c.concept_id)",
        ("concept.concept_id", "concept_ancestor.ancestor_id"),
    ),
    SqlAttribute(
        "concept",
        "is_leaf",
        "True when nothing sits below the concept: the most specific terms in SWEET.",
        "NOT EXISTS (SELECT 1 FROM {concept_parent} AS p WHERE p.parent_id = c.concept_id)",
        ("concept.concept_id", "concept_parent.parent_id"),
    ),
    SqlAttribute(
        "concept",
        "is_root",
        "True when the concept has no parent: a top of one of SWEET's hierarchies.",
        "NOT EXISTS (SELECT 1 FROM {concept_parent} AS p WHERE p.concept_id = c.concept_id)",
        ("concept.concept_id", "concept_parent.concept_id"),
    ),
    SqlAttribute(
        "concept",
        "has_definition",
        "True when SWEET gives the concept a textual definition. Most concepts have a label only.",
        "c.definition IS NOT NULL",
        ("concept.definition",),
    ),
    SqlAttribute(
        "concept",
        "has_gcmd_match",
        "True when the concept is aligned to a NASA GCMD science keyword.",
        "EXISTS (SELECT 1 FROM {external_mapping} AS m WHERE m.concept_id = c.concept_id AND m.vocabulary = 'GCMD')",
        ("concept.concept_id", "external_mapping.concept_id", "external_mapping.vocabulary"),
    ),
    SqlAttribute(
        "module",
        "concept_count",
        "Number of concepts whose home is the module.",
        "(SELECT COUNT(*) FROM {concept} AS k WHERE k.module_id = c.module_id)",
        ("module.module_id", "concept.module_id"),
    ),
    SqlAttribute(
        "module",
        "imported_by_count",
        "Number of other modules that import the module: how widely its concepts are reused.",
        "(SELECT COUNT(*) FROM {module_import} AS i WHERE i.imported_module_id = c.module_id)",
        ("module.module_id", "module_import.imported_module_id"),
    ),
)

ANALYSES: tuple[Analysis, ...] = (
    Analysis(
        "concepts_per_facet",
        "How many concepts of each kind each of the nine SWEET facets holds.",
        "SELECT m.facet_label, c.kind, COUNT(*) AS concept_count "
        "FROM {concept} AS c JOIN {module} AS m ON m.module_id = c.module_id "
        "GROUP BY m.facet_label, c.kind ORDER BY m.facet_label, c.kind",
        ("module.facet_label", "concept.kind", "concept.module_id"),
    ),
    Analysis(
        "definition_coverage_by_facet",
        "Share of classes in each facet that carry a textual definition. A gap measure for curation.",
        "SELECT m.facet_label, COUNT(*) AS class_count, COUNT(c.definition) AS defined_count, "
        "ROUND(100.0 * COUNT(c.definition) / COUNT(*), 1) AS defined_percent "
        "FROM {concept} AS c JOIN {module} AS m ON m.module_id = c.module_id "
        "WHERE c.kind = 'class' GROUP BY m.facet_label ORDER BY defined_percent DESC",
        ("module.facet_label", "concept.definition", "concept.kind"),
    ),
    Analysis(
        "gcmd_coverage_by_facet",
        "Number of concepts in each facet aligned to a NASA GCMD science keyword.",
        "SELECT m.facet_label, COUNT(DISTINCT x.concept_id) AS gcmd_mapped_concepts "
        "FROM {external_mapping} AS x JOIN {concept} AS c ON c.concept_id = x.concept_id "
        "JOIN {module} AS m ON m.module_id = c.module_id "
        "WHERE x.vocabulary = 'GCMD' GROUP BY m.facet_label ORDER BY gcmd_mapped_concepts DESC",
        ("external_mapping.vocabulary", "external_mapping.concept_id", "module.facet_label"),
    ),
    Analysis(
        "largest_subtrees",
        "The concepts with the most descendants: the broadest branches of SWEET.",
        "SELECT c.label, m.name AS module_name, COUNT(*) AS descendant_count "
        "FROM {concept_ancestor} AS a JOIN {concept} AS c ON c.concept_id = a.ancestor_id "
        "JOIN {module} AS m ON m.module_id = c.module_id "
        "GROUP BY c.concept_id, c.label, m.name ORDER BY descendant_count DESC LIMIT 25",
        ("concept_ancestor.ancestor_id", "concept.label", "module.name"),
    ),
    Analysis(
        "ambiguous_labels",
        "Labels shared by more than one concept: the same word meaning different things in different modules.",
        "SELECT c.label, COUNT(*) AS concept_count, STRING_AGG(m.name, ', ' ORDER BY m.name) AS modules "
        "FROM {concept} AS c JOIN {module} AS m ON m.module_id = c.module_id "
        "GROUP BY c.label HAVING COUNT(*) > 1 ORDER BY concept_count DESC, c.label",
        ("concept.label", "module.name", "concept.module_id"),
    ),
    Analysis(
        "most_used_relations",
        "The SWEET properties used most often to link concepts, with how many statements use each.",
        "SELECT p.local_name AS property, COUNT(*) AS statement_count "
        "FROM {concept_relation} AS r JOIN {concept} AS p ON p.concept_id = r.predicate_id "
        "GROUP BY p.local_name ORDER BY statement_count DESC",
        ("concept_relation.predicate_id", "concept.local_name"),
    ),
)


def _samples(table: Table, column_index: int, rows: list[tuple]) -> list[Any]:
    """Every value of a small enumeration, otherwise a few examples. Keys get none."""
    column = table.columns[column_index]
    if column.type == "integer" and (column.references or column.name.endswith("_id")):
        return []
    distinct = sorted({row[column_index] for row in rows if row[column_index] is not None})
    return distinct if len(distinct) <= _MAX_ENUM_VALUES else distinct[:_SAMPLE_VALUES]


def build_model(rows: Rows, database: str = "sweet") -> dict[str, Any]:
    def table_id(table: str) -> str:
        return _id("table", database, SCHEMA, table)

    def column_id(reference: str) -> str:
        table, column = reference.split(".")
        TABLE_BY_NAME[table].column(column)  # a typo here should fail the build
        return _id("column", database, SCHEMA, table, column)

    def attribute_id(reference: str) -> str:
        return _id("attribute", *reference.split("."))

    qualified = {t.name: f'"{database}"."{SCHEMA}"."{t.name}"' for t in TABLES}

    tables, terms, foreign_keys, joins, semantic_fks = [], [], [], [], []
    joined: set[tuple[str, str]] = set()
    for table in TABLES:
        data = getattr(rows, table.name)
        tables.append(
            {
                "id": table_id(table.name),
                "name": table.name,
                "description": table.description,
                "pk": list(table.pk),
                "type": "base table",
                "columns": [
                    {
                        "id": column_id(f"{table.name}.{column.name}"),
                        "name": column.name,
                        "description": column.description,
                        "type": column.type,
                        "sample_values": _samples(table, index, data),
                        "is_nullable": column.nullable,
                        "is_unique": column.unique,
                    }
                    for index, column in enumerate(table.columns)
                ],
            }
        )
        description = table.term_description
        if table.synonyms:  # the model document has no synonyms field; keep them searchable
            description += " Also called: " + ", ".join(table.synonyms) + "."
        terms.append(
            {
                "id": _id("term", table.name),
                "name": table.term,
                "description": description,
                "generation_status": "generated",
                "generation_note": None,
                "represents": [table_id(table.name)],
                "columns_attributes": [
                    {
                        "id": attribute_id(f"{table.name}.{column.name}"),
                        "name": column.attribute or column.name,
                        "description": column.description,
                        "column_id": column_id(f"{table.name}.{column.name}"),
                    }
                    for column in table.columns
                ],
            }
        )
        for column in table.columns:
            if not column.references:
                continue
            source = f"{table.name}.{column.name}"
            target_table, target_column = column.references.split(".")
            foreign_keys.append(
                {"source_column_id": column_id(source), "target_column_id": column_id(column.references)}
            )
            # Auto Ontology keeps one join per pair of tables. A link table points
            # at concept through two or three columns, so only the first (the
            # child, the subject) becomes the join; the foreign keys carry the rest.
            if (table.name, target_table) not in joined:
                joined.add((table.name, target_table))
                joins.append(
                    {
                        "source_table_id": table_id(table.name),
                        "target_table_id": table_id(target_table),
                        "join_columns": [{"source": column.name, "target": target_column}],
                    }
                )
            semantic_fks.append(
                {
                    "column_attribute_id": attribute_id(column.references),
                    "column_id": column_id(source),
                    "use_in_join_paths": True,
                }
            )

    return {
        "data_layer": {
            "databases": [
                {
                    "id": _id("database", database),
                    "dialect": "postgres",
                    "schemas": [
                        {
                            "id": _id("schema", database, SCHEMA),
                            "name": SCHEMA,
                            "database_name": database,
                            "tables": tables,
                        }
                    ],
                }
            ],
            "foreign_keys": foreign_keys,
            "joins": joins,
        },
        "semantic_layer": {
            "terms": terms,
            "semantic_fks": semantic_fks,
            "sql_attributes": {
                "manual": [
                    {
                        "id": _id("sql_attribute", a.term, a.name),
                        "name": a.name,
                        "description": a.description,
                        "sql": f'SELECT {a.expression.format(**qualified)} AS "{a.name}" '
                        f"FROM {qualified[a.term]} AS c",
                        "sql_column_is": [column_id(c) for c in a.columns],
                        "term_id": _id("term", a.term),
                    }
                    for a in SQL_ATTRIBUTES
                ],
                "table": [],
                "sql": [],
                "bridge_table": [],
            },
            "custom_analyses": [
                {
                    "id": _id("analysis", a.name),
                    "name": a.name,
                    "description": a.description,
                    "sql": a.sql.format(**qualified),
                    "sql_column_is": [column_id(c) for c in a.columns],
                }
                for a in ANALYSES
            ],
        },
        "zones": [],
    }


def merge_catalog_ids(document: dict[str, Any], export_yaml: str) -> dict[str, Any]:
    """Rebind the document to the ids an Auto Ontology instance already uses.

    An instance that has crawled the database gave every table and column its
    own id, and an import never merges same-named objects: it reports a
    conflict. Given that instance's native export, each generated catalog id is
    swapped for the live one with the same database, schema, table and column
    name, here and wherever the semantic layer points at it.
    """

    def paths(doc: dict[str, Any]) -> dict[tuple[str, ...], str]:
        found: dict[tuple[str, ...], str] = {}
        for database in doc.get("data_layer", {}).get("databases", []):
            for schema in database.get("schemas", []):
                key = (schema.get("database_name", ""), schema["name"])
                found[(key[0],)] = database["id"]
                found[key] = schema["id"]
                for table in schema.get("tables", []):
                    found[(*key, table["name"])] = table["id"]
                    for column in table.get("columns", []):
                        found[(*key, table["name"], column["name"])] = column["id"]
        return found

    live = paths(yaml.safe_load(export_yaml) or {})
    swap = {generated: live[path] for path, generated in paths(document).items() if path in live}

    def rebind(node: Any) -> Any:
        if isinstance(node, dict):
            return {key: rebind(value) for key, value in node.items()}
        if isinstance(node, list):
            return [rebind(value) for value in node]
        return swap.get(node, node) if isinstance(node, str) else node

    return rebind(document)


def dump_model(document: dict[str, Any]) -> str:
    return yaml.safe_dump(document, sort_keys=False, allow_unicode=True, width=120)
