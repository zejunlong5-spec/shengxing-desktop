import { describe, expect, test } from 'vitest'

import {
  matchStopPhrase,
  matchStopSignal,
  stripTrailingStopPhrase,
  updateStopConfirmation,
  isWakeWordOnly,
  isRepeatedShortUtterance,
  isInvalidVoiceCommandText,
  isExitControlText,
  isStopGenerationText,
  isAffirmativeConfirmation,
  isNegativeConfirmation,
} from './stopPhrases.js'

describe('结束短语严格匹配与清理', () => {
  test('只匹配末尾，并取最长短语', () => {
    expect(matchStopPhrase('今天天气怎么样，我说完了。')).toBe('我说完了')
    expect(matchStopPhrase('我说完了演讲')).toBeNull()
  })

  test('从最终文本剥离明确控制短语', () => {
    expect(stripTrailingStopPhrase('今天天气怎么样?我说完了。')).toBe('今天天气怎么样')
    expect(stripTrailingStopPhrase('今天有什么安排﹑我说完了﹑')).toBe('今天有什么安排')
    expect(stripTrailingStopPhrase('就这样吧')).toBe('')
  })

  test('清理真实 ASR 中与结束语连用的“好了”，但不误删正常表达', () => {
    const sample = '给我详细介绍一下武汉今天的天气和未来三天的变化。好了,我说完了。'
    expect(stripTrailingStopPhrase(sample))
      .toBe('给我详细介绍一下武汉今天的天气和未来三天的变化')
    expect(stripTrailingStopPhrase('我已经准备好了')).toBe('我已经准备好了')
    expect(stripTrailingStopPhrase('这个方案好了')).toBe('这个方案好了')
  })

  test('清理实测误听“我输完了”，但只在末尾生效', () => {
    expect(stripTrailingStopPhrase('明天武汉到贵阳的火车票。我输完了'))
      .toBe('明天武汉到贵阳的火车票')
    expect(stripTrailingStopPhrase('我输完了再检查一遍')).toBe('我输完了再检查一遍')
  })

  test('不把“我吃完了”等正常内容当作明确控制短语删掉', () => {
    expect(stripTrailingStopPhrase('我吃完了')).toBe('我吃完了')
  })

  test('结束短语后的迟到幻觉不再送给模型，前面的真实命令保留', () => {
    expect(stripTrailingStopPhrase('打开微信。我说完了。OK，兄弟，再讲个笑话。'))
      .toBe('打开微信')
    expect(stripTrailingStopPhrase('RKQ，我说完了。OK，兄弟，我要去提醒他。'))
      .toBe('RKQ')
    expect(stripTrailingStopPhrase('他说完了。后来我们一起回家。'))
      .toBe('他说完了。后来我们一起回家')
  })
})

describe('无效语音短指令过滤', () => {
  test('真实事故中的 # 与「天，我说完了」被拦截', () => {
    expect(isInvalidVoiceCommandText('#')).toBe(true)
    expect(isInvalidVoiceCommandText('。。。')).toBe(true)
    expect(isInvalidVoiceCommandText('天，我说完了。')).toBe(true)
    expect(isInvalidVoiceCommandText('我输完了')).toBe(true)
  })

  test('确认词、停止词、正常句子和非中文短输入不被误杀', () => {
    for (const text of ['对', '是', '好', '确认', '停', '删', '查', '打开微信', '今天有什么安排', 'OK', '1']) {
      expect(isInvalidVoiceCommandText(text), text).toBe(false)
    }
    expect(isInvalidVoiceCommandText('天太冷了，提醒我加衣服')).toBe(false)
  })
})

describe('结束短语误听近似', () => {
  test('识别日志中的常见误听都能产生停录信号', () => {
    for (const text of ['我是晚了', '我是完了', '我是晚样', '我是说了', '我吃完了', '不吃完了', '我输完了']) {
      const signal = matchStopSignal(text)
      expect(signal, text).toBeTruthy()
      expect(signal.canonical).toBe('我说完了')
    }
  })

  test('普通长句末尾不轻易命中', () => {
    expect(matchStopSignal('我想明天早上坐飞机去成都')).toBeNull()
    expect(matchStopSignal('请帮我查询今天天气怎么样')).toBeNull()
  })
})

