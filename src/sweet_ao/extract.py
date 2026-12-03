"""Read the SWEET Turtle files and flatten them into rows.

Nothing here reasons over the ontology: only what SWEET states is kept. The one
derived table is the ancestor closure, which is plain reachability over the
stated parent links.
"""

from __future__ import annotations

import re
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.collection import Collection
from rdflib.namespace import OWL, RDF, RDFS, SKOS

from sweet_ao.schema import FACETS

BASE = "http://sweetontology.net/"
_FACET_RE = re.compile(r"^(" + "|".join(sorted(FACETS, key=len, reverse=True)) + r")(?=[A-Z]|$)")

_KINDS = (
    (OWL.Class, "class"),
    (OWL.ObjectProperty, "object_property"),
    (OWL.DatatypeProperty, "datatype_property"),
    (OWL.NamedIndividual, "individual"),
)
_PARENT_PREDICATES = ((RDFS.subClassOf, "subclass_of"), (RDFS.subPropertyOf, "subproperty_of"))
_EQUIVALENCES = (
    (OWL.equivalentClass, "equivalent_class"),
    (OWL.sameAs, "same_as"),
    (OWL.equivalentProperty, "equivalent_property"),
)
_MATCHES = (
    (SKOS.exactMatch, "exact_match"),
    (SKOS.closeMatch, "close_match"),
    (SKOS.relatedMatch, "related_match"),
    *_EQUIVALENCES,
)
_VOCABULARIES = (
    ("gcmd", "GCMD"),
    ("qudt.org", "QUDT"),
    ("ns/dcat", "DCAT"),
    ("ns/ssn", "SSN"),
    ("ns/sosa", "SOSA"),
    ("ns/prov", "PROV"),
    ("ENVO_", "ENVO"),
)
_QUANTIFIERS = (
    (OWL.someValuesFrom, "some"),
    (OWL.allValuesFrom, "only"),
    (OWL.hasValue, "value"),
)


@dataclass
class Rows:
    """Row tuples per table, in the column order of ``sweet_ao.schema``."""

    module: list[tuple] = field(default_factory=list)
    module_import: list[tuple] = field(default_factory=list)
    concept: list[tuple] = field(default_factory=list)
    concept_parent: list[tuple] = field(default_factory=list)
    concept_ancestor: list[tuple] = field(default_factory=list)
    concept_relation: list[tuple] = field(default_factory=list)
    concept_value: list[tuple] = field(default_factory=list)
    concept_equivalence: list[tuple] = field(default_factory=list)
    external_mapping: list[tuple] = field(default_factory=list)


def _module_of(iri: str) -> str | None:
    """Module name of a SWEET IRI: ``.../phenAtmo/Storm`` and ``.../phenAtmo`` both give phenAtmo."""
    if not iri.startswith(BASE):
        return None
    head = iri[len(BASE) :].split("/", 1)[0]
    return head or None


def _is_concept_iri(iri: str) -> bool:
    return iri.startswith(BASE) and "/" in iri[len(BASE) :].rstrip("/") and not iri.endswith("/")


def _facet(module: str) -> str | None:
    match = _FACET_RE.match(module)
    return match.group(1) if match else None


def _text(graph: Graph, subject: URIRef, *predicates: URIRef) -> str | None:
    """English or untagged literals for the predicates, joined; ``None`` when there are none."""
    found: list[str] = []
    for predicate in predicates:
        for value in graph.objects(subject, predicate):
            if isinstance(value, Literal) and (value.language or "en").startswith("en"):
                text = " ".join(str(value).split())
                if text and text not in found:
                    found.append(text)
    return " ".join(sorted(found)) if found else None


def _humanize(local_name: str) -> str:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", local_name.replace("_", " "))
    return spaced.lower()


def _vocabulary(iri: str) -> str:
    return next((name for needle, name in _VOCABULARIES if needle in iri), "OTHER")


def load_graph(sweet_dir: Path) -> tuple[Graph, Graph]:
    """Parse ``src/*.ttl`` into one graph and ``alignments/*.ttl`` into another."""
    source, alignments = Graph(), Graph()
    for path in sorted((sweet_dir / "src").glob("*.ttl")):
        source.parse(path, format="turtle")
    for path in sorted((sweet_dir / "alignments").glob("*.ttl")):
        alignments.parse(path, format="turtle")
    return source, alignments


