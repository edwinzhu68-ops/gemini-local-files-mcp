// Run with node --test test_extension.cjs. No network or real browser required.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const home = "https://gemini.google.com/app";
const url = home + "/abcdef123456";
const marker = "[Local-demo]";
const source = name => fs.readFileSync(__dirname + "/extension/" + name + ".js", "utf8");

test("the sender rejects missing, extra and unrelated attachments", async () => {
  let clicks=0, files=[];
  const job={marker,url,prompt:"read the file",attachmentStem:"sources-abc"};
  const visible={getClientRects:()=>[1],getAttribute:()=>null};
  const editor={...visible,innerText:marker+" "+job.prompt};
  const send={...visible,innerText:"Send",click:()=>clicks++};
  const ctx={location:new URL(url),document:{querySelectorAll:s=>
    s==="gem-attachment" ? files : s.includes("ql-editor") ? [editor] : [send]}};
  vm.runInNewContext(source("page"),ctx);
  const good={innerText:"TXT\nsources-abc"};
  for(files of [[],[good,good],[{innerText:"other"}]]) assert.match((await ctx.geminiChat("send",job)).error,/附件/);
  files=[good];
  assert.match((await ctx.geminiChat("send",{...job,attachmentStem:null})).error,/附件/);
  assert.equal((await ctx.geminiChat("send",job)).ok,true);
  assert.equal(clicks,1);
});

for (const app of ["ProjectReader","ProjectWriter"])
test(app+" requires the correct unique chip through submit", async () => {
  const job = {marker, url, prompt:app==="ProjectReader" ? "@ProjectReader 请只查项目 demo，读文件" : "@ProjectWriter 开发任务 demo。修改"};
  let clicks = 0, chips = [];
  const visible = {getClientRects:()=>[1], getAttribute:()=>null};
  const editor = {...visible, innerText:"", contains:()=>true, querySelectorAll:()=>chips};
  const submit = {...visible, innerText:"发送", click:()=>clicks++};
  const option = {...visible, innerText:app, click:()=>{
    editor.innerText = marker + " \ufeff"+app+"\ufeff ";
    chips = [{innerText:app}];
  }};
  const ctx = {location:new URL(url), getSelection:()=>({}), document:{
    execCommand:(_, flag, value)=>{editor.innerText+=value;},
    querySelectorAll:s=>s.includes("at-mentions") ?
      (editor.innerText.endsWith("@"+app) ? [option] : [{...visible,innerText:"Other"}]) :
      s.includes("ql-editor") ? [editor] : s==="gem-attachment" ? [] : [submit]
  }};
  vm.runInNewContext(source("page").replace("let observer = null;",
    "let observer = null; globalThis.attach=attachReader;"),ctx);
  await ctx.attach(editor, job);
  assert.deepEqual((await ctx.geminiChat("send",job)).ok,true);
  chips.push({innerText:"ProjectReader"});
  assert.match((await ctx.geminiChat("send",job)).error,/标签/);
  chips = [{innerText:app==="ProjectReader" ? "ProjectWriter" : "ProjectReader"}];
  assert.match((await ctx.geminiChat("send",job)).error,/标签/);
  chips = [];
  editor.innerText = marker + " " + job.prompt;
  assert.match((await ctx.geminiChat("send",job)).error,/标签/);
  assert.equal(clicks,1);
});

