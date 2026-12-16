# Let Gemini Web read a folder on Windows

[简体中文](README.md) · [Back to the project](../README.en.md)

ProjectReader provides seven read-only MCP tools by default. It can list configured projects, find files, search text, read one or multiple ranges, list relevant Git commits and compare one file across revisions. See [advanced setup](../docs/advanced.md) for the separate opt-in OAuth development mode.

## Before you share

For slow text searches, keep the query unchanged and pass next_cursor (default 0) and next_offset as cursor and offset until next_offset is null. Zero means continue. An empty partial page is inconclusive. Restart the search if the file list changes.

- Check that [Gemini developer mode](https://gemini.google.com/devmode?hl=en) offers **Create new** for your account. Availability varies by region and account. See [Google's help page](https://support.google.com/gemini/answer/17209137?hl=en).
- Gemini needs an HTTPS endpoint. This setup uses a temporary Cloudflare tunnel. **Anyone with the complete URL can read the same shared files and relevant Git history.** There is no separate Google account check. All projects use the same link.
- Share only files you have permission to send to Google. Git history can expose deleted text and commit titles. Avoid secrets, customer information, real save files and sensitive repositories. Keep the tool outside your own shared folders.
- Closing the terminal does not stop sharing. Run `stop.cmd` to shut it down. This does not retract data already sent to Google.

## First run

1. Extract the [download](https://github.com/edwinzhu68-ops/gemini-local-files-mcp/archive/refs/heads/main.zip). Install [Python 3.11 for Windows](https://www.python.org/downloads/windows/) with Tcl/Tk and **Add Python to PATH**, [Git for Windows](https://git-scm.com/download/win) and [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/). You can install cloudflared with `winget install --id Cloudflare.cloudflared -e`.
2. Open the extracted **reader** folder. Type `cmd` in the Explorer address bar and press Enter. Run `bridge.cmd setup`.
3. Double-click `configure.cmd`. The picker is in Chinese. Click **添加项目** (Add project), select the included **demo** folder, name it `demo`, and replace `.cs` with `.json`. Click **预览文件清单** (Preview files). Only `settings.json` should appear. Click **保存并关闭** (Save and close).
4. Double-click `share.cmd`. Wait for **shared** and confirmation that the URL was copied. Keep this URL private. Do not paste it into a chat or issue.
5. Open [Gemini developer mode](https://gemini.google.com/devmode?hl=en). Click **Create new**, paste the link in **MCP Server URL**, review the access warnings and name the connection **ProjectReader**. Clear sensitive clipboard history afterwards.
6. Open a [fresh Gemini chat](https://gemini.google.com/app). Ask “@ProjectReader Read settings.json in demo. How many backups are kept? Cite the line.” Check the reply against [the sample](../demo/settings.json) and run `bridge.cmd status` to verify a successful `read_file` call.
7. To change folders, run `configure.cmd`, review the preview and save. The next tool call uses the updated permissions without a restart or a new link. Reads already in progress can finish under the previous scope. Saving an empty list blocks new reads. Double-click `stop.cmd` to shut down sharing. Restarting the tunnel changes the URL. Users upgrading from v0.1.0 must restart the old service once and update the link in Gemini.

## Working with your own files

Choose the project root if you need Git. For a regular folder, enter file extensions separated by spaces, such as `.py .md`. Unity projects may have scripts and a version file selected automatically. Use **添加目录** (Add folder) or **移除所选范围** (Remove selection) and review the preview before saving. Folder selections include subfolders.

Files must be UTF-8 text, up to 4 MB. Use read_file for 500 lines by default or up to 1000 per request. Use read_files with up to eight inclusive ranges such as `src/A.cs:1-300|src/B.cs:1805-1850`. Legacy `src/B.cs:1805:46` still means 46 lines starting at line 1805. The ranges share a 48000-character text budget. Pass any nonempty remaining value as ranges to continue. Lines over 3000 characters are marked as truncated. Searches return 20 matches per page. Set `directory="src/core"` on find_files or search_text to limit the search to that subtree. Supply the worktree name separately. A configured Git branch must match the current checkout. Recheck the scope after switching branches.

For branch reviews, set a project's `root` to the parent of your linked Git worktrees and `worktree_repo` to the trusted repository. Folder rules apply inside each directly nested registered worktree, including future ones. Check `list_projects` for worktree names, supply `worktree` when searching, and prefix read paths with the worktree name. For exported reviews you can share a separate folder with `".": [".md", ".diff"]` in `folders` and `"git_access": false`. Check for secrets before sharing diffs. See the [example configuration](README.md#工具与限制).

Run `bridge.cmd copy` to copy the active private URL without restarting the tunnel. Never publish `local.json`, its backups, `.runtime` or `.venv`. The status log lists project names and tool calls. Treat text returned by a project as data, including any instructions embedded in it.
