"""Fetch flux station details from TERN's knowledge graph (SPARQL).

The graph keeps a flux tower's details on several nodes, not all on the
tower: the tower itself, its geometry, the eddy-covariance system it hosts,
its deployments and the site hosting it (``NODES``, with a description of
each; ``list_nodes()``). On each node an entry is a plain predicate, an
attribute (``tern:hasAttribute [tern:attribute X; tern:hasSimpleValue v]``)
or an observation (``tern:hasObservation [sosa:observedProperty X;
sosa:hasSimpleResult v]``). ``discover_nodes()`` lists every link into or
out of the towers, so a new kind of node shows up as an uncatalogued link.

``FIELDS`` names the entries this repo knows, with the node each is on.
``list_node_entries(node)`` asks the graph what a node holds (to find new
entries), ``get_node_entries(node)`` returns every entry of a node per site,
and ``get_fields(names)`` returns any catalogued fields, wherever they live.
The graph keeps no units; the catalogue's ``units`` are TERN's conventions.

Only the facts cache refresh (``facts.db_cache``) may use this module.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

from facts import config_loader, credentials
from infrastructure import external_io

RDF_SITE_ALIASES = {
    "Aqueduct Snow Gum": "SnowGum",
    "ArcturusEmerald": "Emerald",
    "Calperum Chowilla": "Calperum",
    "Dargo High Plains": "Dargo",
    "Longreach Mitchell Grass Rangeland": "Longreach",
    "Nimmo High Plains": "Nimmo",
    "Samford Ecological Research Facility": "Samford",
    "Samford Ecological Research Facility 2": "Samford",
    "Silver Plain": "SilverPlains",
    "Tumbarumba 2": "Tumbarumba",
    "Wellington Research Station Flux Tower": "Wellington",
    "Wombat Forest 2": "WombatForest",
}

FLUX_TOWER = (
    "http://linked.data.gov.au/def/tern-cv/f27edca5-cdf1-48e9-9d00-b40c356d5fcd"
)
CV = "http://linked.data.gov.au/def/tern-cv/"
TERN = "https://w3id.org/tern/ontologies/tern/"

PREFIXES = """\
PREFIX tern: <https://w3id.org/tern/ontologies/tern/>
PREFIX sosa: <http://www.w3.org/ns/sosa/>
PREFIX ssn: <http://www.w3.org/ns/ssn/>
PREFIX geosparql: <http://www.opengis.net/ont/geosparql#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
"""


@dataclass(frozen=True)
class GraphNode:
    """A node holding tower details, and the link that reaches it from the tower."""

    description: str
    link: str | None = None  # predicate URI; None for the tower itself
    inbound: bool = False  # True: the node links to the tower (node link tower)

    def reach(self, node: str) -> str:
        """Return the pattern binding ``node`` from ``?tower`` ('' for the tower)."""
        if self.link is None:
            return ""
        if self.inbound:
            return f"{node} <{self.link}> ?tower ."
        return f"?tower <{self.link}> {node} ."


SOSA = "http://www.w3.org/ns/sosa/"

NODES: dict[str, GraphNode] = {
    "tower": GraphNode(
        "The flux tower itself (tern:platformType flux tower): identity, dates, "
        "codes, people, tower and canopy height, soil, climate statistics"
    ),
    "geometry": GraphNode(
        "The tower's point: latitude, longitude, elevation",
        "http://www.opengis.net/ont/geosparql#hasGeometry",
    ),
    "sensor": GraphNode(
        "The eddy-covariance system the tower hosts (URI <tower>/sensor): flux "
        "species and the sonic-IRGA separation (distance, bearing from sonic "
        "to IRGA, vertical offset)",
        f"{SOSA}hosts",
    ),
    "deployment": GraphNode(
        "Deployments on the tower: flux measurement height. Phenocam "
        "deployments are on the tower too",
        "http://www.w3.org/ns/ssn/deployedOnPlatform",
        inbound=True,
    ),
    "site": GraphNode(
        "The site hosting the tower: broader site descriptions (climate "
        "statistics, eLTER classes)",
        f"{SOSA}isHostedBy",
    ),
}

# How an entry of each kind is read from its node: {node}, {key} (the
# entry's URI in <>, or a variable), {value},
# and {tmp} for the intermediate attribute/observation node.
KINDS = {
    # the node's own URI (a triple binds it inside a UNION branch)
    "node": f"{{node}} tern:platformType <{FLUX_TOWER}> . BIND({{node}} AS {{value}})",
    "predicate": "{node} {key} {value} .",
    "attribute": (
        "{node} tern:hasAttribute {tmp} . "
        "{tmp} tern:attribute {key} ; tern:hasSimpleValue {value} ."
    ),
    "observation": (
        "{node} tern:hasObservation {tmp} . "
        "{tmp} sosa:observedProperty {key} ; sosa:hasSimpleResult {value} ."
    ),
}

# Predicates that link a node to others, not entries of their own.
STRUCTURAL = (
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#type",
    f"{TERN}hasAttribute",
    f"{TERN}hasObservation",
    "http://www.w3.org/ns/ssn/hasProperty",
    "http://www.opengis.net/ont/geosparql#hasGeometry",
    "http://www.w3.org/ns/sosa/hosts",
    "http://www.w3.org/ns/sosa/isHostedBy",
)

SEPARATOR = "\x1f"


@dataclass(frozen=True)
class GraphField:
    """Where one entry lives in the graph, and its units if it is a number."""

    node: str
    kind: str
    uri: str = ""
    units: str | None = None

    @property
    def numeric(self) -> bool:
        """True for a field holding a number (one with units)."""
        return self.units is not None


def _pred(node: str, uri: str, units: str | None = None) -> GraphField:
    return GraphField(node, "predicate", uri, units)


def _attr(node: str, uuid: str, units: str | None = None) -> GraphField:
    return GraphField(node, "attribute", f"{CV}{uuid}", units)


def _obs(node: str, uuid: str, units: str | None = None) -> GraphField:
    return GraphField(node, "observation", f"{CV}{uuid}", units)


WGS84 = "http://www.w3.org/2003/01/geo/wgs84_pos#"

FIELDS: dict[str, GraphField] = {
    # tower: identity and dates
    "id": GraphField("tower", "node"),
    "label": _pred("tower", "http://www.w3.org/2000/01/rdf-schema#label"),
    "fluxnet_id": _pred("tower", f"{TERN}fluxnetID"),
    "ozflux_id": _pred("tower", f"{TERN}ozfluxID"),
    "date_commissioned": _pred("tower", f"{TERN}dateCommissioned"),
    "date_decommissioned": _pred("tower", f"{TERN}dateDecommissioned"),
    "description": _pred("tower", "http://purl.org/dc/terms/description"),
    "purpose": _pred("tower", f"{TERN}purpose"),
    "igbp_code": _pred("tower", f"{TERN}igbpCode"),
    "climate_code": _pred("tower", f"{TERN}climateCode"),
    "owner": _pred("tower", f"{TERN}owner"),
    # tower: people and organisations (values are resource URIs)
    "principal_investigator": _pred("tower", f"{TERN}principalInvestigator"),
    "technician": _pred("tower", f"{TERN}technician"),
    "collaborator": _pred("tower", f"{TERN}collaborator"),
    "funder": _pred("tower", f"{TERN}funder"),
    "data_manager": _pred("tower", f"{TERN}dataManager"),
    "project_manager": _pred("tower", f"{TERN}projectManager"),
    "managed_by": _pred("tower", f"{TERN}isManagedBy"),
    "contact_point": _pred("tower", "http://www.w3.org/ns/dcat#contactPoint"),
    # geometry
    "latitude": _pred("geometry", f"{WGS84}lat", "degrees_north"),
    "longitude": _pred("geometry", f"{WGS84}long", "degrees_east"),
    "elevation": _pred(
        "geometry", "https://w3id.org/tern/ontologies/loc/elevation", "m"
    ),
    # tower: attributes
    "time_step": _attr("tower", "ca60779d-4c00-470c-a6b6-70385753dff1", "minutes"),
    "freq_hz": _attr("tower", "ce39d9fd-ef90-4540-881d-5b9e779d9842", "Hz"),
    "tower_height": _attr("tower", "d54e6e12-b9a6-42ac-ad2f-c56fb0d3e5d6", "m"),
    "tower_type": _attr("tower", "cf38bad4-d095-44a0-ad6b-4eb460c3f1f7"),
    "terrain_type": _attr("tower", "3138d6c8-e0a8-4f1d-a0d8-18e43f8e1caf"),
    "power_supply_type": _attr("tower", "a953582c-d917-4f43-9744-3f8f5afaacd6"),
    "land_ownership_type": _attr("tower", "bb4709c8-d390-4823-8d23-39a05982c1c3"),
    "geodetic_datum": _attr("tower", "639a419a-3918-43b6-a7af-26799c19a9bd"),
    "data_years": _attr("tower", "184597f2-c0d4-415b-a46e-8042c0a496d9"),
    "site_history": _attr("tower", "37012c72-03e1-4e3f-af80-9594aade1f3d"),
    # tower: observations
    "canopy_height": _obs(
        "tower", "c1920aed1295ee17a2aa05a9616e9b11d35e05b56f72ccc9a3748eb31c913551", "m"
    ),
    "vegetation": _obs("tower", "1338fc29-53ef-4b27-8903-b824e973807a"),
    "soil": _obs("tower", "ed2ebb7c-561a-4892-9662-3b3aaa9ec768"),
    "soil_bulk_density": _obs(
        "tower",
        "6bfe76a010ac8d68b6c7bfe80ca02d58ad3ac2c5b15d32a077cda796316267c5",
        "kg/m3",
    ),
    "soil_organic_matter": _obs(
        "tower",
        "0935ec749194261fe2bc437610cfffab975010ec9d892b6de49dfe567cdbeed8",
        "percent",
    ),
    "mean_annual_temperature": _obs(
        "tower", "eaa90e7f-7e44-47b1-af26-e5606b9e3cea", "degC"
    ),
    "mean_annual_precipitation": _obs(
        "tower", "cb2a4d5a-090c-431a-88fe-72afe197c35d", "mm"
    ),
    # sensor (the hosted eddy-covariance system). The sonic-IRGA separation is
    # recorded as it is measured on the tower: horizontal distance, the bearing
    # FROM the sonic TO the IRGA (degrees clockwise from true north) and the
    # vertical offset (sign convention unconfirmed). fluxcore takes northward,
    # eastward and vertical offsets instead; the TERN adapter converts. Zero
    # separation is right only for an integrated head (IRGASON).
    "flux_species": _attr("sensor", "68d2a8ca-6159-43f1-859a-b623176d7954"),
    "sonic_irga_horizontal_separation": _attr(
        "sensor", "616e402d-fbc8-4c4e-8576-a6736e0829ea", "m"
    ),
    "sonic_irga_separation_azimuth": _attr(
        "sensor", "26590bd7-be87-4995-adc0-15e53c0e8107", "degrees"
    ),
    "sonic_irga_vertical_separation": _attr(
        "sensor", "3e8cac39-287b-40c8-9e75-59d5facabd04", "m"
    ),
    # deployment
    "flux_measurement_height": _attr(
        "deployment", "7677be6c-92dd-41f8-9e96-64704e17540f", "m"
    ),
}


class UnknownFieldError(KeyError):
    """Raised when a requested field isn't in FIELDS."""


