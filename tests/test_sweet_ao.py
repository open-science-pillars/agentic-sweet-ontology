from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml

from sweet_ao.extract import Rows, extract
from sweet_ao.load import load_sqlite
from sweet_ao.model import build_model, dump_model, merge_catalog_ids
from sweet_ao.schema import TABLES

FIXTURE = Path(__file__).parent / "fixture"


@pytest.fixture(scope="module")
def rows() -> Rows:
    return extract(FIXTURE)


@pytest.fixture(scope="module")
def db(rows: Rows, tmp_path_factory: pytest.TempPathFactory) -> sqlite3.Connection:
    path = tmp_path_factory.mktemp("db") / "sweet.sqlite"
    load_sqlite(rows, path)
    return sqlite3.connect(path)


def _labels(db: sqlite3.Connection, sql: str, *args: object) -> list[tuple]:
    return db.execute(sql, args).fetchall()


def test_modules_skip_the_aggregator_and_carry_their_facet(db: sqlite3.Connection) -> None:
    assert _labels(db, "SELECT name, facet, facet_label FROM module ORDER BY name") == [
        ("matrTest", "matr", "Matter"),
        ("phenTest", "phen", "Phenomena"),
        ("relaTest", "rela", "Relation"),
    ]
    imports = _labels(
        db,
        "SELECT a.name, b.name FROM module_import i JOIN module a ON a.module_id = i.module_id "
        "JOIN module b ON b.module_id = i.imported_module_id ORDER BY 2",
    )
    assert imports == [("phenTest", "matrTest"), ("phenTest", "relaTest")]


def test_concept_kinds_labels_and_definitions(db: sqlite3.Connection) -> None:
    found = dict(_labels(db, "SELECT local_name, kind FROM concept"))
    assert found["Hail"] == "class"
    assert found["ampere"] == "individual"
    assert found["hasSubstance"] == "object_property"
    assert found["hasSymbol"] == "datatype_property"
    assert _labels(db, "SELECT label, definition FROM concept WHERE local_name = 'Precipitation'") == [
        ("precipitation", "Water falling from the sky.")
    ]
    # No rdfs:label in the source: the label falls back to the split local name.
    assert _labels(db, "SELECT label FROM concept WHERE local_name = 'UnlabelledThing'") == [
        ("unlabelled thing",)
    ]


def test_ancestor_closure_and_depth(db: sqlite3.Connection) -> None:
    ancestors = _labels(
        db,
        "SELECT p.label, a.distance FROM concept_ancestor a "
        "JOIN concept c ON c.concept_id = a.concept_id JOIN concept p ON p.concept_id = a.ancestor_id "
        "WHERE c.local_name = 'Hail' ORDER BY a.distance",
    )
    assert ancestors == [("precipitation", 1), ("phenomena", 2)]
    assert dict(_labels(db, "SELECT local_name, depth FROM concept"))["Hail"] == 2
    # An individual hangs off its class.
    assert _labels(
        db,
        "SELECT p.label, l.link_type FROM concept_parent l JOIN concept c ON c.concept_id = l.concept_id "
        "JOIN concept p ON p.concept_id = l.parent_id WHERE c.local_name = 'ampere'",
    ) == [("unit", "instance_of")]


def test_restrictions_values_equivalences_and_mappings(db: sqlite3.Connection) -> None:
    assert _labels(
        db,
        "SELECT s.label, p.local_name, o.label, r.quantifier, r.axiom FROM concept_relation r "
        "JOIN concept s ON s.concept_id = r.subject_id JOIN concept p ON p.concept_id = r.predicate_id "
        "JOIN concept o ON o.concept_id = r.object_id",
    ) == [("hail", "hasSubstance", "ice", "only", "subclass")]
    assert _labels(db, "SELECT property, value FROM concept_value") == [("hasSymbol", "A")]
    pairs = _labels(
        db,
        "SELECT a.local_name, b.local_name FROM concept_equivalence e "
        "JOIN concept a ON a.concept_id = e.concept_id JOIN concept b ON b.concept_id = e.equivalent_id "
        "ORDER BY 1",
    )
    assert pairs == [("Hail", "Hailstone"), ("Hailstone", "Hail")]
    assert _labels(db, "SELECT vocabulary, match_type FROM external_mapping") == [("GCMD", "exact_match")]


def test_model_ids_resolve_and_each_table_pair_has_one_join(rows: Rows) -> None:
    document = build_model(rows)
    schema = document["data_layer"]["databases"][0]["schemas"][0]
    tables = {t["id"] for t in schema["tables"]}
    columns = {c["id"] for t in schema["tables"] for c in t["columns"]}
    semantic = document["semantic_layer"]
    attributes = {a["id"] for t in semantic["terms"] for a in t["columns_attributes"]}

    assert len(semantic["terms"]) == len(TABLES)
    for term in semantic["terms"]:
        assert set(term["represents"]) <= tables
        assert {a["column_id"] for a in term["columns_attributes"]} <= columns
    for key in document["data_layer"]["foreign_keys"]:
        assert {key["source_column_id"], key["target_column_id"]} <= columns
    for link in semantic["semantic_fks"]:
        assert link["column_attribute_id"] in attributes and link["column_id"] in columns
    for item in semantic["sql_attributes"]["manual"] + semantic["custom_analyses"]:
        assert set(item["sql_column_is"]) <= columns

    pairs = [(j["source_table_id"], j["target_table_id"]) for j in document["data_layer"]["joins"]]
    assert len(pairs) == len(set(pairs))  # Auto Ontology rejects a second join for a pair
    assert len(document["data_layer"]["foreign_keys"]) > len(pairs)

    kind = next(c for t in schema["tables"] if t["name"] == "concept" for c in t["columns"] if c["name"] == "kind")
    assert kind["sample_values"] == ["class", "datatype_property", "individual", "object_property"]
    assert yaml.safe_load(dump_model(document)) == document


def test_merge_catalog_ids_rebinds_every_reference(rows: Rows) -> None:
    document = build_model(rows)
    export = {
        "data_layer": {
            "databases": [
                {
                    "id": "live-db",
                    "schemas": [
                        {
                            "id": "live-schema",
                            "name": "sweet",
                            "database_name": "sweet",
                            "tables": [
                                {
                                    "id": "live-concept",
                                    "name": "concept",
                                    "columns": [{"id": "live-concept-id", "name": "concept_id"}],
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    }
    merged = merge_catalog_ids(document, yaml.safe_dump(export))

    schema = merged["data_layer"]["databases"][0]["schemas"][0]
    assert (merged["data_layer"]["databases"][0]["id"], schema["id"]) == ("live-db", "live-schema")
    concept_term = next(t for t in merged["semantic_layer"]["terms"] if t["name"] == "Concept")
    assert concept_term["represents"] == ["live-concept"]
    assert concept_term["columns_attributes"][0]["column_id"] == "live-concept-id"
    assert all(k["target_column_id"] == "live-concept-id"
               for k in merged["data_layer"]["foreign_keys"]
               if k["target_column_id"] not in {c["id"] for t in schema["tables"] if t["name"] == "module" for c in t["columns"]})
    # Semantic ids are the document's own and stay put.
    assert concept_term["id"] == next(t for t in document["semantic_layer"]["terms"] if t["name"] == "Concept")["id"]
