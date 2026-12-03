"""The relational shape SWEET is flattened into.

One declaration drives three things: the DDL, the Auto Ontology ``data_layer``
and the curated ``semantic_layer``. Keeping them in one place is what lets the
generated model document stay in step with the database it describes.
"""

from __future__ import annotations

from dataclasses import dataclass, field

SCHEMA = "sweet"


@dataclass(frozen=True)
class Column:
    name: str
    type: str  # "integer" | "text" | "boolean"
    description: str
    nullable: bool = True
    unique: bool = False
    references: str | None = None  # "table.column"
    attribute: str | None = None  # business name in the semantic layer


@dataclass(frozen=True)
class Table:
    name: str
    description: str
    pk: tuple[str, ...]
    columns: tuple[Column, ...]
    # Semantic layer: the business term this table stands for.
    term: str = ""
    term_description: str = ""
    synonyms: tuple[str, ...] = field(default=())

    def column(self, name: str) -> Column:
        return next(c for c in self.columns if c.name == name)


def _fk(name: str, target: str, description: str, attribute: str) -> Column:
    return Column(name, "integer", description, nullable=False, references=target, attribute=attribute)


TABLES: tuple[Table, ...] = (
    Table(
        name="module",
        description="One SWEET ontology file (module), such as phenAtmoPrecipitation.",
        pk=("module_id",),
        term="Module",
        term_description=(
            "A SWEET module: one of the ~225 small ontologies the suite is split into. "
            "Each module belongs to one of nine facets (top-level concept families) and "
            "owns the concepts whose IRIs sit in its namespace."
        ),
        synonyms=("ontology", "ontology file", "namespace", "SWEET ontology"),
        columns=(
            Column("module_id", "integer", "Surrogate key of the module.", False, True, attribute="Module Id"),
            Column("name", "text", "Module name as it appears in the IRI, e.g. phenAtmoPrecipitation.", False, True, attribute="Module Name"),
            Column("iri", "text", "Ontology IRI, e.g. http://sweetontology.net/phenAtmoPrecipitation.", False, True, attribute="Module IRI"),
            Column("label", "text", "Human-readable title of the module.", attribute="Module Label"),
            Column("facet", "text", "Top-level SWEET facet: human, matr (matter), phen (phenomena), proc (process), prop (property), realm, rela (relation), repr (representation), state.", False, attribute="Facet"),
            Column("facet_label", "text", "Spelled-out facet name, e.g. Phenomena.", False, attribute="Facet Label"),
            Column("version", "text", "owl:versionInfo of the module.", attribute="Module Version"),
        ),
    ),
    Table(
        name="module_import",
        description="owl:imports between modules: which module depends on which.",
        pk=("module_id", "imported_module_id"),
        term="Module Import",
        term_description="A dependency between two SWEET modules: the importing module reuses concepts of the imported one.",
        synonyms=("module dependency", "owl:imports"),
        columns=(
            _fk("module_id", "module.module_id", "The importing module.", "Importing Module"),
            _fk("imported_module_id", "module.module_id", "The module being imported.", "Imported Module"),
        ),
    ),
    Table(
        name="concept",
        description="Every named SWEET entity: classes, individuals and properties.",
        pk=("concept_id",),
        term="Concept",
        term_description=(
            "A named SWEET entity. Most are classes (kinds of thing, e.g. Thunderstorm); "
            "individuals are specific instances (e.g. the unit ampere); object and datatype "
            "properties are the relations that link concepts. Filter on kind to pick one sort."
        ),
        synonyms=("class", "term", "entity", "SWEET concept", "vocabulary term", "keyword"),
        columns=(
            Column("concept_id", "integer", "Surrogate key of the concept.", False, True, attribute="Concept Id"),
            Column("iri", "text", "Full IRI, e.g. http://sweetontology.net/phenAtmoPrecipitation/Hail.", False, True, attribute="Concept IRI"),
            Column("local_name", "text", "Last IRI segment, e.g. Hail. CamelCase, unique only within a module.", False, attribute="Local Name"),
            Column("label", "text", "Lower-case English label, e.g. 'freezing rain'. Match on this for name lookups.", False, attribute="Concept Label"),
            Column("definition", "text", "Textual definition where SWEET gives one. Null for about 90% of concepts.", attribute="Definition"),
            Column("kind", "text", "class, individual, object_property or datatype_property.", False, attribute="Concept Kind"),
            _fk("module_id", "module.module_id", "The module whose namespace the concept lives in.", "Home Module"),
            Column("depth", "integer", "Shortest number of parent steps up to a root concept; 0 for a root.", False, attribute="Hierarchy Depth"),
            Column("is_deprecated", "boolean", "True when SWEET marks the concept owl:deprecated.", False, attribute="Deprecated"),
        ),
    ),
    Table(
        name="concept_parent",
        description="Direct parent links: subClassOf, instance-of (rdf:type) and subPropertyOf.",
        pk=("concept_id", "parent_id"),
        term="Parent Link",
        term_description=(
            "A direct, one-step link from a concept to its parent: a class to its superclass, "
            "an individual to its class, or a property to its superproperty. Use it for "
            "children, parents and siblings; use Ancestor Link for anything deeper."
        ),
        synonyms=("subclass", "superclass", "child", "parent", "is-a", "broader", "narrower"),
        columns=(
            _fk("concept_id", "concept.concept_id", "The child concept.", "Child Concept"),
            _fk("parent_id", "concept.concept_id", "The parent concept.", "Parent Concept"),
            Column("link_type", "text", "subclass_of, instance_of or subproperty_of.", False, attribute="Parent Link Type"),
        ),
    ),
    Table(
        name="concept_ancestor",
        description="Transitive closure of concept_parent: every ancestor of every concept.",
        pk=("concept_id", "ancestor_id"),
        term="Ancestor Link",
        term_description=(
            "Every concept paired with each of its ancestors at any distance, precomputed so "
            "that 'all kinds of X' or 'is X a kind of Y' needs one join and no recursion. "
            "A concept is not its own ancestor."
        ),
        synonyms=("descendant", "ancestor", "kind of", "type of", "subtree", "transitive subclass"),
        columns=(
            _fk("concept_id", "concept.concept_id", "The descendant concept.", "Descendant Concept"),
            _fk("ancestor_id", "concept.concept_id", "The ancestor concept.", "Ancestor Concept"),
            Column("distance", "integer", "Number of parent steps between the two; 1 is a direct parent.", False, attribute="Ancestor Distance"),
        ),
    ),
    Table(
        name="concept_relation",
        description="Non-hierarchical links between concepts, from OWL restrictions and individual assertions.",
        pk=("relation_id",),
        term="Concept Relation",
        term_description=(
            "A statement that one concept is linked to another through a SWEET property, e.g. "
            "Hail hasSubstance Ice. Rows from class restrictions carry a quantifier (some, only, "
            "value); rows stated directly about individuals are 'asserted'."
        ),
        synonyms=("relationship", "property assertion", "restriction", "link", "triple"),
        columns=(
            Column("relation_id", "integer", "Surrogate key of the statement.", False, True, attribute="Relation Id"),
            _fk("subject_id", "concept.concept_id", "The concept the statement is about.", "Relation Subject"),
            _fk("predicate_id", "concept.concept_id", "The property concept naming the relation, e.g. hasSubstance.", "Relation Predicate"),
            _fk("object_id", "concept.concept_id", "The concept the subject is linked to.", "Relation Object"),
            Column("quantifier", "text", "some (someValuesFrom), only (allValuesFrom), value (hasValue) or asserted (stated on an individual).", False, attribute="Relation Quantifier"),
            Column("axiom", "text", "subclass when the restriction is a necessary condition, equivalent when it is part of a definition, assertion for individuals.", False, attribute="Relation Axiom"),
        ),
    ),
    Table(
        name="concept_value",
        description="Literal values stated about concepts: unit symbols, numeric constants, notations.",
        pk=("value_id",),
        term="Concept Value",
        term_description=(
            "A literal fact about a concept, mostly units and constants: the symbol of a unit, "
            "a scaling number, a numeric value, a UCUM notation."
        ),
        synonyms=("literal", "symbol", "numeric value", "notation", "constant"),
        columns=(
            Column("value_id", "integer", "Surrogate key of the value.", False, True, attribute="Value Id"),
            _fk("concept_id", "concept.concept_id", "The concept the value describes.", "Valued Concept"),
            Column("property", "text", "Name of the property, e.g. hasSymbol, hasNumericValue, notation.", False, attribute="Value Property"),
            Column("value", "text", "The literal, as text.", False, attribute="Literal Value"),
            Column("datatype", "text", "XSD or other datatype IRI of the literal, when typed.", attribute="Value Datatype"),
        ),
    ),
    Table(
        name="concept_equivalence",
        description="Pairs of SWEET concepts declared equivalent (equivalentClass, sameAs, equivalentProperty).",
        pk=("concept_id", "equivalent_id"),
        term="Equivalence",
        term_description=(
            "Two SWEET concepts declared to mean the same thing. This is where SWEET keeps its "
            "synonyms: an abbreviation and its spelled-out form, or two names for one class. "
            "Stored once per direction, so every pair appears twice."
        ),
        synonyms=("synonym", "alias", "same as", "equivalent class", "alternate name"),
        columns=(
            _fk("concept_id", "concept.concept_id", "One concept of the pair.", "Equivalence Concept"),
            _fk("equivalent_id", "concept.concept_id", "The concept it is equivalent to.", "Equivalent Concept"),
            Column("equivalence_type", "text", "equivalent_class, same_as or equivalent_property.", False, attribute="Equivalence Type"),
        ),
    ),
    Table(
        name="external_mapping",
        description="Alignments from SWEET concepts to terms in other vocabularies.",
        pk=("mapping_id",),
        term="External Mapping",
        term_description=(
            "A published alignment between a SWEET concept and a term in another vocabulary: "
            "NASA GCMD science keywords, QUDT units, DCAT, SSN/SOSA and a few others. "
            "match_type says how close the two are."
        ),
        synonyms=("alignment", "crosswalk", "GCMD mapping", "QUDT mapping", "exact match"),
        columns=(
            Column("mapping_id", "integer", "Surrogate key of the mapping.", False, True, attribute="Mapping Id"),
            _fk("concept_id", "concept.concept_id", "The SWEET concept.", "Mapped Concept"),
            Column("vocabulary", "text", "Target vocabulary: GCMD, QUDT, DCAT, SSN, SOSA, PROV, ENVO or OTHER.", False, attribute="Target Vocabulary"),
            Column("target_iri", "text", "IRI of the term in the other vocabulary.", False, attribute="Target IRI"),
            Column("match_type", "text", "exact_match, close_match, related_match, equivalent_class, equivalent_property or same_as.", False, attribute="Match Type"),
        ),
    ),
)

TABLE_BY_NAME = {t.name: t for t in TABLES}

FACETS = {
    "human": "Human Activities",
    "matr": "Matter",
    "phen": "Phenomena",
    "proc": "Process",
    "prop": "Property",
    "realm": "Realm",
    "rela": "Relation",
    "repr": "Representation",
    "state": "State",
}
