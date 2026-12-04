from __future__ import annotations

import argparse

from fundamenta.pipeline import Screener, configured_universe
from fundamenta.storage.raw_export import export_fundamentals_snapshot
from fundamenta.storage.repository import Repository, data_directory


def main():
    parser = argparse.ArgumentParser(description="Export cached fundamentals to local runtime storage")
    parser.add_argument("--demo", action="store_true", help="Export synthetic demo records")
    args = parser.parse_args()
    directory = data_directory()
    engine = Screener(Repository(directory), configured_universe())
    try:
        rows = engine.overview(demo=args.demo)["rows"]
        files = export_fundamentals_snapshot(rows, directory / ("demo" if args.demo else "live") / "raw",
                                             demo=args.demo)
    finally:
        engine.close()
    print(f"Exported {len(rows)} rows")
    for kind, path in files.items():
        print(f"{kind}: {path}")


if __name__ == "__main__":
    main()
