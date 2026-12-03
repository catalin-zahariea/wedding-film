"""Live-snapshot files and their diff. Standard library only (used by both Pythons).

A snapshot file is {timeline name: {"name", "start_frame", "end", "markers", "items": [...]}}; each item has
kind (video | audio | transition), track, name, start, end, dur (timeline frames, relative to the timeline start),
left_offset, right_offset, src_start, src_end (native source frames), src_fps, enabled, color, markers, media_id,
file, and for video speed, props, fusion, nodes, lut, fades; for audio volume and fades.
Written by wf.resolve_items.snapshot (B4).

    python scripts/wfrun.py snapshot --diff before.json after.json [--range 322:975]
"""
import json

KEYS = ("end", "dur", "src_start", "src_end", "speed", "enabled", "color", "media_id", "props", "markers",
        "nodes", "lut", "volume", "fades")


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def timeline(snap, suffix):
    hits = [snap[suffix]] if suffix in snap else [v for k, v in snap.items() if k.endswith(suffix)]
    if len(hits) != 1:
        raise KeyError("%d timelines end with %r" % (len(hits), suffix))
    return hits[0]


def _key(d):
    return (d["kind"], d["track"], d["start"], d["name"])


def diff(snap_a, snap_b, ignore_range=None):
    """Per timeline: items only in A, only in B, changed fields. ignore_range=(f0, f1) skips items that start
    inside it (the range a phase was allowed to change). Returns {timeline: report}."""
    out = {}
    for n in sorted(set(snap_a) | set(snap_b)):
        A = {_key(d): d for d in snap_a.get(n, {}).get("items", [])}
        B = {_key(d): d for d in snap_b.get(n, {}).get("items", [])}

        def keep(k):
            return not (ignore_range and ignore_range[0] <= k[2] < ignore_range[1])
        rep = {
            "length": (snap_a.get(n, {}).get("end"), snap_b.get(n, {}).get("end")),
            "markers_same": snap_a.get(n, {}).get("markers") == snap_b.get(n, {}).get("markers"),
            "only_a": sorted(k for k in A.keys() - B.keys() if keep(k)),
            "only_b": sorted(k for k in B.keys() - A.keys() if keep(k)),
            "changed": [(k, f, A[k].get(f), B[k].get(f)) for k in sorted(A.keys() & B.keys()) if keep(k)
                        for f in KEYS if A[k].get(f) != B[k].get(f)],
        }
        rep["clean"] = not (rep["only_a"] or rep["only_b"] or rep["changed"])
        out[n] = rep
    return out


def print_diff(rep):
    for n, r in rep.items():
        print("%s: length %s -> %s | markers same: %s | only before %d, only after %d, changed %d%s" % (
            n.encode("ascii", "replace").decode(), r["length"][0], r["length"][1], r["markers_same"],
            len(r["only_a"]), len(r["only_b"]), len(r["changed"]), "  CLEAN" if r["clean"] else ""))
        for k in r["only_a"]:
            print("   only before:", k)
        for k in r["only_b"]:
            print("   only after:", k)
        for c in r["changed"]:
            print("   changed:", c)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Diff two live snapshots")
    ap.add_argument("--diff", nargs=2, metavar=("BEFORE", "AFTER"), required=True)
    ap.add_argument("--range", help="f0:f1 timeline frames the phase was allowed to change")
    a = ap.parse_args(argv)
    rng = tuple(int(x) for x in a.range.split(":")) if a.range else None
    rep = diff(load(a.diff[0]), load(a.diff[1]), rng)
    print_diff(rep)
    return 0 if all(r["clean"] for r in rep.values()) else 1
