#!/usr/bin/env python3
"""声行后台巡警开机自启安装/卸载/状态
用法: python3 install_autostart.py [--install|--uninstall|--status]
"""
import os, sys, shutil

STARTUP = os.path.join(os.environ.get("APPDATA", ""), r"Microsoft\Windows\Start Menu\Programs\Startup")
VBS = os.path.join(STARTUP, "ShengXingPatrol.vbs")
PATROL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patrol.py")

def pythonw():
    exe = sys.executable
    cand = exe.replace("python.exe", "pythonw.exe")
    return cand if os.path.exists(cand) else exe

def install():
    if not os.path.exists(PATROL):
        print("patrol.py 不存在:", PATROL)
        return 1
    os.makedirs(STARTUP, exist_ok=True)
    content = (
        'Set sh = CreateObject("WScript.Shell")\r\n'
        f'sh.Run """{pythonw()}"" ""{PATROL}""", 0, False\r\n'
    )
    with open(VBS, "w", encoding="utf-8") as f:
        f.write(content)
    print("已安装开机自启:", VBS)
    print("启动目标:", pythonw(), PATROL)
    return 0

def uninstall():
    if os.path.exists(VBS):
        os.remove(VBS)
        print("已卸载开机自启:", VBS)
    else:
        print("未安装")
    return 0

def status():
    print("自启脚本:", VBS, "->", "存在" if os.path.exists(VBS) else "不存在")
    return 0

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "--install"
    sys.exit({"--install": install, "--uninstall": uninstall, "--status": status}.get(mode, status)())
