"""P5 regression coverage at the AstrBot web-handler boundary."""

import base64
import json
import sys
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

import main
from kernel.assets import MIB, AssetStore, base64_length


pytestmark = pytest.mark.asyncio
MAPS = Path(__file__).resolve().parents[1] / "maps"
PNG = b"\x89PNG\r\n\x1a\n"


class Host:
    def __init__(self):
        self.registered_web_apis = []

    def register_web_api(self, path, handler, methods, description):
        self.registered_web_apis.append((path, handler, methods, description))

    def handler(self, method, endpoint):
        path = f"/{main.PLUGIN_NAME}/console/{endpoint}"
        handler, = [fn for route, fn, methods, _ in self.registered_web_apis if route == path and method in methods]
        return handler


@asynccontextmanager
async def plugin_world(tmp_path, config=None, **kwargs):
    instance = main.SolarisWorldPlugin(Host(), {"auto_start_heartbeat": False, **(config or {})}, data_root=tmp_path, **kwargs)
    try:
        await instance.initialize()
        yield instance
    finally:
        await instance.terminate()


async def request(plugin, monkeypatch, method, endpoint, *, query=None, body=None, raw=b"", headers=None):
    req = SimpleNamespace(query=query or {}, headers=headers or {}, body=AsyncMock(return_value=raw),
                          json=AsyncMock(return_value=body))
    monkeypatch.setattr(main, "request", req)
    response = await plugin.context.handler(method, endpoint)()
    return response.status_code, json.loads(response.body)


@pytest.mark.parametrize(("config", "expected"), [({}, 50), ({"max_upload_size_mb": None}, 50),
    ({"max_upload_size_mb": -1}, 50), ({"max_upload_size_mb": "2"}, 50),
    ({"max_upload_size_mb": True}, 50), ({"max_upload_size_mb": 1}, 1),
    ({"max_upload_size_mb": 120}, 120), ({"max_upload_size_mb": 0}, 0)])
async def test_upload_limit_resolves_and_aligns_astrbot_http(tmp_path, monkeypatch, config, expected):
    old = (("/api/other", 42),)
    dashboard = SimpleNamespace(_BODY_LIMIT_OVERRIDES=old)
    monkeypatch.setitem(sys.modules, "astrbot.dashboard.server", dashboard)
    warning = Mock()
    monkeypatch.setattr(main.StructuredLogger, "warning", warning)
    async with plugin_world(tmp_path, config) as plugin:
        assert plugin.max_upload_size_mb == expected
        assert plugin.assets.max_upload_bytes == (expected * MIB or None)
        assert AssetStore(tmp_path).max_upload_bytes == 50 * MIB
        expected_transport = base64_length(expected * MIB) + 64 * 1024 if expected else float("inf")
        assert dashboard._BODY_LIMIT_OVERRIDES[:2] == tuple(
            (prefix + main._UPLOAD_PATH, expected_transport) for prefix in ("/api/plug", "/api/v1/plugins/extensions")
        )
        assert dashboard._BODY_LIMIT_OVERRIDES[2:] == old
        if config.get("max_upload_size_mb") in (-1, "2") or config.get("max_upload_size_mb") is True:
            assert any(call.args[1] == "upload.limit.invalid" and "50 MiB" in call.args[2] for call in warning.call_args_list)
        if expected:
            status, error = await request(plugin, monkeypatch, "POST", "assets/upload",
                headers={"content-length": str(int(expected_transport) + 1)})
            assert (status, error["code"]) == (413, "UPLOAD_BODY_TOO_LARGE")
            main.request.body.assert_not_awaited()
    assert dashboard._BODY_LIMIT_OVERRIDES == old


@pytest.mark.parametrize(("limit", "expected"), [(1, 400), (8, 200), (0, 200)])
async def test_upload_through_registered_route_and_read_after_limit_reduction(tmp_path, monkeypatch, limit, expected):
    image = PNG + bytes(5 * MIB + 1 - len(PNG))
    body = {"filename": "头像.png", "mime_type": "image/png", "data_base64": base64.b64encode(image).decode()}
    async with plugin_world(tmp_path, {"max_upload_size_mb": limit}) as plugin:
        status, result = await request(plugin, monkeypatch, "POST", "assets/upload", body=body)
        assert status == expected
        if limit == 1:
            assert "1 MiB" in result["message"]
            status, error = await request(plugin, monkeypatch, "POST", "assets/upload", raw=json.dumps(body).encode())
            assert (status, error["code"]) == (413, "UPLOAD_BODY_TOO_LARGE")
        else:
            name = result["data"]["asset_name"]
            assert AssetStore(plugin.data_dir, max_upload_bytes=1).get(name)["size_bytes"] == len(image)