describe('updateStopConfirmation 停录状态机', () => {
  test('第一次命中不立即停，连续两次且超过间隔后可在无静音证据时停', () => {
    const first = updateStopConfirmation(null, {
      text: '今天天气怎么样我是晚了', now: 1000, silenceMs: 0,
    })
    expect(first.shouldStop).toBe(false)
    expect(first.state).toBeTruthy()

    const second = updateStopConfirmation(first.state, {
      text: '今天天气怎么样我是晚了', now: 1700, silenceMs: 0,
    })
    expect(second.shouldStop).toBe(false) // 距首次不足 1s

    const third = updateStopConfirmation(second.state, {
      text: '我吃完了', now: 2200, silenceMs: 0,
    })
    expect(third.shouldStop).toBe(true)
    expect(third.reason).toBe('repeat')
  })

  test('命中后有足够能量停顿可直接停', () => {
    const result = updateStopConfirmation(null, {
      text: '我说完了', now: 5000, silenceMs: 600,
    })
    expect(result.shouldStop).toBe(true)
    expect(result.reason).toBe('silence')
  })

  test('只命中一次，后续识别无新增内容，超过宽限时间也能停', () => {
    const first = updateStopConfirmation(null, {
      text: '今天天气怎么样我是说了', now: 0, silenceMs: 0,
    })
    const later = updateStopConfirmation(first.state, {
      text: '我', now: 1900, silenceMs: 0,
    })
    expect(later.shouldStop).toBe(true)
    expect(later.reason).toBe('grace')
  })

  test('“我说完了演讲”后续增加新内容会取消候选，不停录', () => {
    const first = updateStopConfirmation(null, {
      text: '我说完了', now: 0, silenceMs: 0,
    })
    const continued = updateStopConfirmation(first.state, {
      text: '我说完了演讲', now: 900, silenceMs: 0,
    })
    expect(continued.canceled).toBe(true)
    expect(continued.state).toBeNull()
    expect(continued.shouldStop).toBe(false)
  })

  test('短语后继续说另一句新内容，即使更短也取消候选，不误停', () => {
    const first = updateStopConfirmation(null, {
      text: '今天天气怎么样我说完了', now: 0, silenceMs: 0,
    })
    const continued = updateStopConfirmation(first.state, {
      text: '明天武汉天气', now: 1900, silenceMs: 0,
    })
    expect(continued.canceled).toBe(true)
    expect(continued.shouldStop).toBe(false)
    expect(continued.state).toBeNull()
  })

  test('普通识别完全跑偏时，高置信度专用语法仍可通过两次确认停录', () => {
    const first = updateStopConfirmation(null, {
      text: '今天妻子说', now: 1000, silenceMs: 0,
      grammarText: '我 说 完 了', grammarConfidence: 0.98,
    })
    expect(first.shouldStop).toBe(false)

    const second = updateStopConfirmation(first.state, {
      text: '说网络', now: 2100, silenceMs: 0,
      grammarText: '我 说 完 了', grammarConfidence: 0.96,
    })
    expect(second.shouldStop).toBe(true)
    expect(second.reason).toBe('repeat')
    expect(second.state.signal.grammar).toBe(true)
  })

  test('语法候选不会被普通识别的乱跳取消，单次高置信度过宽限也能停', () => {
    const first = updateStopConfirmation(null, {
      text: '今天妻子说', now: 1000, silenceMs: 0,
      grammarText: '我说完了', grammarConfidence: 0.96,
    })
    const changedAsr = updateStopConfirmation(first.state, {
      text: '说网络', now: 3000, silenceMs: 0,
      grammarText: '[unk]', grammarConfidence: 0,
    })
    expect(changedAsr.canceled).toBe(false)
    expect(changedAsr.shouldStop).toBe(true)
    expect(changedAsr.reason).toBe('grammar-grace')
  })

  test('低置信度语法候选和 [unk] 不会触发停录', () => {
    const low = updateStopConfirmation(null, {
      text: '今天天气怎么样', now: 0,
      grammarText: '我 说 完 了', grammarConfidence: 0.31,
    })
    expect(low.state).toBeNull()

    const unk = updateStopConfirmation(null, {
      text: '今天天气怎么样', now: 0,
      grammarText: '[unk]', grammarConfidence: 0.99,
    })
    expect(unk.state).toBeNull()
  })

  test('无关文本不会创建停录候选', () => {
    const result = updateStopConfirmation(null, {
      text: '明天去武汉', now: 0, silenceMs: 0,
    })
    expect(result.state).toBeNull()
    expect(result.shouldStop).toBe(false)
  })
})

