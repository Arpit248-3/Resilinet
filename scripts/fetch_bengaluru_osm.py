"""Fetch and build the bundled South Bengaluru OpenStreetMap road corridor dataset.

Reproduces ``datasets/bengaluru_osm_corridor.json`` and
``frontend/src/data/bengaluruCorridor.json`` from the OpenStreetMap API 0.6
``/map`` endpoint (or a locally saved ``.osm`` XML snapshot) with ODbL provenance
metadata, Haversine distances, junction splitting, and oneway flags.
"""

from __future__ import annotations

import argparse
import json
import math
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

DEFAULT_BBOX_LON_LAT = (77.500, 12.900, 77.520, 12.920)
DEFAULT_REGION = (
    "South Bengaluru (Uttarahalli / Subramanyapura / Banashankari West Corridor), "
    "Karnataka, India"
)
OSM_MAP_API = "https://api.openstreetmap.org/api/0.6/map"
OVERPASS_API = "https://overpass-api.de/api/interpreter"
OSM_LICENSE = "Open Database License (ODbL) 1.0"
OSM_ATTRIBUTION = "© OpenStreetMap contributors (ODbL)"

ALLOWED_HIGHWAYS = frozenset({
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
    "unclassified",
    "residential",
    "living_street",
    "service",
})


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in metres between two WGS84 points."""
    earth_radius_m = 6_371_000.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * earth_radius_m * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def parse_osm_xml(
    xml_bytes: bytes,
    *,
    bbox_lon_lat: tuple[float, float, float, float] = DEFAULT_BBOX_LON_LAT,
    region: str = DEFAULT_REGION,
    extracted_at_utc: str | None = None,
    max_named_ways: int = 80,
) -> tuple[dict, dict]:
    """Parse raw OSM XML bytes into full dataset dict and lightweight frontend JSON dict."""
    root = ET.fromstring(xml_bytes)

    nodes_ll: dict[int, tuple[float, float]] = {}
    for node_el in root.findall("node"):
        nid = int(node_el.attrib["id"])
        lat = round(float(node_el.attrib["lat"]), 6)
        lon = round(float(node_el.attrib["lon"]), 6)
        nodes_ll[nid] = (lat, lon)

    raw_ways: list[dict] = []
    node_ref_counts: Counter[int] = Counter()

    for way_el in root.findall("way"):
        tags = {t.attrib["k"]: t.attrib["v"] for t in way_el.findall("tag")}
        highway = tags.get("highway")
        if highway not in ALLOWED_HIGHWAYS:
            continue
        if tags.get("access") in {"private", "no"}:
            continue
        nd_refs = [int(nd.attrib["ref"]) for nd in way_el.findall("nd")]
        nd_refs = [nid for nid in nd_refs if nid in nodes_ll]
        if len(nd_refs) < 2:
            continue

        oneway_tag = tags.get("oneway", "").lower()
        if oneway_tag == "-1":
            nd_refs = list(reversed(nd_refs))
            oneway = True
        elif oneway_tag in {"yes", "true", "1"} or highway in {"trunk_link", "primary_link"}:
            oneway = True
        else:
            oneway = False

        name = tags.get("name") or tags.get("ref") or f"{highway.replace('_', ' ').title()} road"
        raw_ways.append({
            "osm_way_id": int(way_el.attrib["id"]),
            "name": name,
            "highway": highway,
            "oneway": oneway,
            "nds": nd_refs,
        })

    # When clipping to max_named_ways, grow BFS from named arterial junctions so loops remain intact.
    if len(raw_ways) > max_named_ways:
        node_to_ways: dict[int, list[int]] = {}
        for idx, w in enumerate(raw_ways):
            for nid in w["nds"]:
                node_to_ways.setdefault(nid, []).append(idx)
        tier = {"trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3, "unclassified": 4}
        ranked = sorted(
            range(len(raw_ways)),
            key=lambda i: (
                tier.get(raw_ways[i]["highway"], 5),
                raw_ways[i]["name"].endswith(" road"),
                -len(raw_ways[i]["nds"]),
                raw_ways[i]["osm_way_id"],
            ),
        )
        chosen: list[int] = []
        seen_idx: set[int] = set()
        queue_ways: list[int] = [ranked[0]]
        while len(chosen) < max_named_ways:
            if not queue_ways:
                nxt = next((i for i in ranked if i not in seen_idx), None)
                if nxt is None:
                    break
                queue_ways.append(nxt)
            wi = queue_ways.pop(0)
            if wi in seen_idx:
                continue
            seen_idx.add(wi)
            chosen.append(wi)
            for nid in raw_ways[wi]["nds"]:
                for nb in sorted(
                    node_to_ways.get(nid, ()),
                    key=lambda j: (tier.get(raw_ways[j]["highway"], 5), raw_ways[j]["osm_way_id"]),
                ):
                    if nb not in seen_idx:
                        queue_ways.append(nb)
        raw_ways = [raw_ways[i] for i in chosen]

    for w in raw_ways:
        node_ref_counts.update(set(w["nds"]))

    junction_nodes: set[int] = set()
    for w in raw_ways:
        junction_nodes.add(w["nds"][0])
        junction_nodes.add(w["nds"][-1])
        for nid in w["nds"][1:-1]:
            if node_ref_counts[nid] > 1:
                junction_nodes.add(nid)

    graph_nodes_map: dict[int, dict] = {}
    graph_edges: list[dict] = []
    map_segments: list[dict] = []

    for w in raw_ways:
        nds = w["nds"]
        way_poly = [[nodes_ll[nid][0], nodes_ll[nid][1]] for nid in nds]
        map_segments.append({
            "id": f"osm-{w['osm_way_id']}",
            "osm_way_id": w["osm_way_id"],
            "name": w["name"],
            "highway": w["highway"],
            "oneway": w["oneway"],
            "coordinates": way_poly,
        })

        split_indices = [0]
        for idx in range(1, len(nds) - 1):
            if nds[idx] in junction_nodes:
                split_indices.append(idx)
        split_indices.append(len(nds) - 1)

        for seg_idx in range(len(split_indices) - 1):
            i0 = split_indices[seg_idx]
            i1 = split_indices[seg_idx + 1]
            seg_nds = nds[i0 : i1 + 1]
            if len(seg_nds) < 2 or seg_nds[0] == seg_nds[-1]:
                continue
            src = seg_nds[0]
            dst = seg_nds[-1]
            for end_nid in (src, dst):
                if end_nid not in graph_nodes_map:
                    lat, lon = nodes_ll[end_nid]
                    graph_nodes_map[end_nid] = {
                        "node_id": str(end_nid),
                        "osm_node_id": end_nid,
                        "latitude": lat,
                        "longitude": lon,
                    }
            dist = sum(
                haversine_m(
                    nodes_ll[seg_nds[k]][0],
                    nodes_ll[seg_nds[k]][1],
                    nodes_ll[seg_nds[k + 1]][0],
                    nodes_ll[seg_nds[k + 1]][1],
                )
                for k in range(len(seg_nds) - 1)
            )
            graph_edges.append({
                "edge_id": f"osm-way-{w['osm_way_id']}-{seg_idx}",
                "osm_way_id": w["osm_way_id"],
                "road_name": w["name"],
                "highway": w["highway"],
                "source_node_id": str(src),
                "destination_node_id": str(dst),
                "oneway": w["oneway"],
                "distance_m": round(dist, 1),
                "polyline": [[nodes_ll[nid][0], nodes_ll[nid][1]] for nid in seg_nds],
            })

    timestamp = extracted_at_utc or datetime.now(UTC).isoformat()
    metadata = {
        "region": region,
        "source": f"OpenStreetMap API 0.6 ({OSM_MAP_API})",
        "license": OSM_LICENSE,
        "attribution": OSM_ATTRIBUTION,
        "bbox_lon_lat": list(bbox_lon_lat),
        "extracted_at_utc": timestamp,
        "way_count": len(map_segments),
        "node_count": len(graph_nodes_map),
        "routable_segment_count": len(graph_edges),
    }
    full_dataset = {
        "metadata": metadata,
        "map_segments": map_segments,
        "graph": {
            "nodes": sorted(graph_nodes_map.values(), key=lambda n: n["osm_node_id"]),
            "edges": graph_edges,
        },
    }
    frontend_dataset = {
        "metadata": metadata,
        "segments": map_segments,
    }
    return full_dataset, frontend_dataset


def fetch_osm_xml(bbox_lon_lat: tuple[float, float, float, float] = DEFAULT_BBOX_LON_LAT) -> bytes:
    """Download raw highway XML from Overpass API (with OSM 0.6 /map fallback)."""
    w, s, e, n = bbox_lon_lat
    overpass_query = (
        f"[out:xml][timeout:25];"
        f'(way["highway"~"^(trunk|primary|secondary|tertiary|unclassified|residential|living_street)$"]'
        f"({s},{w},{n},{e});>;);out body;"
    )
    req = urllib.request.Request(
        OVERPASS_API,
        data=overpass_query.encode("utf-8"),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": "ResiliNet-CorridorExtractor/1.0 (+ODbL-Dataset-Script)",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return resp.read()
    except Exception:
        bbox_str = f"{w},{s},{e},{n}"
        fallback_req = urllib.request.Request(
            f"{OSM_MAP_API}?bbox={bbox_str}",
            headers={"User-Agent": "ResiliNet-CorridorExtractor/1.0 (+ODbL-Dataset-Script)"},
        )
        with urllib.request.urlopen(fallback_req, timeout=30) as resp:
            return resp.read()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build South Bengaluru OSM corridor dataset")
    parser.add_argument("--input-xml", type=Path, help="Optional cached .osm XML file")
    parser.add_argument("--max-ways", type=int, default=260, help="Maximum highway ways to retain")
    parser.add_argument(
        "--out-dataset",
        type=Path,
        default=Path("datasets/bengaluru_osm_corridor.json"),
    )
    parser.add_argument(
        "--out-frontend",
        type=Path,
        default=Path("frontend/src/data/bengaluruCorridor.json"),
    )
    parser.add_argument(
        "--out-frontend-graph",
        type=Path,
        default=Path("frontend/src/data/bengaluruGraph.json"),
    )
    args = parser.parse_args(argv)

    xml_bytes = args.input_xml.read_bytes() if args.input_xml else fetch_osm_xml()
    full_dataset, frontend_dataset = parse_osm_xml(xml_bytes, max_named_ways=args.max_ways)

    args.out_dataset.parent.mkdir(parents=True, exist_ok=True)
    args.out_frontend.parent.mkdir(parents=True, exist_ok=True)
    args.out_frontend_graph.parent.mkdir(parents=True, exist_ok=True)
    args.out_dataset.write_text(json.dumps(full_dataset, indent=2) + "\n", encoding="utf-8")
    args.out_frontend.write_text(json.dumps(frontend_dataset, indent=2) + "\n", encoding="utf-8")
    args.out_frontend_graph.write_text(
        json.dumps({"metadata": full_dataset["metadata"], "graph": full_dataset["graph"]}) + "\n",
        encoding="utf-8",
    )
    print(
        f"Wrote {full_dataset['metadata']['way_count']} ways, "
        f"{full_dataset['metadata']['node_count']} nodes, "
        f"{full_dataset['metadata']['routable_segment_count']} segments."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
