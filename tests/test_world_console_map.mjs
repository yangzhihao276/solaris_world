import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import {
  beaconsInView, createMapModel, floorFor, floorOptions, labelLevel, mapStatusView, moveState,
  panelFor, projectWorld, routeSegments, searchMap, visibleOverlays, visibleTiles,
} from "../views/world_console/js/map_model.js";

const json = (file) => JSON.parse(readFileSync(new URL(file, import.meta.url), "utf8"));
const placement = json("../maps/shared/placement.json");
const places = json("../maps/shared/places.json").labels;
const master = json("../maps/V1.0/master.json");
const { meta, scenes } = placement;
const beacons = master.nodes.map((node) => ({ ...node, display_name: node.area_l3 || node.area_l2 }));
const byInternalId = new Map(beacons.map((node) => [node.id, node.kuro_id]));
const edges = master.edges.map((edge) => ({
  ...edge, edge_id: edge.id, from_id: byInternalId.get(edge.from), to_id: byInternalId.get(edge.to),
}));
const tiles = Object.fromEntries(readdirSync(new URL("../maps/shared/tiles/", import.meta.url)).map((z) => {
  const directory = new URL(`../maps/shared/tiles/${z}/`, import.meta.url);
  return [z, readdirSync(directory).flatMap((x) => readdirSync(new URL(x + "/", directory))
    .map((name) => [Number(x), Number(name.slice(0, -4))]))];
}));
const overlays = [
  { state_id: 906, kind: "surface", default_on: true, images: [{ path: "906_panel/17_3.png", box: [8704, 1536, 9216, 2048] }] },
  { state_id: 906, kind: "floor", level: "-1/30", floor_id: "30", label: "广场区",
    images: [{ path: "906_floor_-1_30/19_6.png", box: [9728, 3072, 10240, 3584] }] },
  { state_id: 903, kind: "gravity", gravity_type: 2, label: "反重力", images: [] },
];
const model = createMapModel({
  placement, beacons, edges, places, imagery: { tiles, overlays },
  regions: [...new Set(beacons.map(({ unit }) => unit))].map((unit) => ({ unit, area_names: [] })),
});

test("全图信标与地名和原始拼接投影一致，纵轴无附加瓦片偏移", () => {
  for (const item of [...beacons, ...places]) {
    const scene = scenes.find(({ state_id }) => state_id === item.state_id);
    const [x, y] = projectWorld(meta, scene, item.world_x, item.world_y);
    assert.ok(Math.abs(x - item.stitched_x) <= .051 && Math.abs(y - item.stitched_y) <= .051, item.kuro_id ?? item.name);
  }
  assert.deepEqual(projectWorld(meta, scenes[0], 0, 0), [6656, 7168]);
  assert.deepEqual([labelLevel(meta, .05), labelLevel(meta, .15), labelLevel(meta, 2)], [1, 2, 3]);
});

test("稀疏瓦片按视口选取，原生级和总览对齐", () => {
  assert.deepEqual(visibleTiles(meta, tiles, [0, 0, 4096, 4096], 1 / 16),
    [{ path: "0/0/0.jpg", box: [0, 0, 4096, 4096] }]);
  assert.deepEqual(visibleTiles(meta, tiles, [768, 6656, 1024, 6912], 1),
    [{ path: "4/3/26.jpg", box: [768, 6656, 1024, 6912] }]);
  assert.deepEqual(visibleTiles(meta, tiles, [0, 0, 256, 256], 1), []);
});

test("独立面板、楼层和反重力依据目录筛选，叠加层沿用拼接盒", () => {
  const scene = scenes.find(({ panel_canvas_box_px }) => panel_canvas_box_px);
  const panel = String(scene.state_id);
  const underground = beacons.find((node) => node.state_id === scene.state_id && node.level === "-1/30");
  const floor = floorFor(underground);
  assert.equal(panelFor(model, underground), panel);
  assert.deepEqual(model.panels.get(panel), { name: scene.name, bounds: scene.panel_canvas_box_px });
  assert.equal(floorOptions(model, panel).get(floor), scene.name + " · 广场区");
  assert.ok(beaconsInView(model, panel, floor).includes(underground));
  assert.ok(beaconsInView(model, panel, "*").every(({ state_id }) => state_id === scene.state_id));
  assert.ok(!beaconsInView(model, panel, "").includes(underground));
  const anti = beacons.find(({ is_antigravity }) => is_antigravity);
  assert.ok(beaconsInView(model, "", floorFor(anti)).includes(anti));
  assert.deepEqual(visibleOverlays(model, panel, floor, [8700, 1500, 10500, 3700]),
    [{ ...overlays[0].images[0], order: 1 }, { ...overlays[1].images[0], order: 2 }]);
  assert.deepEqual(visibleOverlays(model, panel, "", [0, 0, 800, 800]), []);
});

