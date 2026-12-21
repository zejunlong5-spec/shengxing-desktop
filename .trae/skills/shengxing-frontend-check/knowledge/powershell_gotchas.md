# PowerShell 开发避坑清单（frontend）

1. **`$pid` 是内置只读变量**，不能赋值 → 用 `$targetPid` / `$procId`
2. **EnumWindows 回调里 `$script:` scope 赋值无效** → 用 `$global:` 或干脆 kill+Start-Process
3. **托盘态无可见窗口**（Shell_NotifyIcon 不在 EnumWindows 范畴）→ 直接 kill 旧进程 + Start-Process 新实例
4. **bash heredoc 会转义反斜杠** → 写 ps1 用 node 生成 UTF-16LE + BOM，再 `powershell -File`
5. **`powershell -EncodedCommand` 输入必须是 UTF-16LE 的 base64** → node: `Buffer.concat([Buffer.from([0xFF,0xFE]), Buffer.from(ps,"utf16le")]).toString("base64")`
