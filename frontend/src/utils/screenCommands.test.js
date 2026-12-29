import { describe, expect, it } from 'vitest'

import {
  describeScreenAction, nextScreenVoiceStep, parseOpAnswer, parseScope, parseScopeAnswer,
  parseScreenCommand,
} from './screenCommands'

describe('parseScreenCommand', () => {
  it.each([
    ['读屏', 'read', null],
    ['帮我把屏幕上的字读一遍', 'read', null],
    ['念一下这个屏幕', 'read', 'full'],
    ['读一下当前页面上的文字', 'read', null],
    ['小伴，识屏', 'recognize', null],
    ['看看屏幕上是什么东西', 'recognize', null],
    ['这是什么界面', 'recognize', null],
    ['屏幕上是什么软件', 'recognize', null],
    ['帮我截个全屏', 'screenshot', 'full'],
    ['截取当前窗口', 'screenshot', 'window'],
    ['开始录屏', 'record_start', null],
    ['录个屏吧', 'record_start', null],
    ['停止录屏', 'record_stop', null],
    ['把全屏识屏一下', 'recognize', 'full'],
    ['读一下当前窗口里的文字', 'read', 'window'],
  ])('%s → op=%s scope=%s', (text, op, scope) => {
    const parsed = parseScreenCommand(text)
    expect(parsed).toMatchObject({ op, scope, ambiguous: false })
  })

  it.each(['看看屏幕', '屏幕上有什么', '屏幕上有啥', '看一下屏幕内容'])('vague screen reference is ambiguous: %s', (text) => {
    const parsed = parseScreenCommand(text)
    expect(parsed).toMatchObject({ op: null, ambiguous: true })
  })

  it.each(['今天天气怎么样', '帮我订一张去北京的火车票', '给我讲个笑话', '打开微信', '读一下剪贴板网址', ''])('non-screen text ignored: %s', (text) => {
    expect(parseScreenCommand(text)).toBeNull()
  })

  it('stop phrase never gets parsed as record_start', () => {
    expect(parseScreenCommand('别录屏了').op).toBe('record_stop')
  })
})

describe('parseScope / answers', () => {
  it('parses scope words', () => {
    expect(parseScope('全屏')).toBe('full')
    expect(parseScope('整个屏幕')).toBe('full')
    expect(parseScope('主屏幕')).toBe('full')
    expect(parseScope('这个窗口')).toBe('window')
    expect(parseScope('窗口')).toBe('window')
    expect(parseScope('读屏')).toBeNull()
  })

  it('parses answers to follow-up questions', () => {
    expect(parseOpAnswer('读文字')).toBe('read')
    expect(parseOpAnswer('识屏')).toBe('recognize')
    expect(parseOpAnswer('看看是什么东西')).toBe('recognize')
    expect(parseOpAnswer('截图')).toBe('screenshot')
    expect(parseOpAnswer('全屏')).toBeNull()
    expect(parseScopeAnswer('全屏吧')).toBe('full')
    expect(parseScopeAnswer('整个屏幕')).toBe('full')
    expect(parseScopeAnswer('窗口')).toBe('window')
    expect(parseScopeAnswer('当前窗口')).toBe('window')
    expect(parseScopeAnswer('嗯嗯')).toBeNull()
  })
})

describe('nextScreenVoiceStep', () => {
  it('asks which operation when ambiguous or missing', () => {
    const vague = nextScreenVoiceStep(parseScreenCommand('看看屏幕'))
    expect(vague.step).toBe('op')
    expect(vague.question).toMatch(/读一遍|识屏/)
    const bare = nextScreenVoiceStep({ op: null, scope: null })
    expect(bare.step).toBe('op')
    expect(bare.question).toMatch(/读屏、识屏、截图，还是录屏/)
  })

  it('asks full screen or window when scope is missing', () => {
    const step = nextScreenVoiceStep(parseScreenCommand('识屏'))
    expect(step.step).toBe('scope')
    expect(step.question).toBe('识屏要操作全屏，还是某个窗口？')
  })

  it('asks confirmation once op and scope are clear', () => {
    const step = nextScreenVoiceStep(parseScreenCommand('识屏全屏'))
    expect(step.step).toBe('confirm')
    expect(step.question).toBe('我这就识别一下全屏上是什么东西，可以吗？')
    const readWin = nextScreenVoiceStep(parseScreenCommand('读一下窗口里的文字'))
    expect(readWin.step).toBe('confirm')
    expect(readWin.question).toBe('我这就把所选窗口上的文字完整读一遍，可以吗？')
  })

  it('executes stop recording without extra confirmation', () => {
    const step = nextScreenVoiceStep(parseScreenCommand('停止录屏'))
    expect(step.step).toBe('execute')
    expect(step.question).toMatch(/停止录屏/)
  })

  it('describeScreenAction covers every op', () => {
    expect(describeScreenAction('screenshot', 'window')).toBe('截取所选窗口')
    expect(describeScreenAction('record_start', 'full')).toBe('开始录制全屏')
  })
})