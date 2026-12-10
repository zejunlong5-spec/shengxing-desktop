// 桌宠「小伴」渲染入口：2.5D 形象 + 鼠标交互 + 气泡 + 桌面语音全流程 + 音频能量驱动动画
import idle from '../assets/pet/idle.png'
import listening from '../assets/pet/listening.png'
import speaking from '../assets/pet/speaking.png'
import confirm from '../assets/pet/confirm.png'
import gesture from '../assets/pet/gesture.png'
import puzzled from '../assets/pet/puzzled.png'
import recording from '../assets/pet/recording.png'
import thinking from '../assets/pet/thinking.png'
import welcome from '../assets/pet/welcome.png'
import reminder from '../assets/pet/reminder.png'
import navigate from '../assets/pet/navigate.png'
import located from '../assets/pet/located.png'
import error from '../assets/pet/error.png'
import goodbye from '../assets/pet/goodbye.png'
import hover from '../assets/pet/hover.png'
import dragging from '../assets/pet/dragging.png'
import { watch } from 'vue'
import { useWakeWord } from '../composables/useWakeWord'

const IMGS = { idle, listening, speaking, confirm, gesture, puzzled,
  recording, thinking, welcome, reminder, navigate, located, error, goodbye, hover, dragging }
const VALID = new Set(Object.keys(IMGS))
// 所有动画 class，切换状态时统一清理，避免残留
const ALL_ANIM = ['anim-breathe','anim-talk','anim-sway','anim-tilt','anim-nod',
  'anim-hover','anim-drag','anim-pulse','anim-think','anim-wave','anim-ring','anim-point','anim-droop']

// 打包(file://)直连本地后端；dev 走 vite 代理
const API = (typeof location !== 'undefined' && location.protocol === 'file:')
  ? 'http://127.0.0.1:8000/api' : '/api'

// 各状态对应的 CSS 微动效（speaking 由真实音频能量驱动，不用固定正弦）
const STATE_ANIM = {
  idle: 'anim-breathe',
  listening: 'anim-sway',
  confirm: 'anim-nod',
  gesture: 'anim-sway',
  puzzled: 'anim-tilt',
  recording: 'anim-pulse',     // 录音：声波脉动
  thinking: 'anim-think',      // 思考：轻晃
  welcome: 'anim-wave',        // 欢迎：挥手
  reminder: 'anim-ring',       // 提醒：铃铛轻振
  navigate: 'anim-point',      // 引路：前倾指向
  located: 'anim-breathe',     // 定位成功：平稳
  error: 'anim-droop',         // 出错：低头下沉
  goodbye: 'anim-wave',        // 道别：挥手
  hover: 'anim-hover',         // 悬停：上浮轻摇
  dragging: 'anim-drag',       // 拖动：被拎起
}

let avatar, curImg, bubbleEl, menuEl
let wake = null            // 唤醒监听（放桌宠，常驻桌面不依赖主窗口）
let currentState = 'idle'
let bubbleTimer = null, blinkTimer = null

// 桌面语音流程状态
let voiceBusy = false
let pendingPrefix = ''   // 菜单「记一句话」等场景给识别文本加前缀
let inRecording = false  // 正在录音
let stopRecordingFn = null
let cancelRequested = false   // 录音/思考/播报中再点一下 = 取消本轮，回到待机（不识别、不重听）
let mediaRecorder = null, audioChunks = []
let audioCtx = null, energyActive = false
let rafId = null, currentAudio = null

function log(...a){ console.log('[pet]', ...a) }
function el(id){ return document.getElementById(id) }

function injectStyles(){
  const s = document.createElement('style')
  s.textContent = `
    @keyframes floaty  { 0%,100%{transform:translateY(0)} 50%{transform:translateY(-5px)} }
    @keyframes breathe { 0%,100%{transform:scale(1)} 50%{transform:scale(1.035)} }
    @keyframes talk    { 0%,100%{transform:scale(1) rotate(0)} 50%{transform:scale(1.05) rotate(-1deg)} }
    @keyframes sway    { 0%,100%{transform:rotate(-2.5deg)} 50%{transform:rotate(2.5deg)} }
    @keyframes tilt    { 0%,100%{transform:rotate(-4deg)} 50%{transform:rotate(4deg)} }
    @keyframes nod     { 0%,100%{transform:translateY(0) scale(1)} 30%{transform:translateY(5px) scale(.98)} 60%{transform:translateY(-2px) scale(1.02)} }
    @keyframes pop     { 0%{transform:scale(.82);opacity:.2} 60%{transform:scale(1.06);opacity:1} 100%{transform:scale(1);opacity:1} }
    @keyframes blink   { 0%,100%{transform:scaleY(1)} 45%{transform:scaleY(1)} 50%{transform:scaleY(.12)} 55%{transform:scaleY(1)} }
    #avatar{ animation: floaty 4.2s ease-in-out infinite; }
    .anim-breathe{ animation: breathe 3.2s ease-in-out infinite; }
    .anim-talk   { animation: talk .9s ease-in-out infinite; }
    .anim-sway   { animation: sway 2.4s ease-in-out infinite; }
    .anim-tilt   { animation: tilt 2.0s ease-in-out infinite; }
    .anim-nod    { animation: nod 1.1s ease-in-out 2; }
    .anim-pulse  { animation: pulse 1.1s ease-in-out infinite; }
    .anim-think  { animation: think 1.8s ease-in-out infinite; }
    .anim-wave   { animation: wave 1.0s ease-in-out infinite; }
    .anim-ring   { animation: ring .9s ease-in-out infinite; }
    .anim-point  { animation: point 1.6s ease-in-out infinite; }
    .anim-droop  { animation: droop 2.2s ease-in-out infinite; }
    .anim-hover  { animation: hoverA 1.5s ease-in-out infinite; }
    .anim-drag   { animation: dragA .8s ease-in-out infinite; }
    .pet-img.blink{ animation: blink .18s ease-in-out; }
    @keyframes pulse { 0%,100%{transform:scale(1)} 50%{transform:scale(1.045)} }
    @keyframes think { 0%,100%{transform:rotate(-2deg)} 50%{transform:rotate(2deg)} }
    @keyframes wave  { 0%,100%{transform:rotate(-3deg) translateY(0)} 50%{transform:rotate(3deg) translateY(-3px)} }
    @keyframes ring  { 0%,100%{transform:translateY(0) rotate(0)} 25%{transform:translateY(-2px) rotate(-2deg)} 75%{transform:translateY(-2px) rotate(2deg)} }
    @keyframes point { 0%,100%{transform:translateY(0) scale(1)} 50%{transform:translateY(-2px) scale(1.02)} }
    @keyframes droop { 0%,100%{transform:translateY(2px) scale(.985)} 50%{transform:translateY(3px) scale(.98)} }
    @keyframes hoverA{ 0%,100%{transform:translateY(-4px) rotate(-2deg)} 50%{transform:translateY(-8px) rotate(2deg)} }
    @keyframes dragA { 0%,100%{transform:translateY(-10px) rotate(-1deg)} 50%{transform:translateY(-12px) rotate(1deg)} }
    /* 悬停：持续上下浮动 + 左右轻摇，比静止放大更有生气 */
    #avatar.hover .pet-img{ animation: hoverWiggle 1.5s ease-in-out infinite !important; }
    @keyframes hoverWiggle {
      0%,100%{ transform: translateY(-4px) scale(1.05) rotate(-2deg); }
      50%    { transform: translateY(-9px) scale(1.09) rotate(2deg); }
    }
    .pop{ animation: pop .32s cubic-bezier(.2,1.4,.4,1) !important; }
  `
  document.head.appendChild(s)
}

