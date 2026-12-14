"""Refresh the local caches of TERN's database facts.

Queries TERN's knowledge graph (site metadata) and controlled vocabularies
(instruments), and shows what would change in ``configs/site_metadata.yml``
and ``configs/instrument_vocab.json``. Nothing is written without
``--write``. Nothing else in the system queries these databases
(``facts.db_cache``), so run this when a site's details or the instrument
vocabulary have changed in the database, review the diff, then commit the
cache files with ``configs/facts_cache.yml``.

Usage (from the project root, with ep_cntl activated):
    python -m tools.refresh_facts_cache [--only site_metadata|instrument_vocab]
                                        [--write] [--all]
"""

import argparse

from facts import db_cache


def main(argv: list[str] | None = None) -> None:
    """Run the refresh from the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--only",
        choices=[db_cache.SITE_METADATA, db_cache.INSTRUMENT_VOCAB],
        help="refresh one cache (default: both)",
    )
    parser.add_argument(
        "--write", action="store_true", help="replace the caches (default: show only)"
    )
    parser.add_argument(
        "--all", action="store_true", help="list every difference, not the first 20"
    )
    args = parser.parse_args(argv)

    names = (
        [args.only]
        if args.only
        else [db_cache.SITE_METADATA, db_cache.INSTRUMENT_VOCAB]
    )
    for name, record in db_cache.load_refresh_record().items():
        if name in names:
            print(f"{name}: last refreshed {record['refreshed_at']}")
    diffs = db_cache.refresh(names, write=args.write)
    for diff in diffs:
        print("\n".join(diff.lines(limit=10**9 if args.all else 20)))
    print("Written." if args.write else "Nothing written (use --write).")


if __name__ == "__main__":
    main()
