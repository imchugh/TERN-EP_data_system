"""Local caches of TERN's database facts, refreshed only on request.

Two facts come from TERN's databases rather than from files edited here:

- **site metadata** (location, commissioning, heights, FLUXNET code), from
  the knowledge graph's SPARQL endpoint, cached in
  ``configs/site_metadata.yml``;
- **the instrument vocabulary** (instrument labels, their categories and
  URIs), from TERN's controlled vocabularies, cached in
  ``configs/instrument_vocab.json``.

Everything reads the caches (``facts.sites`` for site metadata,
``facts.instrument_registry`` for instruments). Only a refresh queries the
databases, and a refresh is a deliberate step
(``python -m tools.refresh_facts_cache``), so a database outage never stops
a run. ``configs/facts_cache.yml`` records when each cache was last
refreshed and from where.
"""

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from facts import config_loader, paths
from fluxtools.datetime_utils import get_utc_now, get_UTC_offset
from fluxtools.file_io import write_yml_file

SITE_METADATA = "site_metadata"
INSTRUMENT_VOCAB = "instrument_vocab"

FILES = {
    SITE_METADATA: "site_metadata.yml",
    INSTRUMENT_VOCAB: "instrument_vocab.json",
}
SOURCES = {
    SITE_METADATA: "TERN knowledge graph, SPARQL (knowledge_graph_core)",
    INSTRUMENT_VOCAB: "TERN controlled vocabularies, SPARQL (tern_vocabs_core)",
}
RECORD_FILE = "facts_cache.yml"

# The knowledge graph fields the site metadata cache holds (names from
# facts.site_metadata_repository.FIELDS), in the order the cache writes them.
SITE_METADATA_FIELDS = (
    "id",
    "fluxnet_id",
    "date_commissioned",
    "date_decommissioned",
    "latitude",
    "longitude",
    "elevation",
    "time_step",
    "freq_hz",
    "canopy_height",
    "soil",
    "tower_height",
    "vegetation",
    "soil_bulk_density",
    "soil_organic_matter",
    "sonic_irga_horizontal_separation",
    "sonic_irga_separation_azimuth",
    "sonic_irga_vertical_separation",
)

# Site metadata fields that hold numbers. The endpoint returns them as text,
# heights with float32 noise ("13.69999980926514"); the cache keeps them as
# quoted decimal text ("13.7", "606.0"), as it always has.
NUMERIC_FIELDS = (
    "latitude",
    "longitude",
    "elevation",
    "time_step",
    "freq_hz",
    "canopy_height",
    "tower_height",
    "soil_bulk_density",
    "soil_organic_matter",
    "sonic_irga_horizontal_separation",
    "sonic_irga_separation_azimuth",
    "sonic_irga_vertical_separation",
)


class CacheMissingError(FileNotFoundError):
    """Raised when a database cache hasn't been written yet."""


def cache_path(name: str, config_dir: Path = paths.CONFIG_PATH) -> Path:
    """Return the file a database cache lives in."""
    return Path(config_dir) / FILES[name]


# Reading


def load_refresh_record(config_dir: Path = paths.CONFIG_PATH) -> dict[str, dict]:
    """Return ``{cache: {file, source, refreshed_at}}``; {} if never refreshed."""
    path = Path(config_dir) / RECORD_FILE
    if not path.exists():
        return {}
    return config_loader.load_config_file(path) or {}


def load_instrument_vocab(config_dir: Path = paths.CONFIG_PATH) -> list[dict]:
    """Return the cached instrument vocabulary, one dict per concept.

    Each concept: ``uri``, ``label``, ``broader`` (URIs of its direct
    parents), ``broader_label`` (their labels, same order) and ``top`` (a
    top concept of the scheme).

    Raises:
        CacheMissingError: the cache hasn't been written; refresh it.
    """
    path = cache_path(INSTRUMENT_VOCAB, config_dir)
    if not path.exists():
        raise CacheMissingError(
            f"No instrument vocabulary cache at {path}; "
            "run python -m tools.refresh_facts_cache --write"
        )
    return json.loads(path.read_text(encoding="utf-8"))


