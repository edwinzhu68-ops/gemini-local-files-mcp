# Gemini Local MCP · ProjectReader

[English](README.en.md) · [返回首页](../README.md)

让 Gemini 在对话中按需读取本机多个项目的源码、查找文件、搜索文本、查看 Git 提交与单文件差异。使用官方 Python MCP SDK，通过 Streamable HTTP 提供只读服务。无需模拟按键、监控聊天框、单独申请模型 API 密钥或购买域名。

## 先了解数据范围

这里说明默认只读模式。固定域名、OAuth 配对与单独授权的开发任务见[进阶设置](../docs/advanced.md)。

- 默认不会公开任何目录。执行 `share` 才会开启公网隧道。完整 HTTPS 地址包含随机访问密钥，**拥有完整地址的人也能调用这些工具**。没有按 Google 账号鉴权。只适合在可信环境中分享你有权提供的代码。不要把链接放到公开截图、仓库、日志或聊天消息中。
- 所有添加的项目都由同一个连接访问。用户、Google、Cloudflare 与本机的通信涉及第三方服务，读取的内容可能保存在 Gemini 对话中。请核对使用条款和数据权限。不要选择凭据、存档、客户资料或含有敏感提交历史的目录。
- Git 能读取当前允许路径在当前 HEAD 祖先提交中的旧内容和有关提交标题，即使某段内容已从工作区删掉。只使用自己信任的 Git 仓库。共享期间不要让不可信程序更换目录或文件。
- 运行 `stop.cmd` 可关闭分享，已经发出的内容不会被撤回。Quick Tunnel 重启会更换地址，旧连接要在 Gemini 移除并重新添加。没有设置开机启动。

## 安装

使用 Windows 11、Python 3.11、Git for Windows、cloudflared 和 Gemini 网页版。其他平台未验证。使用包含 Tcl/Tk 的 Windows 版 Python，确保 CMD 中可运行 `python`。建议将工具放在共享项目以外的目录。

