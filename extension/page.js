// Runs in Chrome's isolated world only in a bridge-created tab.
(() => {
  const home = "https://gemini.google.com/app";
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const url = () => location.origin + location.pathname.replace(/\/$/, "");
  const all = selector => [...document.querySelectorAll(selector)].filter(e => e.getClientRects().length);
  const label = el => (el?.getAttribute("aria-label") || el?.innerText || "").trim();
  const enabled = el => el && !el.disabled && el.getAttribute("aria-disabled") !== "true";
  const button = re => all('button,[role="button"],[role="menuitem"]').find(e => re.test(label(e)) && enabled(e));
  const field = () => all('.ql-editor[contenteditable="true"]')[0];
  const empty = el => el && !el.innerText.trim() && !el.querySelector("img,video");
  const picker = () => button(/打开模式选择器|open mode picker/i);
  const stop = () => button(/^(停止回答|stop response|stop generating)/i);
  const submit = () => button(/^(发送|发送提示|Send message|Submit|Send)$/i);
  const choices = () => all('[role="menuitemradio"],[role="radio"],[role="option"],mat-radio-button,button[aria-checked]');
  const model = el => label(el).toLowerCase().match(/\b(auto|carbon|neon|hydrogen)\b/)?.[1]
    || (label(el).includes("自动") ? "auto" : "");
  const level = el => {
    const value = label(el).replace(/^(已选中|selected)\s*/i, "").toLowerCase();
    return ["low","medium","high"].find((x,i) => value.startsWith(x) || value.startsWith("低中高"[i]));
  };
  const selected = el => el.getAttribute("aria-checked") === "true" ||
    el.getAttribute("aria-selected") === "true" || /^(已选中|selected)/i.test(label(el));
  async function until(fn, message, ms = 6000) {
    const end = Date.now() + ms;
    do {
      const value = fn();
      if (value) return value;
      await sleep(180);
    } while (Date.now() < end);
    throw Error(message);
  }
  const check = job => {
    if (url() !== job.url || stop()) throw Error("会话地址已变或正在生成，已停止");
  };
  async function menu() {
    if (!choices().some(model)) picker().click();
    await until(() => choices().some(model), "未找到模型菜单");
  }
  async function levels() {
    await menu();
    const item = button(/^(思考等级|thinking level)/i);
    if (!item) return [];
    if (!choices().some(level)) item.click();
    await until(() => choices().some(level), "未找到思考等级");
    return choices().filter(e => enabled(e) && level(e));
  }
  async function prepare(job) {
    await until(() => field() && picker(), "请检查 Gemini 登录和模型菜单", 45000);
    check(job);
    if (!empty(field())) throw Error("已有草稿，未发送");
    const wanted = job.model === "current" ? model(picker()) : job.model;
    if (!wanted) throw Error("无法识别当前模型");
    if (model(picker()) !== wanted) {
      await menu();
      const option = choices().find(e => enabled(e) && model(e) === wanted);
      if (!option) throw Error("账号没有可用的 " + wanted);
      option.click();
      await until(() => model(picker()) === wanted, "模型切换未生效");
      await sleep(350);
    }
    let options = wanted === "auto" ? [] : await levels();
    let actual = level(options.find(selected));
    if (job.effort !== "current" && actual !== job.effort) {
      const option = options.find(e => level(e) === job.effort);
      if (!option) throw Error(wanted + " 不支持指定思考等级");
      option.click();
      await sleep(500);
      options = await levels();
      actual = level(options.find(selected));
      if (actual !== job.effort) throw Error("思考等级切换未生效");
    }
    document.querySelector(".cdk-overlay-backdrop")?.click();
    await sleep(300);
    check(job);
    if (model(picker()) !== wanted || !empty(field())) throw Error("模型或草稿已变");
    const editor = field();
    editor.focus();
    const text = job.marker + " " + job.prompt;
    const range = document.createRange();
    range.selectNodeContents(editor);
    const sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    document.execCommand("insertText", false, text);
    await until(submit, "请检查 Gemini 草稿和发送按钮");
    return {model: wanted, effort: actual || null, levels: options.map(level)};
  }
  const norm = s => s.replace(/\ufeff([^\ufeff\n]+)\ufeff/g, "@$1").replace(/\s+/g, " ").trim();
  let stable = "";
  function read(job) {
    const link = url();
    if (link === home && job.url === home) return {};
    if (!/^https:\/\/gemini\.google\.com\/app\/[a-f0-9]{8,64}$/.test(link) ||
        (job.url !== home && link !== job.url)) throw Error("对话已切换，请核对原会话");
    const turn = all(".conversation-container").at(-1);
    const query = turn?.querySelector("user-query,.query-text");
    if (!query?.innerText.includes(job.marker)) {
      if (job.bound && query?.innerText && !stop())
        throw Error("当前页面的最新消息不属于这个任务，请核对原会话。");
      return {};
    }
    // Gemini may end the turn with a retry panel instead of an answer.
    // Ignore retry labels in the user's question and in generated examples.
    const retry = [...turn.querySelectorAll('button,[role="button"]')].find(e =>
      e.getClientRects().length && enabled(e) &&
      !e.closest("user-query,.query-text,message-content,.markdown") &&
      /^(重试|再试一次|retry|try again)$/i.test(label(e)));
    if (retry && !stop()) {
      return {failure: "Gemini 网页显示错误并提供重试。本轮没有完整回答，请核对原标签页。", url: link};
    }
    const response = turn.querySelector("model-response,.model-response-text");
    const answer = [...(response?.querySelectorAll("message-content") || [])]
      .map(e => e.innerText.trim()).filter(Boolean).join("\n") ||
      response?.querySelector(".markdown")?.innerText.trim();
    const done = [...turn.querySelectorAll("button")].some(e => /^(复制|copy)(回答|回复| response)?$/i.test(label(e)));
    if (stop() || !done || !answer) {
      stable = "";
      return {url: link};
    }
    if (stable === answer) return {url: link, answer};
    stable = answer;
    return {url: link};
  }
  globalThis.geminiChat = async (op, job) => {
    try {
      if (op === "prepare") return await prepare(job);
      if (op === "send") {
        check(job);
        if (norm(field().innerText) !== norm(job.marker + " " + job.prompt) || !submit())
          throw Error("草稿与待发送内容不符，请检查标签页");
        submit().click();
        return {ok: true};
      }
      if (op === "read") return read(job);
      if (op === "clean") {
        const turn = all(".conversation-container").at(-1);
        const query = turn?.querySelector("user-query,.query-text");
        return {ok: url() === job.url && empty(field()) && !stop() &&
          !!query?.innerText.includes(job.marker)};
      }
    } catch (e) {
      return {error: e.message};
    }
  };
})();
