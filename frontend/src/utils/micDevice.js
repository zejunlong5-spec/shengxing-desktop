// 统一录音设备选择：唤醒 KWS、桌宠指令、助手页、行程录音必须使用同一个麦克风。
//
// 背景：唤醒链路曾自己 enumerate 后取 real[0]，而指令录音 getUserMedia 不指定
// deviceId（走系统默认）。两者可能不是同一设备，出现「能唤醒，但之后指令录不到
// 人声 / 识别为空」。本模块把选择结果持久化到 localStorage，所有录音入口共用。
//
// 设计：
// - 选择用 deviceId（不做 name→id 二次映射），deviceId 可能为空字符串，必须用
//   显式空值判断，不能用 truthy 丢弃合法设备；
// - 打分只用于「没有已保存偏好」时的自动挑选：内置/有线优先，蓝牙免提与虚拟
//   设备降权（蓝牙 HFP 窄带 + 低增益，实测识别明显更差）；
// - 已保存的 deviceId 若已从 enumerateDevices 消失（拔出/断开），清除偏好并
//   回退默认，避免 NotFoundError 让录音直接失败；
// - 权限未授予时 enumerateDevices 可能只返回空 label，此时不做名字打分，直接
//   回退系统默认（返回 undefined，由调用方省略 deviceId）。

const STORAGE_KEY = 'shengxing.mic.deviceId.v1'

// 虚拟/远程设备：采不到真人说话或延迟极高，尽量避开。
const VIRTUAL_RE = /ToDesk|Virtual|Nahimic|mirroring|NVIDIA|AMD HD|HDMI|远程|虚拟/i
// 蓝牙免提：Windows 上通常是 Hands-Free AG，窄带音质差且容易与 A2DP 切换冲突。
const BLUETOOTH_RE = /Hands-Free|Bluetooth|蓝牙|AirPods|FreeBuds|Buds|Headset/i
// 内置/有线：相对更稳的优先级正向信号。
// 注意：不要把泛称「麦克风」算正向——虚拟设备也叫「麦克风 (ToDesk ...)」，
// 会抵消虚拟设备的降权。只给阵列/内置/具体声卡等真正的内置信号加分。
const BUILTIN_RE = /阵列|Array|内置|Internal|Realtek|Senary|USB/i

function safeStorageGet(key) {
  try {
    return globalThis.localStorage?.getItem(key) || ''
  } catch {
    return ''
  }
}

function safeStorageSet(key, value) {
  try {
    if (value) globalThis.localStorage?.setItem(key, value)
    else globalThis.localStorage?.removeItem(key)
  } catch {
    /* 隐私模式 / file:// 受限：仅本次会话内有效 */
  }
}

/**
 * 设备打分，分数越高越优先。导出以便单测。
 * @param {{label?: string}} device
 */
export function scoreMicDevice(device) {
  const label = String(device?.label || '')
  let score = 0
  if (BUILTIN_RE.test(label)) score += 2
  if (BLUETOOTH_RE.test(label)) score -= 3
  if (VIRTUAL_RE.test(label)) score -= 5
  // default / communications 是系统默认设备的别名。同分时优先真实设备 ID，
  // 避免 Windows 默认设备切换后，已保存的 "default" 在用户不知情时跟着换麦。
  if (device?.deviceId === 'default' || device?.deviceId === 'communications') score -= 1
  return score
}

/** 读取已保存的 deviceId（可能为空串）。 */
export function getPreferredMicDeviceId() {
  return safeStorageGet(STORAGE_KEY)
}

/** 保存用户/自动选择的 deviceId；传空表示清除偏好。 */
export function setPreferredMicDeviceId(deviceId) {
  safeStorageSet(STORAGE_KEY, typeof deviceId === 'string' ? deviceId : '')
}

/**
 * 从输入设备列表中挑选最合适的 deviceId。
 * @param {Array<{deviceId?: string, label?: string}>} devices
 * @param {string} [preferredId] 已保存偏好；仍存在则优先使用
 * @returns {string|undefined}
 */