// 唤醒命中：直接开桌面语音流程（桌宠内闭环，不依赖主窗口）
function onWake(){
  if(voiceBusy) return
  log('onWake 触发，启动桌面语音流程')
  startVoiceFlow()
}

// 快捷键/托盘把桌宠召唤出来时：挥手 + 气泡打招呼，再回待机（不打断正在进行的语音）
function greetSummon(){
  if(voiceBusy) return
  hideMenu()
  setState('welcome')
  showBubble('我在这儿呢～', 1800)
  setTimeout(()=>{ if(currentState === 'welcome') setState('idle') }, 1800)
}

function init(){
  injectStyles()
  avatar = el('avatar'); bubbleEl = el('bubble'); menuEl = el('menu')
  if(!avatar){ console.error('[pet] #avatar missing'); return }
  curImg = document.createElement('img')
  curImg.className = 'pet-img ' + (STATE_ANIM.idle || '')
  curImg.draggable = false
  avatar.appendChild(curImg)
  setState('idle')
  // 开场：先挥手打招呼，再回到待机
  setState('welcome')
  showBubble('你好，我是小伴', 1800)
  setTimeout(()=>{ if(currentState === 'welcome') setState('idle') }, 1800)
  scheduleBlink()
  bindMouse()
  buildMenu()

  // 唤醒监听放桌宠：桌宠常驻桌面，主窗口关闭/隐藏/切页都不影响喊「小伴」
  wake = useWakeWord()
  wake.start('小伴', onWake)
  watch(wake.state, (s) => window.electron?.petWakeState?.(s))   // 状态同步给主窗口显示
  window.electron?.onPetWakePause?.(() => wake.pause())          // 主窗口录音时让麦
  window.electron?.onPetWakeResume?.(() => wake.resume())

  // 主窗口语音状态 → 切形象
  window.electron?.onSetState?.((s)=>{ setState(s) })
  // 主窗口聊天朗读 → 同步气泡到桌宠头顶
  window.electron?.onPetBubble?.((t)=>{ showBubble(t, 6000) })
  // 主窗口唤醒 → 桌宠开始桌面语音流程（不打开聊天页）
  window.electron?.onPetStartVoice?.(()=>{ startVoiceFlow() })
  // 进入 12306 / 携程 / 高德等服务页 → 主进程通知：自动问候 + 进入持续听指令模式
  window.electron?.onPageEntered?.((p)=>{ onPageEntered(p) })
  // 被快捷键 / 托盘召唤显示出来 → 挥手打个招呼
  window.electron?.onPetShown?.(() => greetSummon())
  // 主进程检测到点到窗口外 → 关闭右键菜单（桌宠 focusable:false，不依赖 window.blur）
  window.electron?.onPetHideMenu?.(() => hideMenu())
}

// ── 状态切换 ────────────────────────────────────────────
function setState(name){
  if(!curImg || !VALID.has(name)) return
  if(curImg.dataset.state === name) return
  currentState = name
  curImg.src = IMGS[name]
  curImg.dataset.state = name
  curImg.classList.remove(...ALL_ANIM)
  const anim = STATE_ANIM[name]
  if(anim) curImg.classList.add(anim)
  else if(name === 'speaking' && !energyActive) curImg.classList.add('anim-talk')
  // 重播 pop 回弹
  curImg.classList.remove('pop')
  void curImg.offsetWidth
  curImg.classList.add('pop')
}

// ── 定时眨眼（仅 idle 时，避免死板） ───────────────────
function scheduleBlink(){
  clearTimeout(blinkTimer)
  blinkTimer = setTimeout(()=>{
    if(currentState === 'idle' && curImg){
      curImg.classList.remove('blink'); void curImg.offsetWidth; curImg.classList.add('blink')
    }
    scheduleBlink()
  }, 2500 + Math.random()*3000)
}

// ── 气泡 ───────────────────────────────────────────────
function showBubble(text, ms){
  if(!bubbleEl || text == null || text === '') return
  bubbleEl.textContent = String(text)
  bubbleEl.classList.add('show')
  clearTimeout(bubbleTimer)
  if(ms && ms > 0) bubbleTimer = setTimeout(()=> hideBubble(), ms)
}
function hideBubble(){ if(bubbleEl){ bubbleEl.classList.remove('show','expand'); window.electron?.petBubbleHover?.(false) } }
function resetImgStyle(){ if(curImg){ curImg.style.transform=''; curImg.style.animation='' } }

