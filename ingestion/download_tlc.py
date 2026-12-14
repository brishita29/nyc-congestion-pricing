"""Download monthly NYC TLC trip-record files (Parquet) into the raw landing zone.

Idempotent: a file that already exists with the same size as the remote copy is skipped,
so the Airflow task can be retried or backfilled safely.

Usage:
    python ingestion/download_tlc.py --start 2023-01 --end 2026-10 --services yellow fhvhv
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
import urllib.request
from pathlib import Path

BASE_URL = "https://d37ci6vzurychx.cloudfront.net"
TRIP_URL = BASE_URL + "/trip-data/{service}_tripdata_{month}.parquet"
MISC_FILES = {
    "taxi_zone_lookup.csv": BASE_URL + "/misc/taxi_zone_lookup.csv",
    "taxi_zones.zip": BASE_URL + "/misc/taxi_zones.zip",
}
DEFAULT_RAW_DIR = Path(os.environ.get("TLC_RAW_DIR", Path(__file__).resolve().parents[1] / "data" / "raw"))

log = logging.getLogger("download_tlc")


def month_range(start: str, end: str) -> list[str]:
    y, m = map(int, start.split("-"))
    ey, em = map(int, end.split("-"))
    out = []
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def remote_size(url: str) -> int | None:
    req = urllib.request.Request(url, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return int(r.headers.get("Content-Length", 0)) or None
    except Exception as exc:  # 403/404 = month not published yet
        log.warning("HEAD failed for %s: %s", url, exc)
        return None


def download(url: str, dest: Path, retries: int = 3) -> bool:
    size = remote_size(url)
    if size is None:
        return False
    if dest.exists() and dest.stat().st_size == size:
        log.info("skip %s (up to date)", dest.name)
        return True
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(url, timeout=300) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            if tmp.stat().st_size != size:
                raise IOError(f"size mismatch {tmp.stat().st_size} != {size}")
            tmp.replace(dest)
            log.info("downloaded %s (%.1f MB)", dest.name, size / 1e6)
            return True
        except Exception as exc:
            log.warning("attempt %d failed for %s: %s", attempt, url, exc)
            time.sleep(5 * attempt)
    return False


def run(start: str, end: str, services: list[str], raw_dir: Path = DEFAULT_RAW_DIR) -> list[str]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    for name, url in MISC_FILES.items():
        download(url, raw_dir / name)
    missing = []
    for month in month_range(start, end):
        for service in services:
            fname = f"{service}_tripdata_{month}.parquet"
            if not download(TRIP_URL.format(service=service, month=month), raw_dir / fname):
                missing.append(fname)
    if missing:
        log.warning("not available: %s", ", ".join(missing))
    return missing


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", default="2023-01")
    p.add_argument("--end", default="2026-10")
    p.add_argument("--services", nargs="+", default=["yellow", "fhvhv"])
    p.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    run(a.start, a.end, a.services, a.raw_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
