import assert from "node:assert/strict";
import { test } from "node:test";
import * as settings from "../views/world_console/js/panels/settings.js";
import * as characters from "../views/world_console/js/panels/characters.js";

// The panels use DOM construction directly. Exercise their handlers without a browser or network.
class Element extends EventTarget {
  constructor(tag) {
    super();
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.dataset = {};
    this.style = {};
    this.classList = { add() {} };
    this.value = "";
  }
  get value() { return this._value; }
  set value(value) { this._value = String(value); }
  get valueAsNumber() { return Number(this.value); }
  get firstElementChild() { return this.children[0]; }
  get childElementCount() { return this.children.length; }
  get textContent() { return (this.text ?? "") + this.children.map((node) => node.textContent).join(""); }
  set textContent(value) { this.text = String(value); this.children = []; }
  append(...nodes) { for (const node of nodes) { this.children.push(node); node.parent = this; } }
  prepend(node) { this.children.unshift(node); node.parent = this; }
  replaceChildren(...nodes) { this.children = []; this.append(...nodes); }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((node) => node !== this); }
  addChild(tag) { const child = new Element(tag); this.append(child); return child; }
  createTHead() { return this.addChild("thead"); }
  createTBody() { return this.addChild("tbody"); }
  insertRow() { return this.addChild("tr"); }
  setAttribute() {}
  removeAttribute() {}
  focus() {}
  reportValidity() { return true; }
  click() { this.dispatchEvent(new Event("click", { cancelable: true })); }
  querySelector() { return null; }
  querySelectorAll(tag) { return [...descendants(this)].filter((node) => node.tagName === tag.toUpperCase()); }
}

function* descendants(root) {
  for (const node of root.children) { yield node; yield* descendants(node); }
}

function find(root, predicate) {
  const node = [...descendants(root)].find(predicate);
  assert.ok(node, "expected panel control");
  return node;
}

function setup() {
  const document = globalThis.document = new Element("document");
  document.head = new Element("head");
  document.body = new Element("body");
  document.hidden = true; // Keep the debug log poller offline.
  document.createElement = (tag) => new Element(tag);
  document.createTextNode = (text) => Object.assign(new Element("text"), { textContent: text });
  globalThis.Option = function (label, value) {
    return Object.assign(new Element("option"), { textContent: label, value });
  };
  const binding = { enabled: true, channel_type: "vocechat_dm" };
  const character = { id: "fixture-role", name: "测试角色", visual: {}, channel_bindings: [binding] };
  const state = {
    debugEnabled: true, characters: [character], locations: [], available_sessions: [], pending_todos: [],
    available_providers: [], relations: [], manifest: {}, world_state: {},
  };
  const requests = [];
  const errors = [];
  const container = new Element("main");
  const context = {
    api: {
      async apiGet(endpoint) {
        if (endpoint === "console/settings") return state;
        if (endpoint === "console/snapshots") return { items: [] };
        assert.fail(`Unexpected GET ${endpoint}`);
      },
      async apiPost(endpoint, body) {
        requests.push([endpoint, body]);
        return { character: { ...character, ...body }, ok: true };
      },
    },
    store: { getState: () => state, subscribe: () => () => {}, async bootstrap() {}, setState() {} },
    utils: {
      signal: new AbortController().signal,
      withLock: (_key, action) => action(),
      assets: { set: async () => "", release() {} },
    },
    toast: { error: (message) => errors.push(message), success() {}, info() {}, warning() {} },
  };
  return { container, context, errors, requests, character, binding };
}

const button = (root, text) => find(root, (node) => node.tagName === "BUTTON" && node.textContent === text);
const named = (root, name) => find(root, (node) => node.name === name);
const formFor = (control) => control.tagName === "FORM" ? control : formFor(control.parent);
const submit = (control) => formFor(control).dispatchEvent(new Event("submit", { cancelable: true }));
const max = "9223372036854775807";
const uidError = /Bot UID.*正整数/;

for (const [label, panel] of [["设置向导", settings], ["角色面板", characters]]) {
  for (const [value, expected] of [["0"], ["-1"], ["9223372036854775808"], ["1.5"], ["", null], ["1", 1], [max, max]]) {
    test(`${label}保存 Bot UID ${value || "留空"}`, async () => {
      const { container, context, errors, requests } = setup();
      try {
        await panel.mount(container, context);
        const uid = named(container, "bot_uid");
        const form = formFor(uid);
        const target = named(form, "target_id");
        target.value = "测试收件人"; // Ensure even the empty UID case changes the binding.
        if (panel === settings) {
          const next = button(container, "下一步");
          next.click();
          uid.disabled = false;
          const unset = [...descendants(uid.parent)].find((node) => node.type === "checkbox");
          if (unset) unset.checked = false;
          uid.value = value;
          next.click();
          const save = button(container, "保存 VoceChat 绑定");
          assert.equal(save.hidden, expected === undefined);
          if (expected !== undefined) submit(save);
        } else {
          uid.value = value;
          submit(uid);
        }
        if (expected === undefined) {
          assert.equal(requests.length, 0);
          assert.match(panel === settings ? form.textContent : errors.join("\n"), uidError);
        } else {
          assert.equal(requests.length, 1);
          assert.equal(requests[0][1].channel_bindings[0].bot_uid, expected);
        }
      } finally {
        await panel.unmount();
      }
    });
  }
}

for (const sendHandshake of [false, true]) {
  test(`未填 Bot UID 时阻止${sendHandshake ? "握手" : "连通测试"}`, async () => {
    const { container, context, requests, character, binding } = setup();
    character.channel_bindings = [{ ...binding, bot_uid: 1 }, { ...binding, is_primary: true, bot_uid: null }];
    try {
      await settings.mount(container, context);
      const form = formFor(button(container, "测试通道"));
      find(form, (node) => node.type === "checkbox").checked = sendHandshake;
      submit(form); // The default probe selects the primary binding, not the first enabled entry.
      assert.equal(requests.length, 0);
      assert.match(form.textContent, /角色 Bot UID 在连通测试和握手消息中必填/);
      named(form, "binding_index").value = "0";
      submit(form);
      assert.deepEqual(requests, [["console/debug/channel/test", {
        character_id: character.id, binding_index: 0, send_handshake: sendHandshake,
      }]]);
    } finally {
      await settings.unmount();
    }
  });
}
