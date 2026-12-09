---
name: shengxing-build-verify
description: 声行项目改完代码后的构建打包与启动验证。用户修改前端 .vue/.js/.html、main.cjs/preload.cjs 或后端 .py 后要求重新构建、打包 exe 或运行测试时使用。不要用于不需要运行验证的纯代码或文档修改。
---

# 声行构建验证

改了代码后，改动必须重新构建打包进 exe 才会生效。先判断改了什么，决定跑哪些步骤，再按顺序执行。

## 先判断要不要构建

| 改了什么 | 必须做的 |
|---|---|
| 前端 `.vue` / `.js` / `.html` / `.css` | `vite build` |
| `electron/main.cjs` / `electron/preload.cjs` | 重新打包（进 app.asar） |
| 后端 `calendar_backend/**.py` | 重新打包（进 extraResources） |
| 纯文档 / markdown / 注释 | 跳过，不需要构建 |

只改前端不打包也行（dev 模式），但要在打包后的 exe 里看到效果就必须打包。改了 main.cjs / 后端 .py **不打包 = 白改**。

## 完整流程

按顺序执行，每一步成功再进下一步。任何一步报错先修错误，不要跳过。

### 1. 停掉旧进程

旧 exe 还在跑时打包，文件会被占用导致失败。先停：

```powershell
Get-Process | ? { $_.ProcessName -match '声行|electron|python' } | Stop-Process -Force -ErrorAction SilentlyContinue
```

### 2. 前端构建

```powershell
$env:PATH="D:\libretv\node;"+$env:PATH
Set-Location D:\timeplay\TimePlay\frontend
npm.cmd run build
```

成功标志：输出 `✓ built in Xs`，`dist/` 下生成 `index.html`、`pet.html` 及 `assets/`。

### 3. 打包 exe

```powershell
npx.cmd electron-builder --config electron-builder.preview.yml --win
```

成功标志：输出 `packaging platform=win32 arch=x64` 到 `D:\timeplay\build\preview\win-unpacked\`，末尾出现 `updating asar integrity executable resource ... 声行.exe`。

### 4. 脱离启动（关键，别用普通方式）

**不要**用 Shell 直接 `Start-Process` 或直接跑 exe——Trae 终端的命令结束时会清理子进程，应用会被当成残留杀掉，看起来像"崩溃"。必须用 WMI 脱离启动：

```powershell
$exe='D:\timeplay\build\preview\win-unpacked\声行.exe'
Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine="`"$exe`""; CurrentDirectory=(Split-Path $exe) }
```

返回 `ReturnValue=0` 即启动成功，记下 PID。

### 5. 确认后端起来

等 10~12 秒（后端要加载模型、预热 12306），查日志：

```powershell
Get-Content (Join-Path $env:APPDATA '声行\backend.log') -Tail 25
```

成功标志（缺一不可）：
- `Uvicorn running on http://127.0.0.1:8000`
- `声行服务启动`
- `12306 Cookie 预热成功`（或至少无 traceback）

如果日志里有 Python traceback，说明后端代码改坏了，去查报错行。

### 6. 截屏验证界面

验证桌宠/主窗口是否正常显示。**截屏前必须先让进程 DPI 感知**，否则 DPI 缩放下坐标会错位（逻辑分辨率 1707×1067，物理 2560×1600，直接 CopyFromScreen 会截到错误位置）：

```powershell
Add-Type -TypeDefinition 'using System;using System.Runtime.InteropServices;public class DPI{[DllImport("user32.dll")]public static extern bool SetProcessDPIAware();}'
[DPI]::SetProcessDPIAware() | Out-Null
Add-Type -AssemblyName System.Windows.Forms,System.Drawing
$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds
# 桌宠在右下角，截 400x360 区域
$w=400;$h=360;$x=$b.Right-$w;$y=$b.Bottom-$h
$bmp=New-Object System.Drawing.Bitmap $w,$h
$g=[System.Drawing.Graphics]::FromImage($bmp)
$g.CopyFromScreen($x,$y,0,0,(New-Object System.Drawing.Size($w,$h)))
$bmp.Save('E:\OneDrive\图片\Screenshots\verify.png')
$g.Dispose();$bmp.Dispose()
```

然后用 Read 工具读这张图确认形象/气泡/界面正常。

## 一键脚本

`scripts/build-verify.ps1` 把上面第 1~4 步串成一条命令，改完代码直接跑它即可。第 5、6 步需要人工观察，脚本跑完后手动做。

运行方式（绕过默认执行策略）：

```powershell
powershell -ExecutionPolicy Bypass -File "D:\timeplay\TimePlay\.trae\skills\shengxing-build-verify\scripts\build-verify.ps1"
```

## 硬约束（踩过的坑，违反就会出问题）

- PowerShell 5 用 `;` 串联命令，**不要**用 `&&` 或 `||`（PS5 不支持）
- 调 npm / npx 用 `npm.cmd` / `npx.cmd`，**不要**用 `.ps1` 版本（默认执行策略会拦）
- Node 装在 `D:\libretv\node`，**每个新 Shell 都要先** `$env:PATH="D:\libretv\node;"+$env:PATH`
- 启动应用**必须**用 WMI `Win32_Process.Create` 脱离，不能直接 Shell 启动
- 截屏**必须**先 `SetProcessDPIAware()`，否则截到的是错误位置
- 后端日志固定在 `%APPDATA%\声行\backend.log`
- 用户要求不进 git，构建产物和临时文件不要提交

## 边界

- 只改文档 / markdown / 代码注释，不涉及会运行的代码 → 跳过本流程
- 只是分析代码逻辑、不需要跑起来验证 → 跳过
- build 报错时先修代码，不要跳过 build 直接打包（打包出来的还是旧代码）
- 本 skill 只覆盖 Windows 打包验证；dev 模式热更新（`npm run dev`）不在此列