export function pickMicDeviceId(devices, preferredId = getPreferredMicDeviceId()) {
  const inputs = (Array.isArray(devices) ? devices : [])
    .filter((d) => d && d.kind === 'audioinput' && d.deviceId)
  if (!inputs.length) return undefined

  if (preferredId && inputs.some((d) => d.deviceId === preferredId)) {
    return preferredId
  }

  // label 为空通常意味着尚未获得权限，无法可靠打分：交给系统默认。
  const labeled = inputs.filter((d) => (d.label || '').trim())
  if (!labeled.length) return undefined

  let best = labeled[0]
  let bestScore = scoreMicDevice(best)
  for (const d of labeled.slice(1)) {
    const s = scoreMicDevice(d)
    if (s > bestScore) {
      best = d
      bestScore = s
    }
  }
  return best.deviceId || undefined
}

/**
 * 解析本次录音应使用的 deviceId，并在偏好失效时清理。
 * @param {MediaDevices} [mediaDevices]
 * @returns {Promise<string|undefined>}
 */
export async function resolveMicDeviceId(mediaDevices = globalThis.navigator?.mediaDevices) {
  if (!mediaDevices?.enumerateDevices) return getPreferredMicDeviceId() || undefined
  try {
    const devices = await mediaDevices.enumerateDevices()
    const preferred = getPreferredMicDeviceId()
    const exists = preferred && devices.some(
      (d) => d.kind === 'audioinput' && d.deviceId === preferred,
    )
    if (preferred && !exists) setPreferredMicDeviceId('')
    const chosen = pickMicDeviceId(devices, exists ? preferred : '')
    if (chosen) setPreferredMicDeviceId(chosen)
    return chosen
  } catch {
    // enumerate 失败（权限/旧内核）：沿用已保存值，否则系统默认。
    return getPreferredMicDeviceId() || undefined
  }
}

/**
 * 在 getUserMedia 的 audio 约束上附加统一 deviceId。
 * @param {MediaTrackConstraints|boolean|undefined} constraints
 * @param {string|undefined} deviceId
 */
export function withMicDevice(constraints, deviceId) {
  if (!deviceId || constraints === false) return constraints
  const base = (constraints && typeof constraints === 'object') ? constraints : {}
  return { ...base, deviceId: { exact: deviceId } }
}

function withoutMicDevice(constraints) {
  if (!constraints || typeof constraints !== 'object') return constraints
  const { deviceId: _deviceId, ...rest } = constraints
  return rest
}

/**
 * 统一 getUserMedia：自动带上共享设备；若指定设备恰好失效（NotFoundError /
 * OverconstrainedError），清除偏好并用系统默认重试一次，避免录音直接失败。
 *
 * @param {MediaStreamConstraints} constraints 不含 deviceId 的 audio 约束
 * @param {{mediaDevices?: MediaDevices, deviceId?: string}} [opts]
 */
export async function getUserMediaWithPreferredMic(constraints, opts = {}) {
  const md = opts.mediaDevices || globalThis.navigator?.mediaDevices
  if (!md?.getUserMedia) throw new Error('getUserMedia unavailable')

  const audio = constraints?.audio
  let deviceId = Object.prototype.hasOwnProperty.call(opts, 'deviceId')
    ? opts.deviceId
    : await resolveMicDeviceId(md)

  try {
    return await md.getUserMedia({
      ...constraints,
      audio: withMicDevice(audio, deviceId),
    })
  } catch (err) {
    const name = err?.name || ''
    const invalidDevice = name === 'NotFoundError' ||
      (name === 'OverconstrainedError' && (!err.constraint || err.constraint === 'deviceId'))
    if (!deviceId || !invalidDevice) throw err
    setPreferredMicDeviceId('')
    deviceId = undefined
    return md.getUserMedia({ ...constraints, audio: withoutMicDevice(audio) })
  }
}
