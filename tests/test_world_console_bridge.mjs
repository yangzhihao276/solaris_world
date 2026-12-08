import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { runInNewContext } from "node:vm";

const calls = [];
const get = new Map();
const post = new Map();
let readyCalls = 0;
globalThis.location = { search: "" };
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
globalThis.window = {
  AstrBotPluginPage: {
    async ready() { readyCalls += 1; },
    apiGet(endpoint, params) {
      calls.push(["GET", endpoint, params]);
      return get.get(endpoint)();
    },
    apiPost(endpoint, body) {
      calls.push(["POST", endpoint, body]);
      return post.get(endpoint)();
    },
  },
};

const { apiGet, apiPost, isMockMode } = await import("../views/world_console/js/api.js");
const store = await import("../views/world_console/js/store.js");

test("宿主直接返回的清单和首屏 DTO 能完成首次连接", async () => {
  const manifest = { panels: [{ id: "map", order: 0 }] };
  const bootstrap = {
    world_state: { player_location_id: "harbor", tick_count: 5 },
    regions: [{ id: "coast" }],
    locations: [{ id: "harbor", region_id: "coast" }],
  };
  get.set("console/manifest", () => manifest);
  get.set("console/bootstrap", () => bootstrap);

  assert.equal(isMockMode(), false);
  const state = await store.bootstrap();
  assert.equal(state.phase, "ready");
  assert.equal(state.error, null);
  assert.equal(state.manifest, manifest);
  assert.equal(state.world_state, bootstrap.world_state);
  assert.equal(state.activePanel.id, "map");
  assert.equal(state.currentLocation.id, "harbor");
  assert.equal(state.currentRegion.id, "coast");
  assert.equal(readyCalls, 1);
  assert.deepEqual(calls.slice(0, 2), [
    ["GET", "console/manifest", undefined],
    ["GET", "console/bootstrap", undefined],
  ]);
});

test("裸 DTO 保留业务状态、诊断结果和 GET/POST 入参", async () => {
  const endpoint = "console/mod/content_compiler/drafts";
  const query = { status: "pending" };
  const drafts = { items: [{ id: "draft-1", status: "pending" }], total: 1 };
  get.set(endpoint, () => drafts);
  assert.equal(await apiGet(endpoint, query), drafts);
  assert.deepEqual(calls.at(-1), ["GET", endpoint, query]);

  const probe = "console/debug/llm/test";
  const body = { purpose: "world_director" };
  const outcome = { ok: false, provider_id: "", latency_ms: 0, sample_preview: "", detail_zh: "探测失败" };
  post.set(probe, () => outcome);
  assert.equal(await apiPost(probe, body), outcome);
  assert.deepEqual(calls.at(-1), ["POST", probe, body]);

  get.set(endpoint, () => JSON.stringify({ status: "pending", data: { id: "draft-1" } }));
  assert.deepEqual(await apiGet(endpoint), { status: "pending", data: { id: "draft-1" } });
});

const dto = { world_state: { tick_count: 12 } };
const success = { status: "ok", data: dto };

for (const [label, response] of [
  ["插件信封", () => success],
  ["外层 SDK 信封", () => ({ status: 200, data: success })],
  ["JSON 字符串信封", () => JSON.stringify(success)],
  ["外层 SDK 的 JSON 字符串信封", () => ({ data: JSON.stringify(success) })],
  ["Fetch Response", () => Response.json(success)],
]) {
  test(`继续支持${label}`, async () => {
    const endpoint = "console/bootstrap";
    get.set(endpoint, response);
    assert.deepEqual(await apiGet(endpoint), dto);
  });
}

const denied = {
  status: "error",
  code: "DEBUG_MODE_REQUIRED",
  message: "请先开启开发者调试模式",
};

for (const [label, response, httpStatus] of [
  ["直接业务错误", () => denied, null],
  ["已解包的业务错误", () => ({ code: denied.code, message: denied.message }), null],
  ["内层业务错误", () => ({ status: 200, data: JSON.stringify(denied) }), null],
  ["外层 HTTP 错误", () => ({ statusCode: "403", data: denied }), 403],
  ["内层 HTTP 错误", () => ({ status: "ok", data: { http_status: 403, ...denied } }), 403],
  ["SDK 错误对象", () => ({ response: { status: 403, data: denied } }), 403],
  ["非成功 Fetch Response", () => Response.json(denied, { status: 403 }), 403],
  ["SDK Promise reject", () => Promise.reject({ response: { status: 403, data: denied } }), 403],
]) {
  test(`${label}保留错误码、提示及可用的 HTTP 状态`, async () => {
    const endpoint = "console/debug/llm/test";
    post.set(endpoint, response);
    await assert.rejects(apiPost(endpoint), (error) => {
      assert.ok(error instanceof Error);
      assert.equal(error.status, "error");
      assert.equal(error.http_status, httpStatus);
      assert.equal(error.code, denied.code);
      assert.equal(error.message, denied.message);
      return true;
    });
  });
}

