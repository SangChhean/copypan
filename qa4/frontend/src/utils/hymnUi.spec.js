import { describe, it, expect } from 'vitest'
import {
  availableAnswerLangs,
  hymnPlainForCopy,
  hymnTitleText,
  langOptionsForMessage,
  parseHymnStanzas,
} from './hymnUi.js'
import {
  showAnswerLangBar,
  showMinistryDisclaimer,
  showTtsButton,
} from './streamState.js'

describe('hymnUi', () => {
  it('parse_six_stanzas_and_supplement_quote_line', () => {
    const six = parseHymnStanzas(
      '一　但愿荣耀归于圣父。\n 二　当我观赏。\n 三　但是我神。\n 四　你话已向。\n 五　因此藉着。\n 六　但愿荣耀。',
    )
    expect(six.map((s) => s.label)).toEqual(['一', '二', '三', '四', '五', '六'])
    const withQuote = parseHymnStanzas('一　首行。\n「引文」\n续行。\n 二　第二节。')
    expect(withQuote).toHaveLength(2)
    expect(withQuote[0].lines).toHaveLength(3)
    expect(withQuote[0].lines[1]).toContain('引文')
  })

  it('parse_no_stanza_number_and_unknown_marker', () => {
    const one = parseHymnStanzas('无节号诗歌\n第二行')
    expect(one).toHaveLength(1)
    expect(one[0].label).toBe('')
    const unk = parseHymnStanzas('（插入）原样\n一　正规')
    expect(unk[0].label).toBe('')
    expect(unk[0].lines[0]).toContain('（插入）')
    expect(unk[1].label).toBe('一')
  })

  it('copy_has_title_once_after_backend_strip', () => {
    const name = '诗歌第1首　颂赞三一神─祂的计划'
    const data = {
      hymns: [
        {
          series_zh: '大本',
          hymn_number: 1,
          name,
          text: '一　但愿荣耀归于圣父\n 二　当我观赏',
          stanzas: [
            { label: '一', lines: ['但愿荣耀归于圣父'] },
            { label: '二', lines: ['当我观赏'] },
          ],
          reference: '（英 1　西 1）',
          langs: ['zh', 'zh_tw'],
        },
      ],
    }
    const plain = hymnPlainForCopy(data, 'zh')
    expect(plain.split(name).length - 1).toBe(1)
    expect(plain).toContain('但愿荣耀')
    expect(hymnTitleText(data.hymns[0], 'zh')).toBe(name)
  })

  it('traditional_fields_used_for_title_and_lyrics', () => {
    const h = {
      series_zh: '大本',
      series_zh_tw: '大本',
      hymn_number: 1,
      name: '诗歌第1首　颂赞三一神',
      name_zh_tw: '詩歌第1首　頌讚三一神',
      text: '一　但愿荣耀',
      text_zh_tw: '一　但願榮耀',
      reference: '（英 1　西 1）',
      reference_zh_tw: '（英 1　西 1）',
      stanzas: [{ label: '一', lines: ['但愿荣耀'] }],
      stanzas_zh_tw: [{ label: '一', lines: ['但願榮耀'] }],
    }
    expect(hymnTitleText(h, 'zh_tw')).toContain('頌讚')
    const plainTw = hymnPlainForCopy({ hymns: [h] }, 'zh_tw')
    expect(plainTw).toContain('但願榮耀')
    expect(plainTw).not.toContain('但愿荣耀')
  })

  it('lang_bar_zh_zh_tw_only_no_tts_tip_hides', () => {
    const hymnMsg = {
      intent: 'hymn',
      hymnData: {
        langs: ['zh', 'zh_tw'],
        hymns: [{ text: '一　歌词', langs: ['zh', 'zh_tw'] }],
      },
      plain: '',
    }
    expect(availableAnswerLangs(hymnMsg)).toEqual(['zh', 'zh_tw'])
    expect(langOptionsForMessage(hymnMsg).map((o) => o.value)).toEqual(['zh', 'zh_tw'])
    expect(langOptionsForMessage(hymnMsg).some((o) => o.value === 'en')).toBe(false)
    expect(showAnswerLangBar(hymnMsg)).toBe(true)
    expect(showTtsButton(hymnMsg)).toBe(false)

    const tip = {
      intent: 'hymn',
      notFoundMsg: '诗歌第9999首不存在',
      plain: '',
      hymnData: null,
    }
    expect(showAnswerLangBar(tip)).toBe(false)
    expect(showTtsButton(tip)).toBe(false)
    expect(availableAnswerLangs(tip)).toEqual([])
  })

  it('ministry_disclaimer_only_when_quoted_ministry', () => {
    expect(
      showMinistryDisclaimer({
        intent: 'hymn',
        hymnData: { hymns: [{ text: '一　a' }] },
        plain: '',
      }),
    ).toBe(false)
    expect(
      showMinistryDisclaimer({
        intent: 'bible',
        verse: { text_gb: '神爱世人' },
        plain: '',
        plan: { main_type: '经文' },
      }),
    ).toBe(false)
    expect(
      showMinistryDisclaimer({
        plain: '',
        directs: [{ html_zh: '<h3>生命</h3>', meta: { index: 'life_html' } }],
        plan: { main_type: '生命读经' },
      }),
    ).toBe(false)
    expect(
      showMinistryDisclaimer({
        plain: '',
        directs: [{ html_zh: '<h3>节期</h3>', meta: { index: 'feast_html', source: 'outline_feasts' } }],
        plan: { main_type: '节期纲目' },
      }),
    ).toBe(false)
    expect(
      showMinistryDisclaimer({
        plain: '',
        directs: [{ html_zh: '<h3>题</h3>', meta: { index: 'map_note_html' } }],
        intent: 'topic_notes',
        plan: { main_type: '话题注解' },
      }),
    ).toBe(false)
    expect(
      showMinistryDisclaimer({
        plain: '',
        plan: { main_type: '注解' },
        intent: 'bible',
        verse: { footnotes: [{ zh: '注' }] },
      }),
    ).toBe(false)
    // 通用职事回答含「」才显示
    expect(
      showMinistryDisclaimer({
        plain: '衔接语。「这是职事原文」继续。',
        plan: { main_type: '一般' },
      }),
    ).toBe(true)
  })
})