@pytest.mark.parametrize("streaming", [False, True], ids=["host-response", "path-only-file-response"])
async def test_real_images_and_safe_rejections(tmp_path, monkeypatch, streaming):
    if streaming:
        def path_only_response(path, *, content_type, headers):
            return SimpleNamespace(
                path=str(path), status_code=200, media_type=content_type,
                headers={"Content-Type": content_type, **headers},
            )

        monkeypatch.setattr(main, "file_response", path_only_response)

    async with plugin_world(tmp_path, {"max_upload_size_mb": 1}) as plugin:
        for kind, pattern, mime in (("tiles", "*/*/*.jpg", "image/jpeg"), ("overlays", "*/*.png", "image/png")):
            root = MAPS / "shared" / kind
            file = sorted(root.glob(pattern))[0]
            name = file.relative_to(root).as_posix()
            handler = plugin.context.handler("GET", f"map/{kind}/<path:path>")
            response = await handler(path=name)
            assert response.status_code == 200 and response.headers["Content-Type"] == mime
            image = Path(response.path).read_bytes()
            assert "max-age" in response.headers["Cache-Control"] and image == file.read_bytes()
            status, bridge = await request(plugin, monkeypatch, "GET", "map/image", query={"kind": kind, "path": name})
            assert status == 200 and bridge["data"]["mime_type"] == mime
            assert base64.b64decode(bridge["data"]["data_base64"], validate=True) == image
            for path in ("../outside.png", "%2e%2e/outside.png", "%252e%252e/outside.png", "/image.png",
                         "C:/image.png", "fake.txt", "missing.png"):
                assert (await handler(path=path)).status_code in (400, 403, 404)
        assert all(methods == ["GET"] for path, _, methods, _ in plugin.context.registered_web_apis if "<path:path>" in path)


async def test_symlink_escape(tmp_path):
    custom = tmp_path / "maps"
    tiles = custom / "shared" / "tiles"
    tiles.mkdir(parents=True)
    outside = tmp_path / "outside.png"
    outside.write_bytes(PNG)
    try:
        (tiles / "image.png").symlink_to(outside)
    except OSError as exc:
        if getattr(exc, "winerror", None) != 1314:
            raise
        # Windows may withhold file-symlink privileges. An NTFS directory junction
        # exercises the same resolve/is_relative_to boundary without elevation.
        import subprocess
        subprocess.run(["cmd", "/c", "mklink", "/J", str(tiles / "junction"), str(tmp_path)], check=True, capture_output=True)
        relative = "junction/outside.png"
    else:
        relative = "image.png"
    async with plugin_world(tmp_path / "data", maps_root=custom) as plugin:
        response = await plugin.context.handler("GET", "map/tiles/<path:path>")(path=relative)
        assert response.status_code == 403


@pytest.mark.parametrize("version", ["V1.0", "V2.0"])
async def test_map_catalog_preview_and_move_over_http(tmp_path, monkeypatch, version):
    async with plugin_world(tmp_path, {"map_version": version}) as plugin:
        async def get(endpoint, query=None):
            status, response = await request(plugin, monkeypatch, "GET", endpoint, query=query)
            assert status == 200, response
            return response["data"]

        bootstrap = await get("bootstrap")
        assert bootstrap["map_status"]["ready"] is True and bootstrap["map_status"]["active_version"] == version
        assert bootstrap["max_upload_bytes"] == 50 * MIB
        catalog = await get("map/catalog")
        assert catalog["map_status"] == bootstrap["map_status"]
        assert catalog["supported_versions"] == ["V1.0", "V2.0"]
        assert catalog["beacons"] and catalog["regions"] and catalog["places"]
        assert sum(len(rows) for rows in catalog["imagery"]["tiles"].values()) == 1616
        overlays = catalog["imagery"]["overlays"]
        assert sum(len(row["images"]) for row in overlays) == 278
        assert any(row["default_on"] and row["state_id"] == 906 for row in overlays)
        layer = next(row for row in overlays if row["id"] == "8_floor_-2_1")
        assert (layer["level"], layer["floor_id"], layer["images"][0]["box"]) == ("-2/1", "1", [7680, 8704, 8192, 9216])
        world = bootstrap["world_state"]
        origin = world["player_location_id"]
        destination = "1253813533603057664"
        route = await get("map/route", {"origin_id": origin, "destination_id": destination})
        assert route["steps"] and route["map_version"] == version
        status, response = await request(plugin, monkeypatch, "POST", "player/move", body={"location_id": destination})
        assert status == 200, response
        result = response["data"]
        expected_time = datetime.fromisoformat(world["world_time_iso"]) + timedelta(minutes=route["total_minutes"])
        assert result["world_state"]["player_location_id"] == destination
        assert datetime.fromisoformat(result["world_time"]) == expected_time
        assert result["steps"] == route["steps"] and result["map_version"] == version
        assert await plugin.db.get_journey(result["journey_id"]) is not None