def extract(sweet_dir: Path) -> Rows:
    graph, alignments = load_graph(sweet_dir)
    rows = Rows()

    # --- modules -----------------------------------------------------------
    module_ids: dict[str, int] = {}
    ontologies = sorted(
        str(s) for s in graph.subjects(RDF.type, OWL.Ontology) if isinstance(s, URIRef)
    )
    for iri in ontologies:
        name = _module_of(iri.rstrip("/") + "/")
        facet = _facet(name) if name else None
        if not name or not facet:  # sweetAll and anything outside the nine facets
            continue
        module_ids[name] = len(module_ids) + 1
        subject = URIRef(iri)
        rows.module.append(
            (
                module_ids[name],
                name,
                iri.rstrip("/"),
                _text(graph, subject, RDFS.label),
                facet,
                FACETS[facet],
                _text(graph, subject, OWL.versionInfo),
            )
        )
    for iri in ontologies:
        name = _module_of(iri.rstrip("/") + "/")
        if name not in module_ids:
            continue
        imported = {
            _module_of(str(o).rstrip("/") + "/") for o in graph.objects(URIRef(iri), OWL.imports)
        }
        for other in sorted(m for m in imported if m in module_ids and m != name):
            rows.module_import.append((module_ids[name], module_ids[other]))

    # --- concepts ----------------------------------------------------------
    kinds: dict[str, str] = {}
    for rdf_type, kind in _KINDS:  # earlier entries win: a punned class stays a class
        for subject in graph.subjects(RDF.type, rdf_type):
            iri = str(subject)
            if isinstance(subject, URIRef) and _is_concept_iri(iri) and _module_of(iri) in module_ids:
                kinds.setdefault(iri, kind)
    concept_ids = {iri: i for i, iri in enumerate(sorted(kinds), start=1)}

    def cid(node: object) -> int | None:
        return concept_ids.get(str(node)) if isinstance(node, URIRef) else None

    # --- parents and the ancestor closure ----------------------------------
    parents: dict[int, dict[int, str]] = defaultdict(dict)
    for predicate, link_type in _PARENT_PREDICATES:
        for child, parent in graph.subject_objects(predicate):
            c, p = cid(child), cid(parent)
            if c and p and c != p:
                parents[c].setdefault(p, link_type)
    for iri, kind in kinds.items():
        if kind != "individual":
            continue
        for rdf_type in graph.objects(URIRef(iri), RDF.type):
            p = cid(rdf_type)
            if p and p != concept_ids[iri]:
                parents[concept_ids[iri]].setdefault(p, "instance_of")
    for child in sorted(parents):
        for parent, link_type in sorted(parents[child].items()):
            rows.concept_parent.append((child, parent, link_type))

    depth: dict[int, int] = {}
    for concept in concept_ids.values():
        distances: dict[int, int] = {}
        queue = deque((p, 1) for p in parents.get(concept, ()))
        while queue:
            node, distance = queue.popleft()
            if node in distances or node == concept:  # cycles exist via equivalences
                continue
            distances[node] = distance
            queue.extend((p, distance + 1) for p in parents.get(node, ()))
        roots = [d for a, d in distances.items() if not parents.get(a)]
        depth[concept] = min(roots) if roots else 0
        rows.concept_ancestor.extend((concept, a, d) for a, d in sorted(distances.items()))

    for iri, concept in concept_ids.items():
        subject = URIRef(iri)
        local_name = iri.rsplit("/", 1)[1]
        rows.concept.append(
            (
                concept,
                iri,
                local_name,
                _text(graph, subject, RDFS.label) or _humanize(local_name),
                _text(graph, subject, SKOS.definition, RDFS.comment),
                kinds[iri],
                module_ids[_module_of(iri)],
                depth[concept],
                (subject, OWL.deprecated, Literal(True)) in graph,
            )
        )

    # --- relations: restrictions and individual assertions ------------------
    relations: set[tuple[int, int, int, str, str]] = set()

    def walk(subject: int, node: object, axiom: str, seen: set[BNode]) -> None:
        """Collect restrictions reachable through intersections and unions of an anonymous class."""
        if not isinstance(node, BNode) or node in seen:
            return
        seen.add(node)
        predicate = cid(graph.value(node, OWL.onProperty))
        if predicate:
            for owl_predicate, quantifier in _QUANTIFIERS:
                target = cid(graph.value(node, owl_predicate))
                if target:
                    relations.add((subject, predicate, target, quantifier, axiom))
        for list_predicate in (OWL.intersectionOf, OWL.unionOf):
            head = graph.value(node, list_predicate)
            if head is not None:
                for member in Collection(graph, head):
                    walk(subject, member, axiom, seen)

    for predicate, axiom in ((RDFS.subClassOf, "subclass"), (OWL.equivalentClass, "equivalent")):
        for subject, anonymous in graph.subject_objects(predicate):
            s = cid(subject)
            if s:
                walk(s, anonymous, axiom, set())

    values: set[tuple[int, str, str, str | None]] = set()
    for iri, concept in concept_ids.items():
        for predicate, obj in graph.predicate_objects(URIRef(iri)):
            p = cid(predicate)
            if isinstance(obj, Literal):
                name = (
                    str(predicate).rsplit("/", 1)[1]
                    if p
                    else "notation" if predicate == SKOS.notation else None
                )
                if name:
                    values.add((concept, name, str(obj), str(obj.datatype) if obj.datatype else None))
            elif p and cid(obj):
                relations.add((concept, p, cid(obj), "asserted", "assertion"))
    for i, row in enumerate(sorted(relations), start=1):
        rows.concept_relation.append((i, *row))
    for i, row in enumerate(sorted(values, key=lambda r: (r[0], r[1], r[2], r[3] or "")), start=1):
        rows.concept_value.append((i, *row))

    # --- equivalences inside SWEET, mappings out of it ----------------------
    equivalences: dict[tuple[int, int], str] = {}
    mappings: set[tuple[int, str, str, str]] = set()
    for source in (graph, alignments):
        for predicate, match_type in _MATCHES:
            for left, right in source.subject_objects(predicate):
                l, r = cid(left), cid(right)
                if l and r and l != r:
                    if source is graph and (predicate, match_type) in _EQUIVALENCES:
                        equivalences.setdefault((l, r), match_type)
                        equivalences.setdefault((r, l), match_type)
                    continue
                for concept, other in ((l, right), (r, left)):
                    if concept and isinstance(other, URIRef) and not str(other).startswith(BASE):
                        mappings.add((concept, _vocabulary(str(other)), str(other), match_type))
    for (left, right), match_type in sorted(equivalences.items()):
        rows.concept_equivalence.append((left, right, match_type))
    for i, row in enumerate(sorted(mappings), start=1):
        rows.external_mapping.append((i, *row))
    return rows