// ── 右键菜单 ───────────────────────────────────────────
const MENU_ITEMS = [
  { label:'今天有什么安排',  action:'today',   state:'reminder' },
  { label:'今天天气怎么样',  action:'weather', state:'thinking' },
  { label:'附近有什么好吃的', action:'food',    state:'located' },
  { label:'帮我订火车票/机票', action:'ticket', state:'navigate' },
  { label:'给我讲个笑话',    action:'joke',    state:'welcome' },
  { sep:true },
  { label:'快速记一句话',    action:'note',    state:'recording' },
  { label:'打开声行主界面',  action:'open-main', state:'gesture' },
  { sep:true },
  { label:'隐藏桌宠',        action:'hide-pet', state:'idle' },
  { sep:true },
  { label:'退出声行',        action:'quit',    state:'goodbye' },
]
function buildMenu(){
  menuEl.innerHTML = ''
  MENU_ITEMS.forEach((it)=>{
    if(it.sep){ const sep=document.createElement('div'); sep.className='sep'; menuEl.appendChild(sep); return }
    const d = document.createElement('div'); d.className='item'; d.textContent = it.label
    d.addEventListener('click', (e)=>{ e.stopPropagation(); onMenuAction(it.action, it.state) })
    menuEl.appendChild(d)
  })
}
// 上报头像/气泡/菜单的矩形（CSS px 相对窗口客户区）给主进程，主进程用全局鼠标位置轮询命中，
// 不依赖渲染层 forward 的 mousemove——控制中心等系统浮层出现后转发事件会停摆，主进程轮询可自愈。
function reportHitRects(){
  const rects = []
  const push = (el) => {
    if(!el) return
    const r = el.getBoundingClientRect()
    if(r.width > 0 && r.height > 0) rects.push({ x: r.x, y: r.y, width: r.width, height: r.height })
  }
  push(avatar); push(bubbleEl)
  if(menuEl && menuEl.classList.contains('show')) push(menuEl)
  window.electron?.petRects?.(rects)
}
function showMenu(){
  menuEl.classList.add('show')
  document.body.classList.add('menu-open')   // 窗口内空白临时接收点击，便于点空白关菜单
  window.electron?.petMenuShown?.()           // 主进程开始监视「点窗口外」
  reportHitRects()                            // 菜单出现 → 交互区变大，重报矩形
}
function hideMenu(){
  if(!menuEl.classList.contains('show')) return
  menuEl.classList.remove('show')
  document.body.classList.remove('menu-open')
  window.electron?.petMenuHidden?.()
  reportHitRects()                            // 菜单消失 → 重报矩形
}
function onMenuAction(action, state){
  hideMenu()
  if(state) setState(state)
  if(action === 'open-main'){ window.electron?.petOpenMain?.(); return }
  if(action === 'hide-pet'){ window.electron?.petHide?.(); return }
  if(action === 'quit'){ setTimeout(()=>{ window.electron?.petQuit?.() }, 350); return }
  if(action === 'today'){ answerQuestion('今天有什么安排？'); return }
  if(action === 'weather'){ answerQuestion('今天天气怎么样？'); return }
  if(action === 'food'){ answerQuestion('附近有什么好吃的？'); return }
  if(action === 'ticket'){ answerQuestion('帮我订一张火车票'); return }
  if(action === 'joke'){ answerQuestion('给我讲个笑话吧'); return }
  if(action === 'note'){ pendingPrefix = '帮我记一下：'; startVoiceFlow(); return }
  window.electron?.petOpenMain?.()
}

