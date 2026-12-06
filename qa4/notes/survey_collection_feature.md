# 汇集功能（定稿方向）数据摸底

日期：2026-11-24。范围：只摸底，不写产品方案、不改产品代码。探针：`qa4/tools/_diag_collection_probe.py`；原始数字：`qa4/data/reports/collection_*.json`。

定稿做法（对照）：主题词（+词条同义/近义）只匹配**书名/篇题**，不看正文；命中篇（书名+篇题）按六个阶段分组；数量不设上限；不调对话模型；点开看完整原文（类似注解）。职事信息与节期凡有篇题都要；只有书名无篇题则抓书名。第一原则：齐全。

---

## A. 现状

### A.1 汇集题型今天怎么走（step3～8）

| 步骤 | 行为 | 状态 | 依据 |
|------|------|------|------|
| step3 分类 | `QType.汇集` 存在；属 `GENERAL_TYPES`（非定向） | **已实现**（题型枚举） | `qa4/backend/pipeline/schemas.py:18`、`37-38` |
| step3 计划 | 由模型/规则给出 `main_type=汇集`；无单独「只搜书名/篇题」规则 | **已实现**（走一般题） | `step03_plan.py` 一般路径；设计见 `qa4/notes/qa4_function_design_20261118.md:136-144`（**只在设计里**写了取量大、按时期分组） |
| step4 选词 | 一般题走 layer1；汇集 caps 启示层偏多 | **已实现** | `orchestrator.py:439-443`；`step5_caps.json:11` |
| step5 分层 | 汇集 `revelation:5 … total:8` | **已实现** | `step5_caps.json:11`；`orchestrator.py:445-454` |
| step6 检索 | `qtype_scope.汇集.scope=default` → 七索引正文/混合检索，**不是**书名/篇题专用 | **已实现**（旧路径）；定稿标题匹配 **未做** | `retrieval.json:236-240`；`orchestrator.py:456-466` → `step06_retrieve.run` |
| step7 把关 | 一般题走 judge | **已实现** | `orchestrator.py:468-471` |
| step8 回答 | 流式对话模型成文；**非**「只列篇目、不调模型」 | **已实现**（旧路径）；定稿无模型列表 **未做** | `orchestrator.py:473-480` |
| 阶段分组列出 | 设计写六个阶段；产品流水线无阶段桶输出 | **只在设计里** | `qa4_function_design_20261118.md:152`（该段写在「发展」下；汇集段 `136-144` 写「按来源和时期分组」） |
| 数量不设上限 | 现 caps total=8、检索仍有配额 | **未做**（相对定稿） | `step5_caps.json:11` |
| 点开整篇原文 | 汇集回答无「篇目→整篇」交互 | **未做** | — |

结论：今日「汇集」= 一般 RAG + 成文；与定稿「标题命中 → 阶段列表 → 点开原文、无模型」**不是同一条路径**。

### A.2 「按篇看原文」现成机制（可复用性）

| 机制 | 接口/组件 | 数据从哪来 | 状态 | 汇集可否直接复用 |
|------|-----------|------------|------|------------------|
| 生命读经 / 节期纲目直出 | SSE `direct`；`orchestrator.py:400-427`、`339-344`；前端 `Qa4Page.vue:824-832`、`123-126` | 本地 `reading_json`：`retrieval/reading_json.py:175+` `load_message` | **已实现** | 可复用**展示与分块**；汇集需先有 message id / 篇定位。仅覆盖 life/feasts，不覆盖文集正文。 |
| 话题注解 | `run_targeted` → map_note 块；`topic_notes.py` / `map_note_json.py`；前端 `topic_notes` / direct HTML | 本地 `map_note_json`（非 ES 拼篇） | **已实现** | 可复用**卡片/折叠展示**；篇题目录匹配逻辑面向「话题」，不是汇集书名/篇题检索。 |
| 经文注解（节注） | SSE `verse_data`；`orchestrator.py:280-329`；`BibleMessage.vue` | bible + 注解载荷 | **已实现** | 与职事篇原文无关；**不宜**当汇集主路径。 |
| ES 按 `message_key` 拼段落 | 探针 `_recon_stats`；产品无「文集整篇阅读」专用 API | `text_*` / `outline_*` 分块 | **部分有数据、无产品 UI** | 数据可拼；UI/API **未做**。 |
| 汇集专用「篇列表 + 点开」 | — | — | **未做** | — |

