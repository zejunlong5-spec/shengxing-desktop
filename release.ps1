$ErrorActionPreference = 'Continue'
$DevRoot  = 'D:\timeplay\TimePlay'
$ProdRoot = 'D:\timeplay\ShengXing'
$Frontend = "$DevRoot\frontend"
$Backend  = "$DevRoot\calendar_backend"
$AsarSrc  = 'C:\Users\Loen\phase6_final'
$NodeExe  = 'C:\Users\Loen\.trae-cn\binaries\node\versions\26.14.0\node.exe'

Write-Host '=== ShengXing Release ===' -ForegroundColor Cyan

# 1. kill old
Write-Host '[1/6] kill old...' -ForegroundColor Yellow
Get-Process -Name 'node','pythonw','python' -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Write-Host '  OK' -ForegroundColor Green

# 2. vite build
Write-Host '[2/6] vite build...' -ForegroundColor Yellow
Push-Location $Frontend
& $NodeExe node_modules\vite\bin\vite.js build 2>&1 | Select-Object -Last 3
Pop-Location
Write-Host '  OK' -ForegroundColor Green

# 3. asar pack
Write-Host '[3/6] asar pack...' -ForegroundColor Yellow
if (Test-Path $AsarSrc) { Remove-Item -Recurse -Force $AsarSrc }
New-Item -ItemType Directory -Path $AsarSrc | Out-Null
Copy-Item -Recurse "$Frontend\dist"      "$AsarSrc\"
Copy-Item -Recurse "$Frontend\electron"  "$AsarSrc\"
Copy-Item           "$Frontend\package.json" "$AsarSrc\package.json"
& $NodeExe "$Frontend\node_modules\@electron\asar\bin\asar.mjs" pack $AsarSrc "$ProdRoot\resources\app.asar" 2>$null
$mb = [math]::Round((Get-Item "$ProdRoot\resources\app.asar").Length/1MB, 1)
Write-Host "  OK ($mb MB)" -ForegroundColor Green

# 4. sync Python backend
Write-Host '[4/6] sync Python backend...' -ForegroundColor Yellow
Copy-Item -Force "$Backend\sign_hands.py" "$ProdRoot\resources\calendar_backend\sign_hands.py"
Copy-Item -Force "$Backend\routes\sign.py" "$ProdRoot\resources\calendar_backend\routes\sign.py"
Write-Host '  OK' -ForegroundColor Green

# 5. deps check + quick classify test
Write-Host '[5/6] quick test...' -ForegroundColor Yellow
$PyRuntime = "$ProdRoot\resources\calendar_backend\python-runtime\python.exe"
& $PyRuntime -c @'
import sys; sys.path.insert(0, r"D:\timeplay\ShengXing\resources\calendar_backend")
import sign_hands, cv2, base64, json
sign_hands._probe()
frame = cv2.imread("C:/Users/Loen/user_hand.jpg")
_, buf = cv2.imencode(".jpg", frame)
r = sign_hands.detect_hands(base64.b64encode(buf).decode())
g = sign_hands.classify_gesture(r)
for h in g:
    print(f"  {h['zh']} ({h['label']}) agent_prompt={h.get('agent_prompt')}")
'@ 2>&1 | Select-Object -Last 5
Write-Host '  OK' -ForegroundColor Green

# 6. launch
Write-Host '[6/6] launch...' -ForegroundColor Yellow
Start-Process -FilePath "$ProdRoot\声行.exe" -WindowStyle Minimized
Start-Sleep -Seconds 7
Write-Host '  OK' -ForegroundColor Green

Write-Host '=== Done ===' -ForegroundColor Cyan