// ── 鼠标交互：悬停 / 点击 / 右键 ────────────────────────
function bindMouse(){
  const root = document.body
  // 鼠标穿透：主进程默认让整窗穿透到桌面（透明区不挡控制中心/任务栏），
  // 这里用 elementFromPoint 检测鼠标是否落在小伴交互区，落在则通知主进程切回接收鼠标。
  // setIgnoreMouseEvents({forward:true}) 下 mousemove 仍会送达页面，elementFromPoint 可正确命中元素。
  let _overPet = false
  document.addEventListener('mousemove', (e) => {
    const el = document.elementFromPoint(e.clientX, e.clientY)
    const over = !!el && (
      (avatar && avatar.contains(el)) ||
      (bubbleEl && bubbleEl.contains(el)) ||
      (menuEl && menuEl.contains(el))
    )
    if (over !== _overPet) {
      _overPet = over
      window.electron?.petMouseOver?.(over)
      // 穿透态下元素 mouseenter/mouseleave 可能不触发，这里兜底切换悬停形象
      if (over) { if (!voiceBusy && currentState === 'idle') setState('hover') }
      else if (!voiceBusy && currentState === 'hover') setState('idle')
    }
  })
  // 气泡悬停 → 主进程把窗口向上加高看长文；离开缩回
  if(bubbleEl){
    let hoverTimer = null
    const doExpand = ()=>{
      // 只有内容确实溢出（还有下文被截断）时才展开，短气泡不折腾
      if(bubbleEl.scrollHeight > bubbleEl.clientHeight){
        bubbleEl.classList.add('expand')
        window.electron?.petBubbleHover?.(true)
        reportHitRects(); setTimeout(reportHitRects, 260)   // 主进程加高窗口后矩形会变，延迟再报一次
      }
    }
    bubbleEl.addEventListener('mouseenter', ()=>{
      clearTimeout(hoverTimer)
      hoverTimer = setTimeout(doExpand, 160)   // 防抖：稳定悬停才展开，避免边缘抖动反复伸缩窗口
    })
    bubbleEl.addEventListener('mouseleave', ()=>{
      clearTimeout(hoverTimer)
      bubbleEl.classList.remove('expand')
      window.electron?.petBubbleHover?.(false)
      reportHitRects(); setTimeout(reportHitRects, 260)
    })
  }
  // 只在头像上响应悬停/点击/右键（透明区已 pointer-events:none 穿透到桌面）
  avatar.addEventListener('mouseenter', ()=>{
    if(voiceBusy) return
    setState('hover')   // 悬停 → 切换到 hover 形象（上浮）
    if(curImg){ curImg.classList.remove('blink'); void curImg.offsetWidth; curImg.classList.add('blink') }
  })
  avatar.addEventListener('mouseleave', ()=>{
    if(!voiceBusy && currentState === 'hover') setState('idle')
  })
  // 左键：JS 统一控制——拖动=IPC 移动窗口，双击=开始录音，单击(录音中)=停止（不再用 CSS app-region，避免拖动误触）
  let sx=0, sy=0, lastX=0, lastY=0, dt=0, down=false, dragged=false
  let lastDownTime = 0
  const DOUBLE_CLICK_MS = 400
  let pendingDx=0, pendingDy=0, rafScheduled=false
  function flushMove(){
    rafScheduled = false
    if(pendingDx || pendingDy){
      window.electron?.petMove?.(pendingDx, pendingDy)
      pendingDx = 0; pendingDy = 0
    }
  }
  function onMove(ev){
    if(!down) return
    pendingDx += ev.screenX - lastX
    pendingDy += ev.screenY - lastY
    lastX = ev.screenX; lastY = ev.screenY
    if(!dragged && Math.hypot(lastX - sx, lastY - sy) > 6){
      dragged = true
      setState('dragging')   // 拖动中：被拎起的形象
    }
    if(dragged && !rafScheduled){ rafScheduled = true; requestAnimationFrame(flushMove) }
  }
  function onUp(ev){
    if(ev.button !== 0 || !down) return
    down = false
    window.electron?.petDragEnd?.()
    document.removeEventListener('mousemove', onMove)
    document.removeEventListener('mouseup', onUp)
    if(rafScheduled) cancelAnimationFrame(rafScheduled)
    flushMove()
    hideMenu()
    // 单击（非拖动）：页面/导航模式下 = 退出页面模式停止续听（视障说"停"之外的鼠标退出手段）
    if(!dragged && (pageActive || navigating) && !voiceBusy){ exitPageMode(); return }
    // 单击（非拖动）：空闲时不开始录音（录音靠双击），仅复位形象
    setState(avatar.matches(':hover') ? 'hover' : 'idle')
  }
  avatar.addEventListener('mousedown', (e)=>{
    if(bubbleEl && bubbleEl.contains(e.target)) return   // 点/滚动气泡不触发语音、不拖动
    if(e.button !== 0) return
    const now = Date.now()
    if(voiceBusy){  // 录音/思考/播报中：单击 = 停止取消本轮，回到待机
      cancelVoiceFlow()
      lastDownTime = now
      return
    }
    if(now - lastDownTime < DOUBLE_CLICK_MS){  // 双击 = 开始录音（空闲时）
      lastDownTime = 0
      setState('confirm')
      if(wake) wake.pause()
      startVoiceFlow()
      return
    }
    lastDownTime = now
    sx = lastX = e.screenX; sy = lastY = e.screenY; dt = now
    down = true; dragged = false; pendingDx = 0; pendingDy = 0
    window.electron?.petDragStart?.()   // 主进程拖动期间强制不穿透，避免光标移出头像时拖动中断
    document.addEventListener('mousemove', onMove)
    document.addEventListener('mouseup', onUp)
  })
  // 右键 → 快捷菜单（再次右键则关闭，切换式）；只在头像上弹，透明区右键穿透到桌面
  avatar.addEventListener('contextmenu', (e)=>{
    if(bubbleEl && bubbleEl.contains(e.target)) return   // 气泡上右键不弹菜单，便于交互
    e.preventDefault()
    e.stopPropagation()
    if(menuEl.classList.contains('show')) hideMenu()
    else showMenu()
  })
  // 点菜单外任意处关闭：drag 区域会吞掉 click，所以用 mousedown（在拖动拦截前触发）
  document.addEventListener('mousedown', (e)=>{
    if(menuEl.classList.contains('show') && !menuEl.contains(e.target)) hideMenu()
  })
  // 点到其他窗口 / 按 Esc 也关闭
  window.addEventListener('blur', hideMenu)
  document.addEventListener('keydown', (e)=>{ if(e.key === 'Escape') hideMenu() })
  // 初始上报交互区矩形 + 窗口尺寸变化时重报（气泡展开会让主进程改窗口高度）
  reportHitRects()
  setTimeout(reportHitRects, 400)
  window.addEventListener('resize', reportHitRects)
}

// ════════════════════════════════════════════════════════
//  页面模式：进入 12306 / 携程 / 高德等服务页后，桌宠持续听指令，不用反复喊唤醒词
// ════════════════════════════════════════════════════════
let pageActive = false       // 正在外部服务页
let navigating = false       // 正在高德导航（持续态，不被打断/重置）
let continueTimer = null
let continueRetries = 0
let silentRounds = 0   // 页面模式下连续空转（没说话）的轮数，达 2 自动退出
const _openedLinks = new Set()

