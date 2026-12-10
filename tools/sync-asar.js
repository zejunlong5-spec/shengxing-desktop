/*
 * sync-asar.js — 把最新 dist 同步进预览版 app.asar
 * 用法: node sync-asar.js <srcDist> <appAsar>
 * 流程: 备份 -> 解包 -> 替换 dist -> 重 pack -> 验证 -> 替换
 * 不碰 app.asar.unpacked / calendar_backend / .venv / *.db
 */
const asar = require('D:/timeplay/TimePlay/frontend/node_modules/@electron/asar');
const fs = require('fs');
const path = require('path');

const srcDist = process.argv[2];
const appAsar = process.argv[3];
if (!srcDist || !appAsar) { console.error('用法: node sync-asar.js <srcDist> <appAsar>'); process.exit(2); }
if (!fs.existsSync(srcDist)) { console.error('srcDist 不存在: ' + srcDist); process.exit(2); }
if (!fs.existsSync(appAsar)) { console.error('appAsar 不存在: ' + appAsar); process.exit(2); }

const resDir = path.dirname(appAsar);
const tempDir = path.join(resDir, '_asar_work');
const newAsar = path.join(resDir, 'app_new.asar');
const bakAsar = appAsar + '.bak';
const log = [];
const L = (s) => { log.push(s); console.log(s); };

function copyDir(src, dst) {
  fs.mkdirSync(dst, { recursive: true });
  for (const e of fs.readdirSync(src, { withFileTypes: true })) {
    const s = path.join(src, e.name), d = path.join(dst, e.name);
    if (e.isDirectory()) copyDir(s, d);
    else fs.copyFileSync(s, d);
  }
}

// asar 路径统一成 "dist\assets\xxx.js"（无首斜杠、反斜杠）才能 extractFile
function norm(f) { return f.replace(/^[\\/]+/, '').replace(/\//g, '\\'); }

(async () => {
  try {
    // 清理上次残留
    if (fs.existsSync(tempDir)) fs.rmSync(tempDir, { recursive: true, force: true });
    if (fs.existsSync(newAsar)) fs.rmSync(newAsar, { force: true });

    // 1. 备份
    if (fs.existsSync(bakAsar)) fs.rmSync(bakAsar, { force: true });
    fs.copyFileSync(appAsar, bakAsar);
    L('[1/5] 已备份 -> ' + bakAsar);

    // 2. 解包
    L('[2/5] 解包 app.asar ...');
    await asar.extractAll(appAsar, tempDir);

    // 3. 替换 dist（递归复制，避开 fs.cpSync 在解包文件上的不可靠行为）
    const dstDist = path.join(tempDir, 'dist');
    if (fs.existsSync(dstDist)) fs.rmSync(dstDist, { recursive: true, force: true });
    copyDir(srcDist, dstDist);
    L('[3/5] dist 已替换为 ' + srcDist);
    // 3b. 替换 electron 主进程/预加载脚本（main.cjs / preload.cjs），让 IPC 改动也生效
    const srcElectron = path.join(path.dirname(srcDist), 'electron');
    const dstElectron = path.join(tempDir, 'electron');
    if (fs.existsSync(srcElectron) && fs.existsSync(dstElectron)) {
      for (const name of ['main.cjs', 'preload.cjs']) {
        const s = path.join(srcElectron, name), d = path.join(dstElectron, name);
        if (fs.existsSync(s)) { fs.copyFileSync(s, d); L('      electron/' + name + ' 已替换'); }
      }
    }

    // 4. 重 pack
    asar.uncacheAll();
    L('[4/5] 重新打包 asar ...');
    await asar.createPackage(tempDir, newAsar);
    L('      大小 ' + Math.round(fs.statSync(newAsar).size / 1048576) + ' MB');

    // 5. 验证新 asar 的应用 dist（只看 dist\ 下，排除 node_modules 里的 dist 子目录）
    asar.uncacheAll();
    const files = asar.listPackage(newAsar);
    const distJs = files.filter(f => /^[\\/]?dist[\\/]/.test(f) && /\.js$/i.test(f));
    let txt = '';
    for (const f of distJs) {
      try { txt += asar.extractFile(newAsar, norm(f)).toString('utf8'); } catch (e) { L('      读取失败 ' + f + ': ' + e.message); }
    }
    let mainTxt = '', preTxt = '';
    try { mainTxt = asar.extractFile(newAsar, 'electron\\main.cjs').toString('utf8'); } catch (e) {}
    try { preTxt = asar.extractFile(newAsar, 'electron\\preload.cjs').toString('utf8'); } catch (e) {}
    const ok = txt.includes('/agent/summarize-page') && txt.includes('read_pages')
      && mainTxt.includes('clipboard:read-text') && preTxt.includes('readClipboardText');
    L('[5/5] 验证: 应用 dist js=' + distJs.length + ' 含reader代码=' + ok
      + ' | main含clipboard=' + mainTxt.includes('clipboard:read-text')
      + ' preload含readClipboard=' + preTxt.includes('readClipboardText'));
    if (!ok) {
      L('!! 验证未通过，放弃替换。新 asar 留在 ' + newAsar + ' 供检查。');
      L('!! 旧 asar 未动: ' + appAsar);
      process.exitCode = 1;
      return;
    }

    // 替换
    try {
      fs.copyFileSync(newAsar, appAsar);
      fs.rmSync(newAsar, { force: true });
      L('替换成功: ' + appAsar);
    } catch (e) {
      L('替换失败（预览版 app 可能正在运行占用了文件）: ' + e.message);
      L('新 asar 已留在: ' + newAsar);
      L('请完全关闭预览版 app 后，把该文件覆盖到: ' + appAsar);
      process.exitCode = 1;
    }
  } catch (e) {
    L('ERROR: ' + e.message + '\n' + e.stack);
    process.exitCode = 1;
  } finally {
    if (fs.existsSync(tempDir)) { try { fs.rmSync(tempDir, { recursive: true, force: true }); } catch (e) {} }
  }
})();
