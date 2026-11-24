import { describe, it, expect } from 'vitest'
import {
  collectionItemLabel,
  collectionShouldShowToc,
  pickCollectionHtml,
  pickCollectionHeadingText,
  collectionTipOnly,
  collectionBookKey,
  groupItemsByBook,
  collectionBookLabel,
  messageCatalogLabel,
  countBooksByGroup,
  collectionPlainForCopy,
  collectionTopicMarks,
} from './collectionUi.js'

describe('collectionUi', () => {
  it('item_label_book_dot_title', () => {
    expect(collectionItemLabel({ book_title: '甲书', message_title: '乙篇' })).toBe('甲书 · 乙篇')
    expect(collectionItemLabel({ book_title: '甲书', message_title: '' })).toBe('甲书')
    expect(collectionItemLabel({ book_title: '', message_title: '乙篇' })).toBe('乙篇')
  })

  it('toc_threshold', () => {
    expect(collectionShouldShowToc({ headings: [{}, {}, {}], block_count: 10 })).toBe(true)
    expect(collectionShouldShowToc({ headings: [{}], block_count: 40 })).toBe(true)
    expect(collectionShouldShowToc({ headings: [{}], block_count: 10 })).toBe(false)
  })

  it('pick_html_lang', () => {
    const p = { html_zh: '简', html_zh_tw: '繁', html_en: 'EN' }
    expect(pickCollectionHtml(p, 'zh')).toBe('简')
    expect(pickCollectionHtml(p, 'zh_tw')).toBe('繁')
    expect(pickCollectionHtml(p, 'en')).toBe('EN')
  })

  it('pick_heading_text_follows_lang', () => {
    const h = { level: 2, zh: '国度的真理', zh_tw: '國度的真理', en: 'The Truth of the Kingdom' }
    expect(pickCollectionHeadingText(h, 'zh')).toBe('国度的真理')
    expect(pickCollectionHeadingText(h, 'zh_tw')).toBe('國度的真理')
    expect(pickCollectionHeadingText(h, 'en')).toBe('The Truth of the Kingdom')
    // 缺繁体字段时回落简体（与 html 回落一致）
    expect(pickCollectionHeadingText({ zh: '召会', en: '' }, 'zh_tw')).toBe('召会')
    // 缺英文时回落简体（与正文缺英文处理一致）
    expect(pickCollectionHeadingText({ zh: '召会', zh_tw: '召會', en: '' }, 'en')).toBe('召会')
    // level 不参与取字
    expect(pickCollectionHeadingText({ level: 3, zh: '甲', zh_tw: '甲繁' }, 'zh_tw')).toBe('甲繁')
  })

  it('tip_only', () => {
    expect(collectionTipOnly({ tip: '请输入具体的主题', need_topic: true, total: 0 })).toBe(true)
    expect(collectionTipOnly({ tip: '书名和篇题中没有找到「X」。', total: 0 })).toBe(true)
    expect(collectionTipOnly({ tip: '', total: 3, groups: [{}] })).toBe(false)
  })

  it('group_items_by_book_order_and_inner_sort', () => {
    const items = [
      { id: 'a2', kind: 'cwwl', book_title: '甲书', message_title: '二', message_number: 2 },
      { id: 'b1', kind: 'cwwl', book_title: '乙书', message_title: '一', message_number: 1 },
      { id: 'a1', kind: 'cwwl', book_title: '甲书', message_title: '一', message_number: 1 },
      { id: 'a0', kind: 'cwwl', book_title: '甲书', message_title: '介', message_number: 0 },
    ]
    const books = groupItemsByBook(items)
    expect(books).toHaveLength(2)
    expect(books[0].book_title).toBe('甲书')
    expect(books[0].count).toBe(3)
    expect(books[0].items.map((x) => x.id)).toEqual(['a0', 'a1', 'a2'])
    expect(books[1].book_title).toBe('乙书')
    expect(books[1].count).toBe(1)
    expect(collectionBookKey(items[0])).toBe(collectionBookKey(items[2]))
    expect(collectionBookKey(items[0])).not.toBe(collectionBookKey(items[1]))
  })

  it('book_and_catalog_labels', () => {
    expect(
      collectionBookLabel({
        book_title: '罗马书生命读经',
        count: 2,
        items: [{}, {}],
      }),
    ).toBe('罗马书生命读经（2篇）')
    expect(
      messageCatalogLabel({ message_number: 3, message_title: '世代的末了与国度' }),
    ).toBe('世代的末了与国度')
    expect(messageCatalogLabel({ message_number: 0, message_title: '' })).toBe('（无篇题）')
    expect(messageCatalogLabel({ message_number: 1, message_title: '第一篇　前言' })).toBe(
      '第一篇　前言',
    )
  })

  it('all_books_listed_no_paging', () => {
    const books = Array.from({ length: 25 }, (_, i) => ({
      id: `x${i}`,
      kind: 'life',
      book_title: `书${i}`,
      message_title: '篇',
      message_number: 1,
    }))
    const grouped = groupItemsByBook(books)
    expect(grouped).toHaveLength(25)
    expect(grouped.every((b) => b.count === 1)).toBe(true)
  })

  it('count_books_by_group', () => {
    const groups = [
      {
        group: 1,
        items: [
          { kind: 'cwwn', book_title: '倪甲', message_number: 1 },
          { kind: 'cwwn', book_title: '倪甲', message_number: 2 },
          { kind: 'cwwn', book_title: '倪乙', message_number: 1 },
        ],
      },
      {
        group: 4,
        items: [{ kind: 'life', book_title: '罗马书生命读经', message_number: 1 }],
      },
    ]
    const c = countBooksByGroup(groups)
    expect(c[1]).toBe(2)
    expect(c[4]).toBe(1)
    expect(c.total).toBe(3)
  })

  it('toc_click_index_maps_to_heading', () => {
    // 目录点击按 headings 下标对应 .outline 节点下标（阅读层约定）
    const payload = {
      headings: [
        { i: 1, level: 1, zh: '一' },
        { i: 5, level: 2, zh: '二' },
      ],
      block_count: 40,
    }
    expect(collectionShouldShowToc(payload)).toBe(true)
    expect(payload.headings[1].zh).toBe('二')
  })

  it('copy_plain_multi_group_multi_book', () => {
    const text = collectionPlainForCopy({
      topic: '国度',
      total: 3,
      tip: '',
      need_topic: false,
      groups: [
        {
          group: 1,
          label: '倪柝声弟兄职事',
          count: 2,
          items: [
            {
              kind: 'cwwn',
              book_title: '倪柝声文集第一辑第八册，复兴报（卷一）',
              message_title: '世代的末了与国度',
              message_number: 1,
            },
            {
              kind: 'cwwn',
              book_title: '倪柝声文集第一辑第十六册，启示录的研究',
              message_title: '第十篇　千年国度以后--启示录的研究',
              message_number: 10,
            },
          ],
        },
        {
          group: 2,
          label: '李常受弟兄职事第一阶段（1932-1960）',
          count: 1,
          items: [
            {
              kind: 'cwwl',
              book_title: '李常受文集一九五七年第二册，国度之于信徒',
              message_title: '第一篇　国度之于信徒（一）—公义、和平、并圣灵中的喜乐',
              message_number: 1,
            },
          ],
        },
      ],
    })
    expect(text).toBe(
      [
        '汇集「国度」· 共3篇',
        '【倪柝声弟兄职事】（2篇）',
        '倪柝声文集第一辑第八册，复兴报（卷一）（1篇）',
        '　世代的末了与国度',
        '倪柝声文集第一辑第十六册，启示录的研究（1篇）',
        '　第十篇　千年国度以后--启示录的研究',
        '',
        '【李常受弟兄职事第一阶段（1932-1960）】（1篇）',
        '李常受文集一九五七年第二册，国度之于信徒（1篇）',
        '　第一篇　国度之于信徒（一）—公义、和平、并圣灵中的喜乐',
      ].join('\n'),
    )
  })

  it('copy_plain_no_message_title', () => {
    const text = collectionPlainForCopy({
      topic: '甲',
      total: 1,
      groups: [
        {
          group: 1,
          label: '倪柝声弟兄职事',
          count: 1,
          items: [
            {
              kind: 'cwwn',
              book_title: '某书',
              message_title: '',
              message_number: 0,
            },
          ],
        },
      ],
    })
    expect(text).toContain('某书（1篇）')
    expect(text).toContain('　（无篇题）')
  })

  it('copy_plain_zero_hit_tip', () => {
    expect(
      collectionPlainForCopy({
        topic: '锆',
        total: 0,
        tip: '书名和篇题中没有找到「锆」。',
        groups: [],
      }),
    ).toBe('书名和篇题中没有找到「锆」。')
  })

  it('copy_plain_need_topic_tip', () => {
    expect(
      collectionPlainForCopy({
        topic: '',
        total: 0,
        tip: '请输入具体的主题',
        need_topic: true,
        groups: [],
      }),
    ).toBe('请输入具体的主题')
  })

  it('topic_marks_multi', () => {
    expect(collectionTopicMarks({ topics: ['国度', '召会'] })).toBe('「国度」「召会」')
    expect(collectionTopicMarks({ topic: '国度' })).toBe('「国度」')
    expect(
      collectionPlainForCopy({
        topics: ['国度', '召会'],
        topic: '国度」「召会',
        total: 2,
        groups: [
          {
            group: 1,
            label: '倪柝声弟兄职事',
            count: 1,
            items: [
              {
                kind: 'cwwn',
                book_title: '甲书',
                message_title: '乙篇',
                message_number: 1,
              },
            ],
          },
        ],
      }),
    ).toContain('汇集「国度」「召会」· 共2篇')
  })
})