test("only a matching native ProjectReader card gets one click", async () => {
  const policy = {project:"demo", folders:{"Data":[".json"]}, files:["Version.txt"], git:true};
  const local = {location:new URL(url)};
  vm.runInNewContext(source("page").replace("let observer = null;",
    "let observer = null; globalThis.permitted=permitted; globalThis.approve=approve; grant=globalThis.policy; grantedMarker='tag';"),
    Object.assign(local,{policy}));
  const text = (tool,args) => 'ProjectReader\nLet Gemini use "'+tool+'" from ProjectReader\nTool: '+tool+'\n'+args+'\n拒绝\n允许';
  const project = "project: demo";
  for (const tool of ["task edit","task export","job start","job stop"])
    assert.equal(local.permitted(text(tool,project),policy),false);
  assert.ok(local.permitted(text("read files",project+"\nranges: Data/x.json:1:500|Version.txt:2:1000"),policy));
  assert.ok(local.permitted(text("read files",project+"\nranges: Data/x.json:620-660|Version.txt:1805-1850"),policy));
  for (const span of ["1805:1850","1850-1805","1-1001","0-12"])
    assert.equal(local.permitted(text("read files",project+"\nranges: Version.txt:"+span),policy),false);
  assert.ok(local.permitted(text("search text",project+"\ndirectory: Data"),policy));
  assert.equal(local.permitted(text("search text",project+"\ndirectory: ../Data"),policy),false);
  for (const bad of ["Data/../oops.json:1:2","Keys.txt:1:1","Data/x.json:0:1","Version.txt:1:1001",
                     "Version.txt:1:1|".repeat(8)+"Version.txt:1:1"]) {
    assert.equal(local.permitted(text("read files",project+"\nranges: Data/x.json:1:2|"+bad),policy),false);
  }
  for (const [name,args] of [["list projects",""],["find files",project],["search text",project+"\nkeyword: Sample"],
    ["read file",project+"\npath: Data/x.json"],["git history",project],
    ["git diff",project+"\npath: Version.txt"]]) assert.ok(local.permitted(text(name,args),policy), name);
  for (const [name,args] of [["write file",project],["search text","project: other"],
    ["read file",project+"\npath: Data/x.txt"],["find files",project+"\nproject: other"],
    ["read file",project+"\npath: Data/../private.json"],["git diff",project+"\ncmd: execute"]])
    assert.equal(local.permitted(text(name,args),policy),false);
  let clicked=0;
  const visible = {getClientRects:()=>[1],closest:()=>null};
  const card = {...visible,innerText:text("find files",project),querySelectorAll:()=>[
    {...visible,getAttribute:()=>"拒绝",click:()=>assert.fail()},
    {...visible,getAttribute:()=>"允许",click:()=>clicked++}]};
  const response={querySelectorAll:()=>[card]};
  const malformed = {...card,innerText:text("read files",project+"\nranges: Version.txt:1805:1850")};
  const issue = {};
  assert.equal(local.approve({querySelectorAll:()=>[malformed]},{marker:"tag"},issue),false);
  assert.equal(issue.invalidRange,true);
  assert.equal(clicked,0);
  assert.equal(local.approve(response,{marker:"other"}),false);
  assert.equal(local.approve({querySelectorAll:()=>[card,card]},{marker:"tag"}),false);
  assert.equal(local.approve(response,{marker:"tag"}),true);
  local.approve(response,{marker:"tag"});
  assert.equal(clicked,1);
  const permanent = name => ({...card,innerText:card.innerText+"\n"+name,
    querySelectorAll:()=>[...card.querySelectorAll(),{...visible,getAttribute:()=>name,click:()=>clicked+=10}]});
  assert.ok(local.approve({querySelectorAll:()=>[permanent("始终允许")]},{marker:"tag"}));
  assert.equal(clicked,2);
  policy.preferAlways=true;
  for (const name of ["始终允许","Always allow"]) {
    const choice=permanent(name);
    assert.ok(local.approve({querySelectorAll:()=>[choice]},{marker:"tag"}));
    assert.equal(local.approve({querySelectorAll:()=>[{...choice,innerText:choice.innerText.replaceAll("ProjectReader","Other")}]},{marker:"tag"}),false);
  }
  assert.equal(clicked,22);
  assert.ok(local.approve({querySelectorAll:()=>[{...card}]},{marker:"tag"}));
  assert.equal(clicked,23);
});

