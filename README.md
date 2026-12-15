# Gemini Chat MCP

**在 Claude 或 Codex 里问 Gemini，答案直接回到你正在聊的窗口。** 不用自己切网页、复制问题、再把答案贴回来。

比如，你可以这样问 Claude。

> 帮我问问 Gemini，这句提示“操作失败，错误码 1001”怎么写才让玩家看得懂？已知原因是背包满了。

等回答回来，再说“接着问它，能不能缩到 10 个字以内？” Gemini 会记得上一条说的是背包满了。

[下载 ZIP](https://github.com/edwinzhu68-ops/gemini-chat-mcp/archive/refs/heads/main.zip) · [自己安装](#自己安装) · [常见问题](#常见问题) · [给 AI 的操作指南](AGENTS.md)

## 让 AI 帮你装

准备一台 **Windows 11** 电脑，用 [Chrome](https://www.google.com/chrome/) 登录 [Gemini 网页版](https://gemini.google.com/app)，先确认你自己能正常提问。用的是你自己的 Gemini 账号和额度，不用装 Gemini 桌面版，也不用申请 API 密钥。

**把下面整段复制给这台电脑上的 Claude Code 或 Codex。**

```text
请帮我安装 https://github.com/edwinzhu68-ops/gemini-chat-mcp
先读 README.md 和 AGENTS.md，再把 gemini_chat 接到我现在用的助手里。
保留我原来的设置。需要我加载 Chrome 扩展时，请告诉我选哪个文件夹。
装好后请实际问 Gemini 一道算术题，再追问一次，把两次答案都发回这里。
```

Chrome 这一步需要你亲手点几下。在地址栏输入 `chrome://extensions` 并回车，打开右上角的 **开发者模式**，点 **加载已解压的扩展程序**，选 AI 告诉你的 **extension** 文件夹。看到 **Gemini Chat MCP** 卡片，开关已打开，就可以告诉 AI “装好了，继续测试”。

## 怎么知道装好了？

在 Claude 或 Codex 里新开一个对话，先后发这两句。

> 用 gemini_chat 问 Gemini，记住代号海星，17 加 8 是多少？只回复代号和结果。

> 接着问刚才的 Gemini，把上次的结果加一，代号也写出来。

如果先收到 **海星 25**，再收到 **海星 26**，说明提问、收回答、接着聊都通了。

## 一次问几个问题

想让 Gemini 分头做两件事，只要在同一个聊天窗口里发一条消息。

> 用 gemini_parallel 同时问 Gemini 两个问题。第一题用 Carbon，给我三种不用鸡蛋的早餐。第二题用 Hydrogen，列三份适合带去上班的午餐。两份答案都发回这里。

Chrome 会开一个专用窗口，每道题用一个标签页。你会看到标签页自己切换，这是为了让 Chrome 继续加载回答。**不用你点，也不用一直把 Chrome 放在最前面。** 你可以在别的窗口做自己的事，等这批问题答完，助手会按提问顺序把答案带回来。

**选哪个模型？** 建议先用默认的 **Carbon**。简单问题可以试 **Hydrogen**。**Neon 有时答到一半会突然拒答**，甚至简单算术题也遇到过。工具不会偷偷换模型重发。

想指定思考程度，直接说“用 Carbon，思考等级选高”。可选模型和等级取决于你的 Gemini 账号。如果菜单里没有 Carbon，就说“沿用网页当前的模型”。

## 自己安装

如果 AI 已经帮你装好，跳过这一节。

1. **准备好 Python 和 Chrome。** 安装 [Python 3.11](https://www.python.org/downloads/windows/)，安装时勾选 **Add Python to PATH**。在 Chrome 里登录 Gemini。
2. **解压下载包。** [下载 ZIP](https://github.com/edwinzhu68-ops/gemini-chat-mcp/archive/refs/heads/main.zip)，右键选“全部解压”。打开解压后的文件夹，直到能同时看到 `setup.cmd` 和 `extension`。安装后别移动这个文件夹。
3. **运行安装程序。** 在文件夹上方的地址栏输入 `cmd`，按回车。在弹出的黑色窗口输入 `setup.cmd`，再按回车。程序会安装所需组件、运行测试，并让 Chrome 能和这台电脑上的助手通信。看到两条安装命令后，先别关窗口。
4. **加载扩展。** 在登录了 Gemini 的 Chrome 地址栏输入 `chrome://extensions`。打开 **开发者模式**，点 **加载已解压的扩展程序**，选择第 2 步看到的 `extension` 文件夹。只在一个 Chrome 个人资料里加载。
5. **告诉助手去哪里找工具。** 回到黑色窗口，按下表操作。这一步做完，助手才能找到工具。
6. **重新打开助手**，试试上面的“海星”两句话。

| 你用的是 | 第 5 步怎么做 |
| --- | --- |
| Claude Code | 复制以 `claude mcp add` 开头的整行，粘贴回黑色窗口，按回车 |
| Codex | 复制以 `codex mcp add` 开头的整行，粘贴回黑色窗口，按回车 |
| 两个都用 | 把安装程序给出的两条命令分别执行一次 |
| Claude Desktop 普通聊天，或电脑提示找不到命令 | 展开下面的手动设置 |

<details>
<summary>点这里查看 Claude Desktop 和 Codex 的手动设置</summary>

下面用 `D:\Tools\gemini-chat-mcp` 举例，请换成你电脑上能看到 `bridge.py` 的文件夹。先备份原配置。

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

## 常见问题

**助手说找不到工具，怎么办？**

先确认做过安装第 5 步，再完全退出并重新打开助手。让它“调用 gemini_status，检查扩展是否已连接”。如果显示 `connected: false`，打开 Chrome，点地址栏旁的拼图图标，再点 **Gemini Chat MCP** 重连。连接成功后还要确认网页已登录。

**等了很久，要再发一次吗？**

先别重发。可以告诉助手“用刚才的任务编号继续取结果”。如果它说不确定有没有发出去，先看 Gemini 原对话。请保持 Chrome 和原会话开着，关闭后工具无法主动把答案送进已关闭的聊天。

**为什么有些标签页还在？**

答完后，工具会关闭没有草稿的后台任务页。当前选中的页和出错的页会留下。全部答完就能关闭专用窗口。任务进行中请别刷新扩展、改模型或编辑输入框。

**Claude 问过的问题，Codex 能接着问吗？**

可以。先让 Claude “把这段 Gemini 对话的编号 `chat_id` 给我”，再把编号交给 Codex，说“接着这段 Gemini 对话问”。两边要用同一台电脑、同一个安装文件夹和同一个 Gemini 账号。

**Gemini 能直接翻我电脑里的文件吗？**

这个工具只传文字，不提供本地文件读取、图片或附件上传。如果你另外给 Gemini 接了文件工具，提问可能会用到它们。

**哪些内容会发出去？**

发给 Gemini 的文字会交给 Google 处理，可能保存在 Gemini 历史记录里。请勿发送密码、密钥或未经允许的资料。每条问题前的短编号用来核对答案。安装目录里的 `.runtime` 会临时存放待发问题，并保留回答、对话链接和任务状态，请勿分享这个文件夹。

<details>
<summary>更新、长任务超时和卸载</summary>

- **更新**时先等所有任务结束。在原目录更新程序文件，保留 `.runtime`，重新运行 `setup.cmd`。在 `chrome://extensions` 找到 Gemini Chat MCP，点开关旁边的圆形箭头 ↻，再重启助手。已经注册过的命令不用重复执行。
- **长任务超时**时，可以告诉助手“每次等 25 秒，没答完就自动续查”。Codex 用户也可以在已有的 `[mcp_servers.gemini_chat]` 下设置 `tool_timeout_sec = 1300`。
- **卸载**时，用命令安装的用户运行 `codex mcp remove gemini_chat` 或 `claude mcp remove gemini_chat -s user`。手动配置的用户移除对应配置项。重启助手，从 Chrome 移除扩展，在安装目录的命令提示符里运行 `.venv\Scripts\python.exe native.py remove`。卸载不会清除 Google 端的对话。

</details>

这是独立开发的社区工具，主要在简体中文界面上测试。Gemini 网页改版可能影响使用。
