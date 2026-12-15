const home = "https://gemini.google.com/app";
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
let port;
let opening = Promise.resolve();
const waiting = new Map();
let preparing = false;
let rotating = false;

// Some Gemini pages pause rendering when hidden. Rotate only our pending
// tabs, never focus the browser window or interrupt a model selection.
async function rotate() {
  if (preparing || rotating || !waiting.size) return;
  rotating = true;
  const [id, windowId] = waiting.entries().next().value;
  waiting.delete(id);
  waiting.set(id, windowId);
  try {
    const tab = await chrome.tabs.get(id);
    if (!preparing && waiting.has(id) && tab.windowId === windowId &&
        !tab.active && tab.url?.startsWith(home)) {
      await chrome.tabs.update(id, {active: true});
    }
  } catch {
    // The job's read loop reports closed or navigated tabs.
    waiting.delete(id);
  } finally {
    rotating = false;
  }
}
setInterval(rotate, 7000);

function connect(attempt = 0) {
  if (port) return;
  const channel = chrome.runtime.connectNative("org.geminichat.bridge");
  port = channel;
  chrome.action.setBadgeText({text: "ON"});
  channel.onDisconnect.addListener(() => {
    void chrome.runtime.lastError;
    port = undefined;
    chrome.action.setBadgeText({text: "OFF"});
    const delays = [1000, 3500, 8000];
    if (attempt < delays.length) {
      setTimeout(() => connect(attempt + 1), delays[attempt]);
    }
  });
  channel.onMessage.addListener(job => {
    attempt = 0;
    run(channel, job);
  });
}
chrome.runtime.onInstalled.addListener(() => connect());
chrome.runtime.onStartup.addListener(() => connect());
chrome.action.onClicked.addListener(() => connect());
connect();

async function openTab(job) {
  if (job.url !== home && !/^https:\/\/gemini\.google\.com\/app\/[a-f0-9]{8,64}$/.test(job.url))
    throw Error("会话地址无效");
  const {windowId} = await chrome.storage.session.get("windowId");
  const win = windowId && await chrome.windows.get(windowId).catch(() => null);
  if (win) {
    // Chrome can defer Gemini initialization in an unselected background tab.
    // Select the tab inside our own window without focusing the window.
    return chrome.tabs.create({windowId, url: job.url, active: true});
  }
  const created = await chrome.windows.create({url: job.url, focused: false, type: "normal"});
  await chrome.storage.session.set({windowId: created.id});
  return created.tabs[0];
}

async function run(channel, job) {
  let attempted = false;
  let finished = false;
  const post = (state, fields = {}) => {
    if (port !== channel) throw Error("本机连接中断");
    channel.postMessage({...fields, state, job_id: job.job_id});
  };
  const previous = opening;
  const queuedAt = Date.now();
  let unlock;
  let taskTab;
  opening = new Promise(resolve => { unlock = resolve; });
  await previous;
  preparing = true;
  const release = () => {
    if (!unlock) return;
    preparing = false;
    unlock();
    unlock = null;
  };
  try {
    if (port !== channel || Date.now() - queuedAt > 300000)
      throw Error("任务排队超时，未发送");
    const tab = await openTab(job);
    const target = {tabId: tab.id};
    const call = async (op, args) => {
      const [frame] = await chrome.scripting.executeScript({
        target, func: (op, args) => globalThis.geminiChat(op, args), args: [op, args]
      });
      if (!frame?.result) throw Error("页面已变化，请检查 Gemini 标签页");
      if (frame.result.error) throw Error(frame.result.error);
      return frame.result;
    };
    const limit = Date.now() + 65000;
    while (true) {
      const current = await chrome.tabs.get(tab.id);
      if (current.status === "complete" && current.url?.startsWith(home)) break;
      if (Date.now() > limit) throw Error("请在 Chrome 登录 Gemini 并检查网络");
      await sleep(500);
    }
    await chrome.scripting.executeScript({target, files: ["page.js"]});
    const selection = await call("prepare", job);
    if (Date.now() - queuedAt > 420000)
      throw Error("页面准备超时，未发送，请检查草稿");
    post("sending", {...selection, windowId: tab.windowId, tabId: tab.id});
    attempted = true;
    await call("send", job);
    taskTab = tab.id;
    waiting.set(tab.id, tab.windowId);
    let url;
    // Keep this tab selected until Gemini acknowledges the message. A slow
    // first response must not keep unrelated chats queued indefinitely.
    setTimeout(release, 15000);
    const deadline = Date.now() + 480000;
    while (Date.now() < deadline) {
      await sleep(1200);
      const result = await call("read", {marker: job.marker, url: url || job.url});
      if (!result.url) continue;
      if (!url) {
        url = result.url;
        post("waiting", {...selection, url, windowId: tab.windowId, tabId: tab.id});
        release();
      }
      if (result.answer) {
        post("finished", {...selection, url, answer: result.answer, windowId: tab.windowId, tabId: tab.id});
        finished = true;
        waiting.delete(tab.id);
        // Only retire an untouched background tab opened for this job.
        const current = await chrome.tabs.get(tab.id);
        if (!current.active && current.windowId === tab.windowId &&
            current.url === url && (await call("clean", {url})).ok) {
          await chrome.tabs.remove(tab.id);
        }
        return;
      }
    }
    throw Error("等待超时，请检查原对话，勿重发");
  } catch (e) {
    if (!finished && port === channel) post(attempted ? "uncertain" : "error", {message: String(e.message).slice(0, 250)});
  } finally {
    waiting.delete(taskTab);
    release();
  }
}
