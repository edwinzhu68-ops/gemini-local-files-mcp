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
  const appName = job => job.prompt.startsWith("@ProjectWriter 开发任务 ") ? "ProjectWriter" : "ProjectReader";
  const needsReader = job => job.prompt.startsWith("@ProjectReader 请只查项目 ") ||
    job.prompt.startsWith("@ProjectReader 开发任务 ") || appName(job) === "ProjectWriter";
  const readerChip = (editor,job) => {
    const chips = editor.querySelectorAll(".inline-chip [data-at-mention-chip][data-mention-tool-name]");
    return chips.length === 1 && chips[0].innerText.trim() === appName(job);
  };
  async function attachReader(editor, job) {
    const app = appName(job);
    document.execCommand("insertText", false, job.marker + " ");
    document.execCommand("insertText", false, "@");
    // The unfiltered menu can show only ten suggestions after reconnecting an app.
    await until(() => all('.at-mentions-v2-panel button[role="menuitem"]').length,
      "未打开工具菜单，未发送", 10000);
    check(job);
    if (field() !== editor || norm(editor.innerText) !== job.marker + " @")
      throw Error("打开工具菜单时草稿已变，未发送");
    document.execCommand("insertText", false, app);
    const item = await until(() => {
      const matches = all('.at-mentions-v2-panel button[role="menuitem"]')
        .filter(e => enabled(e) && e.innerText.trim() === app);
      return matches.length === 1 && matches[0];
    }, "没有找到唯一的 " + app + "，请检查当前账号的工具连接。未发送。", 10000);
    check(job);
    if (field() !== editor || norm(editor.innerText) !== job.marker + " @" + app)
      throw Error("选择工具时草稿已变，未发送");
    item.click();
    await until(() => readerChip(editor,job), "未能确认 " + app + " 工具标签，未发送");
    check(job);
    if (field() !== editor || !editor.contains(getSelection()?.anchorNode))
      throw Error("工具选择后输入位置已变，未发送");
    document.execCommand("insertText", false, job.prompt.slice(app.length + 1));
  }
  async function prepare(job) {
    await until(() => field() && picker(), "请检查 Gemini 登录和模型菜单", 45000);
    check(job);
    // Gemini can briefly restore a draft from another tab before loading this chat.
    if (!empty(field())) {
      await until(() => empty(field()), "已有草稿，已保留原文，本轮未发送", 3500);
      check(job);
    }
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
    if (needsReader(job)) await attachReader(editor, job);
    else document.execCommand("insertText", false, text);
    await until(submit, "请检查 Gemini 草稿和发送按钮");
    return {model: wanted, effort: actual || null, levels: options.map(level), reader_selected: needsReader(job) && readerChip(editor,job)};
  }
  const norm = s => s.replace(/\ufeff([^\ufeff\n]+)\ufeff/g, "@$1").replace(/\s+/g, " ").trim();
  // Consent is tied to one bridge turn and one configured ProjectReader project.
  let grant, grantedMarker;
  const approved = new WeakMap();
  const tools = new Map([
    ["list_projects", []], ["find_files", ["project","keyword","offset","worktree","directory"]],
    ["search_text", ["project","keyword","offset","worktree","directory","cursor"]],
    ["read_file", ["project","path","start","count"]],
    ["read_files", ["project","ranges"]],
    ["git_history", ["project","path","count"]],
    ["git_diff", ["project","path","base","target","start"]]
  ]);
  const once = /^(允许|允许一次|Allow|Allow once)$/i;
  const always = /^(始终允许|总是允许|Always allow|Allow always)$/i;
  const deny = /^(拒绝|Deny|Reject|Decline)$/i;
  function permitted(text, policy, issue = {}) {
    const lines = text.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    if (lines.shift() !== "ProjectReader") return false;
    const title = lines.shift()?.match(/^Let Gemini use "([a-z_ ]+)" from ProjectReader$/i);
    if (!title || lines.shift() !== "Tool: " + title[1]) return false;
    const name = title[1].toLowerCase().replaceAll(" ", "_");
    if (!tools.has(name) || (name.startsWith("git_") && !policy.git)) return false;
    const actions = [];
    while (lines.length && [once, always, deny].some(re => re.test(lines.at(-1))))
      actions.push(lines.pop());
    if (!actions.some(a => deny.test(a)) || !actions.some(a => once.test(a) || always.test(a))) return false;
    const args = Object.create(null);
    for (const line of lines) {
      const match = line.match(/^([a-z_]+):\s*(.*)$/);
      if (!match || !tools.get(name).includes(match[1]) || match[1] in args) return false;
      args[match[1]] = match[2];
    }
    if (name === "list_projects") return true;
    if (args.project !== policy.project) return false;
    if (args.directory && (/[\\:*?"<>|]/.test(args.directory) ||
        args.directory.split("/").some(part => !part || part.startsWith(".") || /[. ]$/.test(part)))) return false;
    if (name === "read_files") {
      const ranges = (args.ranges || "").split("|");
      return ranges.length <= 8 && ranges.every(spec => {
        const match = spec.trim().match(/^([^:]+):([1-9][0-9]{0,6})([-:])([1-9][0-9]{0,6})$/);
        if (!match) return false;
        const count = match[3] === "-" ? Number(match[4])-Number(match[2])+1 : Number(match[4]);
        if (!allowedPath(match[1], policy)) return false;
        if (count < 1 || count > 1000) {
          issue.invalidRange = true;
          return false;
        }
        return true;
      });
    }
    if (!args.path) return name !== "read_file" && name !== "git_diff";
    return allowedPath(args.path, policy);
  }
  function allowedPath(p, policy) {
    if (/[\\:*?"<>|]/.test(p) || p.split("/").some(part => !part || part.startsWith(".") || /[. ]$/.test(part))) return false;
    return policy.files.includes(p) || Object.entries(policy.folders).some(([folder, exts]) =>
      (folder === "." || p.startsWith(folder + "/")) && exts.some(ext => p.toLowerCase().endsWith(ext)));
  }
  function approve(response, job, issue) {
    if (!grant || job.marker !== grantedMarker || !response || location.origin !== "https://gemini.google.com") return false;
    const cards = [...response.querySelectorAll("response-element.no-md > action-card > .container > remy-confirmation-card-v2")]
      .filter(c => c.getClientRects().length && !c.closest("pre,code,user-query"));
    if (cards.length !== 1 || !permitted(cards[0].innerText, grant, issue)) return false;
    const card = cards[0];
    const buttons = [...card.querySelectorAll(".button-group button")].filter(b => b.getClientRects().length && enabled(b));
    const previous = approved.get(card);
    if (previous?.text === card.innerText) return !buttons.length || Date.now() - previous.at < 5000;
    const single = buttons.filter(b => once.test(label(b)));
    const persistent = buttons.filter(b => always.test(label(b)));
    if (single.length > 1 || persistent.length > 1 ||
        buttons.length !== single.length + persistent.length + 1 ||
        !buttons.some(b => deny.test(label(b)))) return false;
    const allow = grant.preferAlways && persistent.length ? persistent : single;
    if (!allow.length) return false;
    approved.set(card, {text: card.innerText, at: Date.now()});
    allow[0].click();
    return true;
  }
  // Gemini renders a consent decision as a separate user turn. Walk back
  // only across native, completed ProjectReader cards, never arbitrary turns.
  function belongs(turns, marker, decisions) {
    for (let i=turns.length-1; i>=0; --i) {
      const query = turns[i].querySelector("user-query,.query-text");
      // Gemini virtualizes older turns after several approval cards.
      const q = query?.innerText || query?.textContent || "";
      if (q.includes(marker)) return true;
      if (!i || !/^(?:(?:你说|You said)\s*)?(允许|允许一次|始终允许|总是允许|拒绝|Allow|Allow once|Always allow|Allow always|Deny)(?:\s*\1)?$/i.test(q.trim())) return false;
      const cards = turns[i-1].querySelectorAll("model-response remy-confirmation-card-v2");
      if (cards.length !== 1 || !/^Project(?:Reader|Writer)(?:\s|Let Gemini use)/.test((cards[0].innerText || cards[0].textContent || "").trim())) return false;
      const buttons = [...cards[0].querySelectorAll(".button-group button")];
      if (![2,3].includes(buttons.length) || buttons.some(enabled)) return false;
      if (decisions) {
        const text = cards[0].innerText || cards[0].textContent || "";
        const name = text.match(/Let Gemini use "([a-z_ ]+)" from ProjectReader/i)?.[1].toLowerCase().replaceAll(" ", "_");
        decisions.unshift({tool: tools.has(name) ? name : "unknown", allowed: /允许|Allow/i.test(q)});
      }
    }
    return false;
  }
  let stable = "";
  function read(job) {
    const link = url();
    const opening = link === home && job.url === home;
    if (!opening && (!/^https:\/\/gemini\.google\.com\/app\/[a-f0-9]{8,64}$/.test(link) ||
        (job.url !== home && link !== job.url))) throw Error("对话已切换，请核对原会话");
    const turn = all(".conversation-container").at(-1);
    const query = turn?.querySelector("user-query,.query-text");
    if (!belongs(all(".conversation-container"), job.marker)) {
      if (job.bound && query?.innerText && !stop())
        throw Error("当前页面的最新消息不属于这个任务，请核对原会话。");
      return {phase: "awaiting_marker", hidden: document.hidden};
    }
    // A tool consent card can be inside message-content and even have a Copy button.
    // Only an explicitly granted native card may be clicked.
    const response = turn.querySelector("model-response,.model-response-text");
    const consent = el => {
      const text = el?.innerText || "";
      if (!/Project(?:Reader|Writer)/i.test(text) && !el?.querySelector?.("remy-confirmation-card-v2")) return false;
      const buttons = [...el.querySelectorAll('button,[role="button"]')].filter(b =>
        b.getClientRects().length && enabled(b) && !b.closest("user-query,.query-text,pre,code"));
      return buttons.some(b => once.test(label(b)) || always.test(label(b))) &&
        buttons.some(b => deny.test(label(b)));
    };
    const card = text => /(?:Let Gemini use .{1,150} from Project(?:Reader|Writer)|允许 Gemini 使用.{0,150}Project(?:Reader|Writer))/i.test(text)
      && /(?:拒绝|Deny|Reject|Decline)(?:\s+(?:始终允许|总是允许|允许一次|允许|Always allow|Allow always|Allow once|Allow)){1,2}\s*$/i.test(text);
    if (consent(response) || all('[role="dialog"],[role="alertdialog"]').some(consent) ||
        card(response?.innerText || "")) {
      stable = "";
      const issue = {};
      if (approve(response, job, issue)) return {url: opening ? null : link, phase: "reader_approved"};
      if (issue.invalidRange) return {url: opening ? null : link, phase: "invalid_range",
        failure: "ProjectReader 读取区间无效，未授权。每段限 1 到 1000 行，起止行请用路径:1805-1850。"};
      const message = "Gemini 正在请求工具授权。请本人到原会话核对并选择允许或拒绝，不要重发。";
      return {url: opening ? null : link, phase: "approval_required", message,
              failure: job.approvalAware ? undefined : message};
    }
    // Gemini may end the turn with a retry panel instead of an answer.
    // Ignore retry labels in the user's question and in generated examples.
    const retry = [...turn.querySelectorAll('button,[role="button"]')].find(e =>
      e.getClientRects().length && enabled(e) &&
      !e.closest("user-query,.query-text,message-content,.markdown") &&
      /^(重试|再试一次|retry|try again)$/i.test(label(e)));
    if (retry && !stop()) {
      return {failure: "Gemini 网页显示错误并提供重试。本轮没有完整回答，请核对原标签页。", url: opening ? null : link};
    }
    const answer = [...(response?.querySelectorAll("message-content") || [])]
      .map(e => e.innerText.trim()).filter(Boolean).join("\n") ||
      response?.querySelector(".markdown")?.innerText.trim();
    const done = [...turn.querySelectorAll("button")].some(e => /^(复制|copy)(回答|回复| response)?$/i.test(label(e)));
    const busy = !!stop();
    if (opening || busy || !done || !answer) {
      stable = "";
      return {url: opening ? null : link, phase: busy ? "generating" :
        opening ? "awaiting_url" : answer ? "awaiting_completion" : "awaiting_answer",
        hidden: document.hidden, answer_chars: answer?.length || 0,
        activity: response?.textContent?.length || 0};
    }
    if (stable === answer) {
      const reader_decisions = [];
      if (!belongs(all(".conversation-container"), job.marker, reader_decisions))
        throw Error("回答与原任务标记不符");
      return {url: link, answer, reader_decisions};
    }
    stable = answer;
    return {url: link};
  }
  let observer = null;
  globalThis.geminiChat = async (op, job) => {
    try {
      if (op === "prepare") {
        if (job.attachment) throw Error("当前后台进程不支持本机附件，请等在途任务完成后重连。未发送。");
        grant = !job.observeOnly || job.continueApproval ? job.readerGrant : null;
        grantedMarker = job.marker;
      }
      // Read-only snapshot for an already submitted, bound turn. Older workers
      // call prepare/send/read in order, so guard both mutating operations.
      if (job.observeOnly || observer) {
        if (op === "prepare" && job.observeOnly) {
          if (job.url === home || url() !== job.url || !job.marker || job.prompt)
            throw Error("只读核对需要原会话和消息标记");
          observer = {url: job.url, marker: job.marker, approvalAware: !!job.resumePolling};
          // Gemini initially loads only the last ten turns of longer chats.
          let nextScroll = 0;
          try {
            await until(() => {
              if (url() !== job.url) return false;
              const turns = all(".conversation-container");
              if (belongs(turns, job.marker)) return true;
              if (turns.length && Date.now() >= nextScroll) {
                turns[0].scrollIntoView({block:"start"});
                nextScroll = Date.now() + 1100;
              }
              return false;
            }, "未找到本轮标记", 20000);
          } catch {
            const turns = all(".conversation-container");
            const matched = turns.some(t => t.querySelector("user-query,.query-text")
              ?.textContent.includes(job.marker));
            throw Error("未找到本轮标记，未重发。原网址=" + (url() === job.url) +
              "，可见轮数=" + turns.length + "，正文含标记=" +
              document.body.innerText.includes(job.marker) + "，对话含标记=" + matched +
              "，编辑器=" + !!field() + "，生成中=" + !!stop());
          }
          return {model: job.model, effort: job.effort, levels: []};
        }
        if (!observer || observer.marker !== job.marker || observer.url !== job.url)
          throw Error("只读核对标记不符");
        if (op === "send") return {ok: true};
        if (op === "read") {
          const result = read({...observer, bound: true});
          if (observer.approvalAware || grant || result.failure || result.answer || stable) return result;
          return {url: observer.url, failure: stop() ? "原会话仍在生成" : "原会话暂时没有可确认的完整回答"};
        }
        throw Error("只读核对不支持此操作");
      }
      if (op === "prepare") return await prepare(job);
      if (op === "send") {
        check(job);
        const attachments = document.querySelectorAll("gem-attachment");
        if (job.attachmentStem ? attachments.length !== 1 ||
            !attachments[0].innerText.includes(job.attachmentStem) : attachments.length !== 0)
          throw Error("附件与任务不符，未发送");
        if (needsReader(job) && !readerChip(field(),job)) throw Error(appName(job) + " 工具标签已丢失，未发送");
        if (norm(field().innerText) !== norm(job.marker + " " + job.prompt) || !submit())
          throw Error("草稿与待发送内容不符，请检查标签页");
        submit().click();
        return {ok: true};
      }
      if (op === "resume") {
        await until(() => url() === job.url && belongs(all(".conversation-container"), job.marker),
          "原会话没有找到本轮标记，请核对网页，不要重发", 30000);
        return {ok: true};
      }
      if (op === "read") return read(job);
      if (op === "clean") {
        const turn = all(".conversation-container").at(-1);
        const query = turn?.querySelector("user-query,.query-text");
        return {ok: url() === job.url && empty(field()) && !stop() &&
          belongs(all(".conversation-container"), job.marker)};
      }
    } catch (e) {
      return {error: e.message};
    }
  };
})();
