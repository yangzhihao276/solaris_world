(() => {
  "use strict";
  // 鉴权由宿主 SDK 处理，仅显式预览使用内存数据。
  const mock = new URLSearchParams(location.search).get("mock") === "1";
  async function getBridge() {
    if (mock) {
      const bridge = window.Solaris.mockBridge;
      await bridge.ready();
      return bridge;
    }
    const deadline = Date.now() + 6000;
    while (!window.AstrBotPluginPage && Date.now() < deadline) {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    if (!window.AstrBotPluginPage) {
      throw {
        status: "error",
        code: "BRIDGE_NOT_READY",
        message: "AstrBot Bridge SDK 未就绪，请从 AstrBot 后台插件页打开控制台",
      };
    }
    await window.AstrBotPluginPage.ready();
    return window.AstrBotPluginPage;
  }

  function readJson(value) {
    // 兼容 SDK 把 JSON 响应序列化成 err.body 或 err.message 字符串；普通文本原样返回。
    if (typeof value !== "string" || !value.trimStart().startsWith("{")) return value;
    try {
      return JSON.parse(value);
    } catch {
      return value;
    }
  }

  function readHttpStatus(value) {
    const status = typeof value === "string" && /^\d{3}$/.test(value) ? Number(value) : value;
    return Number.isInteger(status) && status >= 400 && status <= 599 ? status : null;
  }

  async function normalizeBridgeError(err) {
    const queue = [err];
    const seen = new Set();
    let backend = null;
    let httpStatus = null;
    let textStatus = null;
    for (let i = 0; i < queue.length && i < 32; i += 1) {
      const value = readJson(queue[i]);
      if (typeof value === "string") {
        // 兼容 SDK 只给出 HTTP 文本或附带 JSON 后缀的 Error.message，不回显原始文本。
        const match = value.match(
          /\b(?:HTTP(?:\/\d(?:\.\d)?)?\s+|status(?: code)?\s*[:=]?\s*)([45]\d\d)\b/i,
        );
        textStatus ??= readHttpStatus(match?.[1]);
        const jsonStart = value.indexOf("{");
        if (jsonStart > 0) queue.push(value.slice(jsonStart));
        continue;
      }
      if (!value || typeof value !== "object" || seen.has(value)) continue;
      seen.add(value);
      const status =
        readHttpStatus(value.http_status) ??
        readHttpStatus(value.status) ??
        readHttpStatus(value.statusCode) ??
        readHttpStatus(value.httpStatus) ??
        readHttpStatus(value.status_code);
      httpStatus ??= status;
      const hasBusinessFields =
        typeof value.code === "string" &&
        /^[A-Z][A-Z0-9_]*$/.test(value.code) &&
        typeof value.message === "string" &&
        /[㐀-鿿]/u.test(value.message);
      if (
        hasBusinessFields &&
        (value.status === "error" || !(value instanceof Error) || status !== null)
      ) {
        // 优先采用明确的后端错误包裹；无 status 时只识别带中文提示的 code/message。
        if (!backend || (backend.status !== "error" && value.status === "error")) backend = value;
      }
      if (isResponse(value)) {
        // SDK 若直接给 Fetch Response，克隆后尝试解析，不消费调用者持有的流。
        try {
          queue.push(await value.clone().json());
        } catch {
          /* 保留已提取的 HTTP 状态 */
        }
      } else {
        queue.push(value.body, value.data, value.response, value.error, value.message);
      }
    }
    const status =
      readHttpStatus(backend?.http_status) ??
      readHttpStatus(backend?.status) ??
      httpStatus ??
      textStatus;
    const code = backend?.code ?? (status ? `HTTP_${status}` : "BRIDGE_REQUEST_FAILED");
    const message =
      backend?.message ??
      (status === 401
        ? "登录已失效，请刷新 AstrBot 后台后重试"
        : status === 403
          ? "当前操作不可用或未获授权，请检查权限和调试模式"
          : status === 500
            ? "服务内部异常，请查看调试日志"
            : status !== null
              ? `请求失败（HTTP ${status}），请稍后重试`
              : "无法完成请求，请检查连接后重试");
    return Object.assign(new Error(message), { status: "error", http_status: status, code, message });
  }

  function isResponse(value) {
    // 宿主与插件页可能属于不同窗口，instanceof 会漏掉跨窗口的 Response。
    return (
      Object.prototype.toString.call(value) === "[object Response]" && typeof value.clone === "function"
    );
  }
  async function unwrap(resp) {
    if (isResponse(resp)) {
      if (!resp.ok) throw resp;
      resp = await resp.json();
    }
    // 支持直接回包及 SDK 的 {data: 统一包裹}，也允许外层 status 为 HTTP 数字。
    const res = readJson(resp);
    if (res?.status === "ok") return res.data;
    const inner = readJson(res?.data);
    if (inner?.status === "ok" && readHttpStatus(res?.status) === null) return inner.data;
    // 4.30.0-beta.2 的 PluginViewFrame 已取 response.data.data。
    if (res && typeof res === "object" && res.status === undefined && inner?.status !== "error") return res;
    throw res;
  }

  async function apiGet(endpoint, params = undefined) {
    try {
      if (!/^console\/(?:[\w-]+\/)*[\w-]+$/.test(endpoint))
        throw { code: "INVALID_ENDPOINT", message: "接口路径无效" };
      const bridge = await getBridge();
      return await unwrap(await bridge.apiGet(endpoint, params));
    } catch (err) {
      throw await normalizeBridgeError(err);
    }
  }

  async function apiPost(endpoint, body = {}) {
    try {
      if (!/^console\/(?:[\w-]+\/)*[\w-]+$/.test(endpoint))
        throw { code: "INVALID_ENDPOINT", message: "接口路径无效" };
      const bridge = await getBridge();
      return await unwrap(await bridge.apiPost(endpoint, body));
    } catch (err) {
      throw await normalizeBridgeError(err);
    }
  }

  // 路径令牌区分登录会话。令牌只参与摘要；无法确定身份时只缓存于本页内存。
  async function namespace() {
    const identity = mock ? "offline" : location.pathname.match(/\/_t\/([^/]+)/)?.[1];
    if (!identity || !globalThis.crypto?.subtle) return null;
    const bytes = await crypto.subtle.digest(
      "SHA-256",
      new TextEncoder().encode(location.origin + "/" + identity),
    );
    return (
      "solaris-world-" +
      Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, "0")).join("")
    );
  }
  const scope = namespace(),
    memory = new Map(),
    bindings = new WeakMap();
  const placeholder =
    "data:image/svg+xml," +
    encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 80 80"><rect width="80" height="80" fill="#273744"/><path d="M40 20 55 40 40 60 25 40Z" fill="none" stroke="#c0cbd2"/></svg>',
    );
  async function indexed(name, key, blob) {
    const db = await new Promise((resolve, reject) => {
      const open = indexedDB.open(name, 1);
      open.onupgradeneeded = () => open.result.createObjectStore("images");
      open.onsuccess = () => resolve(open.result);
      open.onerror = () => reject(open.error);
    });
    try {
      return await new Promise((resolve, reject) => {
        const tx = db.transaction("images", blob ? "readwrite" : "readonly");
        const table = tx.objectStore("images");
        const request = blob ? table.put(blob, key) : table.get(key);
        tx.oncomplete = () => resolve(request.result);
        tx.onabort = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
  }
  async function loadImage(key) {
    const name = await scope;
    let cache;
    if (name) {
      try {
        cache = await caches.open(name);
        const hit = await cache.match(key);
        if (hit) return await hit.blob();
      } catch {
        /* Cache API 不可用 */
      }
      try {
        const hit = await indexed(name, key);
        if (hit) return hit;
      } catch {
        /* 隐私窗口仍可读后端 */
      }
    }
    const { data_url } = await apiGet("console/assets/get", { name: key });
    const data = /^data:(image\/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/=]+)$/.exec(data_url);
    if (!data) throw new Error("素材数据无效");
    const blob = new Blob([Uint8Array.from(atob(data[2]), (c) => c.charCodeAt(0))], { type: data[1] });
    if (cache) {
      try {
        await cache.put(key, new Response(blob));
        return blob;
      } catch {
        /* 配额不足时尝试备用层 */
      }
    }
    if (name) {
      try {
        await indexed(name, key, blob);
      } catch {
        /* 本次仍可显示 */
      }
    }
    return blob;
  }
  function assetKey(ref) {
    return /^asset:\/\/([a-f0-9]{16}\.(?:jpg|jpeg|png|gif|webp))$/.exec(ref)?.[1];
  }
  async function resolveAssetUrl(ref) {
    const key = assetKey(ref);
    if (!key) {
      try {
        const url = new URL(ref);
        if (["http:", "https:"].includes(url.protocol)) return ref;
      } catch {}
      return placeholder;
    }
    let entry = memory.get(key);
    if (!entry) {
      entry = { refs: 0, url: null };
      memory.set(key, entry);
      entry.pending = loadImage(key)
        .then((blob) => {
          if (!entry.refs) return placeholder;
          entry.url = URL.createObjectURL(blob);
          return entry.url;
        })
        .catch(() => placeholder);
    }
    entry.refs++;
    return entry.pending;
  }
  function releaseAssetUrl(ref) {
    const key = assetKey(ref),
      entry = memory.get(key);
    if (entry && --entry.refs === 0) {
      if (entry.url) URL.revokeObjectURL(entry.url);
      memory.delete(key);
    }
  }
  // 每次绑定返回清理函数；卸载或换图先释放，迟到结果不能覆盖新图。
  function bindAsset(img, ref) {
    bindings.get(img)?.();
    let active = true;
    const fallback = () => {
      img.src = placeholder;
    };
    const clear = () => {
      if (!active) return;
      active = false;
      img.removeEventListener("error", fallback);
      img.removeAttribute("src");
      releaseAssetUrl(ref);
      bindings.delete(img);
    };
    bindings.set(img, clear);
    img.addEventListener("error", fallback, { once: true });
    resolveAssetUrl(ref).then((url) => {
      if (active) img.src = url;
    });
    return clear;
  }
  window.Solaris = {
    mock,
    api: { apiGet, apiPost, normalizeBridgeError, resolveAssetUrl, releaseAssetUrl, bindAsset },
  };
})();
