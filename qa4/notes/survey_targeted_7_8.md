# 定向功能 ⑦ 书目与篇目介绍 / ⑧ 目录与清单 — 摸底

日期：2026-11-24。只读调查；口径：定向统一「只显示准备好的原文，不写重点摘录」（⑦⑧ 沿用；设计草案原文里「另附重点摘录」作废）。

设计依据：`qa4/notes/qa4_function_design_20261118.md`

- 功能列表：```80:82:qa4/notes/qa4_function_design_20261118.md```
- 细项 ⑦：范围李文集 / 倪文集 / 新约总论 / 真理课程 / 生命课程；书→目录（各篇篇题）；篇→纲目+正文。生命读经与节期另有专项。```290:296:qa4/notes/qa4_function_design_20261118.md```
- 细项 ⑧：查表列出目录（册/篇数/篇题）；运行时不经模型、不经检索；范围含生命读经、节期纲目及上列文集/课程。```298:304:qa4/notes/qa4_function_design_20261118.md```

---

## A. 3.0（back_qa / back_shared / front_qa）

**结论：3.0 没有 ⑦「书目/篇目介绍」、也没有 ⑧「目录与清单」。**

检索范围：`back_qa/`、`back_shared/`、`front_qa/`（关键词：书目/篇目/目录/清单/有哪些册/共几篇/各篇题目/重点摘录/catalog/TOC 等）。无专用意图、无查表列目录、无「某年有哪些册 / 某卷共几篇」的答问路径。

### 3.0 近邻（不是 ⑦/⑧）

| 近邻 | 说明 | 出处 |
|---|---|---|
| 定向取**单篇** | 须同时有书名 **与** 篇/章号；只点书不出目录 | `back_qa/qa/prompts.py:173-179`；闸门 `back_qa/qa/qa_service.py:402-414` |
| ES 取一篇 | 聚合找一个 `message_key` 再取段，不输出 TOC | `back_qa/qa/qa_service.py:768-777`（支持索引）、约 `801-805`（Step A/B） |
| 【引用书目】 | 答案末引用脚注，不是目录功能 | `back_qa/qa/prompts.py` 引用书目规则；UI「引用书目」 |
| 圣经章 ↔ 生命读经篇目下拉 | 前端 PDF 助手，非问答意图 | `front_qa/public/lsm_mapping.json`；`BibleMessage.vue` |

另见既有笔记：`qa4/notes/qa_enumeration_probe.md`（3.0 无枚举/目录意图）。

---

## B. qa4 现有数据

### B.1 lookups（`qa4/data/lookups`，计数见 `MANIFEST.json`）

| 文件 | 条数 | 内容 | 能否当目录表 |
|---|---:|---|---|
| `authors.json` | 3 | 李常受 / 倪柝声 / 恢复本圣经 | 否（作者过滤） |
| `cwwn_books.json` | 106 | `book_title` + `series`/`volume` + `chunk_count` | **册级列表可用**；**无** `message_count`、**无**篇题 |
| `feasts.json` | 259 | `year` + `month_code` + `name` | **场次列表可用**；**无**各篇篇题/篇数 |
| `hymn_series.json` | 398* | 诗歌系列区间（\*MANIFEST 存重叠计数） | 诗歌号码用；非 ⑦⑧ 正文目录 |
| `life_books.json` | 63 | `book_title` + `message_count` + `chunk_count` | **篇数可用**；**无**各篇篇题 |
| `others_books.json` | 3 | 新约总论 436 篇 / 生命课程 48 / 真理课程 64 + chunk | **书级+篇数可用**；**无**篇题 |
| `wenji_volume_table.csv` | 1293 | 李文集「册」展示表（年、书名、段数等） | **⑧「某年有哪些册」接近现成**；README：只说明涵盖册，不用于筛选（`qa4/backend/README_stage0.md:70`） |
| `wenji_year_table.json` | 42 | 年代 → 书名集合（检索年代过滤） | 年代限定用，不是篇题 TOC |
| `no_year_titles.json` | 61 | 永不参与年代筛选的书名 | 否 |

生成逻辑：`qa4/backend/tools/gen_lookups.py`（life/others 有 `message_count`；cwwn 仅册与 chunk；feasts 无篇题）。

**册表草案：** `qa4/notes/wenji_volume_table_draft.csv` → 写入 lookups 的 `wenji_volume_table.csv`（同 SHA）。`qa4/data` 下未见其它独立「目录 TOC」成品表（仅 MANIFEST + 上述查表）。

样例：

- `others_books.json`：```1:16:qa4/data/lookups/others_books.json```
- `life_books.json`：含 `message_count`（如以弗所书 97 篇）
- `cwwn_books.json`：```1:18:qa4/data/lookups/cwwn_books.json```（辑/册，无 message_count）

### B.2 五个来源 ↔ ES

