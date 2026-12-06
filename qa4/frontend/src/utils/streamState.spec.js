import { describe, it, expect } from 'vitest'
import { formatSourceTitle,
  createStreamState,
  applyEvent,
  truncateHistory,
  renderCitationsMarkdown,
  decorateAnswerHtml,
  chooseFollowupQuestion,
  doneAnswerText,
  formatDirectTitle,
  formatNotFoundMessage,
  hasUnverifiedMark,
  planIsComplex,
  planIsSensitive,
  planSubquestions,
  renderDirectHtml,
  pickDirectHtml,
  directHasReadingJsonHtml,
  showAnswerLangBar,
  showTtsButton,
  isTipOnlyAnswer,
  htmlToPlainText,
  directPlainForTts,
  TTS_MAX_CHARS,
  TTS_OVER_LIMIT_TIP,
  ttsTextOverLimit,
  messageTtsOverLimit,
  ttsPlainForMessage,
  bibleVerseAndNotesTtsText,
  topicNotesTtsText,
  detachTtsAudio,
  directIsFeastHtml,
  directIsLifeHtml,
  MAP_NOTE_UI,
  defaultMapNoteExpandedIndices,
  isMapNoteDirect,
  isCollectionIntent,
  showMinistryDisclaimer,
} from './streamState.js'

