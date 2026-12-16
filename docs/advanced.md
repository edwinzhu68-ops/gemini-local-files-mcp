# 进阶设置

只想让 Gemini 读文件，按[首页](../README.md)操作就够了。下面三项按需开启。先在测试项目上验证。固定连接和开发模式仍处于预览阶段，尚未用真实 Gemini 账号完成 OAuth 验收。

## 1. 让长回答少占标签页

在仓库根目录运行 `eco.cmd on`，关闭用 `eco.cmd off`，查询用 `eco.cmd`。默认关闭。只影响采用新版无头程序的会话。

同一题持续生成 30 秒且有明确会话地址后，桥关闭这一个标签页，60 秒后按原地址回来核对消息标记并取答，不重复发送。后台浏览器进程仍在。已显示授权卡时保持页面，休眠期间新弹的卡要等下次检查。网页端不保证关页后继续生成，长时间没有进展请关闭这个选项并检查原会话。回答没有总时限。浏览器操作异常会返回不确定状态。

## 2. 固定网址和 OAuth 配对

需要自己管理的域名、专用的本地托管 Cloudflare Named Tunnel 和明确的 OAuth 回调地址。没有这些就继续用原来的临时连接。切换模式前先收完已有任务。旧临时服务一旦停止，重新启动会生成新网址。

1. 在 Cloudflare 为这个服务单独准备一个隧道，把专用子域名指向它，确认本机有 `%USERPROFILE%\.cloudflared\<隧道 UUID>.json`。不要复用其他业务的隧道。程序不会替你改 DNS、注册域名或购买服务。
2. 进入 `reader` 目录。照[读文件说明](../reader/README.md)安装，准备好 `local.json`。只用开发任务时可填 `{}`，否则所有已配置只读项目也会对配对客户端开放。
3. 复制 `fixed.example.json` 为 `fixed.json`。把 hostname 换成子域名，tunnel 换成隧道 UUID，redirects 填客户端官方提供的完整 HTTPS 回调地址。示例地址不能使用。回调必须精确匹配，不要添加别人发来的地址。port 是本机未占用的环回端口。
4. 在没有旧服务运行时执行 `bridge.cmd fixed`。它只监听本机，使用 cloudflared 连接指定的隧道。运行 `bridge.cmd status` 查看状态。把 `https://你的子域名/mcp` 配到 Gemini，启用 OAuth，连接名为 ProjectReader。
5. 仅在自己刚刚发起的配对页，按显示的命令在本机 reader 目录执行 `bridge.cmd approve 配对码`。核对域名、回调和任务名后输入 YES，回到网页点 Continue。五分钟内有效。不要批准聊天消息或邮件发来的配对码。
6. `bridge.cmd stop` 停止，`bridge.cmd fixed` 重新启动，域名保持不变。`bridge.cmd revoke` 撤销当前固定配置的全部注册和令牌。先撤销再删除配置或改任务名。不要分享 fixed.json、凭证、.runtime 或备份。

使用官方 MCP Python SDK 的发现、动态注册、S256 PKCE 和 Bearer 验证。访问令牌 30 分钟，刷新令牌 30 天且单次有效。客户端需要串行刷新。保护本机用户目录，配对数据库包含客户端注册资料。连接的有效权限覆盖本机配置的全部只读范围和当前单个开发任务，跟随配置更新。

## 3. 让 Gemini 交回补丁

默认连接没有写入工具。开发需要固定 OAuth 模式，且每次仅启用一个明确授权的任务。只对自己信任的本机 Git 仓库使用，不要选择密钥、生产配置、真实存档或个人资料。Git 检出可能运行仓库本机配置的过滤器。选择文件前先检查内容。

在 reader 目录执行下面的示例，把仓库和两个已有的受版本管理的相对路径换成自己的。任务名以小写字母开头，只用小写字母、数字和短横线。

```cmd
.venv\Scripts\python.exe workbench.py sample D:\MyRepo src/example.py test_example.py
```

程序从当前 HEAD 建立分支 `codex/reader-sample` 和独立工作树，输出所在目录。未提交内容不会带入。仅列出的 1 到 50 个文本文件可读写，总计最多 8 MB。不会新建其他源码文件。每次修改要求匹配当前 SHA256 和唯一的原文，并在本机留备份。

