# TERN processing rules

DRAFT, 2026-12-17.

TERN's data is processed by fluxcore, whose rules are in fluxcore's
`docs/processing_rules.md`. This document covers what TERN adds on top: the
rules in TERN's own code that change what fluxcore is given, and TERN's policy
for writing QC configs. As in fluxcore, a rule belongs in code only if it holds
everywhere; anything a site might need to do differently belongs in its config.

## Where TERN's readable rules are

| File | What it sets |
|---|---|
| `site_configs/operational/L1/<Site>.yml` | Raw columns, units, instruments, heights and dates for each variable |
| `site_configs/operational/L2/<Site>.yml` | The site's QC overrides, each with a comment giving the reason and evidence |
| `site_configs/operational/L3/<Site>.yml` | Flux preference, met series, soil arrays, the Ta used for CO2 (`# REVIEW` marks guesses for operators to confirm) |
| `configs/site_metadata.yml` | Site facts from the TERN site database (location, commissioning date, heights, soil, sonic–IRGA separation) |
| `configs/instrument_vocab.json`, `instrument_name_corrections.yml` | The instrument names a site config may use |
| `configs/nc_metadata.yml` | TERN's NetCDF global attributes |

---

## Site facts

| Rule | Why | Where |
|---|---|---|
| Site facts come from a cache of the TERN site database, refreshed only by hand (`python -m tools.refresh_facts_cache`). A database edit reaches processing only after a refresh. | A database outage never stops a run, and every change is reviewed. | `facts/db_cache.py` |
| Soil organic matter is recorded in the database as a percent; fluxcore is given a mass fraction (divided by 100). | fluxcore's unit. | `services/metadata/site_facts.py` |
| The sonic–IRGA separation is recorded as measured on the tower (horizontal distance, bearing from sonic to IRGA in degrees true, vertical offset); fluxcore is given northward, eastward and vertical offsets. | fluxcore's (EddyPro's) convention. | `site_facts.py` |
| The separation applies only to the current IRGA (the open-ended period), and never to legacy snapshots. | The database knows only the current installation. | `site_facts.py`, `SiteRegistry` |
| Values pass through as recorded, dubious ones included; an absent value leaves fluxcore to its default, recorded as defaulted at L3. | Dubious values are listed in the site issues register rather than guessed at in code. | `site_facts.py` |

## Site configs

| Rule | Why | Where |
|---|---|---|
| Every instrument name in an L1 config must be in TERN's instrument vocabulary (after the name corrections), or the build fails. A new instrument needs a vocabulary refresh first. | Instrument URIs in the output must resolve. | `services/metadata/runtime_config_loader.py` |
| A site's raw-data and output directories come from `configs/paths.yml`. | Locations are data, not code. | `facts/paths.py` |

## Output

| Rule | Why | Where |
|---|---|---|
| L1 NetCDF gets TERN's global attributes from `configs/nc_metadata.yml`, over fluxcore's own. | Network attribution. | `orchestration/build_runner.py` |

---

## QC policy (how TERN writes its L2 configs)

These are agreed practice, not code. They keep the configs a reliable record of
every decision, and they limit what an operator can do by mistake once QC is
edited through the web UI.

- **L1 is the data as logged.** Sign, scale and offset fixes go in the L2
  config as corrections, with a comment, never in code.
- **No masking of plausible values on their value alone.** A value inside the
  plausible range is masked only with independent evidence of a fault:
  - a range bound beyond anything physically real at that site (e.g. RH below 1%);
  - a dependency on another channel that fails with it (e.g. RH on its own
    probe's Ta);
  - a dated exclusion of a known fault, with the evidence in its comment.

  There is deliberately no "reject this value" option: it would also mask real
  readings, such as a true 0 °C.
- **RH on its own probe's Ta is set per site, not network-wide.** A failing
  Vaisala HMP155 typically reads about −80 °C while its RH stays in range, so RH
  should depend on the probe's Ta. It isn't a default because a `Ta_<h>`/`RH_<h>`
  pair isn't always one probe (MyallVale and Wedgetail pair an HMP155 with a
  CS 107 or IRGASON-derived series), and a hot Ta fault can leave a good RH
  (Wedgetail `RH_2.5m1`, Gingin `RH_7m`). 2026-12-17 network scan.
- **Every override carries its reason** in the entry's `comment`: what was
  wrong, the evidence and the date found. Per-site findings go in the site
  issues register (`/mnt/Network/Documents/site_issues.md`).
