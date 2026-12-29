import { describe, it, expect } from 'vitest'
import { coverMetrics, mapPoint, mapBBox } from './videoOverlay.js'

describe('摄像头叠加层坐标换算（cover + 镜像）', () => {
  it('容器与视频同为 4:3 时不缩放不偏移', () => {
    const m = coverMetrics(640, 480, 640, 480)
    expect(m.scale).toBeCloseTo(1, 6)
    expect(m.ox).toBeCloseTo(0, 6)
    expect(m.oy).toBeCloseTo(0, 6)
    const p = mapPoint(100, 200, m, false)
    expect(p.x).toBeCloseTo(100, 6)
    expect(p.y).toBeCloseTo(200, 6)
  })

  it('容器比视频更方（cover 裁左右）：按缩放和偏移映射，中心点仍在中心', () => {
    // 800x800 的容器放 640x480 视频：scale=800/480，左右各裁掉 (640*scale-800)/2
    const m = coverMetrics(800, 800, 640, 480)
    expect(m.scale).toBeCloseTo(800 / 480, 6)
    expect(m.ox).toBeLessThan(0)
    const center = mapPoint(320, 240, m, false)
    expect(center.x).toBeCloseTo(400, 6)
    expect(center.y).toBeCloseTo(400, 6)
  })

  it('镜像时原始帧右侧的脸应出现在画布左侧（旧版双重镜像会跑到右侧）', () => {
    const m = coverMetrics(640, 480, 640, 480)
    const raw = mapPoint(500, 100, m, false)
    const mirrored = mapPoint(500, 100, m, true)
    expect(raw.x).toBeCloseTo(500, 6)
    expect(mirrored.x).toBeCloseTo(140, 6) // 640 - 500
    expect(mirrored.y).toBeCloseTo(100, 6)
  })

  it('bbox 镜像后仍是正矩形，且与非镜像位置关于画布中线对称', () => {
    const m = coverMetrics(640, 480, 640, 480)
    const bbox = [400, 100, 100, 120]
    const a = mapBBox(bbox, m, false)
    const b = mapBBox(bbox, m, true)
    expect(a.left).toBeCloseTo(400, 6)
    expect(a.width).toBeCloseTo(100, 6)
    expect(a.height).toBeCloseTo(120, 6)
    expect(b.width).toBeCloseTo(100, 6)
    expect(b.height).toBeCloseTo(120, 6)
    // 非镜像左边界 400，镜像后左边界应为 640-500=140；两者左边界 + 宽度 + 另一个左边界 = 容器宽
    expect(b.left).toBeCloseTo(140, 6)
    expect(a.left + a.width + b.left).toBeCloseTo(640, 6)
  })

  it('容器尺寸为 0 时不抛错', () => {
    const m = coverMetrics(0, 0, 640, 480)
    expect(m.cw).toBe(0)
    expect(() => mapPoint(10, 10, m, true)).not.toThrow()
  })
})