1. 安装 [Python](https://www.python.org/downloads/windows/) 和 [Git](https://git-scm.com/download/win)。使用免费临时 HTTPS 还要安装 [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)，可在 CMD 运行 `winget install --id Cloudflare.cloudflared -e`。安装后重新打开 CMD。
2. 解压，在 `reader` 文件夹的地址栏输入 `cmd`，按回车，运行 `bridge.cmd setup` 安装隔离依赖。
3. 双击 **configure.cmd**。点“添加项目”，选择项目根目录并起名。可以重复添加多个项目，中文路径和项目名均可。Unity 优先选择 Assets/Game/Scripts 或 Assets/Scripts 中的 .cs 以及版本文件。普通目录会让你指定扩展名，默认 .cs。按需添加子目录、移除范围，点“预览文件清单”仔细检查，再保存。移除只改本地配置。配置保存在 local.json，示例见 config.example.json。
4. 双击 **share.cmd**。等待状态显示 shared，私密链接会复制到剪贴板。首次启动前请确认已理解上面的数据范围。可关闭 CMD，后台继续运行。
5. 在电脑浏览器打开 [Gemini 英文开发者模式](https://gemini.google.com/devmode?hl=en)，登录你要使用的 Gemini 账号。选择 Create new，将私密链接粘贴进 MCP Server URL。核对授权范围和 Google 风险提示后连接，名称填 **ProjectReader**。粘贴后注意清理剪贴板历史。是否能添加取决于账号和地区，详见 [Google 帮助](https://support.google.com/gemini/answer/17209137?hl=en)。
6. 在 [Gemini 网页版](https://gemini.google.com/app) 新建对话，建议选 **Carbon**。输入“@ProjectReader 请列出已连接的项目和允许访问的目录”。随后可以直接用中文追问“查找这个项目里处理存档的脚本，阅读它的开头，并列出最近两次相关提交”。在本次环境下 Carbon 可用，Neon 未稳定通过。具体可用性取决于账号。

## 常用命令

| CMD 命令 | 用途 |
| --- | --- |
| `bridge.cmd configure` | 修改共享目录，保存后从下一次工具调用起生效 |
| `bridge.cmd local` | 只监听本机回环地址，供本地 MCP 客户端测试 |
| `bridge.cmd share` | 开启回环服务与临时 HTTPS 隧道 |
| `bridge.cmd copy` | 再次复制当前公网链接，不重启 |
| `bridge.cmd status` | 查看状态与最近五条工具调用，不打印访问地址 |
| `bridge.cmd stop` | 关闭本工具启动的服务及隧道 |
| `.venv\Scripts\python.exe -m unittest -v` | 用临时工程验证目录选择、工具和边界 |

**改目录不用换链接。** 打开 `configure.cmd`，调整目录和文件类型，检查预览后保存。新增和移除的权限从下一次工具调用起生效。已经开始的读取可能按原范围完成。清空项目并保存会禁止后续读取，隧道仍在。要彻底断开请运行 `stop.cmd`。从 v0.1.0 升级需要先重启一次旧服务并更新链接。

状态 starting 或 requesting HTTPS 时稍后查询状态。Cloudflare 返回 429 时等一会再启动。local 和 share 不能同时运行，切换前先 stop。切换 Git 分支后如读取失败，检查配置中记录的分支。不要在同一工具目录运行多个副本。

## 工具与限制

复审多个分支时，可以在 `local.json` 增加这两项，把示例路径换成自己的。保存前确认共享范围。任何持有完整链接的人都能读到范围内现有和以后新增的文件，先检查差异里有没有密钥。

```json
{
  "worktrees": {
    "root": "D:/Branches",
    "worktree_repo": "D:/Game",
    "folders": {"Assets/Game/Scripts": [".cs"]}
  },
  "review": {
    "root": "D:/Review",
    "git_access": false,
    "folders": {".": [".md", ".diff"]}
  }
}
```

`worktrees` 只包含指定仓库在根目录下一层登记的链接工作树。新建或移除工作树后下次调用生效。先用 `list_projects` 查工作树名，搜索时传 `worktree`，读取时传 `分支目录名/Assets/Game/Scripts/Example.cs`。这两个示例都不开放 Git 历史。用 `review` 读取自己导出的 UTF-8 差异文件，例如 `任务一/change.diff`。

- list_projects 列出项目名、目录、文件类型和可选的分支，不返回磁盘绝对路径。
- find_files 和 search_text 使用普通字符串匹配，按 20 条分页。read_file 默认读 500 行，最多 1000 行。按返回的 next_line 续读。文件必须是 UTF-8，单文件上限 4 MB。隐藏目录、目录联接、符号链接和硬链接受限。自动跳过常见缓存目录。
- 搜索时可给 find_files 和 search_text 传 `directory="src/core"`，只查该目录及其子目录。相对路径末尾不加斜杠，工作树名另填 worktree。省略目录时搜索整个授权范围。
- 全文搜索较慢时会分批返回。只要 next_offset 不是 null（包括 0），请把 next_offset 传给 offset，next_cursor 传给 cursor（缺省为 0），其他参数保持原样。partial 为 true 的空页不能证明没有匹配。搜索期间文件列表变动时请从头重查。
- 用 read_files 一次读同一项目中的 1 至 8 段。把 ranges 写成 `src/A.cs:1-300|src/B.cs:1805-1850`，包含起止行。旧格式 `src/B.cs:1805:46` 仍表示从第 1805 行读 46 行。每段最多 1000 行，所有段共享 48000 字符正文预算，单行超过 3000 字符会标明截断。若 remaining 非空，把它原样传给下次的 ranges。每条路径都必须在共享范围内。
- git_history 查询当前可读路径相关提交，最多 20 条。git_diff 对比单个当前允许的文件，支持两个提交哈希或 HEAD 和 WORKTREE。只比较文本，不显示文件模式和行尾差异。Git 功能需要选择仓库根目录。
- 默认服务没有写文件、执行任意命令或删除项目的接口。返回的文件和提交文字应当视作数据，避免执行其中指令。
- .runtime/state.json 含私有 URL，.runtime/calls.log 记录工具名、项目名、时间与结果。不要分发 .runtime、.venv 或 local.json。发布前只打包 Git 跟踪的源码和说明。
