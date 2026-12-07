"""Verify the offline map exporter and the committed runtime assets."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from tools import export_map


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "export_map.py"
VERSIONS = ("V1.0", "V2.0")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def snapshot(directory):
    return {path.relative_to(directory).as_posix(): path.read_bytes()
            for path in directory.rglob("*") if path.is_file()}


def run_export(source, output, *flags):
    command = [sys.executable, str(SCRIPT), "--output", str(output), *flags]
    if source is not None:
        command.extend(("--source", str(source)))
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ, "PYTHONUTF8": "1"}, check=False)


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "map source"
    coords = {"world_x": -1, "world_y": 2.5, "stitched_x": 4, "stitched_y": 6,
              "px_x": 4, "px_y": 6, "pct_x": 1, "pct_y": 2}
    node = {"unit": "测试分区", "region": "测试区", "area_l2": "测试区", "category": "小型信标",
            "layer": "地表", "floor_id": "", "level": "0", "state_id": 8, "is_antigravity": False,
            **coords}
    master = {
        "metadata": {"schema_version": "v3"},
        "maps": [{"state_id": 8, "image_file": "previews/_basemaps/preview.jpg"}],
        "nodes": [{**node, "id": "A", "kuro_id": "ka"}, {**node, "id": "B", "kuro_id": "kb"}],
        "edges": [{"id": "ab", "from": "A", "to": "B", "world_minutes": 1.5}],
    }
    for version, scale in zip(VERSIONS, (100 / 3, 100)):
        write_json(root / version / "总表.json", master)
        write_json(root / version / f"travel_config_{version}.json", {"world_units_per_meter": scale})
        preview = root / version / "previews" / "_basemaps" / "preview.jpg"
        preview.parent.mkdir(parents=True)
        preview.write_bytes(b"preview")
        (root / version / "excluded.xlsx").write_bytes(b"workbook")
        write_json(root / version / "分表.json", {})
    shared = root / "拼接定稿"
    write_json(shared / "地名.json", {"resource_version": "test", "labels": [
        {"name": "测试区", "level": 2, "country_id": 1, "state_id": 8, **coords},
    ]})
    image = b"tile bytes"
    for path in ("tiles/0/0/0.jpg", "overlays/8_floor_1/0_0.png"):
        asset = shared / path
        asset.parent.mkdir(parents=True)
        asset.write_bytes(image)
    write_json(shared / "placement.json", {
        "meta": {"resource_version": "test", "canvas_px": [64, 64], "origin_global_px": [0, 0],
                 "tile_px": 16, "world_per_tile": 100,
                 "pyramid": {"levels": 1, "counts": {"0": 1}, "bytes": {"0": len(image)}},
                 "overlays": {"count": 1, "images": 1, "empty": []},
                 "svg": {"preview": {"file": "拼接总图_预览.svg"}},
                 "raster": {"large": {"file": "拼接总图_大图.jpg"}}},
        "scenes": [{"name": "试验区", "state_id": 8, "scheme": "A", "offset_px": [0, 0],
                    "canvas_box_px": [0, 0, 64, 64], "image_file": "overlays/8_floor_1/0_0.png"}],
    })
    (shared / "拼接总图_大图.jpg").write_bytes(b"overview")
    write_json(shared / "验证结果.json", {})
    return root


def test_export_replaces_output_and_is_byte_reproducible(source, tmp_path, monkeypatch):
    output = tmp_path / "output"
    first_run = run_export(source, output)
    assert first_run.returncode == 0, first_run.stderr
    first = snapshot(output)
    expected = {f"{version}/{name}" for version in VERSIONS for name in ("master.json", "travel_config.json")}
    assert first.keys() == expected | {
        "manifest.json", "shared/places.json", "shared/placement.json",
        "shared/tiles/0/0/0.jpg", "shared/overlays/8_floor_1/0_0.png",
    }
    for version in VERSIONS:
        master = json.loads(first[f"{version}/master.json"])
        assert "image_file" not in master["maps"][0]
        assert json.loads(first[f"{version}/travel_config.json"])["version"] == version
        assert "测试分区".encode() in first[f"{version}/master.json"]
    placement = json.loads(first["shared/placement.json"])
    assert {"svg", "raster"}.isdisjoint(placement["meta"])
    assert placement["scenes"][0]["image_file"] == "overlays/8_floor_1/0_0.png"

    (output / "stale.txt").write_bytes(b"stale")
    monkeypatch.setenv("SOLARIS_MAP_SOURCE", str(source))
    second_run = run_export(None, output)
    assert second_run.returncode == 0, second_run.stderr
    assert snapshot(output) == first
    assert set(tmp_path.iterdir()) == {source, output}


def test_missing_source_leaves_no_output(source, tmp_path):
    (source / "V1.0" / "travel_config_V1.0.json").unlink()
    output = tmp_path / "unused" / "output"
    result = run_export(source, output)
    assert result.returncode != 0
    assert "missing source file: V1.0/travel_config_V1.0.json" in result.stderr
    assert set(tmp_path.iterdir()) == {source}


@pytest.mark.parametrize(
    ("section", "field", "value", "message"),
    [
        ("nodes", "kuro_id", "ka", "duplicate kuro_id"),
        ("nodes", "stitched_x", float("inf"), "stitched_x must be a finite number"),
        ("edges", "to", "missing", "unknown edge endpoint"),
        ("edges", "world_minutes", 0, "world_minutes must be a positive finite number"),
        ("edges", "world_minutes", -1, "world_minutes must be a positive finite number"),
        ("edges", "world_minutes", float("nan"), "world_minutes must be a positive finite number"),
        ("edges", "world_minutes", True, "world_minutes must be a positive finite number"),
        ("nodes", "kuro_id", "kc", "different kuro_id sets"),
        ("edges", "to", "A", "different edge topology"),
    ],
)
def test_invalid_graph_preserves_existing_output(source, tmp_path, section, field, value, message):
    output = tmp_path / "output"
    output.mkdir()
    (output / "marker").write_bytes(b"previous release")
    path = source / "V2.0" / "总表.json"
    master = read_json(path)
    master[section][-1][field] = value
    write_json(path, master)

    result = run_export(source, output, "--strict-same-topology")
    assert result.returncode != 0
    assert message in result.stderr
    assert snapshot(output) == {"marker": b"previous release"}
    assert set(tmp_path.iterdir()) == {source, output}


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [("version", "V1.0", "travel_config version mismatch"),
     ("world_units_per_meter", 100 / 3, "world_units_per_meter must be 100")],
)
def test_travel_config_matches_its_directory(source, tmp_path, field, value, message):
    path = source / "V2.0" / "travel_config_V2.0.json"
    write_json(path, {**read_json(path), field: value})
    output = tmp_path / "output"
    result = run_export(source, output)
    assert result.returncode != 0
    assert f"V2.0: {message}" in result.stderr
    assert not output.exists()


def test_placement_reference_must_exist(source, tmp_path):
    path = source / "拼接定稿" / "placement.json"
    placement = read_json(path)
    placement["scenes"][0]["image_file"] = "overlays/missing/0_0.png"
    write_json(path, placement)
    output = tmp_path / "output"
    result = run_export(source, output, "--check-only")
    assert result.returncode != 0
    assert "unknown resource 'overlays/missing/0_0.png'" in result.stderr
    assert not output.exists()


def test_check_only_does_not_write(source, tmp_path):
    output = tmp_path / "unused" / "output"
    result = run_export(source, output, "--check-only")
    assert result.returncode == 0, result.stderr
    assert set(tmp_path.iterdir()) == {source}


def test_failed_publication_restores_previous_output(source, tmp_path, monkeypatch):
    output = tmp_path / "output"
    output.mkdir()
    (output / "marker").write_bytes(b"previous release")
    rename = Path.rename

    def fail_install(path, target):
        if path.name == "maps" and target == output:
            raise OSError("simulated directory rename failure")
        return rename(path, target)

    monkeypatch.setattr(Path, "rename", fail_install)
    with pytest.raises(OSError, match="simulated directory rename failure"):
        export_map.export_map(source, output)
    assert snapshot(output) == {"marker": b"previous release"}
    assert set(tmp_path.iterdir()) == {source, output}


def test_committed_map_manifest_matches_assets():
    maps = ROOT / "maps"
    manifest = read_json(maps / "manifest.json")
    assert manifest["manifest_version"] == 1
    assert manifest["default_version"] == "V1.0"
    assert manifest["supported_versions"] == list(VERSIONS)
    assert set(manifest["versions"]) == set(VERSIONS)
    assert set(manifest["shared"]) == {"places.json", "placement.json", "tiles", "overlays"}

    expected_paths = {"manifest.json"}

    def verify_file(info, relative):
        expected_paths.add(relative)
        assert info["path"] == relative
        data = (maps / relative).read_bytes()
        assert info["size"] == len(data)
        assert info["sha256"] == hashlib.sha256(data).hexdigest()
        return json.loads(data)

    for version, minutes in zip(VERSIONS, (43, 15)):
        info = manifest["versions"][version]
        assert set(info["files"]) == {"master.json", "travel_config.json"}
        master = verify_file(info["files"]["master.json"], f"{version}/master.json")
        config = verify_file(info["files"]["travel_config.json"], f"{version}/travel_config.json")
        assert config["version"] == version
        assert info["world_units_per_meter"] == config["world_units_per_meter"]
        assert info["schema_version"] == master["metadata"]["schema_version"] == "v3"
        assert info["node_count"] == len(master["nodes"]) == 321
        assert info["edge_count"] == len(master["edges"]) == 411
        assert [edge["world_minutes"] for edge in master["edges"] if edge["id"] == "CE-026"] == [minutes]

    for file_name in ("places.json", "placement.json"):
        verify_file(manifest["shared"][file_name], f"shared/{file_name}")
    for name, count, suffix in (("tiles", 1616, ".jpg"), ("overlays", 278, ".png")):
        info = manifest["shared"][name]
        assert info["path"] == f"shared/{name}"
        files = snapshot(maps / info["path"])
        assert info["file_count"] == len(files) == count
        assert info["total_size"] == sum(map(len, files.values()))
        lines = []
        for relative, data in sorted(files.items()):
            assert relative.endswith(suffix)
            expected_paths.add(f"shared/{name}/{relative}")
            lines.append(f"{relative}:{len(data)}:{hashlib.sha256(data).hexdigest()}\n")
        assert info["sha256"] == hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()

    assert {path.relative_to(maps).as_posix() for path in maps.rglob("*") if path.is_file()} == expected_paths