function onPageEntered(p){
  if(!p) return
  if(p.navigating) navigating = true
  if(p.page) pageActive = true
  // 正忙不打断：pageActive 已置位，当前轮播完会自动续听
  if(p.greeting && !voiceBusy) greetPage(p.greeting, !!p.navigating)
}
async function greetPage(text, nav){
  if(voiceBusy) return
  voiceBusy = true
  hideMenu()
  if(avatar) avatar.classList.remove('hover')
  try{
    setState(nav ? 'navigate' : 'welcome')
    showBubble(text, 0)
    setState('speaking')
    const audio = await doTts(text)
    if(audio){ await playWithEnergy(audio) } else { await sleep(1200) }
  }catch(err){ log('greet error', err) }
  finally{
    setState(nav ? 'navigate' : 'idle')
    hideBubble()
    voiceBusy = false
    if(pageActive || navigating) scheduleContinue()
  }
}
// 页面/导航模式下，播完 650ms 自动开下一轮录音（盲人无需再喊「小伴」）
function scheduleContinue(){
  clearTimeout(continueTimer)
  continueTimer = setTimeout(()=>{
    if(!(pageActive || navigating)){ window.electron?.petVoiceEnd?.(); return }
    if(voiceBusy){
      if(++continueRetries < 10){ scheduleContinue() }
      else { window.electron?.petVoiceEnd?.() }   // 卡住兜底：恢复唤醒
      return
    }
    continueRetries = 0
    startVoiceFlow()
  }, 650)
}
function finishVoiceRound(){
  clearTimeout(continueTimer)
  if(pageActive || navigating) scheduleContinue()
  else if(wake) wake.resume()   // 非页面模式：桌宠自己恢复唤醒监听
}
// 短句退出（长句里出现「谢谢」不算，避免误退）
function isExitPhrase(text){
  if(!text) return false
  const t = String(text).trim()
  if(t.length > 12) return false
  return /不用了|不需要|不用谢|谢谢|感谢|没事了?|没别的|就这样吧?|退出|退下|关掉|关闭|结束导航|导航结束|停止导航|不用导航|不导了|别听了|^停$|闭嘴|安静|别说了|不聊了|先这样|好了好了|别再说了/.test(t)
}
async function endPageMode(){
  const wasNav = navigating
  pageActive = false
  navigating = false
  const bye = wasNav ? '好的，已为你结束导航。有需要再叫我。' : '好的，有需要再叫我小伴。'
  showBubble(bye, 0)
  setState('speaking')
  const audio = await doTts(bye)
  if(audio){ await playWithEnergy(audio) } else { await sleep(1200) }
  hideBubble()
}
// 单击 / 空转退出页面模式：停止续听，恢复唤醒监听，播报一句道别（视障可感知）
function exitPageMode(){
  if(voiceBusy) return
  clearTimeout(continueTimer)
  const wasNav = navigating
  pageActive = false
  navigating = false
  silentRounds = 0
  if(wake) wake.resume()
  voiceBusy = true   // 播报期间加锁，防止续听/录音抢入
  const bye = wasNav ? '好的，已为你结束导航。有需要再叫我。' : '好的，先到这儿，有需要再叫我小伴。'
  showBubble(bye, 0)
  setState('speaking')
  doTts(bye).then(async audio => { if(audio) await playWithEnergy(audio); else await sleep(1000) })
    .catch(()=>{}).finally(()=>{ setState('idle'); hideBubble(); voiceBusy = false })
}
// 从回复里提取订票/导航链接并自动打开（盲人无需复制）；识别导航链接 → 进入导航态
function openBookingLinks(text){
  if(!text) return false
  const urls = text.match(/https?:\/\/[^\s，。、）)\]]+/g) || []
  let opened = false, n = 0
  for(const u of urls){
    if(n >= 2) break
    if(_openedLinks.has(u)) continue
    if(/12306|ctrip|amap|uri\.amap|fliggy|qunar|travel|weather|airchina|ceair|csair|hainanairlines|xiamenair|shenzhenairlines|sichuanair|shandongair|ch\.com|juneyaoair|flychinaunited|cdal|loongair|9air|donghaiair|chongqingairlines|hbhk|qdairlines|okair|westair|tianjin-air|variflight/i.test(u)){
      _openedLinks.add(u)
      window.electron?.openExternalUrl?.(u)
      opened = true; n++
      // 天气是单次查询，链接照开但不进入持续对话；订票/导航/12306 等才需要连续下指令
      if(!/weather/i.test(u)){
        pageActive = true
        if(/uri\.amap\.com\/navigation|amap/i.test(u)){ navigating = true; setState('navigate') }
      }
    }
  }
  return opened
}
function stripUrls(text){ return (text || '').replace(/https?:\/\/[^\s，。、）)\]]+/g, '') }   // 直接删 URL，不替换为"相关页面"（避免与前端提示重复）
// 【】是后端 LLM 标注的关键数据：气泡显示去掉括号，朗读时 】→ 短停顿以示强调
function stripMarkers(text){ return (text || '').replace(/[【】]/g, '') }
function markersToSpeech(text){ return (text || '').replace(/】/g, '，').replace(/【/g, '') }

// ── 定位（WGS84 → 高德 GCJ02），发请求时带上，导航/附近搜索才准确 ──
let userLocation = null
let _geoUnavailable = false
function _outOfChina(lng, lat){ return !(lng > 73.66 && lng < 135.05 && lat > 3.86 && lat < 53.55) }
function _transformLat(x, y){
  let ret = -100.0 + 2.0*x + 3.0*y + 0.2*y*y + 0.1*x*y + 0.2*Math.sqrt(Math.abs(x))
  ret += (20.0*Math.sin(6.0*x*Math.PI) + 20.0*Math.sin(2.0*x*Math.PI)) * 2.0/3.0
  ret += (20.0*Math.sin(y*Math.PI) + 40.0*Math.sin(y/3.0*Math.PI)) * 2.0/3.0
  ret += (160.0*Math.sin(y/12.0*Math.PI) + 320*Math.sin(y*Math.PI/30.0)) * 2.0/3.0
  return ret
}
function _transformLng(x, y){
  let ret = 300.0 + x + 2.0*y + 0.1*x*x + 0.1*x*y + 0.1*Math.sqrt(Math.abs(x))
  ret += (20.0*Math.sin(6.0*x*Math.PI) + 20.0*Math.sin(2.0*x*Math.PI)) * 2.0/3.0
  ret += (20.0*Math.sin(x*Math.PI) + 40.0*Math.sin(x/3.0*Math.PI)) * 2.0/3.0
  ret += (150.0*Math.sin(x/12.0*Math.PI) + 300.0*Math.sin(x/30.0*Math.PI)) * 2.0/3.0
  return ret
}
function wgs84ToGcj02(lng, lat){
  if(_outOfChina(lng, lat)) return { lon: lng, lat: lat }
  const a = 6378245.0, ee = 0.00669342162296594323
  let dLat = _transformLat(lng-105.0, lat-35.0)
  let dLng = _transformLng(lng-105.0, lat-35.0)
  const radLat = lat/180.0*Math.PI
  let magic = Math.sin(radLat); magic = 1 - ee*magic*magic
  const sqrtMagic = Math.sqrt(magic)
  dLat = (dLat*180.0)/((a*(1-ee))/(magic*sqrtMagic)*Math.PI)
  dLng = (dLng*180.0)/(a/sqrtMagic*Math.cos(radLat)*Math.PI)
  return { lon: lng+dLng, lat: lat+dLat }
}
function getLocation(){
  return new Promise((resolve)=>{
    if(_geoUnavailable || !navigator.geolocation) return resolve(null)
    if(userLocation && Date.now() - (userLocation.ts||0) < 120000) return resolve(userLocation)
    const timer = setTimeout(()=>{ _geoUnavailable = true; resolve(userLocation) }, 6000)
    navigator.geolocation.getCurrentPosition(
      (pos)=>{
        clearTimeout(timer)
        const gcj = wgs84ToGcj02(pos.coords.longitude, pos.coords.latitude)
        userLocation = { lat: gcj.lat, lon: gcj.lon, ts: Date.now() }
        resolve(userLocation)
      },
      ()=>{ clearTimeout(timer); _geoUnavailable = true; resolve(userLocation) },
      { enableHighAccuracy: true, timeout: 6000, maximumAge: 0 }
    )
  })
}