# Shaping what the databases return


def _number(text: Any) -> Any:
    """Return a numeric field as the cache writes it: decimal text, noise removed."""
    try:
        value = float(text)
    except (TypeError, ValueError):
        return text
    significant = repr(abs(value)).replace(".", "").lstrip("0")
    if len(significant) >= 15:  # float32 noise from the endpoint
        value = float(f"{value:.7g}")
    return repr(value)


def shape_site_metadata(fields: dict[str, dict]) -> dict[str, dict]:
    """Normalise the endpoint's site records into the cache's form."""
    return {
        site: {
            key: _number(value) if key in NUMERIC_FIELDS else value
            for key, value in record.items()
        }
        for site, record in sorted(fields.items())
    }


def shape_instrument_vocab(bindings: list[dict]) -> list[dict]:
    """Reduce the vocabulary query's rows to one record per concept.

    The query walks ``skos:broader+``, so it returns one row per (concept,
    ancestor). Only the rows for direct parents (``broader_chain ==
    broader``) are kept, which is all ``instrument_registry`` uses. Concepts
    keep the order the query first returned them in: two labels can carry
    more than one URI, and that order decides which URI a label resolves to,
    as it did when the registry read the query directly.
    """
    concepts: dict[str, dict] = {}
    for row in bindings:
        concept = concepts.setdefault(
            row["uri"],
            {
                "uri": row["uri"],
                "label": row.get("label"),
                "broader": [],
                "broader_label": [],
                "top": row.get("is_top_concept") == "true",
            },
        )
        parent = row.get("broader")
        if parent and row.get("broader_chain") == parent:
            if parent not in concept["broader"]:
                concept["broader"].append(parent)
                concept["broader_label"].append(row.get("broader_chain_label"))
    return list(concepts.values())


# Comparing a refresh with the cache


@dataclass
class CacheDiff:
    """What a refresh would change in one cache."""

    name: str
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    changed: dict[str, dict[str, tuple[Any, Any]]] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        """True if the refresh would change nothing."""
        return not (self.added or self.removed or self.changed)

    def lines(self, limit: int = 20) -> list[str]:
        """Render the differences for people to read, ``limit`` keys per kind."""
        if self.empty:
            return [f"{self.name}: no changes"]
        out = [
            f"{self.name}: {len(self.added)} added, {len(self.removed)} removed, "
            f"{len(self.changed)} changed"
        ]
        for sign, keys in (("+", self.added), ("-", self.removed)):
            out += [f"  {sign} {key}" for key in keys[:limit]]
            if len(keys) > limit:
                out.append(f"  {sign} ... and {len(keys) - limit} more")
        for key, fields in list(self.changed.items())[:limit]:
            out.append(f"  ~ {key}")
            out += [
                f"      {f}: {old!r} -> {new!r}" for f, (old, new) in fields.items()
            ]
        if len(self.changed) > limit:
            out.append(f"  ~ ... and {len(self.changed) - limit} more")
        return out


def diff_records(name: str, old: dict[str, dict], new: dict[str, dict]) -> CacheDiff:
    """Compare two ``{key: record}`` maps field by field."""
    diff = CacheDiff(name, sorted(set(new) - set(old)), sorted(set(old) - set(new)))
    for key in sorted(set(old) & set(new)):
        fields = {
            f: (old[key].get(f), new[key].get(f))
            for f in list(old[key]) + [f for f in new[key] if f not in old[key]]
            if old[key].get(f) != new[key].get(f)
        }
        if fields:
            diff.changed[key] = fields
    return diff


# Writing


def _write_atomic(path: Path, text: str) -> None:
    """Replace path with text in one step, keeping its mode (new files: 664)."""
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o664
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_site_metadata(records: dict[str, dict], config_dir: Path) -> None:
    """Write the site metadata cache."""
    path = cache_path(SITE_METADATA, config_dir)
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / path.name
        write_yml_file(file_path=staged, data=records)
        _write_atomic(path, staged.read_text(encoding="utf-8"))


