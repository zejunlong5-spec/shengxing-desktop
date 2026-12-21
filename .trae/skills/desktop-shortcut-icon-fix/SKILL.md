---
name: desktop-shortcut-icon-fix
description: 创建或修复 Windows 桌面快捷方式，并恢复缺失、空白、带锁或缓存异常的图标。用户要求在桌面创建快捷方式、修复快捷方式图标、去掉黄色锁或刷新图标缓存时使用。不要用于安装软件或排查程序本身无法启动的问题。
---

# 桌面快捷方式图标修复

适用于 Windows 桌面快捷方式创建、重命名、图标恢复和图标缓存刷新。

## 处理顺序

1. 用 `[Environment]::GetFolderPath('Desktop')` 确认真实桌面路径，不要假设桌面在 `C:\Users\<用户名>\Desktop`。
2. 检查目标是否为 Microsoft Store / MSIX 打包应用。若是，优先用系统应用入口，而不是直接指向 `WindowsApps` 目录里的 exe。
3. 查询应用入口：
   - `Get-StartApps` 找名称和 `AppID`
   - 或 `Get-AppxPackage` + `Get-AppxPackageManifest` 找包信息和应用 Id
4. 创建或重建快捷方式时，推荐目标写成：
   - `TargetPath` = `C:\Windows\explorer.exe`
   - `Arguments` = `shell:AppsFolder\<PackageFamilyName>!<AppId>`
5. 图标缺失、空白、黄色锁或图标缓存异常时：
   - 优先使用已存在且可用的本地 `.ico` 文件作为 `IconLocation`
   - 若没有本地图标，再从可访问的程序 exe 提取图标到用户目录，避免继续依赖受保护的 `WindowsApps` 路径
6. 保存后刷新图标缓存：
   - `ie4uinit.exe -show`
   - 必要时提示用户在桌面按 F5 刷新

## 提取图标兜底

当没有可用图标文件时，可用 PowerShell 从 exe 提取关联图标：

```powershell
Add-Type -AssemblyName System.Drawing
$icon = [System.Drawing.Icon]::ExtractAssociatedIcon('完整程序路径.exe')
$icon.Save('目标图标路径.ico')
```

## 注意事项

- 删除或覆盖现有快捷方式前，先确认路径和文件名，避免误删用户自定义内容。
- 不要把项目技能目录写到 `.trae-cn`，项目技能始终位于 `<workspaceFolder>\.trae\skills\`。
- 不要为了普通空白图标立即重启资源管理器；先刷新图标缓存并提示 F5。