test("SDK Error 的公开提示、业务码与 HTTP 状态可分别恢复", async () => {
  const asset = "console/assets/get";
  const assetHint = "素材名称无效";
  for (const [error, status, code] of [
    [Object.assign(new Error("SDK failure"), { error: assetHint }), null, "BRIDGE_REQUEST_FAILED"],
    [Object.assign(new Error("SDK failure"), { error: assetHint, code: "INVALID_ASSET_NAME" }), null, "INVALID_ASSET_NAME"],
    [Object.assign(new Error("SDK failure"), { error: assetHint, statusCode: "400" }), 400, "HTTP_400"],
    [Object.assign(new Error("SDK failure"), {
      error: assetHint, code: "INVALID_ASSET_NAME", response: { status: 400 },
    }), 400, "INVALID_ASSET_NAME"],
  ]) {
    get.set(asset, () => Promise.reject(error));
    await assert.rejects(apiGet(asset, {}), {
      name: "Error", status: "error", http_status: status, code, message: assetHint,
    });
  }

  const tick = "console/mod/director/tick";
  post.set(tick, () => Promise.reject(new Error("模型的 JSON 结果未通过字段校验")));
  await assert.rejects(apiPost(tick, {}), {
    code: "BRIDGE_REQUEST_FAILED", http_status: null, message: "模型的 JSON 结果未通过字段校验",
  });
});

test("未知 SDK 文本即使含中文或公开提示片段也使用安全回退", async () => {
  const endpoint = "console/assets/get";
  const privateText = "素材名称无效：上游返回私有路径 C:/private";
  for (const [error, status, code, message] of [
    [Object.assign(new Error("SDK failure"), { error: privateText }), null,
      "BRIDGE_REQUEST_FAILED", "无法完成请求，请检查连接后重试"],
    [new Error(`HTTP 400 ${privateText}`), 400, "HTTP_400", "请求失败（HTTP 400），请稍后重试"],
    [Object.assign(runInNewContext("new Error(text)", { text: privateText }), {
      code: "ERR_NETWORK", status: 403,
    }), 403, "HTTP_403", "当前操作不可用或未获授权，请检查权限和调试模式"],
  ]) {
    get.set(endpoint, () => Promise.reject(error));
    await assert.rejects(apiGet(endpoint), { code, http_status: status, message });
  }
});

test("缺失、畸形响应仍失败，HTTP 401 保留登录失效提示", async () => {
  const endpoint = "console/manifest";
  for (const invalid of [undefined, null, [], "{invalid json", new Error("SDK failure")]) {
    get.set(endpoint, () => invalid);
    await assert.rejects(apiGet(endpoint), { code: "BRIDGE_REQUEST_FAILED", http_status: null });
  }
  get.set(endpoint, () => new Response("cannot expose host error", { status: 401 }));
  await assert.rejects(apiGet(endpoint), {
    code: "HTTP_401",
    http_status: 401,
    message: "登录已失效，请刷新 AstrBot 后台后重试",
  });
});

test("入口模块加载失败时退出同步状态，成功加载时不触碰占位页", async () => {
  const html = readFileSync(new URL("../views/world_console/index.html", import.meta.url), "utf8");
  const entry = html.match(/<script type="module">([\s\S]*?)<\/script>/)?.[1];
  assert.ok(entry, "HTML 入口须处理模块加载失败");
  assert.match(entry, /import\("\.\/js\/shell\.js"\)/);
  const evaluate = entry.replace('import("./js/shell.js")', "loadShell()");
  const heading = { textContent: "正在同步世界信号" };
  const changes = [];
  const skeleton = {
    classList: { remove: (value) => changes.push(value) },
    querySelector: (selector) => ({ h1: heading, ".placeholder-copy": { append: (p) => changes.push(p.textContent) } })[selector],
    querySelectorAll: () => [{ remove: () => changes.push("line removed") }],
  };
  const root = {
    querySelector: (selector) => selector === ".shell-skeleton" ? skeleton : null,
    setAttribute: (key, value) => changes.push([key, value]),
  };
  const document = { getElementById: (id) => id === "panel-root" ? root : null, createElement: () => ({}) };

  await runInNewContext(evaluate, { document, loadShell: async () => {} });
  assert.deepEqual(changes, []);
  await runInNewContext(evaluate, { document, loadShell: async () => { throw new Error("module unavailable"); } });
  assert.equal(heading.textContent, "控制台脚本未能加载");
  assert.deepEqual(changes, ["shell-skeleton", "line removed", "请刷新 AstrBot 后台页面后重试。", ["aria-busy", "false"]]);
});

test("离线示例仍能返回清单并保留业务拒绝", async () => {
  globalThis.location.search = "?mock=1";
  // 离线开关在模块加载时决定，因此加载独立模块实例。
  const preview = await import("../views/world_console/js/api.js?mock");
  globalThis.location.search = "";
  assert.equal(preview.isMockMode(), true);
  assert.ok((await preview.apiGet("console/manifest")).panels.length > 0);
  await assert.rejects(preview.apiGet("console/debug/logs"), { code: "DEBUG_MODE_REQUIRED", http_status: 403 });
});

test("离线设置可热保存模型单步超时并校验范围", async () => {
  globalThis.location.search = "?mock=1";
  const preview = await import("../views/world_console/js/api.js?mock-llm-timeout");
  globalThis.location.search = "";
  const read = async () => (await preview.apiGet("console/settings")).world_state.llm_timeout_seconds;
  const save = (value) => preview.apiPost("console/settings/save", { world_settings: { llm_timeout_seconds: value } });

  assert.equal(await read(), 120);
  for (const value of [15, 600, 180]) {
    assert.equal((await save(value)).world_state.llm_timeout_seconds, value);
  }
  for (const value of [0, -1, 9999, 120.5, "180", true]) {
    await assert.rejects(save(value), { code: "INVALID_SETTINGS", http_status: 400 });
  }
  assert.equal(await read(), 180);
});