describe('明确停止/退出命令', () => {
  test.each(['停', '停。', '停止', '停下', '停一下', '别说了', '退出', '结束对话吧'])(
    '接受纯控制短句：%s',
    text => expect(isExitControlText(text)).toBe(true),
  )

  test.each(['不要停止播放音乐', '停止提醒我明天开会', '退出这个页面后帮我查天气', '今天天气怎么样'])(
    '不把包含控制词的正常指令误判为退出：%s',
    text => expect(isExitControlText(text)).toBe(false),
  )
})

describe('主聊天窗停止生成口令', () => {
  test.each([
    '停', '停止', '停下', '停一下', '停止生成', '停止生成。',
    '小伴，停止生成', '小伴停止', '请停止生成', '请小伴停止生成', '小伴请别说了', '别说了', '别读了',
  ])('接受明确叫停：%s', text => expect(isStopGenerationText(text)).toBe(true))

  test.each([
    '不要停止生成这张图', '停止提醒我明天开会', '今天天气怎么样',
    '我想听停止生成这首歌', '继续写', '小伴，明天武汉到北京的高铁',
    '帮我停止明天的日程提醒',
  ])('不把正常指令误判成叫停：%s', text => expect(isStopGenerationText(text)).toBe(false))
})

describe('唤醒词幻觉与低置信度确认防线', () => {
  test('实测连续“小范”和常见唤醒词变体被视为无有效指令', () => {
    expect(isWakeWordOnly('小范')).toBe(true)
    expect(isWakeWordOnly('小范﹑小范﹑小范﹑小范﹑小范﹑小范。')).toBe(true)
    expect(isWakeWordOnly('小伴，小伴，小伴')).toBe(true)
    expect(isWakeWordOnly('小爱同学。')).toBe(true)
  })

  test('唤醒词后带真实指令不能误删', () => {
    expect(isWakeWordOnly('小伴帮我查明天武汉到北京的高铁')).toBe(false)
    expect(isWakeWordOnly('小伴，今天有什么安排')).toBe(false)
  })

  test('同一短句连续重复被拦截，正常重复确认不被误伤', () => {
    expect(isRepeatedShortUtterance('没机会哦，没机会哦。')).toBe(true)
    expect(isRepeatedShortUtterance('小范，小范，小范')).toBe(true)
    expect(isRepeatedShortUtterance('是的，是的')).toBe(false)
    expect(isRepeatedShortUtterance('不是不是，我是说明天去北京')).toBe(false)
    expect(isRepeatedShortUtterance('提醒我明天开会，顺便查一下天气')).toBe(false)
  })

  test('低置信度只有明确肯定才继续，空/无关/否定均放弃', () => {
    for (const text of ['对', '是的', '嗯', '没错', '好的', '确认']) {
      expect(isAffirmativeConfirmation(text), text).toBe(true)
    }
    for (const text of ['', '   ', '小范小范', '发的邮寄操火', '不是', '不对，重说']) {
      expect(isAffirmativeConfirmation(text), text).toBe(false)
    }
    expect(isNegativeConfirmation('不是')).toBe(true)
    expect(isNegativeConfirmation('')).toBe(false)
  })
})
