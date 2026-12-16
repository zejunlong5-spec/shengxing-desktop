// 桌宠悬停上报去重。隐藏窗口时必须 reset，否则重新显示后即使鼠标再次
// 进入头像，也会因为渲染层仍记着 over=true 而漏发 IPC，主进程持续鼠标穿透。
export function createPetHoverReporter(report) {
  let over = false
  return {
    get over() { return over },
    update(nextOver) {
      const next = !!nextOver
      if (next === over) return false
      over = next
      report(next)
      return true
    },
    reset() {
      over = false
      report(false)
    },
  }
}
