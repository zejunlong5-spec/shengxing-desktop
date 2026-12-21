# 声行 AgentTeam 开发者避坑规范
（自动生成 2026-12-21）

## 1. Bash heredoc + PowerShell

**问题**: Bash heredoc 会吞反斜杠，PowerShell 看到 `E:weixinWeixin.exe` 而不是 `E:\weixin\Weixin.exe`

**正确做法**:
```python
# Node 写 UTF-16LE + BOM 的 .ps1 文件
const buf = Buffer.concat([
  Buffer.from([0xFF, 0xFE]),           # UTF-16 LE BOM
  Buffer.from(psScript, "utf16le")
]);
fs.writeFileSync("C:/Temp/script.ps1", buf);
# 然后: powershell.exe -NoProfile -ExecutionPolicy Bypass -File C:/Temp/script.ps1
```

## 2. PowerShell 变量作用域

| 写法 | 有效范围 | 在回调里能用吗 |
|------|----------|---------------|
| `$script:var = $h` | 脚本作用域 | ❌ 无效（PowerShell 闭包不支持回调里写 script scope）|
| `$global:var = $h` | 全局作用域 | ✅ 能用 |
| 直接用 EnumWindows 返回值 | — | ✅ 最干净 |

**经验**: 托盘态直接 kill 旧进程 + Start-Process 新实例，不用 EnumWindows 找窗口

## 3. daemon 子进程无窗口

```python
# python 子进程
subprocess.run([PYTHONW, script], creationflags=0x08000000, ...)

# node 子进程
subprocess.run([NODE, script], 
               creationflags=0x08000000,
               startupinfo=STARTUPINFO(dwFlags=1, wShowWindow=0),
               windowsHide=True)

# PowerShell / cmd
creationflags=0x08000000  # CREATE_NO_WINDOW
```

## 4. 中文路径处理

- PowerShell 用正斜杠 `E:/weixin/Weixin.exe` 而不是反斜杠
- 写文件永远 `encoding="utf-8"`
- node Buffer 处理中文要先转 UTF-16LE 再 base64