---

## B. 数据

物理索引名以本机 `index_map` 为准（探针写入各报告的 `physical` 字段，多为 `qa4_*`）。

### B.1 七索引盘点

查询：`GET {phys}/_count`；`POST …/_search` `aggs.cardinality(message_key)`；`exists` 覆盖率；`get_mapping`。报告：`collection_inventory.json`。

| 逻辑索引 | 文档数 | 「一篇」识别键 | 去重篇数（message_key card） | book_title 覆盖 | message_title 覆盖 | year 覆盖 | 仅书名无篇题（缺字段） |
|----------|--------|----------------|------------------------------|-----------------|--------------------|-----------|------------------------|
| outline_12490 | 55841 | 优先 `message_key`；否则 book+number+title | 12326 | 1.0 | 1.0 | 0.6799（37967/55841 docs） | 0 |
| outline_feasts | 11110 | 同上 | 2630 | 1.0 | 1.0 | 1.0 | 0 |
| text_life | 39463 | 同上 | 1984 | 1.0 | 1.0 | **无 year 字段** | 0 |
| text_cwwl | 178107 | 同上 | 7663 | 1.0 | 1.0 | 1.0（docs） | 0 |
| text_cwwn | 32032 | 同上 | 1366 | 1.0 | 1.0 | **无 year 字段** | 0 |
| text_others | 15481 | 同上 | 702 | 1.0 | 1.0 | **无 year 字段** | 0 |
| map_note | 16052 | 同上（实为系列级 key） | **24** | 1.0 | 1.0 | **无 year 字段** | 0 |

补充：

- outline 空字符串篇题：`term message_title:""` → 0（`collection_extra_es.json`）。text_* 空串篇题需 `_source` 脚本，**待核实**（exists=100% 不排除空串）。
- 「只有书名没有篇题」：字段缺失数为 0；若业务上「篇题=书名重复/占位」另计，**待核实**。

#### 字段类型与「字面包含」

| 索引族 | book_title | message_title | 字面包含 |
|--------|------------|---------------|----------|
| outline_* | **keyword** + `.text`（ik_max_word） | **keyword** + `.text` | keyword 上 `wildcard *词*` 可做字面包含；`.text` 为分词 |
| text_* / map_note | **text** ik_max_word + `.keyword` | **text** ik_max_word，**无** `.keyword` | 书名可用 `.keyword` wildcard；**篇题只能** `match`/`match_phrase`（分词短语≈包含，非整串 keyword 通配） |

探针检索：`wildcard`（有 keyword 时）+ `match_phrase`（text）。见 `_diag_collection_probe.py` `_contains_should` / `_title_book_query_fields`。

### B.2 完整原文能否还原

| 来源 | 能否按序还原 | 依据 | 抽样成本（inventory） | 产品级整篇入口 |
|------|--------------|------|----------------------|----------------|
| outline_12490 | ES：有 `chunk_index`，按 key 拉齐可拼 | sample 中位 13 chunks/篇，max 280；字数中位≈7564，max≈23664（200 篇抽样） | 约 **1 次** `term message_key` / 篇（或 scroll） | **未做** |
| outline_feasts | 同上；另有 reading_json | 中位 9 chunks；字数中位≈2859 | 同上；或 `load_message` 1 次读盘 | **已实现**（定向节期） |
| text_life | ES 可拼；权威更宜 reading_json | 中位 33 chunks；字数中位≈6798 | ES 1 次/篇或 reading_json | **已实现**（定向生命读经） |
| text_cwwl | ES 按 chunk_id 序可拼 | 中位 124 chunks；字数中位≈45165，max≈67024 | 1 次/篇；长篇 payload 大 | **未做** UI |
| text_cwwn | 同上 | 中位 55；字数中位≈35889 | 同上 | **未做** |
| text_others | 同上 | 中位 29；字数中位≈9717 | 同上 | **未做** |
| map_note | ES：`message_key` 仅 24，单 key 可上千块（sample max 2947，字数 max≈93k）—粒度是**系列**不是「一篇信息」；整篇宜 `map_note_json` | 话题注解已按篇文件读 | catalog + 读文件 | **已实现**（话题注解）；汇集若用 ES key **会不对齐「一篇」** |