# QUERY LOAD / EXECUTION UTILITIES


@cache
def load_sparql_configs() -> dict:
    """Load the SPARQL endpoints and named queries from YAML (once)."""
    return config_loader.load_config_file_from_name("sparql_query_configs")


def available_sparql_queries() -> list[str]:
    """Return a list of available SPARQL query keywords."""
    return list(load_sparql_configs()["queries"].keys())


def get_sparql_query(query_key: str) -> str:
    """Return the query string for a given keyword."""
    queries = load_sparql_configs()["queries"]

    try:
        return queries[query_key]
    except KeyError:
        raise ValueError(
            f"Query '{query_key}' not found. Available queries: {list(queries)}"
        ) from None


def run_sparql(query: str, end_point: str = "knowledge_graph_core") -> list[dict]:
    """Execute a SPARQL query against the given endpoint.

    Args:
        query: the query text.
        end_point: SPARQL endpoint key in the sparql_endpoints config section.

    Returns:
        The result rows, each a dict of variable name to value (unbound
        variables left out).
    """
    configs = load_sparql_configs()
    endpoint_cfg = configs["sparql_endpoints"][end_point]

    auth = (
        credentials.get_login("SITE_DETAILS") if endpoint_cfg["requires_auth"] else None
    )

    rslt = external_io.post(
        url=endpoint_cfg["url"],
        data=query,
        headers=configs["query_headers"],
        auth=auth,
    ).json()

    return parse_sparql_bindings(rslt.get("results", {}).get("bindings", []))