test("only a native consent decision can extend a marked chat", async () => {
  const ctx = {location:new URL(url)};
  vm.runInNewContext(source("page").replace("let observer = null;",
    "let observer = null; globalThis.belongs=belongs;"),ctx);
  const decision = {innerText:"你说 允许\n\n允许"};
  const card = {innerText:'ProjectReader\nLet Gemini use "read file" from ProjectReader',
    querySelectorAll:()=>[{disabled:true},{disabled:true}]};
  const first = {querySelector:()=>({innerText:marker}),querySelectorAll:()=>[card]};
  const second = {querySelector:()=>decision,querySelectorAll:()=>[]};
  assert.ok(ctx.belongs([first,second],marker));
  const history=[];
  assert.ok(ctx.belongs([first,{...second,querySelector:()=>({innerText:"始终允许"})}],marker,history));
  assert.equal(JSON.stringify(history),JSON.stringify([{tool:"read_file",allowed:true}]));
  const hidden = {querySelector:()=>({innerText:"", textContent:marker}),
    querySelectorAll:()=>[{...card,innerText:"",textContent:'ProjectReaderLet Gemini use "read file" from ProjectReader'}]};
  const allowed = {querySelector:()=>decision,querySelectorAll:()=>[card]};
  const folded = {...allowed, querySelector:()=>({innerText:"", textContent:"你说 允许允许"})};
  assert.ok(ctx.belongs([hidden,folded,allowed,allowed,allowed,second],marker));
  assert.ok(ctx.belongs([hidden,allowed,allowed,allowed,second],marker));
  assert.equal(ctx.belongs([hidden,allowed,allowed,allowed,second],"unrelated"),false);
  assert.equal(ctx.belongs([first,second],"wrong"),false);
  decision.innerText="next question";
  assert.equal(ctx.belongs([first,second],marker),false);
  decision.innerText="允许";
  first.querySelectorAll=()=>[];
  assert.equal(ctx.belongs([first,second],marker),false);
});

test("permission card never counts as an answer even with Copy available", async () => {
  let text = 'ProjectReader\nLet Gemini use "find files" from ProjectReader\nTool: find files\n拒绝\n允许';
  const response = {get innerText() {return text;}, querySelectorAll: sel =>
    sel === "message-content" ? [{innerText:text}] : []};
  const turn = {getClientRects: () => [1],
    querySelector: sel => sel.startsWith("user-query") ? {innerText: marker} : response,
    querySelectorAll: sel => sel === "button" ? [{getAttribute: () => "Copy response"}] : []};
  const ctx = {location:new URL(url), document:{
    querySelectorAll: sel => sel === ".conversation-container" ? [turn] : []}};
  vm.runInNewContext(source("page"), ctx);
  const read = () => ctx.geminiChat("read", {marker,url,approvalAware:true});
  assert.equal((await read()).phase, "approval_required");
  assert.equal((await read()).answer, undefined);
  assert.match((await ctx.geminiChat("read", {marker,url})).failure, /授权/);
  text = "actual answer";
  assert.equal((await read()).answer, undefined);
  assert.equal((await read()).answer, "actual answer");
});

test("read-only snapshot requires the original turn and never uses the editor", async () => {
  const turn = {
    getClientRects: () => [1],
    querySelector: sel => sel.startsWith("user-query") ? {innerText: marker} :
      {querySelectorAll: () => [{innerText: "verified"}]},
    querySelectorAll: sel => sel === "button" ? [{getAttribute: () => "Copy response"}] : []
  };
  const ctx = {location: new URL(url), document: {
    querySelectorAll: sel => sel === ".conversation-container" ? [turn] : []}};
  vm.runInNewContext(source("page"), ctx);
  const job = {observeOnly:true, url, marker, prompt:"", model:"carbon"};
  assert.equal((await ctx.geminiChat("prepare", job)).model, "carbon");
  assert.equal((await ctx.geminiChat("send", job)).ok, true);
  assert.equal((await ctx.geminiChat("read", {url,marker})).answer, undefined);
  assert.equal((await ctx.geminiChat("read", {url,marker})).answer, "verified");
  assert.ok((await ctx.geminiChat("read", {url,marker:"other"})).error);
});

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

for (const missing of [false, true]) test("late reply without resending, lost tab=" + missing, async () => {
  let resumes = 0;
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
    windows: {create: async () => {
      if (reads) tab.id = 7;
      return {id: 2, tabs: [tab]};
    }},
    tabs: {get: async () => tab, remove: async id => closed.push(id)},
    scripting: {executeScript: async ({args}) => {
      if (!args) return [];
      if (args[0] === "send") sends++;
      if (args[0] === "resume") {
        resumes++;
        assert.equal(args[1].marker, marker);
        assert.equal(args[1].url, url);
      }
      if (args[0] === "read") {
        if (missing && reads === 1 && !resumes) throw Error("No tab with id: 4");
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
  assert.equal(resumes, missing ? 1 : 0);
  assert.deepEqual(events, ["sending", "waiting", "finished"]);
  assert.deepEqual(closed, []);
  await run({action: "stored", job_id: "other", close: true});
  assert.deepEqual(closed, []);
  await run({action: "stored", job_id: "example", close: true});
  assert.deepEqual(closed, [missing ? 7 : 4]);
});