逻辑名 → 物理索引：```8:12:qa4/backend/config/index_map.json```

| 来源 | 逻辑索引 | 物理索引 | 文档数（`expected_counts.json`） |
|---|---|---|---:|
| 李常受文集 | `text_cwwl` | `qa4_text_cwwl` | 178107 |
| 倪柝声文集 | `text_cwwn` | `qa4_text_cwwn` | 32032 |
| 新约总论 / 真理课程 / 生命课程 | `text_others` | `qa4_text_others` | 15481 |
| （对照）生命读经正文段 | `text_life` | `qa4_text_life` | 39463（定向取篇现走 reading_json，不靠此索引） |

字段（检索配置 `retrieval.json` + 导入 inherit mapping）：

| 需要 | cwwl | cwwn / others |
|---|---|---|
| 书/册 | `book_title`（`.keyword` 过滤） | 同；cwwn 册信息在标题字面（辑/册），无独立 volume 字段 |
| 年 | 有 `year`；产品年代过滤多用 year_table→书名 terms | **无 year 字段** |
| 篇序 | `message_number` | 同 |
| 篇题 | `message_title`（text/ik；**无 .keyword 子字段**，待核实生产 mapping 是否另有） | 同 |
| 整篇键 | `message_key`（keyword）或 `book_title.keyword` + `message_number` | 同 |

**仅靠字段过滤列出「某书全部篇题」？**  
不能只靠一次 `term` 返回「目录」。应对该 `book_title.keyword` 做 **collapse / terms 聚合**（按 `message_number` 或 `message_key`），从 `_source.message_title` 取题。运行时 **无** 现成 TOC API（`TargetedFetcher` 不做 text_* 目录）。

**取一整篇：**  
`message_key` **或** `book_title.keyword` + `message_number`，拉齐该篇全部 chunk（定向上限见 `retrieval.json` / `targeted.py` `targeted_max_size`）。chunk_id 形态见 `qa4/notes/stage2_targeted_notes.md`。

#### 核对用 ES 查询（在 qa4-es 上执行；数字以线上为准）

**册数 / 书名数（李文集）：**

```http
POST qa4_text_cwwl/_search
{
  "size": 0,
  "aggs": {
    "books": { "cardinality": { "field": "book_title.keyword" } }
  }
}
```

**某书篇数与篇题列表（例：按书名；可改 book_title）：**

```http
POST qa4_text_cwwl/_search
{
  "size": 0,
  "query": { "term": { "book_title.keyword": "李常受文集一九八四年第一册，…" } },
  "aggs": {
    "msgs": {
      "terms": { "field": "message_number", "size": 500, "order": { "_key": "asc" } },
      "aggs": {
        "title": {
          "top_hits": { "size": 1, "_source": ["message_title", "message_key"] }
        }
      }
    }
  }
}
```

**倪文集 / others：** 将索引改为 `qa4_text_cwwn` / `qa4_text_others`；others 三书名即 `others_books.json` 中的 `book_title`。

**篇数对照（不经 ES）：** `others_books.message_count`（436/48/64）；cwwn **lookups 无篇数** → 须用上式聚合或另建表（待核实与 outline 是否一致）。

### B.3 生命读经 / 节期纲目（reading_json）— 能否直接列目录

路径：`QA4_READING_JSON_DIR` → `qa4/data/reading_json/`（`life/` + `feasts/`）。MANIFEST：`counts.life=1984`，`counts.feasts=2593`，`n_files=4577`。

| 能力 | 现状 | 依据 |
|---|---|---|
| 某卷共几篇 | **能**（查表） | `life_books.json.message_count`；或文件名 `life_{book_no}-{n}` |
| 各篇篇题 | **能扫文件，无现成 TOC 表** | 篇 JSON **无**顶层 `message_title`；篇题在 `blocks[]` 且 `type=="title"`（例 life_1-1：`第一篇　创世记—总纲与中心思想`） |
| 某年节期有哪些场 | **能** | `feasts.json`；或 `feast_conferences_for_year` ```422:424:qa4/backend/retrieval/reading_json.py``` |
| 某场有哪些篇号 | **能** | `FeastConferenceInfo.message_numbers`（索引扫描 ```281:318:qa4/backend/retrieval/reading_json.py```） |
| 各篇篇题 | **能扫文件，无现成 TOC 表** | 同：`blocks[type=title]`（例 `feasts_1997-ftta-f_1.json`） |
| 取整篇原文 | **已有**（定向） | `TargetedFetcher.life_study` / `feast` → reading_json，不经 LLM |

设计 ⑧ 要求「事先生成目录表…运行时查表」```302:302:qa4/notes/qa4_function_design_20261118.md``` — **表尚未生成**；数据源已够扫出 TOC。

---

## C. 触发：用户怎么问 / 规则识别到哪一步

### 用户问法示例（期望 ⑦/⑧）

