import { describe, expect, it } from 'vitest'
import {
  ADVANCE_COLLAPSE_LABEL,
  ADVANCE_EXPAND_LABEL,
  ADVANCE_PREVIEW_MAX_HEIGHT_PX,
  advanceCardTipText,
  advanceItems,
  advanceMode,
  advancePlainForCopy,
  advanceTipText,
  pickAdvanceHtml,
  renderAdvanceItemBodyHtml,
  renderAdvanceItemHtml,
  renderAdvanceItemsHtml,
} from './advanceUi.js'
import { MAP_NOTE_UI } from './streamState.js'

describe('advanceUi', () => {
  it('tip_and_mode', () => {
    expect(advanceTipText({ tip: '按篇题匹配：国度' })).toBe('按篇题匹配：国度')
    expect(advanceMode({ mode: 'single', items: [{ id: 'a' }] })).toBe('single')
    expect(advanceMode({ mode: 'list', items: [{ id: 'a' }, { id: 'b' }] })).toBe('list')
  })

  it('card_tip_hidden_when_items_present_once_via_premise', () => {
    const data = {
      tip: '按篇题匹配：国度',
      items: [{ id: 'a', title: '国度', content: '壹　x' }],
    }
    expect(advanceTipText(data)).toBe('按篇题匹配：国度')
    expect(advanceCardTipText(data)).toBe('')
    expect(advanceCardTipText({ tip: '请输入主题', items: [] })).toBe('请输入主题')
  })

  it('fold_preview_aligns_map_note_and_copy_ignores_fold', () => {
    expect(ADVANCE_PREVIEW_MAX_HEIGHT_PX).toBe(MAP_NOTE_UI.previewMaxHeightPx)
    expect(ADVANCE_PREVIEW_MAX_HEIGHT_PX).toBe(220)
    expect(ADVANCE_EXPAND_LABEL).toBe('展开全文')
    expect(ADVANCE_COLLAPSE_LABEL).toBe('收起')
    const data = {
      items: [
        { id: '1', title: '甲', content: '内容甲\n' },
        { id: '2', title: '乙', content: '内容乙' },
      ],
    }
    // 复制始终全文，与折叠状态无关
    expect(advancePlainForCopy(data)).toBe('甲\n内容甲\n\n\n乙\n内容乙')
  })

  it('heading_and_other_classes_in_body_html', () => {
    const html = renderAdvanceItemBodyHtml(
      {
        title: '新妇',
        content: '壹　阶段：\n\n小标题甲\n一　编号\n续行甲\n续行乙',
      },
      'zh',
    )
    expect(html).toContain('class="adv-heading"')
    expect(html).toContain('小标题甲')
    expect(html).toContain('class="adv-other"')
    expect(html).toContain('续行甲')
    expect(html).not.toContain('adv-doc-title')
  })

  it('items_filter', () => {
    expect(advanceItems({ items: [{ id: '1', title: '甲' }, { title: '无id也可' }] })).toEqual([
      { id: '1', title: '甲' },
      { title: '无id也可' },
    ])
  })

  it('direct_display_html_for_each_item', () => {
    const items = [
      { id: '1', title: '国度', content: '壹　阶段：\n\n大点\n一　点' },
      { id: '2', title: '召会', content: '壹　召会：\n一　点' },
    ]
    const htmls = renderAdvanceItemsHtml(items, 'zh')
    expect(htmls).toHaveLength(2)
    expect(htmls[0]).toContain('国度')
    expect(htmls[0]).toContain('adv-doc-title')
    expect(htmls[0]).toContain('壹　阶段：')
    expect(htmls[1]).toContain('召会')
    expect(renderAdvanceItemHtml(items[0], 'zh')).toContain('adv-num')
  })

  it('plain_copy_all_hits_with_titles', () => {
    const data = {
      tip: '按篇题匹配：圣',
      items: [
        { id: '1', title: '圣经—神的话', content: '内容甲\n' },
        { id: '2', title: '圣经的结晶意义', content: '内容乙' },
      ],
    }
    expect(advancePlainForCopy(data)).toBe(
      '圣经—神的话\n内容甲\n\n\n圣经的结晶意义\n内容乙',
    )
  })

  it('pickAdvanceHtml_multi_concat', () => {
    const html = pickAdvanceHtml(
      {
        items: [
          { title: '甲', content: '一　x' },
          { title: '乙', content: '一　y' },
        ],
      },
      'zh',
    )
    expect(html).toContain('甲')
    expect(html).toContain('乙')
  })
})