// ════════════════════════════════════════════════════════
//  桌面语音全流程：录音 → ASR → 助手对话 → TTS → 能量驱动播报
// ════════════════════════════════════════════════════════
// 录音/思考/播报中再点一下：取消本轮语音，立刻回到待机并恢复唤醒监听（不识别、不重听）
function cancelVoiceFlow(){
  cancelRequested = true
  clearTimeout(continueTimer)   // 停掉续听计时，避免取消后 650ms 反弹又开始听
  pageActive = false            // 单击取消即退出页面/导航模式，用户明确想停
  navigating = false
  log('cancelVoiceFlow 触发 inRecording=', inRecording, 'voiceBusy=', voiceBusy)
  if(inRecording && stopRecordingFn){ try{ stopRecordingFn() }catch(_){} }
  cleanupMedia()
  hideBubble()
  resetImgStyle()
  setState('idle')
  // 兜底：若录音 Promise 因异常未 resolve 导致 voiceBusy 卡死（表现为拖不动+唤不醒），
  // 1s 后强制复位并恢复唤醒。正常情况下 startVoiceFlow 的 finally 已把 voiceBusy 置 false，此分支不触发。
  setTimeout(()=>{
    if(voiceBusy){
      log('cancelVoiceFlow 兜底：voiceBusy 仍为 true，强制复位并恢复唤醒')
      voiceBusy = false
      finishVoiceRound()
    }
  }, 1000)
}

async function startVoiceFlow(){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  if(wake) wake.pause()   // 释放唤醒占的麦克风，给桌宠录音
  hideMenu()
  avatar.classList.remove('hover')
  try{
    // 1. 录音（VAD：静音 2.5s 或最长 15s 自动停）
    setState('recording')   // 正在录音采集
    showBubble('在听…', 0)
    const blob = await recordUntilSilence()
    hideBubble()
    if(cancelRequested){ return }   // 用户点了取消：不报错、不重听，直接收尾
    if(!blob){
      showBubble('没听到声音呢', 2200); setState('puzzled')
      setTimeout(()=>{ if(currentState==='puzzled') setState('idle') }, 2200)
      // 页面模式下连续 2 轮没说话 → 自动退出，避免一直空听骚扰
      if(pageActive || navigating){
        silentRounds++
        if(silentRounds >= 2){
          log('页面模式连续空转，自动退出')
          pageActive = false; navigating = false   // finally 的 finishVoiceRound 会走 wake.resume，不续听
        }
      }
      return
    }
    silentRounds = 0   // 有声音，重置空转计数

    // 2. 语音识别
    setState('thinking')
    showBubble('识别中…', 0)
    const text = await doAsr(blob)
    log('asr 转写结果:', JSON.stringify(text))
    if(cancelRequested){ return }
    if(!text){ showBubble('没听清，再说一次？', 2200); setState('puzzled'); setTimeout(()=>{ if(currentState==='puzzled') setState('idle') }, 2200); return }
    showBubble('你：' + text, 0)

    // 退出页面模式 / 结束导航：说完道别即收尾，恢复唤醒
    if(isExitPhrase(text)){ await endPageMode(); return }

    // 3/4. 助手对话（可调用项目工具办事）→ TTS 能量驱动播报
    const finalText = (pendingPrefix || '') + text
    pendingPrefix = ''
    await runReply(finalText)
  }catch(err){
    log('voice flow error', err)
    showBubble('出了点小问题，再说一次？', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound()   // 页面/导航模式自动续听，否则恢复唤醒监听
  }
}

// 对话 → 气泡 + TTS 播报（菜单快捷问答复用，跳过录音）
async function runReply(userText){
  setState('thinking')   // 大模型思考中
  showBubble('想一下…', 0)
  const reply = await doChat(userText)
  if(cancelRequested){ return }
  if(!reply){ showBubble('我卡住了，稍后再试试', 2500); setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800); return }
  // 打开订票/导航链接（盲人无需复制）；识别到高德导航链接 → 进入持续导航态
  const wasPage = pageActive, wasNav = navigating
  const opened = openBookingLinks(reply)
  showBubble(stripMarkers(reply), 0)   // 气泡显示去掉【】括号（链接保留，明眼人可看）
  setState('speaking')
  let say = markersToSpeech(stripUrls(reply))   // 语音不读字母，关键数据处短停顿强调
  if(opened) say += '。已为你打开。'   // 只提示一次，不与正文重复
  // 新进入页面/导航模式：补一句状态说明，让视障用户知道在连续对话、如何退出
  if((pageActive && !wasPage) || (navigating && !wasNav)){
    say += navigating
      ? '。正在导航，我会持续听你指令，说停或点我一下可退出。'
      : '。已进入连续对话，直接说指令就行，想停就说停或点我一下。'
  }
  const audio = await doTts(say)
  if(cancelRequested){ return }
  if(audio){ await playWithEnergy(audio) }
  else { await sleep(1500) }
  if(cancelRequested){ return }
  // 播报结束：导航中保持「引路」形象，否则竖拇指确认一下再回待机
  setState(navigating ? 'navigate' : 'confirm')
  setTimeout(()=>{ setState(navigating ? 'navigate' : 'idle'); hideBubble() }, 800)
}

