import { describe, expect, it } from 'vitest'
import entries from '../../../data/advance/advance_entries.json'
import {
  ADVANCE_LINE_TYPES,
  classifyAdvanceLines,
  isAdvanceNumberedLine,
  isAdvanceStageLine,
  joinAdvanceLines,
  renderAdvanceBodyHtml,
  renderAdvanceOutlineHtml,
} from './advanceOutline.js'

describe('advanceOutline classify', () => {
  it('examples_for_each_line_type', () => {
    expect(isAdvanceStageLine('壹　倪柝声弟兄职事：')).toBe(true)
    expect(isAdvanceStageLine('贰　李常受弟兄职事第一阶段（1932-1960）：')).toBe(true)
    expect(isAdvanceStageLine('一　正文')).toBe(false)

    expect(isAdvanceNumberedLine('一　只有圣经有权威')).toBe(true)
    expect(isAdvanceNumberedLine('十一　认识基督')).toBe(true)
    expect(isAdvanceNumberedLine('二十　主不仅要作公义者')).toBe(true)
    expect(isAdvanceNumberedLine('三而一的神（1925年，福州）')).toBe(false)

    const sample = [
      '壹　倪柝声弟兄职事：',
      '',
      '圣经是最高的法庭（1926年4月，福州）',
      '一　只有圣经有权威—提后三16～17',
      '二　第二点',
      '',
      '圣经是我们独一无二的标准（1927年1月，地点未详）',
      '三　第三点',
      '现今的需要—新妇的预备以及在众地方召会中',
      '基督身体实际的彰显（续行）',
    ].join('\n')

    const rows = classifyAdvanceLines(sample)
    expect(rows.map((r) => r.type)).toEqual([
      'stage',
      'blank',
      'heading',
      'numbered',
      'numbered',
      'blank',
      'heading',
      'numbered',
      'other',
      'other',
    ])
    expect(ADVANCE_LINE_TYPES).toEqual(['stage', 'heading', 'numbered', 'blank', 'other'])
    expect(joinAdvanceLines(rows)).toBe(sample)
  })

  it('all_83_entries_every_line_typed_and_roundtrip', () => {
    expect(Array.isArray(entries)).toBe(true)
    expect(entries.length).toBe(83)

    const counts = {
      stage: 0,
      heading: 0,
      numbered: 0,
      blank: 0,
      other: 0,
    }
    const others = []

    for (const e of entries) {
      const content = e.content
      expect(typeof content).toBe('string')
      const rows = classifyAdvanceLines(content)
      expect(joinAdvanceLines(rows)).toBe(content)
      for (const row of rows) {
        expect(ADVANCE_LINE_TYPES).toContain(row.type)
        counts[row.type] += 1
        if (row.type === 'other') {
          others.push({ title: e.title, text: row.text })
        }
      }
    }

    expect(counts.stage).toBeGreaterThan(0)
    expect(counts.heading).toBeGreaterThan(0)
    expect(counts.numbered).toBeGreaterThan(0)
    expect(counts.blank).toBeGreaterThan(0)
    // 新妇篇两大点折行续行
    expect(counts.other).toBe(2)
    expect(others).toHaveLength(2)
    expect(others[0].title).toBe('新妇')
    expect(others[1].title).toBe('新妇')
  })

  it('render_html_keeps_chars_and_skips_blank_nodes', () => {
    const content = '壹　阶段：\n\n大点标题\n一　编号正文'
    const html = renderAdvanceOutlineHtml('圣经—神的话', content)
    expect(html).toContain('class="adv-doc-title"')
    expect(html).toContain('圣经—神的话')
    expect(html).toContain('class="adv-stage"')
    expect(html).toContain('壹　阶段：')
    expect(html).toContain('class="adv-heading"')
    expect(html).toContain('大点标题')
    expect(html).toContain('class="adv-num"')
    expect(html).toContain('一　编号正文')
    // 空行不输出节点
    expect(html).not.toMatch(/class="adv-blank"/)
    expect(html).not.toContain('<div class="adv-other"></div>')
  })

  it('body_html_omits_title_keeps_heading_and_other_classes', () => {
    const content =
      '壹　倪柝声弟兄职事：\n\n圣经是最高的法庭（1926年4月，福州）\n一　只有圣经有权威\n续行甲\n续行乙'
    const body = renderAdvanceBodyHtml(content)
    expect(body).not.toContain('adv-doc-title')
    expect(body).toContain('class="adv-heading"')
    expect(body).toContain('圣经是最高的法庭（1926年4月，福州）')
    expect(body).toContain('class="adv-other"')
    expect(body).toContain('续行甲')
  })
})

describe('advanceUi copy exact content', () => {
  it('copy_is_byte_identical_to_content', async () => {
    const { advancePlainForCopy, pickAdvanceHtml } = await import('./advanceUi.js')
    const content = '壹　A：\n\n大点\n一　点\n'
    const payload = { title: '国度', content, content_zh_tw: '壹　A：\n\n大點\n一　點\n' }
    expect(advancePlainForCopy(payload)).toBe(content)
    // 简繁 HTML 结构类名一致
    const zh = pickAdvanceHtml(payload, 'zh')
    const tw = pickAdvanceHtml(payload, 'zh_tw')
    expect(zh).toContain('adv-doc-title')
    expect(tw).toContain('adv-doc-title')
    expect(zh).toContain('adv-stage')
    expect(tw).toContain('adv-stage')
  })
})
