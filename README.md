# Gemini Chat MCP

在 Claude 或 Codex 里直接问 Gemini。你负责提问，工具打开 Gemini、发送问题，再把回答带回来。之后说一句“接着问”，就能沿用上次对话。

**适用于 Windows 11。** 通过 Chrome 扩展使用已登录的 Gemini 网页版。多个问题共用一个专用窗口，各自使用独立标签页。使用你自己的 Gemini 账号和额度，无需填写 API 密钥，也不用开启公网服务。

**建议先用 Carbon。** 新建对话和追问都默认用 Carbon。Hydrogen 也可以试。Neon 偶尔会答到一半突然拒答，收到文字后也要检查它有没有答完。

[下载 ZIP](https://github.com/edwinzhu68-ops/gemini-chat-mcp/archive/refs/heads/main.zip) · [给 AI 的操作指南](AGENTS.md) · [常见问题](#常见问题)

## 装好之后，试着这么说

> 用 gemini_chat 问一下 Gemini，给我想三个适合周末做的早餐。选 Carbon，思考等级中。

等它回答后，再说：

> 继续刚才那段对话。家里没有鸡蛋，帮我换一份菜单。

如果你习惯让 AI 帮忙安装，把下面这段发给 Claude Code 或 Codex 即可。

> 请阅读 https://github.com/edwinzhu68-ops/gemini-chat-mcp 的 README.md 和 AGENTS.md，在我的 Windows 电脑上安装到当前客户端。需要我加载 Chrome 扩展时请告诉我具体目录。保留已有 MCP 配置。装好后先检查工具，再用网页版发一道简单算术题并追问一次。遇到 Google 登录请交给我。

## 同一个助手同时问几道题

> 用 gemini_parallel 同时问两个问题。第一页用 Carbon 给我想三个早餐方案，第二页用 Hydrogen 帮我列三种午餐。把两份答案都回到这里。

一个 Claude 或 Codex 会话就能发起整批任务。每道题有自己的 Gemini 上下文，答完后按提问顺序一起返回。单个问题也默认等到答完，直接回到发起调用的会话。请保持原会话和 Chrome 开着。客户端取消调用、超时或关闭会话后，桥无法主动唤醒它。已有任务编号时可以让助手继续取结果。

## 自己安装

1. 确认安装了 [Python 3.11](https://www.python.org/downloads/windows/)，安装时勾选 **Add Python to PATH**。用 [Chrome](https://www.google.com/chrome/) 打开 [Gemini](https://gemini.google.com/app)，登录并确认能正常发消息。有多个 Chrome 个人资料时，先确认默认账号。
2. 下载 ZIP，解压到一个以后不会移动的目录，例如 `D:\Tools\gemini-chat-mcp`。不要直接在压缩包里运行。
3. 在这个文件夹的地址栏输入 `cmd`，按回车，然后运行 `setup.cmd`。它会安装本项目专用的 Python 依赖、运行测试、为当前 Windows 用户注册 Chrome 本机通信程序，并显示两条带有实际安装路径的命令。
4. 在已登录 Gemini 的 Chrome 地址栏输入 `chrome://extensions`。打开右上角的 **开发者模式**，点 **加载已解压的扩展程序**，选解压目录里的 **extension** 文件夹。只在一个 Chrome 个人资料里加载。扩展只申请 Gemini 网站访问权限、本机通信、脚本执行和存储权限。
5. 用 Codex 就复制执行以 `codex mcp add` 开头的那条。用 Claude Code 就执行 `claude mcp add` 那条。两个都用就分别执行。**只执行 setup.cmd 还没有注册工具。**
6. 新开一个 Claude Code 或 Codex 会话，问“请调用 gemini_status，告诉我默认用哪个客户端”。看到 `connected: true` 后，再试上面的早餐问题。找不到工具时完全退出并重开对应客户端。

<details>
<summary>使用 Claude Desktop 普通聊天，或想手动配置</summary>

打开 Claude Desktop 的开发者设置，编辑 MCP 配置。在已有的 `mcpServers` 下增加 `gemini_chat` 这一项。保留其他配置，把下方两处目录改成你的实际路径。保存并完全退出后重新启动 Claude Desktop。

```json
{
  "mcpServers": {
    "gemini_chat": {
      "command": "D:/Tools/gemini-chat-mcp/.venv/Scripts/python.exe",
      "args": ["-X", "utf8", "D:/Tools/gemini-chat-mcp/bridge.py", "Claude"]
    }
  }
}
```

Codex 也可以在 `~/.codex/config.toml` 里添加下面这段。已经用命令注册过就跳过。

```toml
[mcp_servers.gemini_chat]
command = "D:/Tools/gemini-chat-mcp/.venv/Scripts/python.exe"
args = ["-X", "utf8", "D:/Tools/gemini-chat-mcp/bridge.py", "Codex"]
startup_timeout_sec = 30
tool_timeout_sec = 1300
```

</details>

## 怎么选模型

| 想做什么 | 可以怎么说 |
| --- | --- |
| 快速问答 | 用 Hydrogen，低思考 |
| 日常分析 | 用 Carbon，中思考 |
| 复杂代码问题 | 用 Carbon，高思考 |
| 让 Gemini 自己选 | 选自动模式，思考等级保持当前 |
| 同时问两件事 | 分别开两个网页对话，各自回答。请把两个会话编号都给我 |
| 换一个助手接着问 | 在另一端提供原来的 `chat_id`，让它调用 `gemini_reply`。两边要在同一台电脑使用同一安装目录 |

模型和思考等级以你的账号菜单为准。默认使用 Carbon，思考等级沿用该模型当前设置。若账号没有 Carbon，请明确指定可用的模型或用 current 沿用页面选择。选模型会改变 Gemini 界面里的设置。不同对话可以同时等回复。同一段对话的追问会排队。

## 常见问题

**每个问题都会弹出一个窗口吗？** 第一次提问会创建专用窗口。之后在同一窗口开标签页，追问时打开之前的对话网址。扩展会在专用窗口里依次选中新页并发送问题，各页可以同时等回答。为避免 Chrome 暂停后台页面，扩展会每隔约 7 秒轮流选中还在等回复的标签页。它不会主动聚焦整个窗口。请把日常浏览放在其他窗口。

**哪些标签页会关闭？** 正常答完后，仍在后台且没有草稿的任务页会自动关闭。当前选中的页和出错的页会保留。所有任务结束后可以关闭专用窗口，下次会重建。工作时请勿切换模型、编辑草稿或刷新扩展。刷新会断开进行中的任务，之后首次提问会新建专用窗口。

**显示 connected 为 false 怎么办？** 确认 Chrome 已启动，安装目录没有移动。运行过 setup.cmd 后，在 Chrome 扩展菜单里点击 Gemini Chat MCP 图标重连。更新扩展文件后在 chrome://extensions 点该扩展的刷新箭头。仅连接成功还不能证明 Google 已登录。

**要装 Gemini APP 吗？** 不需要。当前版本只用 Chrome 网页版，不会自动切到桌面 APP。

**长任务经常被客户端打断怎么办？** 如果使用 Codex，可以在已有的 `[mcp_servers.gemini_chat]` 下设置 `tool_timeout_sec = 1300`。其他客户端也可能有自己的超时限制，可以让助手每次等 25 秒，没答完就自动续查。

**为什么显示等待中？** 有些回答要等几分钟。让 AI 拿原来的 `job_id` 调用 `gemini_result`。不要把问题再发一遍。若提示发送状态未知，先看原对话。

**为什么有时拒答？** Gemini 能正常返回文字，也可能拒绝回答。试着检查对话内容和当前模型。工具不会自行换模型重发。客户端更新、不同语言或账号菜单也可能影响识别，目前主要测试简体中文界面。

**它能直接读我电脑的文件吗？** 这个工具负责传递文字。若 Gemini 已连接其他工具，提问可能触发它们。图片、附件、语音不在支持范围内，代码排版也可能与网页不同。

**数据存在哪里？** 问题会发给 Google，可能出现在 Gemini 历史记录中。每条问题前会有来源和短编号，用于核对回复。安装目录的 `.runtime` 短暂存放待发送问题，保存本地回答、会话链接和任务状态。不要分享这个目录，也不要发送密码、密钥或无权外传的内容。仅给可信的本机客户端使用。

**如何卸载？** 用命令注册的用户运行 `codex mcp remove gemini_chat` 或 `claude mcp remove gemini_chat -s user`。手动配置的用户移除对应配置项，重启客户端。然后从 Chrome 移除扩展，在安装目录运行 `.venv\Scripts\python.exe native.py remove` 注销本机通信程序。卸载不会清除 Google 端的对话。

这是独立开发的社区工具。使用前请确认符合账号和组织的使用规定。