| 示例 | 期望 |
|---|---|
| 李常受文集一九八四年有哪些册？ | ⑧ 册清单 |
| 新约总论的目录？ / 真理课程有哪些课？ | ⑧ 篇题 TOC |
| 罗马书生命读经共几篇？各篇题目？ | ⑧（生命专项数据） |
| 2020 年夏季训练各篇题目？ | ⑧ 节期 TOC |
| 倪柝声文集第一辑第一册的目录？ | ⑦ 书→目录 |
| 新约总论第一百篇 | ⑦ 篇→纲目+正文（现可能已有「取篇」若规则/模型认出 book+号） |

### 现有 step03 / 别名

| 能力 | 状态 | 出处 |
|---|---|---|
| 「有哪些」类正则 | **仅话题注解**，不是目录 | `step03_rules.py:933-952`（`_TOPIC_TAIL` / `_TOPIC_NOTE_RES`） |
| 生命读经 / 节期 / 诗歌 / 经文规则 | 指向**取具体一篇/一首/一处**，不是列目录 | `step03_rules.py` 各规则 |
| 节期 FTTA 场次列举 | 消歧用场次列表，不是「各篇篇题」答问 | 约 `597-649`（feasts 索引 / feasts.json） |
| `aliases.json` | 仅人名等别名 | `qa4/backend/lookups/aliases.json` |
| step3 提示注入 life/feast 书名列表 | 给**模型规划**用，不是程序直出 TOC | `step03_plan.py`（life_book_titles / feast_list） |
| 主类型「书目介绍 / 目录清单」 | **无** | schemas / rules 未见 |

**缺什么：**

1. 意图/主类型：书目介绍 vs 目录清单 vs 取单篇。  
2. Locator：来源、年/册/书名、是否只要 TOC。  
3. 规则或词表：识别「目录」「有哪些册」「共几篇」「各篇题目」等，并与 `wenji_volume_table` / `life_books` / `others_books` / reading_json 索引对接。  
4. 答问出口：程序拼列表/直出 HTML，**不经** step8 模型、**不经**检索（⑧）；⑦ 取篇可复用现有 reading_json / 将来 text_* 整篇拉齐。  
5. **篇题 TOC 表**（或首次请求时构建并缓存）— lookups 目前只有篇数没有篇题。

「罗马书生命读经第 N 篇」类**取篇**已通；「共几篇/目录」**未通**。

---

## D. 最小做法（3.0 无此二功能）

| 方案 | 做法 | 代价 | 说明 |
|---|---|---|---|
| **A. 预生成 TOC 表（推荐）** | 离线从 ES（cwwl/cwwn/others）聚合 + 从 reading_json 扫 `blocks[type=title]`，写出 `lookups/*_toc.json`（书→[{n,title}]；节期 year+code→篇题；李文集年→册列表可复用/整理 `wenji_volume_table`）。运行时只读表。 | 一次生成与抽查；数据更新要重跑；存储小 | **对齐设计 ⑧**「事先生成…查表…不经模型不经检索」```302:302```；延迟稳定；易人工校对 |
| **B. 运行时 ES 聚合 / 扫盘** | 问到再 `terms`+`top_hits` 或扫 reading_json | 每次延迟与 ES 负载；⑧「不经检索」字面不符；reading_json 扫盘可接受但无抽查落盘 | 适合原型；生产不如 A |
| **C. 混合** | ⑧ 清单/篇数用现有 lookups + volume 表；篇题 TOC 懒生成后写入缓存表；⑦ 取篇接现有 targeted | 实现分两期；缓存失效策略 | 可先交付「有哪些册/共几篇」，再补篇题 |

**推荐：A（预生成 TOC 表）为主，⑦ 取篇复用/扩展现有定向取篇。**  
理由：与设计一致；生命/节期篇题已在 reading_json 可抽；文集/课程用 ES 聚合一次即可；避免问答路径打 ES 聚合；便于 MANIFEST/抽查。代价是上线前多一道 gen 脚本与人工抽看。

**不写代码；下列为实现时注意点（非本摸底范围）：** 触发规则；`message_title` 是否补 keyword；cwwn 篇数表；⑦ 文集单篇是否走 ES 整篇（现 targeted 未覆盖 text_* 取篇）。

---

## 总表

| 项 | 状态 |
|---|---|
| 3.0 ⑦⑧ | **没有** |
| lookups 册/书/篇数 | 部分现成（volume / life / others / cwwn 册） |
| 篇题 TOC 表 | **未建**；源数据可生成 |
| reading_json 列目录 | 篇数/场次现成；篇题须扫 blocks |
| ES 五来源 | 索引与字段够用；须聚合列目录 |
| step03 触发 | **缺**目录/清单意图 |
| 摘录 | ⑦⑧ **不做**重点摘录（现行定向口径） |
