/** The stitch export uses a top-left origin and canvas pixels at native resolution. */
export function projectWorld(meta, scene, x, y) {
  const [offsetX, offsetY] = scene?.offset_px ?? [0, 0];
  const [originX, originY] = meta.origin_global_px;
  return [
    (x / meta.world_per_tile + 1) * meta.tile_px + offsetX - originX,
    y / meta.world_per_tile * meta.tile_px + offsetY - originY,
  ];
}

export const intersects = (a, b) => a[0] < b[2] && a[2] > b[0] && a[1] < b[3] && a[3] > b[1];

export function visibleTiles(meta, inventory, bounds, scale) {
  const levels = Object.keys(inventory).map(Number).sort((a, b) => a - b);
  if (!levels.length) return [];
  const native = meta.pyramid.levels - 1;
  const ideal = native + Math.log2(scale);
  const z = levels.reduce((closest, level) => Math.abs(level - ideal) <= Math.abs(closest - ideal) ? level : closest);
  const size = meta.pyramid.slice * 2 ** (native - z);
  return inventory[z].flatMap(([x, y]) => {
    const box = [x * size, y * size, (x + 1) * size, (y + 1) * size];
    return intersects(bounds, box) ? [{ path: `${z}/${x}/${y}.jpg`, box }] : [];
  });
}

export function labelLevel(meta, scale) {
  const zoom = (meta.pyramid.levels - 1) + Math.log2(scale);
  return scale >= 2 ? 3 : zoom >= 1 ? 2 : 1;
}

export function createMapModel(catalog) {
  const { meta, scenes } = catalog.placement;
  const sceneByState = new Map(scenes.map((scene) => [scene.state_id, scene]));
  const point = (item) => Number.isFinite(item.stitched_x) && Number.isFinite(item.stitched_y)
    ? [item.stitched_x, item.stitched_y]
    : projectWorld(meta, sceneByState.get(item.state_id), item.world_x, item.world_y);
  const panels = new Map([["", { name: "主地图", bounds: [0, 0, ...meta.canvas_px] }]]);
  for (const scene of scenes) {
    if (scene.panel_canvas_box_px) {
      panels.set(String(scene.state_id), { name: scene.name, bounds: scene.panel_canvas_box_px });
    }
  }
  return {
    ...catalog, meta, point, panels, sceneByState,
    beaconsById: new Map(catalog.beacons.map((node) => [node.kuro_id, node])),
    edgesById: new Map(catalog.edges.map((edge) => [edge.edge_id, edge])),
  };
}

export function viewIncludes(panel, item) {
  return !panel || String(item.state_id) === panel;
}

export function panelFor(model, item) {
  const key = String(item.state_id);
  return model.panels.has(key) ? key : "";
}

export function floorFor(beacon) {
  if (beacon.floor_id || (beacon.level && beacon.level !== "0")) {
    return `${beacon.state_id}:floor:${beacon.level}:${beacon.floor_id}`;
  }
  return beacon.is_antigravity ? `${beacon.state_id}:gravity:${beacon.gravity_type}` : "";
}

function overlayFloor(layer) {
  return floorFor({ ...layer, is_antigravity: layer.kind === "gravity" });
}

export function floorOptions(model, panel) {
  const choices = new Map([["", "地表"], ["*", "全部楼层"]]);
  for (const layer of model.imagery.overlays) {
    if (layer.kind !== "surface" && viewIncludes(panel, layer)) {
      choices.set(overlayFloor(layer), `${model.sceneByState.get(layer.state_id)?.name ?? ""} · ${layer.label}`);
    }
  }
  for (const beacon of model.beacons) {
    const key = floorFor(beacon);
    if (key && viewIncludes(panel, beacon) && !choices.has(key)) choices.set(key, beacon.layer || beacon.level);
  }
  return choices;
}

export function beaconsInView(model, panel, floor) {
  return model.beacons.filter((node) => viewIncludes(panel, node) && (floor === "*" || floorFor(node) === floor));
}