「还原不了」的硬缺口（本摸底）：

- **跨 outline 纲目 vs text 正文**：同书名串不一致时，不能假设一条 ES 拼篇=用户认知的「同一篇」（见 B.4）。
- **map_note 用 ES message_key**：24 个 key ≠ 题库篇数；应用 map_note_json 篇文件（**已实现**于话题注解）。
- 段落是否「相对纸书齐全」：本探针未做与纸书/官方 PDF 对照 → **待核实**（仅确认索引内可按序拼接）。

### B.3 六个阶段映射

阶段名（定稿/设计）：倪；李一 1932-1960；李二 1961-1973；李三 1974-1984（**设计写：生命读经属于此阶段**）；李四 1985-1990；高峰 1991-1997。  
依据：`qa4_function_design_20261118.md:152`。

探针规则（启发式，见 `stage_for` / `collection_stages.json`）：

| 来源 | 判定依据 | 篇数分布（message_key 口径） | 无法判定举例 |
|------|----------|------------------------------|--------------|
| text_cwwn | 索引=倪文集 → 全部倪 | 倪 1366 | — |
| text_life | **按设计**整索引归李三（索引无 year） | 李三 1984 | — |
| text_cwwl | `year` range → 五档李；带外/启发式 | 一 2295；二 2155；三 1402；四 1252；高峰 306；无法判定 253 | 「信函与拾遗」「圣经笔记与诗歌…」等（无年或年不在带） |
| outline_12490 | author/书名含倪→倪；否则 year 带；无年抽样 | 倪 309；一 2212；二 2419；三 1894；四 1251；高峰 744；无法判定 3497 | 信函与拾遗、圣经笔记与诗歌…；另无 year 的 mk≈4162（`collection_extra_es.json`） |
| outline_feasts | year→李五档 | 高峰 **63**；无法判定 **2567** | 典型书名均为 **1998+** 场次（2004 春训、2013 华语特会…） |
| text_others | 无 year；书名含倪→倪；否则无法判定 | 无法判定 702 | 「真理课程」等 |
| map_note | 无职事阶段语义 | 无法判定 24 | 圣经真理题库各系列 |

**节期年份如何落到阶段（照实）：**

- `outline_feasts.year` 覆盖率 100%；取值范围 **1997–2026**（`collection_extra_es.json`）。
- 落在六阶段内：仅 1991–1997 带 → **63** 篇；**1998 及以后 2567 篇**按现行六阶段区间 → **无法判定**。
- 设计原文「节期纲目三十年，按年份排」（`qa4_function_design_20261118.md:152`）与「六阶段止于 1997」如何并存：**待产品裁定**；本摸底不下结论。

**第三阶段与生命读经（照实，不下额外结论）：**

- 设计明确写：第三阶段（1974–1984，**生命读经属于此阶段**）— `qa4_function_design_20261118.md:152`。
- `text_life` **无 year 字段**；探针按设计整库计入李三（1984 篇）。
- `text_cwwl` / `outline_12490` 中 1974–1984 另有 year 落带篇数（上表）；与生命读经是否重复叙述同一信息：**见 B.4，抽样未检出同 book+title 跨索引**。

author 对照（outline_12490）：李常受 mk≈11072，倪柝声 mk≈1255（`collection_extra_es.json`）。

### B.4 跨索引重复

报告：`collection_cross_dup.json`（各索引 terms `message_key` size≈800–1200 **抽样，非全量**）。

| 指标 | 数字 | 说明 |
|------|------|------|
| life∩cwwl 同 book\|\|title | **0**（抽样） | 书名串多不一致（「某某生命读经」vs 文集书名） |
| life∩outline_12490 | **0** | 同上 |
| cwwl∩outline | **0** | 纲目 book_title 与正文常差「篇名拼接/标点」 |
| feast∩outline | **0** | 预期分库 |
| 同篇题、不同书名 | 抽样内 **90** 组 | 例：「第一篇　前言」出现在多本生命读经；「第一章」横跨大量文集书 |