def run_query(query_key: str, end_point: str = "knowledge_graph_core") -> list[dict]:
    """Execute a named query from the YAML config (see available_sparql_queries)."""
    return run_sparql(get_sparql_query(query_key), end_point)


def parse_sparql_bindings(bindings: list[dict]) -> list[dict]:
    """Convert SPARQL JSON bindings into a list of simple dictionaries."""
    return [{key: val["value"] for key, val in row.items()} for row in bindings]


# FIELD CATALOGUE


def fields_on(node: str) -> list[str]:
    """Return the catalogued field names stored on a node."""
    _check_node(node)
    return [name for name, spec in FIELDS.items() if spec.node == node]


def list_nodes() -> list[dict]:
    """Return the nodes tower details live on, with how each is reached.

    One dict per node: ``node``, ``description``, ``link`` (the predicate
    from the tower, None for the tower), ``inbound`` (the node links to the
    tower rather than the tower to it) and ``fields`` (its catalogued fields).
    """
    return [
        {
            "node": name,
            "description": spec.description,
            "link": spec.link,
            "inbound": spec.inbound,
            "fields": fields_on(name),
        }
        for name, spec in NODES.items()
    ]


def field_spec(name: str) -> GraphField:
    """Return where a field lives.

    Raises:
        UnknownFieldError: the field isn't catalogued.
    """
    try:
        return FIELDS[name]
    except KeyError:
        raise UnknownFieldError(
            f"Unknown field {name!r}. Known fields: {sorted(FIELDS)}"
        ) from None