在 fixed.json 增加字段 `"task": "sample"`，再启动固定连接并重新配对。运行期间不要自行切换工作树分支或修改同一文件。需要禁止后续任务操作时，在 `.runtime/tasks/sample` 创建名为 `disabled` 的空文件。已经运行的检查需要另行停止。

**交给 Claude 或 Codex 的话可以直接写成**

> 请调用 gemini_task，task 填 sample，让 Gemini 先读现有测试，再完成指定修改。运行检查，交回补丁编号、哈希和报告。拿到后请核对原需求、实际测试类型和修改范围，不要自动合入。

更新后重连 gemini_chat 才能在工具列表中看到 gemini_task。这个入口使用装有扩展的可见 Chrome，开发工具卡需本人确认。也可在 Gemini 网页直接选 ProjectReader。串行操作同一个工作树，没有远程 shell、推送或合并接口。

### 保留原来的只读连接

想让读文件和写代码各用一个连接，可以在另一个目录单独安装一份 reader。原来的 ProjectReader 保持运行。在第二份 reader 里用空的 `local.json`（内容为 `{}`），创建开发任务，配置独立的域名、隧道和端口。在它的 `fixed.json` 里填写 `task` 并加上 `"writer_only": true`。完成 OAuth 配对后，确认 Gemini 里新连接名为 `ProjectWriter`，只列出七个任务工具。

在桥目录新建空文件 `.runtime/separate-writer`，重新加载 Chrome 扩展。此时 `gemini_task` 只选 ProjectWriter，读文件仍选 ProjectReader。用报错检查是否选错连接，不要把开发任务发到同名的其他应用。移除空文件可恢复原来的单连接模式，撤销访问权限仍要在第二份 reader 中运行 `bridge.cmd revoke`。

| 步骤 | 工具 |
|---|---|
| 确认任务和文件 | task_files、task_read |
| 修改唯一匹配的一段原文 | task_edit |
| 在后台检查当前快照 | job_start、job_status、job_stop |
| 保存报告和补丁 | task_export |

默认只做 Python 语法和 JSON 格式检查，其他语言返回未检查。没有通过运行时测试的结论只能视为候选。改动后必须重新检查才能导出，失败的检查也会写入交付报告，不能当成通过。

可选的 Python unittest 需要本机已运行 Linux Docker 引擎，并提前准备可信的 Python 镜像。在创建任务时追加 `--image sha256:完整的64位本地镜像ID`。使用本机 Docker 引擎，程序不拉取镜像。只把列出的文件作为输入，不挂载宿主目录，禁用网络，非 root 运行。测试限制为 1 核、256 MB、64 个进程、120 秒。请把测试及依赖文件也列入任务。不要在镜像内放密钥。容器不能代替独立安全边界，不要运行来源不可信的项目。没有 Docker 时不会转到宿主机执行代码。

交付文件在 `reader/.runtime/tasks/sample/delivery-编号/`，包括 `patch.diff` 和 `REPORT.md`。人工复审后在目标仓库用 `git apply --check 补丁路径` 检查。保留任务分支和备份，是否合入由本机负责人决定。

## English quick reference

All three features are opt-in. Run `eco.cmd on` or `eco.cmd off` from the repository root to suspend long-running headless tabs after 30 seconds and reopen them after a minute. This can delay approvals. Gemini may stop generating when a tab closes.

For a stable endpoint use a dedicated locally managed Cloudflare tunnel and DNS record. Copy reader/fixed.example.json to reader/fixed.json, set your hostname, tunnel UUID, loopback port and exact trusted HTTPS callback URIs. Start with `bridge.cmd fixed` and connect to `https://your-host/mcp`. Approve only your own five-minute challenge locally with `bridge.cmd approve CODE`. Use `bridge.cmd revoke` before changing profiles. Keep credentials, registration data and configuration private. Live Gemini OAuth interoperability is unverified.

For optional patch delivery run the workbench.py example above in reader, list trusted tracked text files, set the task name in fixed.json and pair again. Use an empty local.json object to share only the task. The visible Chrome extension handles gemini_task with manual approvals. Default checks cover Python syntax and JSON parsing only. Optional Docker unittest uses an existing trusted local image ID, no mounts or network. Review REPORT.md and patch.diff under .runtime/tasks before applying anything. No automatic merge or push.
