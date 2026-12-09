// 声行 · 小伴 3D 形象（占位方盒机器人 + 状态机）
// 所有初始化收进 mount(id)，由 pet/main.js 在 DOM 就绪后调用。
// 正式 Blender 建模导出的 xiaoban.glb 放入后，用 GLTFLoader 替换 buildPlaceholderRobot() 即可，状态机不变。

import * as THREE from 'three';

// ---- 身份配色 ----
const COLOR = {
  white: 0xf2f4f5, ink: 0x2b4a5e, teal: 0x2fb8a6,
  screen: 0x11151a, skin: 0xe6e9ea,
};

// ---- 运行时句柄（mount 时创建）----
let scene, camera, renderer, robot, container, rafId;
let destroyed = false;
let currentState = 'idle';

// ---- 状态配置 ----
const STATE_CONFIG = {
  idle:      { headRot: { x: 0, y: 0, z: 0 },    armL: { x: 0, z: 0.12 }, armR: { x: 0, z: -0.12 }, eye: { sx: 1, sy: 1, y: 0.05 }, wave: false },
  listening: { headRot: { x: 0.12, y: 0, z: 0 }, armL: { x: -0.4, z: 0.3 }, armR: { x: 0, z: -0.12 }, eye: { sx: 0.6, sy: 1.4, y: 0.05 }, wave: false },
  speaking:  { headRot: { x: 0, y: 0.15, z: 0 }, armL: { x: 0, z: 0.35 }, armR: { x: 0, z: -0.35 }, eye: { sx: 1, sy: 1, y: 0.05 }, wave: true },
  confirm:   { headRot: { x: 0, y: 0, z: 0 },    armL: { x: 0, z: 0.12 }, armR: { x: -0.8, z: -0.5 }, eye: { sx: 1, sy: 0.55, y: 0.08 }, wave: false },
  gesture:   { headRot: { x: 0, y: 0.2, z: 0 },  armL: { x: 0.2, z: 0.5 }, armR: { x: -0.3, z: -0.7 }, eye: { sx: 1, sy: 1, y: 0.05 }, wave: false },
  puzzled:   { headRot: { x: 0, y: 0, z: 0.18 }, armL: { x: 0, z: 0.3 }, armR: { x: 0.2, z: -0.5 }, eye: { sx: 0.8, sy: 0.8, y: 0.05 }, wave: false },
};
const target = JSON.parse(JSON.stringify(STATE_CONFIG.idle));

// ---- 几何体工具 ----
function box(w, h, d, color, x = 0, y = 0, z = 0) {
  const m = new THREE.Mesh(
    new THREE.BoxGeometry(w, h, d),
    new THREE.MeshStandardMaterial({ color, roughness: 0.85, metalness: 0.05 })
  );
  m.position.set(x, y, z);
  return m;
}

function buildPlaceholderRobot() {
  const group = new THREE.Group();
  const legL = box(0.28, 0.5, 0.28, COLOR.white, -0.18, 0.25, 0);
  const legR = box(0.28, 0.5, 0.28, COLOR.white, 0.18, 0.25, 0);
  group.add(legL, legR);
  const body = box(0.8, 0.7, 0.45, COLOR.skin, 0, 0.85, 0);
  const badge = box(0.18, 0.18, 0.02, COLOR.teal, -0.12, 0.9, 0.23);
  group.add(body, badge);
  const neck = box(0.2, 0.15, 0.2, COLOR.white, 0, 1.27, 0);
  group.add(neck);

  const head = new THREE.Group();
  head.position.set(0, 1.78, 0);
  head.add(box(1.0, 0.75, 0.7, COLOR.white, 0, 0, 0));
  head.add(box(0.08, 0.75, 0.72, COLOR.ink, -0.52, 0, 0));
  head.add(box(0.08, 0.75, 0.72, COLOR.ink, 0.52, 0, 0));
  const screen = box(0.82, 0.58, 0.02, COLOR.screen, 0, 0, 0.36);
  head.add(screen);
  const eyeGeo = new THREE.BoxGeometry(0.1, 0.1, 0.02);
  const eyeMat = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.6 });
  const eyeL = new THREE.Mesh(eyeGeo, eyeMat); eyeL.position.set(-0.16, 0.05, 0.38);
  const eyeR = new THREE.Mesh(eyeGeo, eyeMat); eyeR.position.set(0.16, 0.05, 0.38);
  head.add(eyeL, eyeR);
  const arcGeo = new THREE.TorusGeometry(0.22, 0.025, 8, 16, Math.PI);
  const arcMat = new THREE.MeshStandardMaterial({ color: COLOR.teal });
  const arcL = new THREE.Mesh(arcGeo, arcMat); arcL.position.set(-0.58, 0, 0); arcL.rotation.y = Math.PI / 2;
  const arcR = new THREE.Mesh(arcGeo, arcMat); arcR.position.set(0.58, 0, 0); arcR.rotation.y = -Math.PI / 2;
  head.add(arcL, arcR);
  const waveBars = [];
  for (let i = 0; i < 5; i++) {
    const bar = new THREE.Mesh(new THREE.BoxGeometry(0.05, 0.2, 0.02), new THREE.MeshStandardMaterial({ color: COLOR.teal }));
    bar.position.set(-0.16 + i * 0.08, -0.12, 0.38);
    bar.visible = false;
    waveBars.push(bar); head.add(bar);
  }
  group.add(head);

  function buildArm(side) {
    const arm = new THREE.Group();
    arm.position.set(side * 0.5, 1.1, 0);
    arm.add(box(0.16, 0.5, 0.16, COLOR.ink, 0, -0.22, 0));
    arm.add(box(0.18, 0.18, 0.18, COLOR.white, 0, -0.52, 0));
    group.add(arm);
    return arm;
  }
  const armL = buildArm(-1), armR = buildArm(1);
  const board = box(0.34, 0.42, 0.03, COLOR.teal, -0.62, 0.5, 0.1);
  group.add(board);
  return { group, head, armL, armR, eyeL, eyeR, waveBars, body, board };
}

