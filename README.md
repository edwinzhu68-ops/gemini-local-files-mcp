# Gemini Local Files MCP

简体中文 · [English](README.en.md) · [下载 Windows 预览版](https://github.com/edwinzhu68-ops/gemini-local-files-mcp/archive/refs/heads/main.zip) · [MIT 许可](LICENSE)

**让 Gemini 网页版直接读你电脑里的项目文件。Claude 和 Codex 也能调用它查代码，结果回到原来的对话。**

你选好允许读取的文件夹和文件类型，Gemini 就能自己找文件、搜代码、分段阅读，还能查看 Git 提交和改动。默认只读，不能改文件。

想固定连接地址、让后台标签页休眠，或者让 Gemini 在独立分支改代码并交回补丁？看[进阶设置](docs/advanced.md)。这些功能都需要单独开启。

![示例图：从选中的 settings.json 读取自动保存间隔，Gemini 回答 45 秒](docs/example.svg)

## 不想开公网连接，怎么让 Gemini 读文件？

用 Claude 或 Codex 调用后台 Chrome 时，可以把指定文件打成一份带行号的 TXT 附件。直接发附件不需要隧道，也不用在 Gemini 添加 ProjectReader。文件内容仍会上传到 Google，可能保留在聊天记录里。请只选可以分享的资料。

1. 安装[对话桥](#自己安装)，登录专用 Chrome。在 `reader` 里用 `configure.cmd` 选择项目和允许的文件类型，保存即可。比如把 [demo](demo) 配成 `demo`，只允许 `.json`。
2. 在桥的 `.runtime/attachment-consent.json` 写入 `{"default":["demo"]}`。`default` 是专用 Chrome 账号代号。删掉这个文件即可停止后续上传。
3. 告诉 Claude 或 Codex “用 gemini_new_chat，project 填 demo，source_mode 填 local，source_files 填 `["settings.json"]`，问 Gemini 自动保存间隔是多少。”

已经接好 ProjectReader 的项目也可以启用上面的授权。默认 `auto` 优先让 Gemini 自己查，确认读取失败且有指定路径时才补发一次附件。`reader` 禁止附件。未指定行号时可能上传整个文件。批量任务书和精确选行见 [AI 使用说明](AGENTS.md)。

## 第一次试用

1. 先看 [Gemini 开发者模式](https://gemini.google.com/devmode?hl=en) 里有没有 **Create new**。没有这个入口的账号可能无法添加 ProjectReader。
2. 按 [读文件安装说明](reader/README.md) 操作。第一次只选下载包里的 [demo](demo) 文件夹，项目名填 `demo`，把文件类型改成 `.json`。预览时应该只有 `settings.json`。
3. 连接后在 Gemini 网页里问下面这句。

> @ProjectReader 请读 demo 里的 settings.json。游戏多久自动保存一次？最多留几个备份？请标出行号。

对照 [原文件](demo/settings.json)，第 2 行是 **45 秒**，第 3 行是 **3 个备份**。想确认它读到了你电脑上的版本，可以把本地的 45 改成 60，保存后让它重新读取。修改文件、添加或移除授权目录后都不用重启。打开 `reader/configure.cmd`，检查预览并保存，下一次读取就会使用新范围，链接保持不变。已开始的读取可能按保存前的范围完成。

## 怎么用

**可选的自动授权。** 只在信任当前 Gemini 账号里名为 ProjectReader 的连接时开启。桥按页面显示的连接名识别，无法从授权卡片验证服务器地址。把下面一行保存到安装目录的 `.runtime/reader-consent.json`，将 `game` 换成自己的项目代号。没有这个文件时默认手动确认。

```json
{"accounts":["default"],"extension":false,"projects":["game"],"prefer_always":false}
```

只对带 `project` 的新任务生效，支持列项目、找文件、搜索、读文件、查提交和查看差异。列项目会显示该连接的项目目录清单。文件请求仍受 ProjectReader 本地配置限制。切换账号需要另行指定代号。扩展模式设为 `true` 会信任装有扩展的 Chrome 账号，请只在一个个人资料启用。

无头模式可把 `prefer_always` 设为 `true`。匹配到已授权的 ProjectReader 请求时，桥优先点“始终允许”，网页只提供“允许”就逐次点。Google 决定记住授权的范围和时长，可能覆盖同一连接下的其他项目。删除本机配置会停止新任务自动点击，已保存的网页授权需要在 Gemini 中撤销。回答里的 `reader_decisions` 记录网页显示的授权操作，不能证明读取成功。

假设你把项目取名叫 `game`，装好后就可以这样问。

**在 Gemini 网页里直接问**

> @ProjectReader 在 game 里找到负责存档的代码，看看写盘失败时会不会丢进度。告诉我你读了哪些文件，问题在哪几行。

**在 Claude 或 Codex 里分头查**

> 用 gemini_parallel 查 game 项目，每题的 project 都填 game。让 Carbon 查存档，Hydrogen 查界面按键。让 Gemini 自己读文件，别把源码贴进问题里。两份结果都回到这里，再帮我逐条核实。

两个问题各用一个标签页。后台模式会自己启动 Chrome，扩展模式需要你保持 Chrome 开着。

后台模式没有回答时限。拿到会话网址后，如果网页已停止显示生成状态，正文仍空白且连续 2 分钟没有变化，桥会另开一页只读核对一次。只有原消息标记匹配且回答完整时才收取，否则继续等原页，不会重发。

如果页面没有可见进展，尚未取得会话网址满 3 分钟，或已有网址满 10 分钟，助手会收到 `stalled` 提示。后台继续收答。让助手按原任务编号查结果即可，不用重新提问。

遇到 Google 人机验证时，后台模式会弹出专用 Chrome 窗口，请本人完成验证。若还有其他回答在生成，会先等它们结束再打开。验证后窗口自动关闭，后台继续尚未发送的任务。没自动关窗时，可以在进入 Gemini 后手动关闭专用窗口。只有 HTTP 429 限流提示时，请等待限制解除，不要连续重试。

建议用默认的 **Carbon**。**Neon 有时答到一半会拒答**。可选模型和思考等级以你的账号为准。

## 让 AI 帮你装

在 Windows 11 上，把这段话复制给 Claude Code 或 Codex。[给 AI 的操作指南](AGENTS.md) 也写好了。

```text
请安装 https://github.com/edwinzhu68-ops/gemini-local-files-mcp
先读 AGENTS.md。帮我装好 ProjectReader 和 gemini_chat，保留已有配置。
先让我选择并确认允许读取的文件，再开启共享。私密链接由我自己粘贴到 Gemini。
最后请通过 Gemini 网页读取我指定的测试文件第一行，和本地原文对照。
```

**共享前请注意**，Gemini 需要通过 HTTPS 访问你的电脑。工具可以通过 Cloudflare 生成临时链接，不用买域名。**拿到完整链接的人也能读取你开放的内容，包括相关 Git 历史。** 请先用不含隐私的测试文件夹，不要把链接发给别人。读取的内容会交给 Google 处理。

- 只想让 Gemini 网页读文件，装 [reader 文件夹里的 ProjectReader](reader/README.md)。你的账号需要能在 [Gemini 开发者模式](https://gemini.google.com/devmode?hl=en) 添加连接。
- 还想让 Claude 或 Codex 直接提问，再装下面的对话桥。不用装 Gemini 桌面版，也不用 API 密钥。
- 用完双击 `reader/stop.cmd` 关闭共享。重新启动临时隧道后链接会变，需要在 Gemini 里更新连接。

## 自己安装

<details>
<summary>展开查看对话桥安装步骤和常见问题</summary>

先按 [ProjectReader 安装说明](reader/README.md) 选择文件夹、连接 Gemini。只在网页里读文件，到这一步就够了。还想让 Claude 或 Codex 调用 Gemini，再按下面操作。

1. **准备好 Python 和 Chrome。** 安装 [Python 3.11](https://www.python.org/downloads/windows/)，安装时勾选 **Add Python to PATH**。在 Chrome 里登录 Gemini。
2. **解压下载包。** [下载 ZIP](https://github.com/edwinzhu68-ops/gemini-local-files-mcp/archive/refs/heads/main.zip)，右键选“全部解压”。打开解压后的文件夹，直到能同时看到 `setup.cmd` 和 `extension`。安装后别移动这个文件夹。
3. **运行安装程序。** 在文件夹上方的地址栏输入 `cmd`，按回车。在弹出的黑色窗口输入 `setup.cmd`，再按回车。程序会安装所需组件、运行测试，并让 Chrome 能和这台电脑上的助手通信。看到两条安装命令后，先别关窗口。
4. **选择运行方式。** 试用后台模式就双击 `login.cmd`。在弹出的专用 Chrome 里登录使用 ProjectReader 的账号。进入 Gemini 后工具会尝试自动关窗，没关时可以自己关。以后登录有效时全程无窗口。想用原来的扩展就双击 `switch-account.cmd` 输入 `/chrome`，在日常 Chrome 打开 `chrome://extensions`，启用开发者模式，加载已解压的 `extension` 文件夹。
5. **告诉助手去哪里找工具。** 回到黑色窗口，按下表操作。这一步做完，助手才能找到工具。
6. **重新打开助手**，试试首页的查代码示例，把项目名换成你设置的名字。

**换账号**时双击 `switch-account.cmd`，输入 `work`、`home` 等自取代号。每个代号只登录一个 Google 账号。选已有代号就能切回来。切换只影响新对话，追问仍使用原账号。其他账号需要单独配置 ProjectReader。登录资料保存在本机 `.runtime/profiles`，不要分享这个目录。登录失效时请确认当前要登录的是对应代号的原账号。

| 你用的是 | 第 5 步怎么做 |
| --- | --- |
| Claude Code | 复制以 `claude mcp add` 开头的整行，粘贴回黑色窗口，按回车 |
| Codex | 复制以 `codex mcp add` 开头的整行，粘贴回黑色窗口，按回车 |
| 两个都用 | 把安装程序给出的两条命令分别执行一次 |
| Claude Desktop 普通聊天，或电脑提示找不到命令 | 展开下面的手动设置 |

<details>
<summary>点这里查看 Claude Desktop 和 Codex 的手动设置</summary>

下面用 `D:\Tools\gemini-local-files-mcp` 举例，请换成你电脑上能看到 `bridge.py` 的文件夹。先备份原配置。

打开 Claude Desktop 的开发者设置，编辑 MCP 配置。在已有的 `mcpServers` 下增加 `gemini_chat` 这一项。保留其他配置，把下方两处目录改成你的实际路径。保存并完全退出后重新启动 Claude Desktop。

```json
{
  "mcpServers": {
    "gemini_chat": {
      "command": "D:/Tools/gemini-local-files-mcp/.venv/Scripts/python.exe",
      "args": ["-X", "utf8", "D:/Tools/gemini-local-files-mcp/bridge.py", "Claude"]
    }
  }
}
```

Codex 也可以在 `~/.codex/config.toml` 里添加下面这段。已经用命令注册过就跳过。

```toml
[mcp_servers.gemini_chat]
command = "D:/Tools/gemini-local-files-mcp/.venv/Scripts/python.exe"
args = ["-X", "utf8", "D:/Tools/gemini-local-files-mcp/bridge.py", "Codex"]
startup_timeout_sec = 30
```

</details>

## 常见问题

**为什么有的任务能读，另一个却说没有工具？**

先核对项目名和目录。在 Gemini 新对话里用 `@ProjectReader` 要求读取一个明确的文件，在 reader 目录运行 `bridge.cmd status` 看最近的读文件记录。`gemini_status` 显示的是本地保存的配置。让 Gemini 调用 `list_projects` 核对实际范围。从 v0.1.0 升级时需要重启一次旧服务并在 Gemini 里换链接。模型报告没工具或配额不足时，那次审查没有完成。

**助手说找不到工具，怎么办？**

先确认做过对话桥安装第 5 步，再完全退出并重新打开助手。让它“调用 gemini_status，检查扩展是否已连接”。如果显示 `connected: false`，打开 Chrome，点地址栏旁的拼图图标，再点 **Gemini Chat MCP** 重连。连接成功后还要确认网页已登录。

**等了很久，要再发一次吗？**

只要 Gemini 还在回答，桥会继续等，Carbon 也没有回答时限。请保持 Chrome 和原会话开着。若网页显示“出现错误”和“重试”，这轮已失败，请先核对原标签页。别在网页和助手两边同时重发。

查文件时，如果网页已选中 ProjectReader，Gemini 却明确回答没有读取工具，桥会在原对话追问一次。这会多用一轮 Gemini 额度。用原来的 `job_id` 等结果即可。追问后，`first_job_id` 可查第一次回答，`reader_followup_count` 为 1。若最终仍有 `review_blocked`，这题不能算复审完成。

**标签页关了，还能接着问吗？**

可以。回答传回本机并保存后，工具会关闭自己的任务页，当前选中的也会关。说“接着刚才的对话问”，助手就能用原来的 `chat_id` 重新打开 Gemini 对话。请保留 Google 端的对话和本地 `.runtime` 目录。出错、检测到拒答、有草稿、固定或被移到其他窗口的页面会保留。

**Claude 问过的问题，Codex 能接着问吗？**

可以。先让 Claude “把这段 Gemini 对话的编号 `chat_id` 给我”，再把编号交给 Codex，说“接着这段 Gemini 对话问”。两边要用同一台电脑、同一个安装文件夹和同一个 Gemini 账号。

**哪些内容会发出去？**

发给 Gemini 的文字会交给 Google 处理，可能保存在 Gemini 历史记录里。请勿发送密码、密钥或未经允许的资料。每条问题前的短编号用来核对答案。安装目录里的 `.runtime` 会临时存放待发问题，并保留回答、对话链接和任务状态，请勿分享这个文件夹。

<details>
<summary>更新、长任务超时和卸载</summary>

- **更新**时先等任务结束。在原目录更新程序文件，保留 `.runtime` 和 `reader/local.json`，重新运行 `setup.cmd`。本版会检测本机扩展文件的变化，等桥里的任务完成再刷新，不会自行下载更新。从没有此功能的旧版升级时，先在 `chrome://extensions` 点一次 Gemini Chat MCP 的 ↻。手动刷新会打断在途任务。更新助手端的工具后请重开助手，已注册的命令不用重复执行。
- **助手提前结束等待**时，后台仍可继续取回答。客户端可能对单次调用限时，可以让助手保留任务编号，自动续查到完成。别重新发送问题。
- **卸载**时，用命令安装的用户运行 `codex mcp remove gemini_chat` 或 `claude mcp remove gemini_chat -s user`。手动配置的用户移除对应配置项。重启助手，双击 `reader/stop.cmd` 停止文件共享，在 Gemini 中移除 ProjectReader，再从 Chrome 移除扩展，在安装目录的命令提示符里运行 `.venv\Scripts\python.exe native.py remove`。卸载不会清除 Google 端的对话。

</details>

这是独立开发的社区工具，主要在简体中文界面上测试。Gemini 网页改版可能影响使用。


</details>