例子（同篇题不同书，摘自报告）：

1. 篇题「第一篇　前言」→ 启示录/希伯来书/约翰福音/罗马书生命读经  
2. 「第一篇　介言」→ 多本生命读经  
3. 「第一章」→ 数十本李文集书名  
4. 「第二篇　引言（二）」→ 以西结书/马可福音生命读经  
5. 「李常受弟兄个人笔记，…」→ 1952 / 1961–62 册  

**最稳去重键（摸底建议，非实现）：**

1. **同索引内**：`message_key`（cardinality 已用作篇数）。  
2. **跨索引**：`normalize(book_title) + message_number`（若 number 对齐）或规范化后的 `book_title + message_title`；outline↔text 书名需对照表，**待核实**。  
3. **不可**单用 `message_title`（重名极多）。

### B.5 词条表（lookups）

文件：`qa4/data/lookups/lexicon.json`。报告：`collection_lexicon.json`。

| 项 | 数 |
|----|----|
| 词条总数 | **2380** |
| 有 `same_as` | **8**（括号内外映射；**无**独立「同义词列表」字段） |
| 有 branch_directly / branch_indirectly | **2371** |
| `branch_indirectly` 平均长度 | **0.7** |

探针 `with_synonyms` 工作定义（写进报告，便于复现）：主题词 + same_as 互指 + **名称包含主题词的词条名** + 精确命中词条的 branch_*。  
风险：主题「包罗万有的基督」会扩出裸词「基督」→ 命中暴涨（见 C）。

---

## C. 小实验（只匹配书名/篇题，不调模型）

命令：

```text
python qa4/tools/_diag_collection_probe.py --mode topic --topic <主题> --terms only|with_synonyms
```

输出：`qa4/data/reports/collection_topic_<主题>_<terms>.json` + 屏幕 `SUMMARY` / `SUMMARY_INDEX` 行。  
检索：各索引对 terms 做 book/title 的 wildcard（keyword）+ match_phrase（text）；按 `message_key` terms agg 去重（size 4000，极大主题可能截断 → **待核实上限**）。  
重跑：`国度` + `only` 两次均为 total=**439**，各 INDEX 数一致（耗时可变）。

### C.1 主题：国度

| 模式 | terms | 总篇数 | 倪 | 李一 | 李二 | 李三 | 李四 | 高峰 | 无法判定 | 耗时 s |
|------|-------|--------|----|------|------|------|------|------|----------|--------|
| only | `[国度]` | 439 | 9 | 69 | 134 | 108 | 4 | 2 | 113 | 0.19–0.89 |
| with_synonyms | 13 词（国度的奥秘/操练/福音/…/神的行政 等） | 472 | 9 | 70 | 136 | 112 | 20 | 2 | 123 | 0.81 |

分索引（去重篇）：

| 索引 | only | with_synonyms |
|------|------|---------------|
| outline_12490 | 202 | 214 |
| outline_feasts | 51 | 60 |
| text_life | 38 | 38 |
| text_cwwl | 123 | 134 |
| text_cwwn | 4 | 4 |
| text_others | 15 | 15 |
| map_note | 6 | 7 |

书名命中 vs 篇题（only，照实）：outline_12490 book_only 43 / title_only 77 / both 82；text_cwwl book_only 64 / title 19 / both 40；feasts/life/cwwn/others **几乎全是篇题命中**。  
书名命中时该书下总篇数（cardinality，例）：「李常受文集一九七二年第二册，国度」→ **50** 篇；「新约总论，第八册　国度与新耶路撒冷」→ **25** 篇。探针**只报告该书篇数，未决定是否整本列入**。

样例 10（only，阶段|索引|书名|篇题）：见报告 `samples10`；摘要如：倪/outline「世代的末了与国度」；倪/cwwn 对应正文篇；无法判定/map_note「国度的比喻」等。

### C.2 主题：包罗万有的基督

| 模式 | terms | 总篇数 | 阶段概要 | 耗时 s |
|------|-------|--------|----------|--------|
| only | `[包罗万有的基督]` | **159** | 李二 80；无法判定 50；李三 18；高峰 7；李四 4 | 0.34 |
| with_synonyms | 6 词含 **`基督`**、经历基督、新约的职事、主的恢复、神中心的工作 | **7367**（爆炸） | 各阶段皆大；无法判定 1542 | 9.47 |