// ---- 动画循环 ----
const clock = new THREE.Clock();
const damp = (cur, tgt, lambda, dt) => THREE.MathUtils.damp(cur, tgt, lambda, dt);

function animate() {
  if (destroyed) return;
  rafId = requestAnimationFrame(animate);
  const dt = clock.getDelta();
  const t = clock.elapsedTime;
  robot.head.rotation.x = damp(robot.head.rotation.x, target.headRot.x, 6, dt);
  robot.head.rotation.y = damp(robot.head.rotation.y, target.headRot.y, 6, dt);
  robot.head.rotation.z = damp(robot.head.rotation.z, target.headRot.z, 6, dt);
  robot.armL.rotation.x = damp(robot.armL.rotation.x, target.armL.x, 6, dt);
  robot.armL.rotation.z = damp(robot.armL.rotation.z, target.armL.z, 6, dt);
  robot.armR.rotation.x = damp(robot.armR.rotation.x, target.armR.x, 6, dt);
  robot.armR.rotation.z = damp(robot.armR.rotation.z, target.armR.z, 6, dt);
  [robot.eyeL, robot.eyeR].forEach((eye) => {
    eye.scale.x = damp(eye.scale.x, target.eye.sx, 8, dt);
    eye.scale.y = damp(eye.scale.y, target.eye.sy, 8, dt);
    eye.position.y = damp(eye.position.y, target.eye.y, 8, dt);
  });
  const breathe = currentState === 'idle' ? Math.sin(t * 2) * 0.02 : 0;
  robot.group.position.y = damp(robot.group.position.y, breathe, 4, dt);
  if (target.wave) {
    robot.waveBars.forEach((bar, i) => {
      const h = 0.08 + Math.abs(Math.sin(t * 6 + i * 0.8)) * 0.18;
      bar.scale.y = damp(bar.scale.y, h / 0.2, 10, dt);
      bar.position.y = -0.12 + (bar.scale.y * 0.2) / 2;
    });
  }
  renderer.render(scene, camera);
}

// ---- 对外接口 ----
function setState(name) {
  if (destroyed || !STATE_CONFIG[name]) return;
  currentState = name;
  const cfg = STATE_CONFIG[name];
  target.headRot = { ...cfg.headRot };
  target.armL = { ...cfg.armL };
  target.armR = { ...cfg.armR };
  target.eye = { ...cfg.eye };
  target.wave = cfg.wave;
  robot?.waveBars?.forEach((bar) => (bar.visible = target.wave));
}

function speak(text, audioUrl) {
  setState('speaking');
  if (audioUrl) console.log('[speak] 待接入 TTS 音频:', audioUrl, '文本:', text);
}

function mount(id, opts) {
  container = document.getElementById(id);
  if (!container) { console.error('[avatar] 容器不存在:', id); return; }
  destroyed = false;
  const w = container.clientWidth || 280;
  const h = container.clientHeight || 340;

  scene = new THREE.Scene();
  scene.background = null; // 透明，透出桌面

  camera = new THREE.PerspectiveCamera(35, w / h, 0.1, 100);
  camera.position.set(0, 1.6, 5.2);
  camera.lookAt(0, 1.3, 0);

  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setClearColor(0x000000, 0);
  renderer.setSize(w, h);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  container.appendChild(renderer.domElement);

  scene.add(new THREE.AmbientLight(0xffffff, 0.75));
  const dir = new THREE.DirectionalLight(0xffffff, 1.1);
  dir.position.set(3, 5, 4);
  scene.add(dir);

  robot = buildPlaceholderRobot();
  scene.add(robot.group);
  setState('idle');

  window.addEventListener('resize', onResize);
  animate();
}

function onResize() {
  if (!container || !renderer) return;
  const w = container.clientWidth || 280;
  const h = container.clientHeight || 340;
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  renderer.setSize(w, h);
}

function destroy() {
  destroyed = true;
  if (rafId) cancelAnimationFrame(rafId);
  window.removeEventListener('resize', onResize);
  renderer?.dispose();
  if (renderer?.domElement?.parentNode) renderer.domElement.parentNode.removeChild(renderer.domElement);
}

window.ShenxingAvatar = {
  mount, setState, speak, destroy,
  getState: () => currentState,
};
