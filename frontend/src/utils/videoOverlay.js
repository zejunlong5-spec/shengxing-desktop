// 摄像头叠加层坐标换算（人脸框 / 手部骨架共用思路）
//
// 踩过的坑（2026-12-29 用户反馈坐标「对应不准而且是镜像的」）：
//   1. 发给后端做识别的帧必须是「原始未镜像」帧，后端返回的 bbox / 关键点才是原始坐标；
//      如果发送前镜像一次、叠加层再镜像一次，框就会跑到脸的另一边去。
//   2. 预览画面是 CSS 镜像的（mirror=true 时），叠加层画布本身不翻转，
//      所以要把原始 x 换算成「镜像后的屏幕 x」= 容器宽 - 原始x的屏幕位置。
//   3. 视频是 object-fit: cover：容器比例和摄像头分辨率不一致时会裁掉两边/上下，
//      叠加层必须按 cover 的缩放和偏移来算，否则框会整体偏移。

/** 计算 object-fit: cover 下 视频像素坐标 → 容器 CSS 像素坐标 的缩放与偏移。 */
export function coverMetrics(boxW, boxH, videoW, videoH) {
  const vw = videoW || 640
  const vh = videoH || 480
  const cw = Math.max(0, Number(boxW) || 0)
  const ch = Math.max(0, Number(boxH) || 0)
  if (!cw || !ch) return { cw: 0, ch: 0, scale: 1, ox: 0, oy: 0 }
  const scale = Math.max(cw / vw, ch / vh)
  return {
    cw,
    ch,
    scale,
    ox: (cw - vw * scale) / 2,
    oy: (ch - vh * scale) / 2,
  }
}

/** 原始帧坐标点 → 叠加层画布坐标（mirror=true 时水平翻转）。 */
export function mapPoint(x, y, m, mirror) {
  const px = m.ox + x * m.scale
  return {
    x: mirror ? m.cw - px : px,
    y: m.oy + y * m.scale,
  }
}

/** 原始帧 bbox [x, y, w, h] → 叠加层上的正矩形（镜像后左右边互换，取 min/max 保证宽高为正）。 */
export function mapBBox(bbox, m, mirror) {
  const [bx, by, bw, bh] = bbox
  const a = mapPoint(bx, by, m, mirror)
  const b = mapPoint(bx + bw, by + bh, m, mirror)
  return {
    left: Math.min(a.x, b.x),
    top: Math.min(a.y, b.y),
    width: Math.abs(b.x - a.x),
    height: Math.abs(b.y - a.y),
  }
}
