"""Which sites exist, and their metadata: the one read path for both.

Two site populations:

- **pipeline sites**, the sites with an L1 site config. They are what
  processing runs over, and what the status reports cover today.
- **metadata sites**, every site in the site metadata cache
  (``configs/site_metadata.yml``, refreshed by hand from TERN's SPARQL
  endpoint; ``facts.db_cache``). The refresh keeps current sites only.

``services.metadata.site_registry.SiteRegistry`` is orchestration's
processing view over the pipeline sites (runtime configs and contexts). It
reads its site list and metadata from here. Anything that needs only names,
locations or time settings reads them here instead.
"""

import threading
from pathlib import Path

from fluxcore import DEFAULT_FILE_FORMAT, FileFormat, LoggerType, SiteMetadata

from facts import config_loader, paths
from facts.site_aliases import SITE_ALIASES


class UnknownSiteError(KeyError):
    """Raised when a site has no entry in the site metadata cache."""


SITE_CONFIG_DIR: Path = paths.get_local_stream_path(
    resource="configs", stream="site_config_files"
)

# Earlier-generation config snapshots, for one-off rebuilds of L1 output.
# Not part of the pipeline population.
LEGACY_SITE_CONFIG_DIR: Path = paths.get_local_stream_path(
    resource="configs", stream="site_config_files_legacy"
)

_metadata_cache: dict[str, SiteMetadata] | None = None
_metadata_lock = threading.Lock()


def pipeline_sites() -> list[str]:
    """Return the names of the sites with an L1 site config, sorted."""
    return sorted(path.stem for path in SITE_CONFIG_DIR.glob("*.yml"))


def is_pipeline_site(site: str) -> bool:
    """Return True if the site has an L1 site config."""
    return (SITE_CONFIG_DIR / f"{site}.yml").exists()


def metadata_key(site: str) -> str:
    """Return the key the site metadata cache files a site under."""
    return SITE_ALIASES.get(site, site)


def load_site_metadata_cache() -> dict[str, SiteMetadata]:
    """Read every site in the site metadata cache, keyed as the cache keys them.

    Reads the file on every call. ``all_site_metadata`` and ``site_metadata``
    keep one copy for the life of the process.
    """
    loaded = config_loader.load_config_file_from_name("site_metadata")
    return {key: SiteMetadata(data=value) for key, value in loaded.items()}


def all_site_metadata() -> dict[str, SiteMetadata]:
    """Return the site metadata cache, read once per process (thread-safe)."""
    global _metadata_cache
    with _metadata_lock:
        if _metadata_cache is None:
            _metadata_cache = load_site_metadata_cache()
    return _metadata_cache


def site_metadata(site: str) -> SiteMetadata:
    """Return one site's metadata, by its site-config name.

    Raises:
        UnknownSiteError: the site isn't in the site metadata cache.
    """
    metadata = all_site_metadata().get(metadata_key(site))
    if metadata is None:
        raise UnknownSiteError(f"No metadata found for site {site}!")
    return metadata


def site_config(site: str) -> dict:
    """Return a pipeline site's L1 site config as written (no validation).

    For reading a few facts from it. Building a runtime config from it (with
    instrument validation) is orchestration's job (``SiteRegistry``).
    """
    return config_loader.load_config_file(SITE_CONFIG_DIR / f"{site}.yml")


def flux_file(site: str) -> tuple[Path, FileFormat]:
    """Return the path of a site's master flux file and the format it's read as.

    The flux file is the L1 config's ``flux_file``; it lives in the site's
    ``flux_slow`` raw-data folder.
    """
    config = site_config(site)
    name = config["flux_file"]
    file_format = DEFAULT_FILE_FORMAT[LoggerType(config["file_formats"][name])]
    folder = paths.get_local_stream_path(
        resource="raw_data", stream="flux_slow", site=site
    )
    return folder / f"{name}.{file_format.extension}", file_format