分索引 only：outline 55 / feasts 48 / life 6 / cwwl 48 / cwwn 0 / others 0 / map_note 2。  
书名命中例（only）：「李常受文集一九六一至一九六二年第四册，包罗万有的基督」→ 该书 **16–17** 篇（outline/cwwl card）。

**同义词膨胀结论（照实）：** `名称包含主题` 把「基督」收进 terms，书名/篇题大量误扩；**不能**把此次 with_synonyms 数字当作「齐全近义」的产品预期。

### C.3 主题：基督的身体

| 模式 | terms_n | 总篇数 | 倪 | 李一 | 李二 | 李三 | 李四 | 高峰 | 无法判定 | 耗时 s |
|------|---------|--------|----|------|------|------|------|------|----------|--------|
| only | 1 | 758 | 12 | 72 | 233 | 76 | 250 | 41 | 74 | 0.61 |
| with_synonyms | 17 | 1856 | 14 | 110 | 640 | 437 | 388 | 99 | 168 | 2.53 |

分索引 only：outline 351 / feasts 59 / life 3 / cwwl 332 / cwwn 5 / others 0 / map_note 8。  
书名命中很多：outline book_only **224**；cwwl book_only **228**；多本书名含「基督的身体」，该书下篇数见各 `book_hit_books_message_counts`（例：多本 4–12 篇级）。

---

## D. 缺口与风险（相对「齐全」定稿）

1. **产品路径未对齐定稿**：汇集仍走一般 RAG+模型（A.1）；标题检索、无模型列表、阶段桶、点开原文均 **未做**。  
2. **阶段字段不齐**：life/cwwn/others/map_note 无 `year`；outline_12490 约 1/3 docs 无 year；feasts 年在 **1997–2026**，绝大多数落在六阶段外 → 「无法判定」洪峰。  
3. **节期如何挂六阶段**：设计「按年份排」vs 阶段止于 1997 — **待核实/裁定**。  
4. **生命读经↔李三**：仅有设计句；索引无 year；与文集同年材料是否去重 — **待核实**。  
5. **篇题字段**：mapping 上「无缺失」；空串/占位/书名当篇题 — text_* **待核实**；「只有书名无篇题则抓书名」产品规则未落地。  
6. **去重键**：同索引 `message_key` 稳；跨索引 book+title 抽样 **0** 交叉，说明字符串不对齐；单用篇题会误伤（「第一章」）。需要规范化或对照表。  
7. **整篇还原**：life/feast/map_note_json 有现成阅读器；**文集/纲目 ES 拼篇无产品 UI**；map_note ES key 粒度错误。  
8. **同义词来源**：lexicon **无**专用同义列表；仅 8 条 same_as；用 branch / 名称包含会引入「基督」级噪声（C.2）。齐全近义需另定词表口径。  
9. **书名命中是否整本列入**：探针已报告「该书共 N 篇」；定稿未规定只列命中篇还是整本 — **待裁定**（例：书名「国度」一书 50 篇）。  
10. **检索截断**：terms agg size=4000；超大主题（如错误扩到「基督」）可能丢尾 — **待核实**。  
11. **text 篇题无 keyword**：严格「字面包含」对篇题只能近似 match_phrase。  
12. **数量不设上限**：与现 caps/检索配额冲突。  
13. **职事+节期「凡有篇题都要」**：数据侧篇数字段齐；产品未接标题汇集。  

---

## 附录：可复核查询与产物

- 探针：`qa4/tools/_diag_collection_probe.py`（`--mode inventory|stages|cross|lexicon|topic|all`）  
- 报告目录：`qa4/data/reports/collection_inventory.json`、`collection_stages.json`、`collection_cross_dup.json`、`collection_lexicon.json`、`collection_topic_*.json`、`collection_extra_es.json`  
- 设计引用：`qa4/notes/qa4_function_design_20261118.md:136-154`；技术版汇集简述 `qa4/notes/spec/PanAI4.0_问答流程设计_技术版_20261112.md:246-247,340`  
