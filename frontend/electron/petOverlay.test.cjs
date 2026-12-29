'use strict'

// 桌宠（小伴）布局/命中区契约测试：
// 头像悬浮动画会用 transform 写 translateY/scale，如果水平居中靠 transform:translateX(-50%)，
// 会被动画覆盖 → 头像偏到窗口右侧、半个身子出窗，点偏一点就拖不动。
const test = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')

const root = path.join(__dirname, '..')
const petHtml = fs.readFileSync(path.join(root, 'pet.html'), 'utf8')

test('桌宠头像用固定负外边距居中，不靠会被动画覆盖的 transform', () => {
  const m = petHtml.match(/#avatar\{[^}]*\}/)
  assert.ok(m, 'pet.html 缺少 #avatar 样式')
  const rule = m[0]
  assert.match(rule, /left:\s*50%/)
  assert.match(rule, /margin-left:\s*-75px/)
  assert.doesNotMatch(rule, /translateX\(-50%\)/)
})

test('桌宠头像命中框不再收得过狠（20px→10px），边缘也能按住拖动', () => {
  for (const rel of ['src/pet/main.js', 'electron/pet/main.js']) {
    const src = fs.readFileSync(path.join(root, rel), 'utf8')
    assert.match(src, /push\(avatar,\s*10,\s*10\)/, rel + ' 命中框应为收缩 10px')
    assert.match(src, /insideEl\(avatar,\s*10\)/, rel + ' 悬停命中框应为收缩 10px')
  }
})