test("信标 ID、名称、分区和地名均能搜索和定位", () => {
  const beacon = beacons.find(({ id }) => id === "CXS-XX-04");
  assert.equal(searchMap(model, beacon.kuro_id)[0].item, beacon);
  assert.ok(searchMap(model, beacon.display_name).some(({ item }) => item === beacon));
  assert.ok(searchMap(model, beacon.unit).some(({ kind }) => kind === "region"));
  const place = places.find(({ level }) => level === 3);
  assert.ok(searchMap(model, place.name).some(({ kind, item }) => kind === "place" && item === place));
});

test("路线整理保留普通折线、反向通行、楼层和中枢互传", () => {
  const edge = edges.find(({ edge_id }) => edge_id === "MZDB-E-002");
  const floor = edges.find(({ edge_id }) => edge_id === "JIN-E-104");
  const first = beacons.find(({ category }) => category === "中枢信标");
  const other = beacons.find(({ category, unit }) => category === "中枢信标" && unit !== first.unit);
  const [ordinary, reversed, change, transfer] = routeSegments(model, { steps: [
    { ...edge, kind: "explicit" }, { ...edge, from_id: edge.to_id, to_id: edge.from_id, kind: "explicit" },
    { ...floor, kind: "floor_change" }, { from_id: first.kuro_id, to_id: other.kuro_id, kind: "hub_teleport" },
  ] });
  assert.deepEqual(ordinary.parts[0][0], model.point(ordinary.from));
  assert.equal(ordinary.parts[0].length, edge.waypoints_px.length + 2);
  assert.ok(Math.abs(ordinary.parts[0][1][0] - 1512.9) <= .051);
  assert.deepEqual(reversed.parts[0], [...ordinary.parts[0]].reverse());
  assert.equal(change.kind, "floor_change");
  assert.ok(transfer.crossRegion && transfer.parts[0].length === 2);
});

test("版本和故障视图由 map_status 决定，移动用同一次提交刷新时钟与在场角色", () => {
  assert.deepEqual(mapStatusView({ ready: true, active_version: "V2.0" }), { version: "V2.0", ready: true, error: "" });
  assert.deepEqual(mapStatusView({ ready: false, requested_version: "V9.0", error_message: "地图目录损坏" }),
    { version: "V9.0", ready: false, error: "地图目录损坏" });
  const role = { id: "role", current_location_id: "a", personality: "安静", visual: { halo_mode: "always" } };
  const update = moveState({ characters: [role] }, {
    world_state: { player_location_id: "b", world_time_iso: "2030-01-01T00:00:00+08:00" },
    world_time: "2030-01-01T00:05:00+08:00", journey_id: "journey", map_version: "V2.0", total_minutes: 5, steps: [],
    present_characters: [{ id: "role", current_location_id: "b", visual: { avatar_url: "asset://picture" } }],
  });
  assert.deepEqual(update.journey, { id: "journey", version: "V2.0", minutes: 5, steps: [] });
  assert.equal(update.world.world_time_iso, "2030-01-01T00:05:00+08:00");
  assert.equal(update.world.player_location_id, "b");
  assert.deepEqual(update.presence, { locationId: "b", ids: ["role"] });
  assert.equal(update.characters[0].personality, role.personality);
  assert.equal(update.characters[0].visual.halo_mode, "always");
});

test("全前端不保留旧地点、旧大区 ID 或旧地图编辑操作", () => {
  const root = new URL("../views/world_console/", import.meta.url);
  const oldIds = /\b(?:jinzhou(?:_(?:hub|city_hall|panhua|safehouse|beacon|watchridge|tacet_hollow))?|black_shores(?:_(?:beacon|greenhouse|relay|watchtower|silent_reef))?|harbor|lookout|relay|rift)\b/;
  for (const entry of readdirSync(root, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const text = readFileSync(entry.parentPath + "/" + entry.name, "utf8");
    assert.doesNotMatch(text, oldIds, entry.name);
    assert.doesNotMatch(text, /上传底图|拖拽编辑节点|自动舒展排版|相邻节点 ID/, entry.name);
  }
});