// 右键菜单直接问答（不录音、不开聊天页）
async function answerQuestion(q){
  if(voiceBusy) return
  voiceBusy = true
  cancelRequested = false
  hideMenu()
  avatar.classList.remove('hover')
  try{
    await runReply(q)
  }catch(err){
    log('answer error', err)
    showBubble('出了点小问题，稍后再试试', 2500)
    resetImgStyle()
    setState('error'); setTimeout(()=>{ if(currentState==='error') setState('idle') }, 1800)
  }finally{
    voiceBusy = false
    cleanupMedia()
    finishVoiceRound()   // 页面/导航模式自动续听，否则恢复唤醒监听
  }
}

function recordUntilSilence(){
  return new Promise(async (resolve)=>{
    let stream
    try{
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true },
      })
    }catch(e){ log('getUserMedia fail', e); resolve(null); return }

    ensureAudioCtx()
    // 前置放大 + 软限幅：离麦远时抬升低电平便于 VAD 触发；
    // 关键是 tanh 软限幅防止大声说话时放大后硬削波（峰值顶到 1.0 → 波形失真 →
    // Vosk 把「小伴」听成「小范」、「北京」听成「武汉」）。后端 _normalize_pcm 只放大不削波的安静音频。
    // 实测部分麦克风电平极低（说话 rms 仅 0.015），2 倍增益不够 VAD 听见，故提到 4 倍；
    // 有 tanh 限幅兜底，大声不会削波失真。
    const src = audioCtx.createMediaStreamSource(stream)
    const gain = audioCtx.createGain()
    gain.gain.value = 4.0
    const limiter = audioCtx.createWaveShaper()
    limiter.curve = (() => {
      const n = 1024, curve = new Float32Array(n)
      for (let i = 0; i < n; i++) { const x = (i / (n - 1)) * 2 - 1; curve[i] = Math.tanh(x) }
      return curve
    })()
    const an = audioCtx.createAnalyser(); an.fftSize = 512
    const dest = audioCtx.createMediaStreamDestination()
    src.connect(gain); gain.connect(limiter); limiter.connect(an); limiter.connect(dest)
    const recStream = dest.stream

    audioChunks = []
    const mime = MediaRecorder.isTypeSupported('audio/webm;codecs=opus') ? 'audio/webm;codecs=opus' : 'audio/webm'
    try{
      mediaRecorder = new MediaRecorder(recStream, mime ? { mimeType: mime } : undefined)
    }catch{
      mediaRecorder = new MediaRecorder(recStream)
    }
    mediaRecorder.ondataavailable = (e)=>{ if(e.data && e.data.size > 0) audioChunks.push(e.data) }
    mediaRecorder.onstop = ()=>{
      inRecording = false
      stopRecordingFn = null
      cancelAnimationFrame(rafId)
      const blob = new Blob(audioChunks, { type: 'audio/webm' })
      log(`[vad] 录音结束 时长=${Date.now()-t0}ms blob=${blob.size}B 取消=${cancelRequested}`)
      try{ stream.getTracks().forEach(t=>t.stop()) }catch(_){}
      try{ recStream.getTracks().forEach(t=>t.stop()) }catch(_){}
      resolve(cancelRequested ? null : (blob.size > 500 ? blob : null))   // 取消时丢弃录音
    }
    const buf = new Uint8Array(an.fftSize)
    let silenceStart = 0, started = false, voiced = false, voiceStart = 0
    let dbgLast = 0   // 诊断日志节流
    // 自适应底噪：实测部分麦克风说话 rms 仅 ~0.015、底噪 ~0.01，固定阈值 0.04 会让
    // VAD 全程听不见 → started 永不翻转 → 录音只能撞 MAX 墙停 → 话没说完就被掐断。
    // 改为动态估计底噪 + 平滑能量 + 连续帧确认，适配不同电平的麦克风。
    let noiseFloor = 0.015   // 初始底噪，安静段会自适应下调
    let energyAvg = 0        // 平滑能量，抗单帧抖动
    let speechFrames = 0     // 连续高于阈值的帧数，需累计到确认门限才算真正开口（滤除噪声尖峰）
    const SPEECH_CONFIRM = 6 // 约 6 帧（~100ms）连续高能量才确认开口
    const MAX_MS = 15000, SILENCE_MS = 2500, MIN_VOICE_MS = 1000   // 开口至少 1s 才允许静音停；静音 2.5s 判结束；最长 15s 兜底
    const t0 = Date.now()
    log(`[vad] 录音开始 t0=${t0} MAX=${MAX_MS} SILENCE=${SILENCE_MS}`)
    mediaRecorder.start()
    inRecording = true
    stopRecordingFn = () => { try{ if(mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop() }catch(_){} }
    if(cancelRequested){ try{ mediaRecorder.stop() }catch(_){} resolve(null); return }   // 启动前已被取消：必须 resolve，否则 Promise 永不结束 → voiceBusy 卡死 → 拖不动/唤不醒
    const vad = ()=>{
      if(cancelRequested){ try{ mediaRecorder.stop() }catch(_){ resolve(null) } return }
      an.getByteTimeDomainData(buf)
      let sum = 0
      for(let i=0;i<buf.length;i++){ const v=(buf[i]-128)/128; sum += v*v }
      const rms = Math.sqrt(sum / buf.length)
      const now = Date.now()
      // 低通平滑能量，避免单帧尖峰/跌落误判
      energyAvg = energyAvg === 0 ? rms : energyAvg * 0.6 + rms * 0.4
      // 动态阈值：底噪的 1.35 倍加绝对下限，取较大者。下限压低保证轻声也能被听见。
      const threshold = Math.max(0.010, noiseFloor * 1.35 + 0.003)
      const speaking = energyAvg > threshold
      if(speaking){
        if(++speechFrames >= SPEECH_CONFIRM){
          voiced = true; silenceStart = 0
          if(!started){ started = true; voiceStart = now }
        }
      } else {
        speechFrames = 0
        // 安静段缓慢下调底噪（只跟低不跟高，防止说话段把底噪抬上去）
        if(energyAvg < noiseFloor * 1.3){ noiseFloor = noiseFloor * 0.92 + energyAvg * 0.08 }
        if(started && !silenceStart) silenceStart = now
      }
      // 诊断：每 400ms 打一次，验证阈值/底噪/开口状态是否合理
      if(now - dbgLast > 400){
        dbgLast = now
        log(`[vad] rms=${rms.toFixed(4)} avg=${energyAvg.toFixed(4)} thr=${threshold.toFixed(4)} noise=${noiseFloor.toFixed(4)} spk=${speaking} started=${started} silenceDur=${silenceStart?now-silenceStart:0} voiceDur=${started?now-voiceStart:0}`)
      }
      const over = (started && voiced && silenceStart && (now - silenceStart > SILENCE_MS) && (now - voiceStart > MIN_VOICE_MS)) || (now - t0 > MAX_MS)
      if(over){
        const reason = (now - t0 > MAX_MS) ? '超时MAX' : '静音SILENCE'
        log(`[vad] 停止原因=${reason} avg=${energyAvg.toFixed(4)} thr=${threshold.toFixed(4)} silenceDur=${silenceStart?now-silenceStart:0} voiceDur=${started?now-voiceStart:0} 总时长=${now-t0}`)
        try{ mediaRecorder.stop() }catch(_){} return
      }
      rafId = requestAnimationFrame(vad)
    }
    rafId = requestAnimationFrame(vad)
  })
}

