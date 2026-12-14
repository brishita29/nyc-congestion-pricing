"""Turn the TLC taxi-zone shapefile into simplified SVG paths for the dashboard map.

The shapefile is in NY State Plane (feet), which is already a flat projection, so the
coordinates are only scaled into a 1000-unit-wide box (y flipped) and simplified.

    python -m dashboard.zone_shapes data/raw/taxi_zones.zip reports/extracts/zone_shapes.csv
"""
from __future__ import annotations

import csv
import io
import sys
import zipfile

import shapefile  # pyshp
from shapely.geometry import shape
from shapely.ops import unary_union

WIDTH = 1000.0
TOLERANCE_FT = 250.0


def main(zip_path: str, out_csv: str) -> None:
    with zipfile.ZipFile(zip_path) as z:
        names = {n.rsplit(".", 1)[-1].lower(): n for n in z.namelist() if not n.endswith("/")}
        r = shapefile.Reader(shp=io.BytesIO(z.read(names["shp"])), dbf=io.BytesIO(z.read(names["dbf"])),
                             shx=io.BytesIO(z.read(names["shx"])))
        fields = [f[0] for f in r.fields[1:]]
        geoms = {}
        for sr in r.iterShapeRecords():
            rec = dict(zip(fields, sr.record))
            zid = int(rec["LocationID"])
            g = shape(sr.shape.__geo_interface__)
            geoms[zid] = unary_union([geoms[zid], g]) if zid in geoms else g
    minx = min(g.bounds[0] for g in geoms.values())
    miny = min(g.bounds[1] for g in geoms.values())
    maxx = max(g.bounds[2] for g in geoms.values())
    maxy = max(g.bounds[3] for g in geoms.values())
    k = WIDTH / (maxx - minx)

    def ring(coords) -> str:
        pts = [f"{(x - minx) * k:.1f},{(maxy - y) * k:.1f}" for x, y in coords]
        return "M" + "L".join(pts) + "Z"

    with open(out_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["zone_id", "path", "cx", "cy"])
        for zid, g in sorted(geoms.items()):
            s = g.simplify(TOLERANCE_FT, preserve_topology=True)
            polys = [s] if s.geom_type == "Polygon" else list(s.geoms)
            d = "".join(ring(p.exterior.coords) for p in polys if not p.is_empty)
            c = g.representative_point()
            w.writerow([zid, d, f"{(c.x - minx) * k:.1f}", f"{(maxy - c.y) * k:.1f}"])
    print(f"{len(geoms)} zones, viewBox 0 0 {WIDTH:.0f} {(maxy - miny) * k:.0f}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