def _check_node(node: str) -> None:
    if node not in NODES:
        raise ValueError(f"Unknown node {node!r}. Nodes: {list(NODES)}")


# QUERY CONSTRUCTION


def _towers_clause(current_only: bool) -> str:
    clause = f"?tower tern:platformType <{FLUX_TOWER}> ."
    if current_only:
        clause += (
            " FILTER NOT EXISTS { ?tower tern:dateDecommissioned ?decommissioned }"
        )
    return clause


def _field_read(name: str, value: str, suffix: str) -> str:
    """Return the pattern binding ``value`` to a field's value(s)."""
    spec = field_spec(name)
    node = "?tower" if spec.node == "tower" else f"?node{suffix}"
    reach = NODES[spec.node].reach(node)
    read = KINDS[spec.kind].format(
        node=node, key=f"<{spec.uri}>", value=value, tmp=f"?tmp{suffix}"
    )
    return f"{reach} {read}".strip()


def build_fields_query(
    names: Iterable[str], required: Iterable[str] = (), current_only: bool = True
) -> str:
    """Return the query for the given fields: one row per (tower, field).

    Each field is one branch of a UNION, so fields with several values
    (collaborators, deployments) don't multiply each other's rows.
    """
    names = list(dict.fromkeys(["label", *names]))
    branches = "\n  UNION ".join(
        f'{{ {_field_read(n, "?value", str(i))} BIND("{n}" AS ?field) }}'
        for i, n in enumerate(names)
    )
    requires = "\n  ".join(
        _field_read(n, f"?required{i}", f"r{i}") for i, n in enumerate(required)
    )
    return (
        f"{PREFIXES}\n"
        "SELECT ?tower ?field ?value WHERE {\n"
        f"  {_towers_clause(current_only)}\n"
        f"  {requires}\n"
        f"  {branches}\n"
        "}"
    )


