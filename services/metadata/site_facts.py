"""TERN's site facts in fluxcore's terms (the adapter's translation step).

The site metadata cache (``configs/site_metadata.yml``, ``facts.db_cache``)
keeps TERN's database values as they are recorded, so a cache refresh shows
exactly what an operator changed. fluxcore takes some of them in another
form; this module converts, once, where orchestration builds a
``SiteContext`` (``SiteRegistry``):

- soil organic matter: the database records percent
  (``soil_organic_matter``); fluxcore takes a mass fraction
  (``soil_organic_content``). Bulk density is kg/m^3 in both.
- sonic-to-IRGA separation: the database records it as it is measured on the
  tower, a horizontal distance, the bearing FROM the sonic TO the IRGA
  (degrees clockwise from true north) and a vertical offset; fluxcore takes
  northward, eastward and vertical offsets (``SonicIrgaSeparation``).

Values pass through as recorded, dubious ones included (they are listed in
the site issues register); a value that is absent leaves fluxcore to its
defaults, recorded as defaulted at L3.
"""

import logging
import math
from datetime import datetime

from fluxcore import SiteMetadata, SonicIrgaSeparation

logger = logging.getLogger(__name__)

# Cache fields this module translates; they don't go to fluxcore as recorded.
SEPARATION_FIELDS = (
    "sonic_irga_horizontal_separation",
    "sonic_irga_separation_azimuth",
    "sonic_irga_vertical_separation",
)
ORGANIC_MATTER = "soil_organic_matter"  # percent
TRANSLATED = (*SEPARATION_FIELDS, ORGANIC_MATTER)


def _number(value) -> float | None:
    if value in (None, "", "nan"):
        return None
    return float(value)


def irga_separation(
    distance: float, bearing: float, vertical: float
) -> SonicIrgaSeparation:
    """Convert a measured separation to fluxcore's northward/eastward/vertical form.

    Args:
        distance: horizontal distance between sonic and IRGA (m).
        bearing: bearing from the sonic to the IRGA, degrees clockwise from
            true north.
        vertical: vertical offset of the IRGA from the sonic (m), as recorded.
    """
    radians = math.radians(bearing)
    return SonicIrgaSeparation(
        north=round(distance * math.cos(radians), 6) + 0.0,  # + 0.0: no -0.0
        east=round(distance * math.sin(radians), 6) + 0.0,
        vertical=vertical,
    )


def site_irga_separation(metadata: SiteMetadata) -> SonicIrgaSeparation | None:
    """The site's current sonic-to-IRGA separation, or None if not all recorded."""
    values = [_number(metadata.get(name)) for name in SEPARATION_FIELDS]
    if all(v is None for v in values):
        return None
    if any(v is None for v in values):
        logger.warning(
            "%s: sonic-IRGA separation only partly recorded (%s); not used",
            metadata.get("site_name"),
            dict(zip(SEPARATION_FIELDS, values, strict=True)),
        )
        return None
    return irga_separation(*values)


def processing_metadata(metadata: SiteMetadata) -> SiteMetadata:
    """A site's cached metadata as fluxcore takes it.

    Organic matter becomes ``soil_organic_content`` (mass fraction); the
    separation fields are dropped here, since fluxcore takes the separation
    on the runtime config (``site_irga_separation``).
    """
    # SiteMetadata coerces from text, so typed values go back as they came.
    data = {
        k: v.isoformat() if isinstance(v, datetime) else v
        for k, v in metadata.items()
        if k not in TRANSLATED
    }
    organic = _number(metadata.get(ORGANIC_MATTER))
    if organic is not None:
        data["soil_organic_content"] = round(organic / 100, 8)
    return SiteMetadata(data=data)
