# agentic-sweet-ontology

An exploration: can [NVIDIA Auto Ontology](https://github.com/NVIDIA/auto-ontology)
be built with [ESIP SWEET](https://github.com/esipfed/sweet) loaded in?

**Yes, with one reframing.** The two projects mean different things by
"ontology", so SWEET cannot be imported as Auto Ontology's ontology. It can be
loaded as a *database* that Auto Ontology sits on top of. This repo does that
and ships the semantic layer for it, so the load needs no model call.

Checked against `esipfed/sweet@db60c8d` (SWEET 3.6.0) and
`NVIDIA/auto-ontology@23fdd38`.

## Why a reframing is needed

| | SWEET | Auto Ontology |
|---|---|---|
| What an "ontology" is | An OWL concept hierarchy: 10,251 classes, 2,147 individuals, 354 properties in 224 modules | A semantic layer over SQL databases: terms stand for tables, attributes for columns |
| What a "term" is | `Thunderstorm` | `Invoice Line`, backed by a table |
| What it answers | "Is hail a kind of precipitation?" | "What was revenue in June?", by writing SQL |
| Format | Turtle | Postgres rows, exchanged as YAML (native or Apache Ossie) |

An Auto Ontology term must represent a table. A SWEET class represents no
table, so there is nowhere to put 10,251 of them. Apache Ossie has an
OWL-to-Ossie converter, but it produces an Ossie *ontology* document, and Auto
Ontology only exports those; its import reads Ossie *semantic models*.

So SWEET goes in as data:

```
SWEET .ttl ──sweet-ao load──▶ Postgres schema "sweet" (9 tables)
                                      │
           sweet-ao model ──▶ model/sweet.auto_ontology.yaml
                                      │  POST /api/model/import
                                      ▼
                        Auto Ontology: 9 terms, 43 attributes,
                        14 relationships, 8 SQL attributes, 6 analyses
```

## What is here

| Path | What it does |
|---|---|
| `src/sweet_ao/schema.py` | The nine tables, declared once. Drives the DDL, the catalog and the terms. |
| `src/sweet_ao/extract.py` | Reads SWEET's Turtle with rdflib and flattens it into rows. |
| `src/sweet_ao/load.py` | Writes the rows to Postgres or to a single SQLite file. |
| `src/sweet_ao/model.py` | Writes the Auto Ontology model document. |
| `model/sweet.auto_ontology.yaml` | The generated document, ready to import. |
| `dev/embed_stub.py` | Stand-in embedding endpoint for wiring tests. Ranks by spelling, not meaning. |
| `dev/drive_tools.py` | Calls Auto Ontology's own `retrieve` and `run_sql` tools from a script. |

The tables:

| Table | Rows | Holds |
|---|---:|---|
| `module` | 224 | SWEET's modules and the facet each belongs to |
| `module_import` | 1,473 | `owl:imports` between modules |
| `concept` | 12,752 | Every class, individual and property |
| `concept_parent` | 12,334 | Direct subclass, instance-of and subproperty links |
| `concept_ancestor` | 47,382 | The transitive closure, so "all kinds of X" needs no recursion |
| `concept_relation` | 1,553 | OWL restrictions and assertions, e.g. hail `hasSubstance` ice |
| `concept_value` | 533 | Literals: unit symbols, numeric constants, notations |
| `concept_equivalence` | 1,500 | `equivalentClass` and `sameAs` pairs, both directions |
| `external_mapping` | 376 | Alignments to GCMD, QUDT, ENVO, DCAT, SSN, PROV |

Only what SWEET states is stored. Nothing is inferred beyond reachability over
the parent links.

## Run it

```bash
git clone --depth 1 https://github.com/esipfed/sweet ../sweet
uv sync

# 1. Load SWEET. Postgres for Auto Ontology; SQLite if you only want the file.
uv run sweet-ao load --sweet ../sweet --postgres postgresql://USER:PASS@HOST:5432/sweet
uv run sweet-ao load --sweet ../sweet --sqlite sweet.sqlite

# 2. Regenerate the model document (the committed one matches SWEET 3.6.0).
uv run sweet-ao model --sweet ../sweet -o model/sweet.auto_ontology.yaml
```

Then, on an Auto Ontology instance with a connection to that database:

```bash
curl --fail-with-body -X POST "$AUTO_ONTOLOGY_URL/api/model/import" \
  -H "x-api-key: $AUTO_ONTOLOGY_API_TOKEN" -F file=@model/sweet.auto_ontology.yaml
```

**Import before the instance first crawls the database.** If it has already
crawled, the import finds the tables under ids of its own. Export the catalog
and pass it, and the document is rebound to those ids:

```bash
curl -X POST "$AUTO_ONTOLOGY_URL/api/model/export" -H "x-api-key: $AUTO_ONTOLOGY_API_TOKEN" \
  -H 'content-type: application/json' -d '{}' -o catalog.yaml
uv run sweet-ao model --sweet ../sweet --catalog catalog.yaml -o sweet.bound.yaml
```

That import succeeds but leaves the column descriptions and sample values
behind, as it skips catalog objects that exist. The agent then sees bare column
names. Importing first avoids this.

Tests: `uv run pytest`.

## What was verified, and how

Run in a cloud sandbox with Auto Ontology's backend and ingestion service as
bare processes against a local Postgres 16 with pgvector 0.8.

| Step | Result |
|---|---|
| SWEET to Postgres and SQLite | Works. 2.3 s to extract. |
| Auto Ontology crawls the `sweet` database | Works. 9 tables, 43 columns, 14 declared foreign keys found. |
| Import onto a crawled catalog (rebound ids) | Works. 9 terms, 43 attributes, 14 semantic foreign keys, 8 SQL attributes, 6 analyses. |
| Import onto an empty catalog, then crawl | Works. The crawl matched by name and kept the imported descriptions and samples. |
| All 14 SQL definitions run against the data | Works. |
| `retrieve` returns tables, columns, values, joins and definitions | Works; excerpt below. |
| `run_sql` runs a hierarchy query and enforces its checks | Works: 39 kinds of atmospheric precipitation; rejected an unknown column and a table not yet retrieved. |

Not verified:

- **Anything that calls a model.** No model key was available, so semantic
  compilation, `check_answerable` and Chat were not run. The embedding endpoint
  was `dev/embed_stub.py`, so retrieval ranking here says nothing about ranking
  with a real embedding model.
- **The web app and MCP server.** Neither was started. The backend logs an
  error per feature-flag read without the web app's `frontend` schema and
  carries on with defaults.
- **Docker Compose.** No Docker daemon in the sandbox.
- **Ossie's OWL converter on SWEET.** Running it was blocked in the sandbox.
  The statement above about what it produces comes from its README and source.

`retrieve("kinds of precipitation and their GCMD keyword mapping")`, abridged:

```text
TABLE sweet.concept_ancestor — Every concept paired with each of its ancestors at any distance, precomputed so that…
  concept_id integer — references sweet.concept.concept_id
  distance integer — Number of parent steps between the two; 1 is a direct parent.; values: 1, 2, 3, 4, 5
TABLE sweet.external_mapping — …
  vocabulary text ← matches the query — Target vocabulary: GCMD, QUDT, …; values: 'DCAT', 'ENVO', 'GCMD', 'OTHER', 'PROV'
JOIN sweet.concept_ancestor ↔ sweet.concept: sweet.concept_ancestor.ancestor_id = sweet.concept.concept_id
ATTRIBUTE descendant_count (of Concept) — Number of concepts anywhere below the concept in the hierarchy.
ANALYSIS gcmd_coverage_by_facet — Number of concepts in each facet aligned to a NASA GCMD science keyword.
```

## What the exercise turned up

1. **Auto Ontology learns SWEET's shape, not its content.** Its search covers
   the 9 terms and 43 attributes. The 12,752 concepts are rows, reached only by
   SQL. Term search and global search for "thunderstorm" both return nothing
   (checked); a question about thunderstorms works only because the agent
   writes `WHERE label = 'thunderstorm'`.
2. **One join per pair of tables.** The import rejects a second join between
   two tables. Every link table here points at `concept` two or three times
   (child and parent, subject and predicate and object). The document keeps one
   join per pair and declares all 14 foreign keys, which the import accepts.
3. **Synonyms cannot be imported.** Terms have a `synonyms` column, filled by
   compilation only. Neither the model document nor the term API carries it.
   This repo appends them to the term description ("Also called: …").
4. **Postgres comments are ignored.** The crawler does not read
   `COMMENT ON`. Descriptions arrive only through the import.
5. **SWEET is thin on text.** 1,050 of 12,752 concepts have a definition.
   By facet, for classes: Phenomena 451 of 1,170; Realm 250 of 692; Matter 110
   of 6,273. Meaning-based search has labels and little else to work with.
6. **Labels are not unique.** 272 labels name more than one concept ("point"
   names four). A lookup by label needs the module or facet to disambiguate.
7. **GCMD coverage is narrow.** 208 exact matches, all in the Realm facet.

## What to do with it next

In rough order of value:

1. **Put SWEET beside a real Earth-science database.** This is where the
   hierarchy earns its place. Add a bridge table from that database's variables
   or datasets to `concept`, and "datasets about any kind of precipitation"
   becomes one join through `concept_ancestor`, across sources that name the
   variable differently. Auto Ontology handles several connections; SWEET
   would be the shared one.
2. **Use SWEET to annotate other Auto Ontology models.** A quick probe matched
   25 common variable names against SWEET labels: 8 matched whole
   (`wind_speed`, `salinity`, `albedo`), the other 17 matched in part
   (`sea_surface_temperature` gives the realm "sea surface"), none missed. The
   partial matches are compositional, a realm plus a property, which is how
   SWEET is built. An `annotate` command would propose SWEET IRIs for each term
   and column of an exported model and write them back as Auto Ontology tags.
   That would populate the bridge table in item 1.
3. **Run it with a model.** Point `REASONING`, `EMBED` and the rest at NVIDIA
   or any OpenAI-compatible endpoint and ask real questions. Compare the
   curated layer here with what compilation drafts for the same nine tables.
4. **Write the question set.** Auto Ontology's own measure is lift on verified
   questions. Thirty questions with checked answers (subtree, sibling,
   relation, unit, crosswalk, unanswerable) would tell whether the layer helps.
5. **Serve the SQLite file on its own.** `sweet.sqlite` is 9 tables in one
   file with no service behind it. A small MCP server over it gives any agent
   SWEET lookups without the Auto Ontology stack, and fits inside other tools.
6. **Feed gaps back to ESIP.** `definition_coverage_by_facet` and
   `ambiguous_labels` are curation reports as they stand.
7. **Raise the gaps upstream.** Synonyms in the model document, role-named
   joins between the same two tables, and an Ossie ontology import would each
   remove a workaround above.