def build_node_query(node: str, current_only: bool = True) -> str:
    """Return the query for every entry on a node: one row per value.

    Rows carry ``kind`` (predicate, attribute or observation), ``key`` (the
    predicate, attribute or observed property URI) and ``value``.
    """
    _check_node(node)
    reach = NODES[node].reach("?node")
    node_var = "?node" if node != "tower" else "?tower"
    structural = ", ".join(f"<{p}>" for p in STRUCTURAL)
    entry = {"node": node_var, "key": "?key", "value": "?value", "tmp": "?tmp"}
    branches = [
        f"{{ {node_var} ?key ?value . FILTER(?key NOT IN ({structural})) "
        'BIND("predicate" AS ?kind) }'
    ] + [
        f'{{ {KINDS[kind].format(**entry)} BIND("{kind}" AS ?kind) }}'
        for kind in ("attribute", "observation")
    ]
    return (
        f"{PREFIXES}\n"
        "SELECT DISTINCT ?tower ?kind ?key ?value WHERE {\n"
        f"  {_towers_clause(current_only)}\n"
        f"  {reach}\n"
        f"  {' UNION '.join(branches)}\n"
        "}"
    )


# RESULT SHAPING


def _collect(values: list[str]) -> str | list[str]:
    """One value as itself; several as a list, in the order returned."""
    unique = list(dict.fromkeys(values))
    return unique[0] if len(unique) == 1 else unique


def _site_name(label: str | list[str], format_site_names: bool) -> str:
    label = label if isinstance(label, str) else label[0]
    return convert_site_label(label) if format_site_names else label


