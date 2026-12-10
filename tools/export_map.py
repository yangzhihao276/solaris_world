"""Export validated runtime data from the local Solaris map source."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import tempfile


REPO_ROOT = Path(__file__).resolve().parents[1]
VERSION_SCALES = {"V1.0": 100 / 3, "V2.0": 100}
DEFAULT_VERSION = "V1.0"
VERSION_PATTERN = re.compile(r"V([0-9]+)\.([0-9]+)")
SCHEMA_VERSION = "v3"
COORDINATES = ("world_x", "world_y", "stitched_x", "stitched_y")
ASSET_PATTERNS = {
    "tiles": re.compile(r"[0-9]+/[0-9]+/[0-9]+\.jpg"),
    "overlays": re.compile(r"[A-Za-z0-9_-]+/[0-9]+_[0-9]+\.png"),
}


class ExportError(ValueError):
    """The map source cannot be published."""


def require(condition, message):
    if not condition:
        raise ExportError(message)


def nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def finite_number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def positive_number(value):
    return finite_number(value) and value > 0


def records(value, label):
    require(isinstance(value, list) and value and all(isinstance(item, dict) for item in value),
            f"{label} must be a nonempty array of objects")
    return value


def valid_vector(value, length):
    return (isinstance(value, list) and len(value) == length
            and all(finite_number(number) for number in value))


def read_object(source, relative):
    path = source / relative
    require(path.is_file(), f"missing source file: {relative}")
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ExportError(f"{relative}: {error}") from error
    require(isinstance(value, dict), f"{relative} must be a JSON object")
    return value


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
            + "\n").encode("utf-8")


def read_version(source, version):
    master = read_object(source, f"{version}/总表.json")
    config = read_object(source, f"{version}/travel_config_{version}.json")
    metadata = master.get("metadata")
    require(isinstance(metadata, dict) and metadata.get("schema_version") == SCHEMA_VERSION,
            f"{version}: metadata.schema_version must be {SCHEMA_VERSION}")

    # The source encodes its version in the file name and scale, not a JSON key.
    require(config.get("version", version) == version, f"{version}: travel_config version mismatch")
    scale = config.get("world_units_per_meter")
    require(positive_number(scale), f"{version}: world_units_per_meter must be positive and finite")
    expected_scale = VERSION_SCALES.get(version)
    if expected_scale is not None:
        require(math.isclose(scale, expected_scale, rel_tol=1e-9),
                f"{version}: world_units_per_meter must be {expected_scale}")
    config["version"] = version

    nodes_by_kuro_id = {}
    kuro_id_by_node_id = {}
    for index, node in enumerate(records(master.get("nodes"), f"{version}.nodes")):
        label = f"{version}.nodes[{index}]"
        for field in ("id", "kuro_id", "unit", "region", "area_l2", "category", "layer", "level"):
            require(nonblank(node.get(field)), f"{label}.{field} must be a nonempty string")
        require(isinstance(node.get("floor_id"), str), f"{label}.floor_id must be a string")
        require(type(node.get("state_id")) is int, f"{label}.state_id must be an integer")
        require(type(node.get("is_antigravity")) is bool, f"{label}.is_antigravity must be a boolean")
        for field in (*COORDINATES, "px_x", "px_y", "pct_x", "pct_y"):
            require(finite_number(node.get(field)), f"{label}.{field} must be a finite number")
        node_id, kuro_id = node["id"], node["kuro_id"]
        require(kuro_id not in nodes_by_kuro_id, f"{label}: duplicate kuro_id {kuro_id!r}")
        require(node_id not in kuro_id_by_node_id, f"{label}: duplicate node id {node_id!r}")
        nodes_by_kuro_id[kuro_id] = node
        kuro_id_by_node_id[node_id] = kuro_id

    units = {node["unit"] for node in nodes_by_kuro_id.values()}
    declared_units = metadata.get("units", sorted(units))
    require(isinstance(declared_units, list) and all(nonblank(unit) for unit in declared_units)
            and set(declared_units) == units and len(declared_units) == len(units),
            f"{version}: metadata.units must match node units")
    edges = master.get("edges")
    require(isinstance(edges, list) and all(isinstance(edge, dict) for edge in edges),
            f"{version}.edges must be an array of objects")
    require(metadata.get("total_nodes", len(nodes_by_kuro_id)) == len(nodes_by_kuro_id)
            and metadata.get("total_edges", len(edges)) == len(edges),
            f"{version}: metadata totals must match nodes and edges")

    topology = Counter()
    edge_ids = set()
    for index, edge in enumerate(edges):
        label = f"{version}.edges[{index}]"
        if "id" in edge:
            edge_id = edge["id"]
            require(nonblank(edge_id), f"{label}.id must be a nonempty string")
            require(edge_id not in edge_ids, f"{label}: duplicate edge id {edge_id!r}")
            edge_ids.add(edge_id)
        start, end = edge.get("from"), edge.get("to")
        for endpoint in (start, end):
            require(nonblank(endpoint) and endpoint in kuro_id_by_node_id,
                    f"{label}: unknown edge endpoint {endpoint!r}")
        require(positive_number(edge.get("world_minutes")),
                f"{label}.world_minutes must be a positive finite number")
        direction = edge.get("direction")
        require(direction is None or direction in ("双向", "单向", "待核"), f"{label}.direction is invalid")
        origin, destination = kuro_id_by_node_id[start], kuro_id_by_node_id[end]
        if direction in {"双向", "待核"}:
            origin, destination = sorted((origin, destination))
        topology[origin, destination, direction] += 1

    return master, config, nodes_by_kuro_id, topology


def validate_versions(versions):
    """Require the same IDs and directed connections when exporting paired estimates."""
    first, *others = versions
    _, _, first_nodes, first_topology = versions[first]
    for version in others:
        _, _, nodes, topology = versions[version]
        require(first_nodes.keys() == nodes.keys(), f"{first} and {version} have different kuro_id sets")
        require(first_topology == topology, f"{first} and {version} have different edge topology")


def asset_files(shared, name):
    directory = shared / name
    require(directory.is_dir(), f"missing source directory: {name}/")
    files = {}
    for path in directory.rglob("*"):
        relative = path.relative_to(directory).as_posix()
        if ASSET_PATTERNS[name].fullmatch(relative) and path.is_file():
            size = path.stat().st_size
            require(size > 0, f"empty asset: {name}/{relative}")
            files[relative] = size
    require(files, f"{name}/ must contain runtime images")
    return dict(sorted(files.items()))


def validate_placement_paths(data, asset_paths, label="placement"):
    """Check image references against the selected shared files."""
    if isinstance(data, dict):
        for key, value in data.items():
            field = f"{label}.{key}"
            if isinstance(value, str) and (key.endswith(("_file", "_path")) or key in {"file", "path"}):
                require(value in asset_paths, f"{field}: unknown resource {value!r}")
            else:
                validate_placement_paths(value, asset_paths, field)
    elif isinstance(data, list):
        for index, value in enumerate(data):
            validate_placement_paths(value, asset_paths, f"{label}[{index}]")
    elif isinstance(data, str) and data.startswith(("tiles/", "overlays/")):
        require(data in asset_paths, f"{label}: unknown resource {data!r}")


def read_shared(shared):
    places = read_object(shared, "地名.json")
    require(nonblank(places.get("resource_version")), "places.resource_version must be a nonempty string")
    for index, place in enumerate(records(places.get("labels"), "places.labels")):
        label = f"places.labels[{index}]"
        require(nonblank(place.get("name")), f"{label}.name must be a nonempty string")
        level = place.get("level")
        require(type(level) is int and 1 <= level <= 3, f"{label}.level must be 1, 2 or 3")
        for field in ("country_id", "state_id"):
            require(type(place.get(field)) is int, f"{label}.{field} must be an integer")
        for field in COORDINATES:
            require(finite_number(place.get(field)), f"{label}.{field} must be a finite number")

    placement = read_object(shared, "placement.json")
    meta = placement.get("meta")
    require(isinstance(meta, dict), "placement.meta must be an object")
    require(meta.get("resource_version") == places["resource_version"], "shared resource versions differ")
    canvas = meta.get("canvas_px")
    require(valid_vector(canvas, 2) and all(n > 0 for n in canvas),
            "placement.meta.canvas_px must contain two positive dimensions")
    require(valid_vector(meta.get("origin_global_px"), 2), "placement.meta.origin_global_px is invalid")
    for field in ("tile_px", "world_per_tile"):
        require(positive_number(meta.get(field)), f"placement.meta.{field} must be a positive finite number")
    scene_ids = set()
    for index, scene in enumerate(records(placement.get("scenes"), "placement.scenes")):
        label = f"placement.scenes[{index}]"
        state_id = scene.get("state_id")
        require(type(state_id) is int and state_id not in scene_ids,
                f"{label}.state_id must be a unique integer")
        scene_ids.add(state_id)
        scheme = scene.get("scheme")
        require(nonblank(scene.get("name")) and scheme in ("A", "B", "独立面板"),
                f"{label} must have a name and a valid scheme")
        require(valid_vector(scene.get("offset_px"), 2), f"{label}.offset_px is invalid")
        require(valid_vector(scene.get("canvas_box_px"), 4), f"{label}.canvas_box_px is invalid")
        if scheme == "独立面板":
            require(valid_vector(scene.get("panel_canvas_box_px"), 4),
                    f"{label}.panel_canvas_box_px is invalid")
    require(all(place["state_id"] in scene_ids for place in places["labels"]),
            "places.labels contains a state_id missing from placement.scenes")

    assets = {name: asset_files(shared, name) for name in ASSET_PATTERNS}
    tile_counts = Counter()
    tile_sizes = Counter()
    for path, size in assets["tiles"].items():
        level = path.split("/", 1)[0]
        tile_counts[level] += 1
        tile_sizes[level] += size
    pyramid = meta.get("pyramid")
    require(isinstance(pyramid, dict) and pyramid.get("levels") == len(tile_counts)
            and pyramid.get("counts") == dict(tile_counts) and pyramid.get("bytes") == dict(tile_sizes),
            "placement.meta.pyramid does not match tile counts and sizes")

    overlays = meta.get("overlays")
    require(isinstance(overlays, dict) and overlays.get("images") == len(assets["overlays"]),
            "placement.meta.overlays does not match overlay image count")
    overlay_dirs = {path.split("/", 1)[0] for path in assets["overlays"]}
    empty = overlays.get("empty", [])
    require(isinstance(empty, list) and all(nonblank(name) for name in empty)
            and overlays.get("count") == len(overlay_dirs | set(empty)),
            "placement.meta.overlays does not match overlay layer count")

    # These entries describe source-only stitched previews. The runtime uses tiles.
    meta.pop("svg", None)
    meta.pop("raster", None)
    asset_paths = {f"{name}/{path}" for name, files in assets.items() for path in files}
    validate_placement_paths(placement, asset_paths)
    return places, placement, assets


def write_file(staging, relative, contents):
    path = staging / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(contents)
    return {"path": relative, "size": len(contents), "sha256": hashlib.sha256(contents).hexdigest()}


def write_assets(staging, shared, name, files):
    digest = hashlib.sha256()
    total_size = 0
    for relative, size in files.items():
        contents = (shared / name / relative).read_bytes()
        require(len(contents) == size, f"asset size changed during export: {name}/{relative}")
        info = write_file(staging, f"shared/{name}/{relative}", contents)
        digest.update(f"{relative}:{size}:{info['sha256']}\n".encode("utf-8"))
        total_size += size
    return {"path": f"shared/{name}", "file_count": len(files), "total_size": total_size,
            "sha256": digest.hexdigest()}


def publish(staging, output):
    lock = output.with_name(f".{output.name}.export-lock")
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ExportError(f"another export or recovery is using {output} ({lock.name})") from error

    previous = lock / "previous"
    try:
        require(not output.is_symlink(), f"output must not be a directory link: {output}")
        if output.exists():
            require(output.is_dir(), f"output must be a directory: {output}")
            output.rename(previous)
        try:
            # Both paths are on the same filesystem. Only a complete tree is installed.
            staging.rename(output)
        except BaseException:
            if previous.exists():
                try:
                    previous.rename(output)
                except OSError as recovery_error:
                    raise ExportError(f"publication and rollback failed; previous export is at {previous}") from recovery_error
            raise
        if previous.exists():
            shutil.rmtree(previous)
    finally:
        if not previous.exists():
            lock.rmdir()


def select_versions(source, requested):
    if requested is None:
        names = [path.name for path in source.iterdir()
                 if path.is_dir() and VERSION_PATTERN.fullmatch(path.name)]
    else:
        names = [name.strip().upper() for name in requested]
    require(names and all(VERSION_PATTERN.fullmatch(name) for name in names),
            "select at least one version in V<major>.<minor> format")
    require(len(set(names)) == len(names), "duplicate map versions")

    def sort_key(name):
        return (*map(int, VERSION_PATTERN.fullmatch(name).groups()), name)

    return sorted(names, key=sort_key)


def export_map(source, output, *, check_only=False, versions=None, strict_same_topology=False):
    source = source.resolve()
    versions = {version: read_version(source, version) for version in select_versions(source, versions)}
    if strict_same_topology:
        validate_versions(versions)
    shared = source / "拼接定稿"
    places, placement, assets = read_shared(shared)

    documents = {"shared/places.json": json_bytes(places),
                 "shared/placement.json": json_bytes(placement)}
    default = DEFAULT_VERSION if DEFAULT_VERSION in versions else next(iter(versions))
    manifest = {"manifest_version": 1, "default_version": default,
                "supported_versions": list(versions), "versions": {}, "shared": {}}
    for version, (master, config, _, _) in versions.items():
        for map_info in records(master.get("maps"), f"{version}.maps"):
            # These image paths target previews/_basemaps in the source checkout.
            map_info.pop("image_file", None)
        documents[f"{version}/master.json"] = json_bytes(master)
        documents[f"{version}/travel_config.json"] = json_bytes(config)
        manifest["versions"][version] = {
            "schema_version": master["metadata"]["schema_version"],
            "node_count": len(master["nodes"]),
            "edge_count": len(master["edges"]),
            "region_count": len({node["unit"] for node in master["nodes"]}),
            "world_units_per_meter": config["world_units_per_meter"],
        }
    if check_only:
        return

    output = Path(os.path.abspath(output))
    output = output.parent.resolve() / output.name
    require(output != source and not output.is_relative_to(source) and not source.is_relative_to(output),
            "source and output directories must not overlap")
    require(not REPO_ROOT.is_relative_to(output), "output must not contain the repository root")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{output.name}.export-", dir=output.parent) as temporary:
        staging = Path(temporary) / "maps"
        for version, info in manifest["versions"].items():
            info["files"] = {name: write_file(staging, f"{version}/{name}", documents[f"{version}/{name}"])
                             for name in ("master.json", "travel_config.json")}
        for name in ("places.json", "placement.json"):
            relative = f"shared/{name}"
            manifest["shared"][name] = write_file(staging, relative, documents[relative])
        for name, files in assets.items():
            manifest["shared"][name] = write_assets(staging, shared, name, files)
        write_file(staging, "manifest.json", json_bytes(manifest))
        publish(staging, output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="map source root (or set SOLARIS_MAP_SOURCE)")
    parser.add_argument("--output", type=Path, default=REPO_ROOT / "maps",
                        help="output directory (default: repository maps/)")
    parser.add_argument("--check-only", action="store_true", help="validate without writing output")
    parser.add_argument("--versions", nargs="+", help="export only the listed versions")
    parser.add_argument("--strict-same-topology", action="store_true",
                        help="require identical beacon IDs and edge topology across versions")
    args = parser.parse_args(argv)
    source = args.source
    if source is None:
        source_from_env = os.environ.get("SOLARIS_MAP_SOURCE")
        if not source_from_env:
            parser.error("provide --source or set SOLARIS_MAP_SOURCE")
        source = Path(source_from_env)
    try:
        export_map(source, args.output, check_only=args.check_only, versions=args.versions,
                   strict_same_topology=args.strict_same_topology)
    except (OSError, ValueError) as error:
        parser.exit(1, f"map export: {error}\n")
    print("Map source validation passed." if args.check_only else f"Exported maps to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
