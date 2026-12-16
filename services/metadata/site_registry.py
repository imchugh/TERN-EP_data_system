#!/usr/bin/env python3
"""Orchestration's processing view of the pipeline sites.

A site is part of the pipeline if and only if it has an L1 site config.
The site list and site metadata come from ``facts.sites``, the one read path
for site facts; this registry adds what processing needs on top of them:
runtime configs (including legacy snapshots) and ``SiteContext`` objects.
Code outside orchestration that needs only site names or metadata reads
``facts.sites`` instead (tests/test_subsystem_boundaries.py).
"""

import threading
from collections.abc import Callable
from pathlib import Path

from fluxcore import SiteContext, SiteMetadata, SiteRuntimeConfig

from facts import sites
from facts.site_aliases import SITE_ALIASES  # noqa: F401 (re-exported)
from facts.sites import (  # noqa: F401 (re-exported)
    LEGACY_SITE_CONFIG_DIR,
    SITE_CONFIG_DIR,
)
from services.metadata import site_facts
from services.metadata.runtime_config_loader import load_runtime_config


class InvalidSiteError(KeyError):
    """Raised when a site is not configured in the pipeline."""


class SiteRegistry:
    """Authoritative registry of configured/processable pipeline sites.

    A site exists in the pipeline if and only if a site-level runtime
    configuration YML file exists in SITE_CONFIG_DIR.

    Metadata is loaded lazily on first access and cached for the lifetime
    of the registry instance. Safe to share across threads: the first load
    is serialised, so concurrent callers never race to load it.
    """

    def __init__(
        self,
        metadata_loader: Callable[[], dict[str, SiteMetadata]] = None,
    ):
        """Create a registry instance with an empty metadata/runtime-config cache.

        Args:
            metadata_loader: callable returning site-name-keyed SiteMetadata.
                Defaults to `yml_loader`, the local cache (``facts.db_cache``).
        """
        self._metadata_loader = (
            metadata_loader if metadata_loader is not None else yml_loader
        )
        self._metadata_cache: dict[str, SiteMetadata] | None = None
        self._metadata_lock = threading.Lock()
        self._runtime_config_cache: dict[tuple[str, bool], SiteRuntimeConfig] = {}

    def names(self) -> list[str]:
        """Return all configured pipeline site names."""
        return sites.pipeline_sites()

    def exists(self, site: str) -> bool:
        """Return True if site is configured in the pipeline."""
        return sites.is_pipeline_site(site)

    def require(self, site: str) -> None:
        """Raise InvalidSiteError if site is not in the pipeline."""
        if not self.exists(site):
            raise InvalidSiteError(f"Site is not configured in the pipeline: {site}")

    def get_config_path(self, site: str, legacy: bool = False) -> Path:
        """Return the runtime config path for a pipeline site.

        Args:
            site: registered site name.
            legacy: if True, return the path to the site's legacy config
                snapshot (site_configs/legacy) instead of its operational
                config. Raises InvalidSiteError if no legacy config exists
                for the site.
        """
        self.require(site)
        if not legacy:
            return SITE_CONFIG_DIR / f"{site}.yml"

        legacy_path = LEGACY_SITE_CONFIG_DIR / f"{site}.yml"
        if not legacy_path.exists():
            raise InvalidSiteError(f"No legacy config found for site: {site}")
        return legacy_path

    def get_all_metadata(self) -> dict[str, SiteMetadata]:
        """Return metadata for all pipeline sites.

        Results are loaded once from the metadata loader and cached for
        the lifetime of this registry instance.
        """
        with self._metadata_lock:
            if self._metadata_cache is None:
                all_tern = self._metadata_loader()
                self._metadata_cache = {
                    site: all_tern[sites.metadata_key(site)]
                    for site in self.names()
                    if sites.metadata_key(site) in all_tern
                }

        return self._metadata_cache

    def get_metadata(self, site: str) -> SiteMetadata:
        """Load metadata for a single pipeline site."""
        self.require(site)
        metadata = self.get_all_metadata().get(site)
        if metadata is None:
            raise InvalidSiteError(f"No metadata found for site {site}!")
        return metadata

    def get_runtime_config(self, site: str, legacy: bool = False) -> SiteRuntimeConfig:
        """Load runtime configuration for a pipeline site.

        Args:
            site: registered site name.
            legacy: if True, load the site's legacy config snapshot
                (site_configs/legacy) instead of its operational config.
                Use for one-off rebuilds of L1 output under an earlier
                generation of instruments/variables/files.

        The operational config carries the site's current sonic-to-IRGA
        separation from the site metadata (``site_facts``); a legacy snapshot
        doesn't, since the database knows only the current installation.

        Results are cached by (site, legacy) for the lifetime of this
        registry instance — subsequent calls return the same object without
        re-parsing the config file.
        """
        cache_key = (site, legacy)
        if cache_key not in self._runtime_config_cache:
            config_path = self.get_config_path(site=site, legacy=legacy)
            self._runtime_config_cache[cache_key] = load_runtime_config(
                config_path, irga_separation=self._irga_separation(site, legacy)
            )
        return self._runtime_config_cache[cache_key]

    def _irga_separation(self, site: str, legacy: bool):
        if legacy:
            return None
        metadata = self.get_all_metadata().get(site)
        return None if metadata is None else site_facts.site_irga_separation(metadata)

    def get_context(self, site: str, legacy: bool = False) -> SiteContext:
        """Assemble the combined site context object.

        Args:
            site: registered site name.
            legacy: if True, assemble the context from the site's legacy
                config snapshot instead of its operational config. Site
                metadata (location, tower height, etc.) is unaffected and
                always comes from the standard metadata source.

        The metadata is in fluxcore's terms (``site_facts.processing_metadata``).
        """
        return SiteContext(
            runtime_config=self.get_runtime_config(site, legacy=legacy),
            metadata=site_facts.processing_metadata(self.get_metadata(site)),
        )


def yml_loader() -> dict[str, SiteMetadata]:
    """Load site metadata from the local cache (``facts.sites``).

    This is the standard loader for production use. Pass it as
    ``metadata_loader`` when constructing a SiteRegistry.
    """
    return sites.load_site_metadata_cache()