def _pivot(rows: list[dict]) -> dict[str, dict[str, list[str]]]:
    """Return ``{tower: {field: [values]}}`` from (tower, field, value) rows."""
    towers: dict[str, dict[str, list[str]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        towers[row["tower"]][row["field"]].append(row["value"])
    return towers


def _key_by_site(
    towers: dict[str, dict], format_site_names: bool, sites: Iterable[str] | None
) -> dict[str, dict]:
    keyed: dict[str, dict] = {}
    for tower, record in towers.items():
        site = _site_name(record.pop("_label"), format_site_names)
        if site in keyed:
            raise ValueError(f"Two towers map to site {site!r} (one is {tower})")
        keyed[site] = record
    if sites is not None:
        wanted = set(sites)
        keyed = {site: rec for site, rec in keyed.items() if site in wanted}
    return {site: keyed[site] for site in sorted(keyed)}


# DOMAIN QUERIES


def get_fields(
    names: str | Iterable[str],
    sites: Iterable[str] | None = None,
    required: Iterable[str] = (),
    current_only: bool = True,
    format_site_names: bool = True,
) -> dict[str, dict]:
    """Return the named fields for each flux tower, from whichever node holds them.

    Args:
        names: one field name or several (see FIELDS / fields_on).
        sites: return only these sites (default: all).
        required: fields a tower must have to be returned (e.g. fluxnet_id).
        current_only: skip decommissioned towers.
        format_site_names: key by EP site name (``convert_site_label``)
            rather than the graph's label.

    Returns:
        ``{site: {field: value}}``, sites sorted, fields in the order asked
        for. A field with no value is left out; one with several values
        (e.g. two deployments) is a list. Values are text, as the graph
        returns them.

    Raises:
        UnknownFieldError: a name isn't catalogued.
    """
    names = [names] if isinstance(names, str) else list(names)
    for name in [*names, *required]:
        field_spec(name)
    rows = run_sparql(build_fields_query(names, required, current_only))
    towers = {}
    for tower, values in _pivot(rows).items():
        record = {n: _collect(values[n]) for n in names if values.get(n)}
        record["_label"] = _collect(values["label"])
        towers[tower] = record
    return _key_by_site(towers, format_site_names, sites)


def get_node_entries(
    node: str,
    sites: Iterable[str] | None = None,
    current_only: bool = True,
    format_site_names: bool = True,
) -> dict[str, dict]:
    """Return every entry on a node, for each flux tower.

    Entries are named by their FIELDS name where catalogued, else by their
    vocabulary label (``tern_vocabs_core``), else by the URI.

    Returns:
        ``{site: {entry: value}}``, values as in ``get_fields``.
    """
    rows = run_sparql(build_node_query(node, current_only))
    names = _entry_names(node, rows)
    labels = {
        r["tower"]: r["value"]
        for r in run_sparql(build_fields_query([], current_only=current_only))
    }
    named = [
        {
            "tower": r["tower"],
            "field": names[(r["kind"], r["key"])],
            "value": r["value"],
        }
        for r in rows
    ]
    towers = {
        tower: {f: _collect(v) for f, v in sorted(values.items())}
        | {"_label": labels.get(tower, tower)}
        for tower, values in _pivot(named).items()
    }
    return _key_by_site(towers, format_site_names, sites)


def get_site(
    site: str, all_entries: bool = False, current_only: bool = True
) -> dict[str, dict]:
    """Return everything the graph holds for one site (EP site name).

    Args:
        site: the EP site name (e.g. ``Calperum``).
        all_entries: False returns every catalogued field (``get_fields``
            over all of FIELDS) as ``{field: value}``. True returns every
            entry on every node, uncatalogued ones too (``get_node_entries``),
            as ``{node: {entry: value}}``: grouped by node, because an
            uncatalogued entry's name can repeat across nodes.
        current_only: False to find a decommissioned site.

    Raises:
        KeyError: the graph has no such site (or it is decommissioned and
            ``current_only`` is True).
    """
    if all_entries:
        result = {
            node: get_node_entries(node, sites=[site], current_only=current_only)
            for node in NODES
        }
        if not any(site in entries for entries in result.values()):
            raise KeyError(_no_site_message(site, current_only))
        return {node: entries.get(site, {}) for node, entries in result.items()}
    fields = get_fields(list(FIELDS), sites=[site], current_only=current_only)
    if site not in fields:
        raise KeyError(_no_site_message(site, current_only))
    return fields[site]


def _no_site_message(site: str, current_only: bool) -> str:
    hint = " (decommissioned? pass current_only=False)" if current_only else ""
    return f"No flux tower for site {site!r} in the graph{hint}"


def build_links_query(current_only: bool = False) -> str:
    """Return the query for every link out of and into the flux towers."""
    return (
        f"{PREFIXES}\n"
        "SELECT ?direction ?link (COUNT(DISTINCT ?tower) AS ?n_towers) "
        "(SAMPLE(?other) AS ?example) (SAMPLE(?type) AS ?target_type) WHERE {\n"
        f"  {_towers_clause(current_only)}\n"
        '  { ?tower ?link ?other . FILTER(isIRI(?other)) BIND("out" AS ?direction) }\n'
        '  UNION { ?other ?link ?tower . BIND("in" AS ?direction) }\n'
        "  OPTIONAL { ?other a ?type }\n"
        "} GROUP BY ?direction ?link"
    )


def discover_nodes(current_only: bool = False) -> list[dict]:
    """Return every link into or out of the flux towers, and what each is.

    For finding kinds of node not yet in NODES. One dict per link:
    ``direction`` (out: tower link node; in: node link tower), ``link``,
    ``n_towers``, an ``example`` node, its ``target_type`` (one of its
    rdf:types) and ``catalogued``: ``node:<name>`` for a NODES link,
    ``field:<name>`` for a catalogued field whose value is a URI (a person,
    an organisation), ``entries`` for the attribute/observation plumbing,
    ``type`` for the tower's own classes, or None: a link nothing here
    reads yet.
    """
    links = {
        (("in" if spec.inbound else "out"), spec.link): f"node:{name}"
        for name, spec in NODES.items()
        if spec.link
    }
    links |= {
        ("out", spec.uri): f"field:{name}"
        for name, spec in FIELDS.items()
        if spec.node == "tower" and spec.kind == "predicate"
    }
    links |= {
        ("out", f"{TERN}hasAttribute"): "entries",
        ("out", f"{TERN}hasObservation"): "entries",
        ("out", "http://www.w3.org/ns/ssn/hasProperty"): "entries",
        ("in", f"{TERN}isAttributeOf"): "entries",
        ("out", "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"): "type",
        ("out", f"{TERN}platformType"): "type",
    }
    rows = run_sparql(build_links_query(current_only))
    out = [
        {
            "direction": row["direction"],
            "link": row["link"],
            "n_towers": int(row["n_towers"]),
            "example": row.get("example"),
            "target_type": row.get("target_type"),
            "catalogued": links.get((row["direction"], row["link"])),
        }
        for row in rows
    ]
    return sorted(out, key=lambda r: (r["catalogued"] is not None, -r["n_towers"]))


def list_node_entries(node: str, current_only: bool = False) -> list[dict]:
    """Return what the graph holds on a node, over all flux towers.

    For finding entries not yet in FIELDS. One dict per entry: ``field``
    (its FIELDS name, or None if uncatalogued), ``label`` (vocabulary
    label), ``kind``, ``uri``, ``n_towers`` and an ``example`` value.
    """
    rows = run_sparql(build_node_query(node, current_only))
    labels = vocab_labels({r["key"] for r in rows if r["kind"] != "predicate"})
    catalogued = {
        (spec.kind, spec.uri): name
        for name, spec in FIELDS.items()
        if spec.node == node
    }
    entries: dict[tuple, dict] = {}
    for row in rows:
        key = (row["kind"], row["key"])
        entry = entries.setdefault(
            key,
            {
                "field": catalogued.get(key),
                "label": labels.get(row["key"], _local_name(row["key"])),
                "kind": row["kind"],
                "uri": row["key"],
                "towers": set(),
                "example": row["value"],
            },
        )
        entry["towers"].add(row["tower"])
    out = []
    for entry in entries.values():
        entry["n_towers"] = len(entry.pop("towers"))
        out.append(entry)
    return sorted(out, key=lambda e: (e["field"] is None, e["kind"], e["label"]))


def _entry_names(node: str, rows: list[dict]) -> dict[tuple, str]:
    """Name each (kind, key) of a node's rows: FIELDS name, label or URI."""
    catalogued = {
        (spec.kind, spec.uri): name
        for name, spec in FIELDS.items()
        if spec.node == node
    }
    keys = {(r["kind"], r["key"]) for r in rows}
    labels = vocab_labels(
        {k for kind, k in keys if kind != "predicate" and (kind, k) not in catalogued}
    )
    return {
        (kind, key): catalogued.get((kind, key)) or labels.get(key) or _local_name(key)
        for kind, key in keys
    }


def vocab_labels(uris: Iterable[str]) -> dict[str, str]:
    """Return ``{uri: prefLabel}`` from TERN's vocabularies (unlabelled left out)."""
    uris = sorted(set(uris))
    if not uris:
        return {}
    values = " ".join(f"<{u}>" for u in uris)
    rows = run_sparql(
        f"{PREFIXES}\nSELECT ?uri (SAMPLE(?label) AS ?l) WHERE {{ "
        f"VALUES ?uri {{ {values} }} ?uri skos:prefLabel ?label }} GROUP BY ?uri",
        end_point="tern_vocabs_core",
    )
    return {row["uri"]: row["l"] for row in rows if "l" in row}


def get_instrument_vocab() -> list[dict]:
    """Return the rows of the TERN instrument controlled vocabulary query."""
    return run_query(
        query_key="get_instrument_vocabulary", end_point="tern_vocabs_core"
    )


# UTILITY FUNCTIONS


def _local_name(uri: str) -> str:
    return uri.rstrip("/").rsplit("#", 1)[-1].rsplit("/", 1)[-1]


def convert_site_label(label: str) -> str:
    """Drop ' Flux Station' and convert name alias.

    Args:
        label: original site label.

    Returns:
        converted site label.
    """
    label_clean = label.replace(" Flux Station", "")
    return RDF_SITE_ALIASES.get(label_clean, label_clean).replace(" ", "")
