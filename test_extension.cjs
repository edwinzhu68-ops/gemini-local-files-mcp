// Run with node --test test_extension.cjs. No network or real browser required.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const home = "https://gemini.google.com/app";
const url = home + "/abcdef123456";
const marker = "[Local-demo]";
const source = name => fs.readFileSync(__dirname + "/extension/" + name + ".js", "utf8");

test("an explicit retry ends this turn, but active generation and older turns do not", async () => {
  let generating = true;
  let question = marker;
  const control = name => ({
    innerText: name, getAttribute: () => null, getClientRects: () => [1], closest: () => null
  });
  const turn = {
    getClientRects: () => [1],
    querySelector: sel => sel.startsWith("user-query") ? {innerText: question} : null,
    querySelectorAll: () => [control("重试")]
  };
  const ctx = {
    location: new URL(url),
    document: {querySelectorAll: sel => sel === ".conversation-container" ? [turn] :
      generating ? [control("停止回答")] : []}
  };
  vm.runInNewContext(source("page"), ctx);
  const read = () => ctx.geminiChat("read", {marker, url});
  assert.equal((await read()).failure, undefined);
  generating = false;
  question = "older message";
  assert.equal((await read()).failure, undefined);
  question = marker;
  assert.match((await read()).failure, /重试/);
});

test("a reply arriving an hour later is captured once without resending", async () => {
  let run, now = 0, sends = 0, reads = 0;
  const events = [], closed = [];
  const tab = {windowId: 2, id: 4, status: "complete", url: home, active: true};
  const listener = {addListener() {}};
  const channel = {onDisconnect: listener, onMessage: {addListener(fn) { run = fn; }},
    postMessage(msg) { events.push(msg.state); }};
  const chrome = {
    runtime: {onStartup: listener, onInstalled: listener, connectNative: () => channel},
    action: {setBadgeText() {}, onClicked: listener},
    storage: {session: {get: async () => ({}), set: async () => {}}},
    windows: {create: async () => ({id: 2, tabs: [tab]})},
    tabs: {get: async () => tab, remove: async id => closed.push(id)},
    scripting: {executeScript: async ({args}) => {
      if (!args) return [];
      if (args[0] === "send") sends++;
      if (args[0] === "read") {
        tab.url = url;
        now += 3600000;
        return [{result: ++reads === 1 ? {url} : {url, answer: "complete"}}];
      }
      return [{result: {ok: true}}];
    }}
  };
  vm.runInNewContext(source("worker"), {
    chrome, Date: {now: () => now}, setInterval() {}, setTimeout(fn) { fn(); }
  });
  await run({job_id: "example", url: home, marker});
  assert.equal(sends, 1);
  assert.deepEqual(events, ["sending", "waiting", "finished"]);
  assert.deepEqual(closed, []);
  await run({action: "stored", job_id: "other", close: true});
  assert.deepEqual(closed, []);
  await run({action: "stored", job_id: "example", close: true});
  assert.deepEqual(closed, [4]);
});