def write_instrument_vocab(concepts: list[dict], config_dir: Path) -> None:
    """Write the vocabulary cache: a JSON list, one concept per line."""
    rows = ",\n".join(json.dumps(c, ensure_ascii=False) for c in concepts)
    _write_atomic(cache_path(INSTRUMENT_VOCAB, config_dir), f"[\n{rows}\n]\n")


def record_refresh(names: list[str], config_dir: Path) -> None:
    """Stamp the given caches as refreshed now in ``facts_cache.yml``."""
    record = load_refresh_record(config_dir)
    now = get_utc_now(as_iso=True)
    for name in names:
        record[name] = {
            "file": FILES[name],
            "source": SOURCES[name],
            "refreshed_at": now,
        }
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp) / RECORD_FILE
        write_yml_file(file_path=staged, data=dict(sorted(record.items())))
        header = "# Written by python -m tools.refresh_facts_cache. Do not edit.\n"
        _write_atomic(
            Path(config_dir) / RECORD_FILE, header + staged.read_text(encoding="utf-8")
        )


# Refreshing (the only code here that queries the databases)


def fetch_site_metadata() -> dict[str, dict]:
    """Query the knowledge graph for the current sites, shaped for the cache.

    Fetches ``SITE_METADATA_FIELDS`` for towers with a FLUXNET ID, then adds
    the graph label (``dsa_label``), the site name and the time zone and UTC
    offset derived from the location.
    """
    from facts.site_metadata_repository import get_fields

    fetched = get_fields([*SITE_METADATA_FIELDS, "label"], required=["fluxnet_id"])
    records = {}
    for site, record in fetched.items():
        record["site_name"] = site
        record["dsa_label"] = record.pop("label")
        record.update(_time_zone(record))
        records[site] = record
    return shape_site_metadata(records)


def _time_zone(record: dict) -> dict:
    """Return the time zone and UTC offset at a record's location (None if unknown)."""
    from fluxcore.infrastructure.datetime_utils import get_timezone

    try:
        time_zone = get_timezone(
            lat=float(record["latitude"]), lon=float(record["longitude"])
        )
    except KeyError:
        return {"time_zone": None, "UTC_offset": None}
    return {"time_zone": time_zone, "UTC_offset": get_UTC_offset(tz_name=time_zone)}


def fetch_instrument_vocab() -> list[dict]:
    """Query the controlled vocabularies, shaped for the cache."""
    from facts.site_metadata_repository import get_instrument_vocab

    return shape_instrument_vocab(get_instrument_vocab())


def _by_uri(concepts: list[dict]) -> dict[str, dict]:
    return {c["uri"]: c for c in concepts}


def refresh(
    names: list[str] = (SITE_METADATA, INSTRUMENT_VOCAB),
    write: bool = False,
    config_dir: Path = paths.CONFIG_PATH,
) -> list[CacheDiff]:
    """Query the databases, compare with the caches and (if write) replace them.

    Every named cache is fetched before any is written, so an outage part way
    through leaves the caches as they were. With ``write=False`` nothing is
    written: the diffs show what a write would change.
    """
    fetched: dict[str, Any] = {}
    diffs = []
    if SITE_METADATA in names:
        fetched[SITE_METADATA] = fetch_site_metadata()
        current = config_loader.load_config_file(cache_path(SITE_METADATA, config_dir))
        diffs.append(diff_records(SITE_METADATA, current, fetched[SITE_METADATA]))
    if INSTRUMENT_VOCAB in names:
        fetched[INSTRUMENT_VOCAB] = fetch_instrument_vocab()
        try:
            current = _by_uri(load_instrument_vocab(config_dir))
        except CacheMissingError:
            current = {}
        diffs.append(
            diff_records(INSTRUMENT_VOCAB, current, _by_uri(fetched[INSTRUMENT_VOCAB]))
        )
    if write:
        if SITE_METADATA in fetched:
            write_site_metadata(fetched[SITE_METADATA], config_dir)
        if INSTRUMENT_VOCAB in fetched:
            write_instrument_vocab(fetched[INSTRUMENT_VOCAB], config_dir)
        record_refresh(list(fetched), config_dir)
    return diffs