export function visibleOverlays(model, panel, floor, bounds) {
  return model.imagery.overlays.flatMap((layer) => {
    if (!viewIncludes(panel, layer)) return [];
    const show = layer.kind === "surface" ? layer.default_on : floor === "*" || floor === overlayFloor(layer);
    return show ? layer.images.filter(({ box }) => intersects(bounds, box))
      .map((image) => ({ ...image, order: layer.kind === "surface" ? 1 : 2 })) : [];
  });
}

export function searchMap(model, query) {
  const needle = query.trim().toLocaleLowerCase();
  if (!needle) return [];
  const groups = [
    ["beacon", model.beacons, (node) => [node.display_name, node.kuro_id, node.id, node.unit, node.area_l2, node.area_l3]],
    ["place", model.places, (place) => [place.name, place.parent_name, place.unit, place.map_group]],
    ["region", model.regions, (region) => [region.unit, ...region.area_names]],
  ];
  const matches = [];
  for (const [kind, items, fields] of groups) {
    for (const item of items) {
      const values = fields(item).filter(Boolean).map((value) => value.toLocaleLowerCase());
      if (!values.some((value) => value.includes(needle))) continue;
      const rank = values[0] === needle || (kind === "beacon" && values[1] === needle) ? 0
        : values[0].startsWith(needle) ? 1 : 2;
      matches.push({ kind, item, rank });
    }
  }
  return matches.sort((a, b) => a.rank - b.rank);
}

function edgeParts(model, edge, from, to) {
  const fromPoint = model.point(from);
  const toPoint = model.point(to);
  const world = (node, x, y) => projectWorld(model.meta, model.sceneByState.get(node.state_id), x, y);
  const local = (node, points) => {
    const [x, y] = world(node, node.world_x, node.world_y);
    return points.map(([px, py]) => [x + px - node.px_x, y + py - node.px_y]);
  };
  if (edge?.approach_waypoints_px) {
    const { origin, destination } = edge.approach_waypoints_px;
    return [[fromPoint, ...local(from, origin)], [...local(to, destination), toPoint]];
  }
  const middle = edge?.waypoints_world?.length
    ? edge.waypoints_world.map(([x, y]) => world(from, x, y))
    : edge?.waypoints_px?.length ? local(from, edge.waypoints_px) : [];
  return [[fromPoint, ...middle, toPoint]];
}

export function routeSegments(model, route) {
  return (route?.steps ?? []).flatMap((step) => {
    const from = model.beaconsById.get(step.from_id);
    const to = model.beaconsById.get(step.to_id);
    if (!from || !to) return [];
    const edge = model.edgesById.get(step.edge_id);
    const reversed = edge?.from_id === to.kuro_id;
    const parts = reversed ? edgeParts(model, edge, to, from).reverse().map((part) => part.reverse())
      : edgeParts(model, edge, from, to);
    return [{ ...step, from, to, parts, crossRegion: from.unit !== to.unit }];
  });
}

export function mapStatusView(status) {
  return {
    version: status?.active_version ?? status?.requested_version ?? "—",
    ready: status?.ready === true,
    error: status?.ready === false ? status.error_message || "地图暂不可用" : "",
  };
}

export function moveState(snapshot, result) {
  const world = { ...result.world_state, world_time_iso: result.world_time ?? result.world_state.world_time_iso };
  const byId = new Map(snapshot.characters.map((entry) => [entry.id, entry]));
  const present = result.present_characters ?? [];
  for (const entry of present) {
    const old = byId.get(entry.id);
    byId.set(entry.id, { ...old, ...entry, visual: { ...old?.visual, ...entry.visual } });
  }
  return {
    world, characters: [...byId.values()],
    presence: { locationId: world.player_location_id, ids: present.map(({ id }) => id) },
    journey: { id: result.journey_id, minutes: result.total_minutes, version: result.map_version, steps: result.steps },
  };
}