describe('streamState', () => {
  it('normal_flow_tokens_plan_done', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'step', step: 3 })
    s = applyEvent(s, { event: 'plan', main_type: '定义' })
    s = applyEvent(s, { event: 'token', text: '甲' })
    s = applyEvent(s, { event: 'token', text: '乙' })
    s = applyEvent(s, { event: 'done', answer_text: '甲乙', citations: [{ n: 1 }] })
    expect(s.text).toBe('甲乙')
    expect(s.plan.main_type).toBe('定义')
    expect(s.done.citations[0].n).toBe(1)
  })

  // 1. 【错引】：后端 done.answer 含〔未核实〕；前端须采用 answer 字段
  it('done_answer_field_applies_unverified_mark', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'token', text: '「这句话不在任何段落里」[1]。' })
    s = applyEvent(s, {
      event: 'done',
      answer: '「这句话不在任何段落里」〔未核实〕[1]。',
      quote_checks: [{ quote: '这句话不在任何段落里', ok: false }],
      citations: [{ n: 1, book_title: '甲' }],
    })
    expect(doneAnswerText(s.done)).toContain('〔未核实〕')
    expect(s.text).toContain('〔未核实〕')
    expect(hasUnverifiedMark(s.text)).toBe(true)
    const html = decorateAnswerHtml(s.text)
    expect(html).toContain('class="unverified"')
    expect(s.done.quote_checks[0].ok).toBe(false)
  })

  // 2. 【拆】【敏感】plan 字段
  it('plan_complex_and_sensitive_fields', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'plan',
      main_type: '默认',
      complex: true,
      sensitive: true,
      subquestions: [
        { text: '子问一', qtype: '定义' },
        { text: '子问二', qtype: '个人经历' },
        { text: '综合', qtype: '默认', synthesis: true },
      ],
    })
    expect(planIsComplex(s.plan)).toBe(true)
    expect(planIsSensitive(s.plan)).toBe(true)
    expect(planSubquestions(s.plan)).toHaveLength(3)
    expect(planSubquestions(s.plan)[2].synthesis).toBe(true)
  })

  // 3. direct 出处标题
  it('direct_block_titles_from_meta', () => {
    expect(
      formatDirectTitle({ meta: { book_title: '约翰福音', ref: '约三16' } }, 0),
    ).toBe('约翰福音 约三16')
    expect(
      formatDirectTitle({ meta: { series: '大本', hymn_number: 15 } }, 0),
    ).toBe('诗歌 大本 15')
    expect(
      formatDirectTitle(
        { meta: { book_title: '罗马书生命读经', message_number: 3 } },
        0,
      ),
    ).toBe('罗马书生命读经 第3篇')
    expect(formatDirectTitle({ text: 'x' }, 2)).toBe('块 3')
  })

  // 4. 未找到独立文案
  it('not_found_message_is_standalone', () => {
    const msg = formatNotFoundMessage(
      { not_found: true, premise_note: '大本没有第99999首' },
      'not_found',
    )
    expect(msg.startsWith('没有找到相关内容')).toBe(true)
    expect(msg).toContain('大本没有第99999首')
    expect(msg).not.toContain('request_id')
  })

  it('choose_candidates_followup', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'choose',
      candidates: [{ series: 'big', hymn_number: 3, name: '示例' }],
    })
    expect(s.choose.candidates).toHaveLength(1)
    expect(chooseFollowupQuestion(s.choose.candidates[0])).toBe('诗歌第3首')
    expect(chooseFollowupQuestion({ series: 'sup', hymn_number: 12 })).toBe('补充本第12首')
  })

  it('direct_multi_blocks', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'direct', index: 0, text: '块1' })
    s = applyEvent(s, { event: 'direct', index: 1, text: '块2' })
    s = applyEvent(s, { event: 'direct', index: 2, text: '块3' })
    expect(s.directs).toHaveLength(3)
    expect(s.directs[2].text).toBe('块3')
  })

  it('directHtml_ready_before_done', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'direct',
      index: 0,
      html: '<div class="outline level1">壹　总纲</div>',
      text: '',
      meta: { book_title: '2020年夏季训练', message_number: 1, content_type: 'html', source: 'html' },
    })
    const html = renderDirectHtml(s.directs)
    expect(html).toBeTruthy()
    expect(html).toContain('壹　总纲')
    expect(s.done).toBeNull()
    // 未收到 done 时仍可渲染（页面 directHtml 不依赖 done）
    s = applyEvent(s, { event: 'done', answer: '摘录稍后' })
    expect(s.done).toBeTruthy()
    expect(renderDirectHtml(s.directs)).toContain('壹　总纲')
  })

  it('direct_life_html_single_block_render', () => {
    const html = [
      '<h3 class="life-title">第三篇</h3>',
      '<div class="outline level0">无编号标题</div>',
      '<div class="outline level1">壹　总纲</div>',
      '<div class="outline level2">一　细目</div>',
      '<div class="outline level3">１　条目</div>',
      '<div class="outline level4">a　小点</div>',
      '<div class="outline level5">余级</div>',
      '<div class="hanging-indent"><span class="dujing-label">读经</span></div>',
      '<div class="body">正文</div>',
    ].join('')
    const out = renderDirectHtml([
      {
        index: 0,
        html,
        text: '',
        meta: {
          book_title: '罗马书生命读经',
          message_number: 3,
          content_type: 'html',
          source: 'html',
        },
      },
    ])
    expect(out).toContain('<details open>')
    expect(out).toContain('罗马书生命读经 第3篇')
    expect(out).toContain('class="life-html"')
    expect(out).toContain('class="outline level0"')
    expect(out).toContain('class="outline level1"')
    expect(out).toContain('class="outline level2"')
    expect(out).toContain('class="outline level3"')
    expect(out).toContain('class="outline level4"')
    expect(out).toContain('class="outline level5"')
    expect(out).toContain('class="hanging-indent"')
    expect(out).toContain('class="body"')
    expect(out).not.toContain('<pre>')
    expect(out).not.toContain('class="feast-html"')
  })

  it('direct_reading_json_picks_lang_html', () => {
    const d = {
      index: 0,
      html: '<h3 class="life-title">简</h3>',
      html_zh: '<h3 class="life-title">简</h3>',
      html_zh_tw: '<h3 class="life-title">繁</h3>',
      html_en: '<h3 class="life-title">EN</h3>',
      meta: {
        book_title: '以弗所书生命读经',
        message_number: 2,
        content_type: 'html',
        source: 'reading_json',
        index: 'life_html',
      },
    }
    expect(pickDirectHtml(d, 'zh')).toContain('简')
    expect(pickDirectHtml(d, 'zh_tw')).toContain('繁')
    expect(pickDirectHtml(d, 'en')).toContain('EN')
    expect(renderDirectHtml([d], 'en')).toContain('EN')
    expect(renderDirectHtml([d], 'zh_tw')).toContain('繁')
    expect(directHasReadingJsonHtml([d])).toBe(true)
  })

  it('showAnswerLangBar_true_for_direct_trilingual_html', () => {
    const directs = [
      {
        html_zh: '<h3>简</h3>',
        html_zh_tw: '<h3>繁</h3>',
        html_en: '<h3>EN</h3>',
      },
    ]
    expect(directHasReadingJsonHtml(directs)).toBe(true)
    expect(
      showAnswerLangBar({
        plain: '',
        notFoundMsg: '',
        directs,
      }),
    ).toBe(true)
    // 切换语言只替换 HTML（本地），不依赖 plain
    expect(renderDirectHtml(directs, 'zh_tw')).toContain('繁')
    expect(renderDirectHtml(directs, 'en')).toContain('EN')
    expect(renderDirectHtml(directs, 'zh')).toContain('简')
  })

  it('showAnswerLangBar_regression_bible_notes_plain', () => {
    // 一般回答
    expect(showAnswerLangBar({ plain: '职事摘录正文', directs: [] })).toBe(true)
    // 经文/注解块
    expect(
      showAnswerLangBar({
        plain: '',
        intent: 'bible',
        verse: { book: 43, chapter: 3, verse: 16, footnotes: [{ num: 1, zh: '注' }] },
      }),
    ).toBe(true)
    expect(
      showAnswerLangBar({
        plain: '',
        intent: 'bible',
        verses: [{ book: 43, chapter: 3, verse: 16 }],
      }),
    ).toBe(true)
    // 越界 tip_only：无三语/朗读
    expect(
      showAnswerLangBar({
        plain: '',
        tipOnly: true,
        notFoundMsg: '约3:16 只有 3 条注解，没有第5条',
      }),
    ).toBe(false)
    expect(
      showTtsButton({
        plain: '',
        tipOnly: true,
        notFoundMsg: '约3:16 只有 3 条注解，没有第5条',
      }),
    ).toBe(false)
    // not_found / 空消息
    expect(showAnswerLangBar({ plain: '', notFoundMsg: '没有找到', directs: [] })).toBe(false)
    expect(showAnswerLangBar({ plain: '', directs: [] })).toBe(false)
    expect(showAnswerLangBar(null)).toBe(false)
  })

  it('bible_notes_tts_includes_verse_and_footnote_by_lang', () => {
    const m = {
      plain: '',
      intent: 'bible',
      currentLang: 'zh',
      verse: {
        book: 43,
        chapter: 3,
        verse: 16,
        text_gb: '神爱世人',
        text_big5: '神愛世人',
        text_en: 'For God so loved',
        footnotes: [
          { num: 1, zh: '简注一', zh_big5: '繁註一', en: 'note one' },
          { num: 2, zh: '简注二', zh_big5: '繁註二', en: 'note two' },
        ],
      },
      bibleDisplay: { notes_only: true, hide_verse_text: false },
    }
    const zh = bibleVerseAndNotesTtsText(m)
    expect(zh).toContain('神爱世人')
    expect(zh).toContain('注1 简注一')
    expect(zh).toContain('注2 简注二')
    expect(ttsPlainForMessage(m)).toBe(zh)

    const tw = bibleVerseAndNotesTtsText({ ...m, currentLang: 'zh_tw' })
    expect(tw).toContain('神愛世人')
    expect(tw).toContain('繁註一')

    const en = bibleVerseAndNotesTtsText({ ...m, currentLang: 'en' })
    expect(en).toContain('For God so loved')
    expect(en).toContain('note one')
  })

  it('topic_notes_fold_title_is_core_only', () => {
    expect(
      formatDirectTitle({
        meta: {
          index: 'map_note_html',
          source: 'map_note',
          book_title: '圣经真理题库，第七系列　爱',
          message_title: '第五篇　神的爱（一）',
          message_number: 5,
          display_title: '神的爱（一）',
        },
      }),
    ).toBe('神的爱（一）')
    expect(
      formatDirectTitle({
        meta: {
          index: 'map_note_html',
          source: 'map_note',
          book_title: '圣经真理题库，第九系列',
          message_title: '第二十二篇　蒙神称义',
          message_number: 22,
        },
      }),
    ).toBe('蒙神称义')
  })

  it('map_note_preview_all_collapsed_by_default_full_html_in_dom', () => {
    const directs = [1, 2, 3].map((n) => ({
      index: 'map_note_html',
      source: 'map_note_json',
      display_title: `题${n}`,
      html_zh: `<h3 class="feast-title">题${n}</h3><div class="feast-dujing">读经：约${n}</div><div class="feast-outline feast-level1">壹　正文${n}很长很长很长</div>`,
      html_zh_tw: `<h3 class="feast-title">題${n}</h3>`,
      html_en: `<div class="reading-en-fallback-note">（English 暂无，显示中文）</div><h3 class="feast-title">题${n}</h3>`,
      meta: { index: 'map_note_html', source: 'map_note_json', display_title: `题${n}` },
    }))
    expect(isMapNoteDirect(directs[0])).toBe(true)
    expect(defaultMapNoteExpandedIndices(directs)).toEqual([])
    expect(MAP_NOTE_UI.defaultExpandCount).toBe(0)
    expect(MAP_NOTE_UI.previewMaxHeightPx).toBeGreaterThan(100)
    const html = renderDirectHtml(directs, 'zh')
    expect(html).not.toContain('map-note-card is-expanded')
    expect((html.match(/is-collapsed/g) || []).length).toBe(3)
    expect((html.match(/展开全文/g) || []).length).toBe(3)
    expect(html).not.toContain('收起')
    // 折叠篇全文仍在 DOM
    expect(html).toContain('正文1很长很长很长')
    expect(html).toContain('正文2很长很长很长')
    expect(html).toContain('正文3很长很长很长')
    const tw = renderDirectHtml(directs, 'zh_tw', { expandedIndices: [] })
    expect(tw).toContain('題1')
    const oneOpen = renderDirectHtml(directs, 'zh', { expandedIndices: [0] })
    expect(oneOpen).toContain('map-note-card is-expanded')
    expect(oneOpen).toContain('收起')
    expect((oneOpen.match(/is-collapsed/g) || []).length).toBe(2)
    // 复制用纯文本含全部篇
    const plain = directPlainForTts(directs, 'zh')
    expect(plain).toContain('题1')
    expect(plain).toContain('题2')
    expect(plain).toContain('题3')
    expect(plain).toContain('正文2很长很长很长')
  })

  it('topic_notes_outline_html_lang_bar_no_tts_tip_hides', () => {
    const outlineDirects = [
      {
        html_zh:
          '<h3 class="feast-title">神的爱（一）</h3><div class="feast-outline feast-level1">壹　神就是爱</div>',
        html_zh_tw: '<h3 class="feast-title">繁</h3>',
        html_en: '<div class="reading-en-fallback-note">（English 暂无，显示中文）</div>',
        meta: { index: 'map_note_html', source: 'map_note_json', display_title: '神的爱（一）' },
      },
    ]
    expect(directIsFeastHtml(outlineDirects)).toBe(true)
    expect(
      showAnswerLangBar({
        plain: '',
        tipOnly: false,
        directs: outlineDirects,
      }),
    ).toBe(true)
    expect(
      showTtsButton({
        plain: '',
        tipOnly: false,
        directs: outlineDirects,
      }),
    ).toBe(false)
    expect(
      showAnswerLangBar({
        plain: '',
        tipOnly: true,
        notFoundMsg: '没有找到与「量子纠缠泡沫」相关的纲目',
        intent: 'topic_notes',
      }),
    ).toBe(false)
    expect(
      showTtsButton({
        plain: '圣经真理题库里没有恰好同题的纲目，最接近的有：',
        tipOnly: true,
      }),
    ).toBe(false)
  })

  it('bible_single_note_tts_only_one_footnote', () => {
    const m = {
      plain: '',
      intent: 'bible',
      currentLang: 'zh',
      verse: {
        text_gb: '神爱世人',
        footnotes: [{ num: 1, zh: '仅此一条' }],
      },
    }
    const t = bibleVerseAndNotesTtsText(m)
    expect(t).toContain('神爱世人')
    expect(t).toContain('注1 仅此一条')
    expect(t).not.toContain('注2')
  })

  it('directPlainForTts_strips_html_for_current_lang', () => {
    const directs = [
      {
        html_zh: '<h3 class="life-title">简题</h3><div class="body">简体正文</div>',
        html_zh_tw: '<h3 class="life-title">繁題</h3><div class="body">繁體正文</div>',
        html_en: '<h3 class="life-title">EN Title</h3><div class="body">English body</div>',
      },
    ]
    expect(htmlToPlainText(directs[0].html_zh)).toContain('简题')
    expect(htmlToPlainText(directs[0].html_zh)).not.toContain('<')
    expect(directPlainForTts(directs, 'zh')).toContain('简体正文')
    expect(directPlainForTts(directs, 'zh_tw')).toContain('繁體正文')
    expect(directPlainForTts(directs, 'en')).toContain('English body')
    // en 空则回退 html_zh（与 pickDirectHtml 一致）
    expect(
      directPlainForTts([{ html_zh: '<p>中文</p>', html_en: '' }], 'en'),
    ).toContain('中文')
  })

  it('directPlainForTts_only_current_lang_length_matches_that_html', () => {
    const directs = [
      {
        html_zh: '<h3 class="life-title">简题</h3><div class="body">简体甲乙丙</div>',
        html_zh_tw: '<h3 class="life-title">繁題</h3><div class="body">繁體甲乙丙丁</div>',
        html_en: '<h3 class="life-title">EN</h3><div class="body">English only body here</div>',
      },
    ]
    const zhPlain = htmlToPlainText(directs[0].html_zh)
    const twPlain = htmlToPlainText(directs[0].html_zh_tw)
    const enPlain = htmlToPlainText(directs[0].html_en)
    const ttsZh = directPlainForTts(directs, 'zh')
    const ttsTw = directPlainForTts(directs, 'zh_tw')
    const ttsEn = directPlainForTts(directs, 'en')
    expect(ttsZh).toBe(zhPlain)
    expect(ttsTw).toBe(twPlain)
    expect(ttsEn).toBe(enPlain)
    expect(ttsZh.length).toBe(zhPlain.length)
    expect(ttsTw.length).toBe(twPlain.length)
    expect(ttsEn.length).toBe(enPlain.length)
    // 不含其它语言正文
    expect(ttsZh).not.toContain('繁體')
    expect(ttsZh).not.toContain('English only')
    expect(ttsTw).not.toContain('简体')
    expect(ttsTw).not.toContain('English only')
    expect(ttsEn).not.toContain('简体')
    expect(ttsEn).not.toContain('繁體')
    // 远小于三语拼接
    expect(ttsZh.length + ttsTw.length + ttsEn.length).toBeGreaterThan(ttsZh.length)
    expect(ttsEn).not.toBe(ttsZh + ttsTw + ttsEn)
  })

  it('tip_only_hides_lang_bar_and_tts_content_keeps', () => {
    // 提示型：notFoundMsg / tip_only / choose
    expect(
      isTipOnlyAnswer({
        notFoundMsg: '没有找到相关内容：约3:16 只有 3 条注解，没有第5条',
        plain: '',
      }),
    ).toBe(true)
    expect(
      showAnswerLangBar({
        notFoundMsg: '没有找到相关内容：找不到这一节',
        plain: '',
      }),
    ).toBe(false)
    expect(
      showTtsButton({
        notFoundMsg: '没有找到相关内容',
        plain: '',
      }),
    ).toBe(false)

    const ambTip = {
      plain: '「约翰」对应多卷生命读经，请指明：「约翰福音生命读经第3篇」',
      tipOnly: true,
      doneMeta: { tip_only: true },
      directs: [],
    }
    expect(isTipOnlyAnswer(ambTip)).toBe(true)
    expect(showAnswerLangBar(ambTip)).toBe(false)
    expect(showTtsButton(ambTip)).toBe(false)

    const fttaTip = {
      plain: '没有 2030 年的全时间训练',
      doneMeta: { tip_only: true },
    }
    expect(showAnswerLangBar(fttaTip)).toBe(false)

    const chooseTip = {
      plain: '找到多首可能的诗歌：',
      choose: { candidates: [{ hymn_number: 1 }] },
    }
    expect(isTipOnlyAnswer(chooseTip)).toBe(true)
    expect(showAnswerLangBar(chooseTip)).toBe(false)

    // 正文型：职事 plain / 经文 / 生命读经 HTML
    expect(showAnswerLangBar({ plain: '职事摘录正文', directs: [] })).toBe(true)
    expect(showTtsButton({ plain: '职事摘录正文', directs: [] })).toBe(true)
    expect(
      showAnswerLangBar({
        plain: '',
        intent: 'bible',
        verse: { book: 43, chapter: 3, verse: 16 },
      }),
    ).toBe(true)
    const life = [
      {
        html_zh: '<h3>生命</h3>',
        html_en: '<h3>Life</h3>',
        meta: { index: 'life_html', book_no: 45 },
      },
    ]
    expect(showAnswerLangBar({ plain: '', directs: life })).toBe(true)
    expect(showTtsButton({ plain: '', directs: life })).toBe(true)
  })

  it('showTtsButton_hides_for_feast_keeps_for_life', () => {
    const feast = [
      {
        html_zh: '<h3>节期</h3>',
        html_en: '<h3>Feast</h3>',
        meta: { index: 'feast_html', source: 'outline_feasts' },
      },
    ]
    const life = [
      {
        html_zh: '<h3>生命</h3>',
        html_en: '<h3>Life</h3>',
        meta: { index: 'life_html', book_no: 45 },
      },
    ]
    expect(directIsFeastHtml(feast)).toBe(true)
    expect(showAnswerLangBar({ plain: '', directs: feast })).toBe(true)
    expect(showTtsButton({ plain: '', directs: feast })).toBe(false)
    expect(directIsLifeHtml(life)).toBe(true)
    expect(showTtsButton({ plain: '', directs: life })).toBe(true)
    expect(showTtsButton({ plain: '一般回答', directs: [] })).toBe(true)
  })

  it('tts_over_limit_greys_out_without_request_signal', () => {
    const long = '甲'.repeat(TTS_MAX_CHARS + 1)
    expect(ttsTextOverLimit(long)).toBe(true)
    expect(ttsTextOverLimit('短')).toBe(false)
    expect(TTS_OVER_LIMIT_TIP).toBe('篇幅过长，暂不支持朗读')
    const m = {
      plain: '',
      currentLang: 'zh',
      directs: [
        {
          html_zh: `<p>${long}</p>`,
          html_en: '<p>short</p>',
          meta: { index: 'life_html' },
        },
      ],
    }
    expect(messageTtsOverLimit(m)).toBe(true)
    expect(showTtsButton(m)).toBe(true)
    // 英文未超限
    expect(messageTtsOverLimit({ ...m, currentLang: 'en' })).toBe(false)
  })

  it('tts_over_limit_at_exactly_max_chars_greys_out', () => {
    // MiniMax「少于 10000」：恰好 10000 置灰；9999 可朗读
    expect(ttsTextOverLimit('甲'.repeat(TTS_MAX_CHARS))).toBe(true)
    expect(ttsTextOverLimit('乙'.repeat(TTS_MAX_CHARS - 1))).toBe(false)
    const atMax = {
      plain: '',
      currentLang: 'zh',
      directs: [
        {
          html_zh: `<p>${'甲'.repeat(TTS_MAX_CHARS)}</p>`,
          meta: { index: 'life_html' },
        },
      ],
    }
    const under = {
      plain: '',
      currentLang: 'zh',
      directs: [
        {
          html_zh: `<p>${'乙'.repeat(TTS_MAX_CHARS - 1)}</p>`,
          meta: { index: 'life_html' },
        },
      ],
    }
    expect(messageTtsOverLimit(atMax)).toBe(true)
    expect(messageTtsOverLimit(under)).toBe(false)
  })

  it('detachTtsAudio_clears_onerror_so_lang_switch_not_failure', () => {
    const calls = { error: 0 }
    const audio = {
      onerror: () => {
        calls.error += 1
      },
      onended: () => {},
      pause() {},
      removeAttribute() {},
      src: 'blob:fake',
      load() {},
    }
    detachTtsAudio(audio)
    expect(audio.onerror).toBe(null)
    expect(audio.onended).toBe(null)
    expect(audio.src).toBe('')
    // 主动中断后即便有人再触发错误回调也不应挂着旧 handler
    if (typeof audio.onerror === 'function') audio.onerror()
    expect(calls.error).toBe(0)
  })

  it('direct_feast_html_uses_feast_wrapper', () => {
    const html = [
      '<h3 class="feast-title">篇题甲</h3>',
      '<div class="feast-outline feast-level1">壹　总纲</div>',
      '<div class="feast-outline feast-level2">一　细目</div>',
    ].join('')
    const out = renderDirectHtml([
      {
        index: 0,
        html,
        text: '',
        meta: {
          book_title: '2020年夏季训练',
          message_number: 1,
          index: 'feast_html',
          content_type: 'html',
          source: 'outline_feasts',
        },
      },
    ])
    expect(out).toContain('class="feast-html"')
    expect(out).toContain('feast-outline feast-level1')
    expect(out).not.toContain('class="life-html"')
    // 纯文本多块仍用 pre
    const plain = renderDirectHtml([
      { index: 0, text: '甲', meta: { book_title: '节期' } },
      { index: 1, text: '乙', meta: { book_title: '节期' } },
    ])
    expect(plain).toContain('<pre>甲</pre>')
    expect(plain).toContain('<pre>乙</pre>')
  })

  it('error_invalidates_streamed_text', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'token', text: '将作废' })
    s = applyEvent(s, { event: 'error', message: 'x', invalidate_streamed: true })
    expect(s.text).toBe('')
    expect(s.tokens).toEqual([])
    expect(s.invalidated).toBe(true)
  })

  it('collection_data_payload', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'collection_data',
      data: {
        topic: '国度',
        total: 2,
        tip: '',
        need_topic: false,
        groups: [{ group: 1, label: '倪', count: 2, items: [{ id: 'a', book_title: '甲', message_title: '乙' }] }],
      },
    })
    expect(s.collectionData.topic).toBe('国度')
    expect(s.collectionData.total).toBe(2)
    expect(s.collectionData.groups[0].count).toBe(2)
  })

  it('collection_data_zero_tip', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'collection_data',
      data: {
        topic: '生命读经',
        total: 0,
        tip: '请输入具体的主题',
        need_topic: true,
        groups: [],
      },
    })
    expect(s.collectionData.need_topic).toBe(true)
    expect(s.collectionData.tip).toContain('具体的主题')
  })

  it('collection_card_hides_ministry_disclaimer', () => {
    const m = {
      intent: 'collection',
      collectionData: {
        topic: '锆',
        total: 0,
        tip: '书名和篇题中没有找到「锆」。',
        groups: [],
      },
      plain: '书名和篇题中没有找到「锆」。',
    }
    expect(isCollectionIntent(m)).toBe(true)
    expect(showMinistryDisclaimer(m)).toBe(false)
    // 一般问答含「」仍显示
    expect(
      showMinistryDisclaimer({
        plain: '衔接语。「职事原文」继续。',
        plan: { main_type: '一般' },
      }),
    ).toBe(true)
  })

  it('advance_data_payload', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'advance_data',
      data: {
        topic: '国度',
        tip: '按篇题匹配：国度',
        mode: 'single',
        total: 1,
        items: [{ id: 'adv_1', title: '国度' }],
      },
    })
    expect(s.advanceData.topic).toBe('国度')
    expect(s.advanceData.mode).toBe('single')
    expect(s.advanceData.items[0].title).toBe('国度')
  })

  it('advance_card_hides_ministry_disclaimer', () => {
    const m = {
      intent: 'advance',
      advanceData: {
        topic: '国度',
        tip: '按篇题匹配：国度',
        mode: 'single',
        total: 1,
        items: [{ id: 'a', title: '国度' }],
      },
      plain: '按篇题匹配：国度',
    }
    expect(showMinistryDisclaimer(m)).toBe(false)
  })

  it('advance_shows_lang_bar_hides_tts_like_bottom_qa_actions', () => {
    const m = {
      intent: 'advance',
      advanceData: {
        tip: '按篇题匹配：国度',
        items: [{ id: 'a', title: '国度', content: '壹　x' }],
      },
      plain: '按篇题匹配：国度',
    }
    expect(showAnswerLangBar(m)).toBe(true)
    expect(showTtsButton(m)).toBe(false)
    expect(showAnswerLangBar({ intent: 'advance', advanceData: { tip: 'x', items: [] } })).toBe(
      false,
    )
  })

  it('format_source_title_dedupes_book_and_message', () => {
    expect(
      formatSourceTitle('倪柝声文集第三辑第十一册，倪柝声恢复职事过程中信息记录', '第五篇　同工聚会（三）－教会在地上的路--倪柝声恢复职事过程中信息记录'),
    ).toBe('倪柝声文集第三辑第十一册，倪柝声恢复职事过程中信息记录 第五篇　同工聚会（三）－教会在地上的路')
    expect(
      formatSourceTitle('倪柝声文集第二辑第十八册', '一般的信息（卷二）倪柝声文集第二辑第十八册，一般的信息（卷二）'),
    ).toBe('倪柝声文集第二辑第十八册，一般的信息（卷二）')
    expect(formatSourceTitle('倪柝声文集第二辑第十八册 一般的信息（卷二）', '倪柝声文集第二辑第十八册，一般的信息（卷二）')).toBe(
      '倪柝声文集第二辑第十八册，一般的信息（卷二）',
    )
    expect(formatSourceTitle('罗马书生命读经', '第六十二篇　三一神的生命分赐')).toBe('罗马书生命读经 第六十二篇　三一神的生命分赐')
    expect(formatSourceTitle('甲', '')).toBe('甲')
  })

  it('done_citations_render_superscripts', () => {
    const { body, bibliography } = renderCitationsMarkdown('见[1]与[2]', [
      { n: 1, book_title: '甲' },
      { n: 2, book_title: '乙', message_title: '篇' },
    ])
    expect(body).toContain('data-n="1"')
    expect(body).toContain('data-n="2"')
    expect(bibliography).toContain('[1] 甲')
    expect(bibliography).toContain('[2] 乙 篇')
  })

  it('decorateAnswerHtml_converts_hash_headings', () => {
    const html = decorateAnswerHtml('## 总标题\n正文「原话」\n### 小标题\n〔归纳〕一句')
    expect(html).toContain('class="a-title"')
    expect(html).toContain('总标题')
    expect(html).toContain('class="a-sub"')
    expect(html).toContain('小标题')
    expect(html).toContain('class="quote"')
    expect(html).toContain('class="induction"')
    // 半行 / 非标题前缀不崩
    expect(() => decorateAnswerHtml('##')).not.toThrow()
    expect(decorateAnswerHtml('##')).toBe('##')
    expect(decorateAnswerHtml('###')).toBe('###')
  })

  it('citations_renumber_by_first_appearance_and_drop_unused', () => {
    const text = '先引「乙」[3] 再引「甲」[1] 又引[3]'
    const { body, plainBody, bibliography, sourceItems, origToDisp } = renderCitationsMarkdown(text, [
      { n: 1, book_title: '甲书', source_en: '(Book A)', index: 'text_cwwl' },
      { n: 2, book_title: '未引用' },
      {
        n: 3,
        book_title: '乙书',
        message_title: '篇三',
        source_en: '(Book B, msg. 3)',
        index: 'text_life',
        location: { source_zh: '（乙书，第三篇）', message_number: 3 },
      },
    ])
    // 显示顺序：首次 [3]→[1]，[1]→[2]
    expect(origToDisp).toEqual({ 3: 1, 1: 2 })
    expect(body).toContain('data-n="3">[1]</sup>')
    expect(body).toContain('data-n="1">[2]</sup>')
    expect(plainBody).toBe('先引「乙」[1] 再引「甲」[2] 又引[1]')
    expect(bibliography.split('\n')).toEqual(['[1] 乙书 篇三', '[2] 甲书'])
    expect(bibliography).not.toContain('未引用')
    expect(sourceItems[0]).toMatchObject({
      n: 1,
      zh: '[1] 乙书 篇三',
      en: '(Book B, msg. 3)',
      source_zh: '（乙书，第三篇）',
      message_number: 3,
    })
    expect(sourceItems[1]).toMatchObject({ n: 2, zh: '[2] 甲书', en: '(Book A)' })
  })

  it('map_note_bib_uses_source_zh_with_fallback', () => {
    const text = '注甲[1] 注乙[2] 题库空[3] 文集[4]'
    const { bibliography, sourceItems } = renderCitationsMarkdown(text, [
      {
        n: 1,
        index: 'map_note',
        book_title: '圣经真理题库，第一系列　圣经—神的话',
        message_title: '第一篇　更美之约',
        location: { source_zh: '（恢复本圣经，来八6，注2）' },
      },
      {
        n: 2,
        index: 'map_note',
        book_title: '圣经真理题库，第二系列',
        message_title: '第二篇',
        location: { source_zh: '（恢复本圣经，可十四24，注1）' },
      },
      {
        n: 3,
        index: 'map_note',
        book_title: '圣经真理题库，空出处系列',
        message_title: '某一篇',
        location: { source_zh: '' },
      },
      {
        n: 4,
        index: 'text_cwwl',
        book_title: '李常受文集一九五四年第三册，福音题纲',
        message_title: '第六十六题',
        location: { source_zh: '（李常受文集一九五四年第三册，福音题纲，第六十六题，第二段）' },
      },
    ])
    expect(bibliography.split('\n')).toEqual([
      '[1] 恢复本圣经，来八6，注2',
      '[2] 恢复本圣经，可十四24，注1',
      '[3] 圣经真理题库，空出处系列 某一篇',
      '[4] 李常受文集一九五四年第三册，福音题纲 第六十六题',
    ])
    expect(sourceItems[0].source_zh).toContain('来八6')
    expect(sourceItems[3].zh).toContain('李常受文集')
    expect(sourceItems[3].zh).not.toContain('恢复本')
  })

  it('history_truncate_to_three_turns', () => {
    const h = [1, 2, 3, 4, 5].map((i) => ({ question: String(i), answer: 'a' }))
    const t = truncateHistory(h, 3)
    expect(t).toHaveLength(3)
    expect(t[0].question).toBe('3')
    expect(t[2].question).toBe('5')
  })

  // 空 answer 兜底 done 不抹掉已流式正文
  it('done_empty_answer_keeps_streamed_text', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'token', text: '已流式' })
    s = applyEvent(s, { event: 'token', text: '正文' })
    s = applyEvent(s, { event: 'done', answer: '', degraded: true })
    expect(s.text).toBe('已流式正文')
    expect(s.done.degraded).toBe(true)
  })

  // 非空 answer 覆盖流式正文（含〔未核实〕）
  it('done_nonempty_answer_overwrites_streamed_text', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'token', text: '流式草稿' })
    s = applyEvent(s, {
      event: 'done',
      answer: '定稿「引文」〔未核实〕[1]',
    })
    expect(s.text).toBe('定稿「引文」〔未核实〕[1]')
    expect(s.text).toContain('〔未核实〕')
  })

  // invalidate 后空 answer 的 done 不恢复正文
  it('done_empty_answer_after_invalidate_keeps_empty', () => {
    let s = createStreamState()
    s = applyEvent(s, { event: 'token', text: '将被清空' })
    s = applyEvent(s, { event: 'error', message: 'fail', invalidate_streamed: true })
    expect(s.text).toBe('')
    s = applyEvent(s, { event: 'done', answer: '', degraded: true })
    expect(s.text).toBe('')
    expect(s.invalidated).toBe(true)
  })

  it('verse_data_single_and_multi', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'verse_data',
      data: { book: 43, chapter: 3, verse: 16, text_gb: '神爱世人', footnotes: [], crossrefs: [] },
    })
    expect(s.verseData.book).toBe(43)
    expect(s.verseData.verse).toBe(16)
    s = applyEvent(s, {
      event: 'verse_data',
      data: { verses: [{ book: 43, chapter: 3, verse: 1 }], query_type: 'chapter' },
    })
    expect(s.verseData.query_type).toBe('chapter')
    expect(s.verseData.verses).toHaveLength(1)
  })

  it('hymn_data_payload', () => {
    let s = createStreamState()
    s = applyEvent(s, {
      event: 'hymn_data',
      data: {
        hymns: [{ series_zh: '大本', hymn_number: 15, text: '一　若无流血' }],
        notes: [],
      },
    })
    expect(s.hymnData.hymns).toHaveLength(1)
    expect(s.hymnData.hymns[0].hymn_number).toBe(15)
  })
})