function ensureAudioCtx(){
  if(!audioCtx) audioCtx = new (window.AudioContext || window.webkitAudioContext)()
  if(audioCtx.state === 'suspended') audioCtx.resume()
}

async function doAsr(blob){
  const fd = new FormData()
  fd.append('file', blob, 'wake.webm')
  try{
    const r = await fetch(API + '/voice/asr', { method: 'POST', body: fd })
    const j = await r.json().catch(()=>({}))
    return ((j && j.data && j.data.text) || '').trim()
  }catch(e){ log('asr err', e); return '' }
}

async function doChat(text){
  // 带上定位（高德 GCJ02），导航 / 附近搜索才准确；拿不到就不带（后端会降级）
  const loc = await getLocation()
  const body = { message: text, session_id: 'pet' }
  if(loc){ body.lat = loc.lat; body.lon = loc.lon }
  log('chat 请求 message:', JSON.stringify(text), 'loc=', loc ? (loc.lat+','+loc.lon) : 'none')
  const ctrl = new AbortController()
  const t = setTimeout(()=> ctrl.abort(), 90000)
  try{
    const r = await fetch(API + '/agent/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: ctrl.signal,
    })
    const j = await r.json().catch(()=>({}))
    const reply = ((j && j.data && (j.data.reply || j.data.text)) || '').trim()
    log('chat 回复:', JSON.stringify(reply))
    return reply
  }catch(e){ log('chat err', e); return '' }
  finally{ clearTimeout(t) }
}

async function doTts(text){
  try{
    const r = await fetch(API + '/voice/synthesize', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text }),
    })
    if(!r.ok) return null
    return await r.blob()
  }catch(e){ log('tts err', e); return null }
}

// 用真实音频能量驱动形象动作（比固定正弦自然得多）
async function playWithEnergy(blob){
  ensureAudioCtx()
  const url = URL.createObjectURL(blob)
  currentAudio = new Audio(url)
  currentAudio.volume = 1
  let src, an, ct = null
  try{
    src = audioCtx.createMediaElementSource(currentAudio)
    an = audioCtx.createAnalyser(); an.fftSize = 256
    src.connect(an); an.connect(audioCtx.destination)
    const data = new Uint8Array(an.fftSize)
    energyActive = true
    // 接管 transform：暂停 CSS 说话动画，由音量包络驱动
    if(curImg){ curImg.classList.remove('anim-talk'); curImg.style.animation = 'none' }
    let smooth = 0
    const loop = ()=>{
      an.getByteTimeDomainData(data)
      let sum = 0
      for(let i=0;i<data.length;i++){ const v=(data[i]-128)/128; sum += v*v }
      let rms = Math.sqrt(sum / data.length)
      rms = Math.min(1, rms * 2.4)
      smooth = smooth * 0.55 + rms * 0.45            // 低通，避免抖动
      const scale = 1 + smooth * 0.13
      const ty = -smooth * 5
      if(curImg) curImg.style.transform = `translateY(${ty}px) scale(${scale})`
      rafId = requestAnimationFrame(loop)
    }
    loop()
    await new Promise((resolve, reject)=>{
      currentAudio.onended = resolve
      currentAudio.onerror = reject
      currentAudio.play().catch(reject)
      // 取消时立即结束播报，不再等音频自然播完
      ct = setInterval(()=>{ if(cancelRequested){ try{ currentAudio.pause() }catch(_){} resolve() } }, 120)
    })
  }finally{
    if(ct) clearInterval(ct)
    energyActive = false
    cancelAnimationFrame(rafId)
    resetImgStyle()
    URL.revokeObjectURL(url)
    currentAudio = null
  }
}

function cleanupMedia(){
  cancelAnimationFrame(rafId)
  try{ if(mediaRecorder && mediaRecorder.state !== 'inactive') mediaRecorder.stop() }catch(_){}
  if(currentAudio){ try{ currentAudio.pause() }catch(_){} currentAudio = null }
  energyActive = false
}

function sleep(ms){ return new Promise(r=>setTimeout(r, ms)) }

if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init)
else init()
