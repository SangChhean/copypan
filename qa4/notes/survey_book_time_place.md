# 倪/李文集：时间与地点信息摸底

日期：2026-11-25。只读 `collection_catalog.jsonl` 与 `reading_json/cwwn|cwwl`；不调模型、不查 ES。
探针：`qa4/tools/_diag_book_time_place.py`；原始数字：`qa4/data/reports/book_time_place_diag.json`。

范围：catalog 中 `kind∈{cwwn,cwwl}` 且 `group∈1..6` 的篇与书。
- 【已确认】篇数 **8822**，书数 **980**，缺文件 **0**。
- 阶段码：1 倪；2–5 李一至四；6 高峰（与汇集 `GROUP_LABELS` 一致）。

---

## 1. 每篇 JSON 结构与块类型

### 1.1 顶层字段【已确认】

字段名（全集扫描并集）：

`author`、`blocks`、`book_title`、`bread`、`id`、`kind`、`message_number`、`message_title`、`source_message_id`、`volume`、`year`、`year_end`

### 1.2 blocks[].type 计数【已确认】

| type | 出现次数 |
|------|----------|
| `text` | 220113 |
| `heading` | 65236 |
| `title` | 8059 |
| `b_read` | 4346 |

未见其它 type。块内常用键（抽样）：`i`、`type`、`zh`、`en`（本摸底以 `zh` 为准）。

### 1.3 四阶段各一篇：开头 5 块【已确认】

#### 倪柝声弟兄职事

- 书：倪柝声文集第一辑第一册，灵修指微
- 篇题：怀念简介
- 路径：`reading_json/cwwn/cwwn_1-1_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-1_0.json" -Pattern "怀念简介" -SimpleMatch -Encoding UTF8`

| # | type | zh 前 40 字 |
|---|------|-------------|
| 1 | `title` | 怀念简介 |
| 2 | `text` | 照圣经的启示，和历史的证明，神在每一时代，在地上，在祂为自己所创造的人中间，都有 |
| 3 | `text` | 倪兄熟读圣经，并得助于近两千年来对于圣经讲解的名着，不只晓得圣经中字句的道理，更 |
| 4 | `text` | 倪兄一生所传扬并讲解的，摘其要点而论，共有下列十二项： |
| 5 | `heading` | 壹、关于神 |

#### 李常受第一阶段（1932-1960）

- 书：李常受文集一九五六年第二册，召会的三方面之三—召会的组织
- 篇题：第一篇　引言
- 路径：`reading_json/cwwl/cwwl_1956-2-4_1.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1956-2-4_1.json" -Pattern "第一篇　引言" -SimpleMatch -Encoding UTF8`

| # | type | zh 前 40 字 |
|---|------|-------------|
| 1 | `title` | 第一篇　引言 |
| 2 | `b_read` | 读经：哥林多前书十二章二十四节，二十七至三十节，以弗所书二章二十至二十二节。 |
| 3 | `heading` | 圣经中对召会组织的说法 |
| 4 | `text` | 严格说，圣经里找不出召会的“组织”这样的说法或启示。因为，事实上召会不是一个组织 |
| 5 | `text` | 为什么说召会不是一个组织，没有组织，而又需要用“组织”这辞来说明呢？因为召会是一 |

#### 李常受第三阶段（1974-1984）

- 书：李常受文集一九七五至一九七六年第一册，与青年人的交通
- 篇题：说明
- 路径：`reading_json/cwwl/cwwl_1975-1976-1-1_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1975-1976-1-1_0.json" -Pattern "说明" -SimpleMatch -Encoding UTF8`

| # | type | zh 前 40 字 |
|---|------|-------------|
| 1 | `heading` | 说明 |
| 2 | `text` | 本段系李常受弟兄于一九七五年二月十八和二十五日，以及三月四日，在美国加州安那翰所 |

#### 高峰阶段（1991-1997）

- 书：李常受文集一九九一至一九九二年第一册，对安那翰全时间受训者的交通
- 篇题：说明
- 路径：`reading_json/cwwl/cwwl_1991-1992-1-2_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1991-1992-1-2_0.json" -Pattern "说明" -SimpleMatch -Encoding UTF8`

| # | type | zh 前 40 字 |
|---|------|-------------|
| 1 | `heading` | 说明 |
| 2 | `text` | 本段系李常受弟兄于一九九一年二月四日至十二月十七日，在美国加州安那翰对全时间受训 |

---

## 2. 说明类篇

判定【已确认】：篇题含子串 `序言/介言/说明/出版说明/前言/编者/出版者/引言/导言`，或短篇题含「序」（≤12 字或整题为序/序一…）。

- 说明类篇数：**914**
- 涉及书数：**881** / 总书 **980** = **89.9%**
- 说明类正文（前约 12 块拼接）命中宽松时间/地点正则的书数：**872**

宽松正则【已确认，探针内写死】：`[一二三四五六七八九〇零]+年`；`年…月`；`讲于`；`在.{1,6}(市|城|堂|会所)`；`于.{1,8}(讲|举行|召开)`。

### 2.1 各阶段抽样 3 本（正文开头 ≤200 字）【已确认】

#### 阶段 1（倪柝声）

**倪柝声文集第一辑第三册，基督徒报（卷一）** · 篇题「默想启示录（上卷）-导言」

- 路径：`reading_json/cwwn/cwwn_1-3_8.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-3_8.json" -Pattern "默想启示录（上卷）-" -SimpleMatch -Encoding UTF8`

> 默想启示录（上卷）-导言启示录要义启示录是全部圣经中最末的一卷，是神启示的总结，是神话语的枢纽。设使圣经没有启示录这一卷，则圣经是一本无结束、未终了的书，则圣经中其他各卷的难题，将无从解答。然而何等的可惜！神的儿女们的圣书里，虽有启示录，然而他们的心目中，却无此书！他们对于启示录，完全不读不识。这是许多人，灵性软弱的缘故。启示录是一切应许和预言的应验录。它承律法、先知、诗篇、福音、书信之后，完成其

**倪柝声文集第一辑第七册，基督徒报（卷五）** · 篇题「编者与读者」

- 路径：`reading_json/cwwn/cwwn_1-7_40.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_40.json" -Pattern "编者与读者编者与读者" -SimpleMatch -Encoding UTF8`

> 编者与读者编者与读者　基督徒报第二期自从基督徒报发刊以来，我真是感谢你们，因为你们毫不踌躇的，即来购买，加增本报的用处。更有许多的弟兄姊妹们，更为本报帮忙，代本报推销，代本报收费，我没暇向他们一一道谢，就在此统此说一声的谢。我知道你们原是因着主的缘故，才肯如此费神，但是，本报受惠之下，不能不发谢声。我真盼望你们在祷告中，不要忘记了我们这小小的工作；为我们向神求恩，使编者身子强健，使罪人因阅报而得救

**倪柝声文集第一辑第十册，复兴报（卷三）** · 篇题「魂的潜势力序」

- 路径：`reading_json/cwwn/cwwn_1-10_8.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-10_8.json" -Pattern "魂的潜势力序当我在一" -SimpleMatch -Encoding UTF8`

> 魂的潜势力序当我在一九二四年，起首请神的儿女注意到灵和魂的分别时，有许多存心甚好的弟兄们，以为这不过是字眼上的争执，是无关紧要的。岂知我们所争执的，并不是字眼的问题，乃是它后面的东西。灵和魂是两个完全不同（不是分开）的机关，一个是属神的，一个是属人的。你无论给他们起什么名字都好，但是，他们在实质上是完全不同的。信徒的危险，就是以灵作魂，以魂作灵，受了欺骗，纷乱了神的工作，接受了邪灵的假冒。这是我们

#### 阶段 2（李一）

**李常受文集一九五六年第二册，召会的三方面之三—召会的组织** · 篇题「第一篇　引言」

- 路径：`reading_json/cwwl/cwwl_1956-2-4_1.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1956-2-4_1.json" -Pattern "第一篇　引言读经：哥" -SimpleMatch -Encoding UTF8`

> 第一篇　引言读经：哥林多前书十二章二十四节，二十七至三十节，以弗所书二章二十至二十二节。圣经中对召会组织的说法严格说，圣经里找不出召会的“组织”这样的说法或启示。因为，事实上召会不是一个组织，也没有组织。所以，把召会当作一个组织，或者说召会有组织，在真理上是错误的。然而，从人的观念来说，只有用“组织”这样的说法，才能表达其意。从属灵的事实来说，召会是没有组织的，但为了说明和解释，又好像必须用“组织

**李常受文集一九五七年第一册，召会见证的恢复与实行** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1957-1-8_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1957-1-8_0.json" -Pattern "说明本书系一九五七年" -SimpleMatch -Encoding UTF8`

> 说明本书系一九五七年五月，在台北所释放的信息集成。主仆当时在台北的特会中所释放的信息，己刊于《教会的见证与立场》一书；本书所载者，乃主仆于晚间特会以外，在晨间聚会所讲者，可视为前述信息的补充与应用。本书各篇原刊于一九五八年的《话语职事》，今略加润饰，汇集为单行本。该系列晨间聚会信息共十八篇，前七篇刊于《召会的信仰、见证与立场》一书，后十一篇刊于本书。

**李常受文集一九五八年第一册，读出圣经的本色与中心** · 篇题「李常受文集一九五八年第一册，读出圣经的本色与中心，说明」

- 路径：`reading_json/cwwl/cwwl_1958-1-3_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1958-1-3_0.json" -Pattern "李常受文集一九五八年" -SimpleMatch -Encoding UTF8`

> 李常受文集一九五八年第一册，读出圣经的本色与中心，说明本书系李常受弟兄于一九五八年三月，在全台同工聚会及台北召会家负责聚会中所释放的信息集成。

#### 阶段 3（李二）

**李常受文集一九六一至一九六二年第三册，灵的操练与神的建造** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1961-1962-3-1_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1961-1962-3-1_0.json" -Pattern "说明本书共含十五篇李" -SimpleMatch -Encoding UTF8`

> 说明本书共含十五篇李常受弟兄释放的信息，第一至四篇讲于一九六一年六月台北召会特别聚会，第五至七篇讲于同时期的同工聚会，第八至十二篇讲于同时期台北召会事奉聚会，第十三至十五篇讲时讲地不详；各篇原刊于一九六一年七月至十二月的“话语职事”，今略加润饰，汇集为单行本。

**李常受文集一九六一至一九六二年第三册，神如何来作人的享受** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1961-1962-3-2_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1961-1962-3-2_0.json" -Pattern "说明本书系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本书系李常受弟兄于一九六一年，在台北召会少年聚会所释放的信息集成，原连载于一九六二年的《话语职事》，今略经润饰，以单行本印行。据当年的《教会通问》报导，该聚会于一九六一年八月三日至十九日举行，本书所载者乃晚间聚会之信息；同时期早上聚会之信息，已另收录于《以西结的异象》一书。

**李常受文集一九六三年第一册，信徒对变化的经历** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1963-1-1_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1963-1-1_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九六三年一月二日至八日，在美国加州惠提尔（Whittier）特会中所释放的信息集成。

#### 阶段 4（李三）

**李常受文集一九七五至一九七六年第一册，与青年人的交通** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1975-1976-1-1_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1975-1976-1-1_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九七五年二月十八和二十五日，以及三月四日，在美国加州安那翰所释放的信息集成。

**李常受文集一九七五至一九七六年第一册，关于受浸的交通** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1975-1976-1-2_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1975-1976-1-2_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九七五年三月二日，在美国加州安那翰所释放的一篇信息。

**李常受文集一九七五至一九七六年第一册，给姊妹们的话** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1975-1976-1-3_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1975-1976-1-3_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九七五年三月十一及十八日，在美国加州安那翰所释放的两篇信息集成。英文原刊为‘给姊妹们的话’一书，后亦分为两本小册印行（各自以其篇名为小册书名）；中文翻译则收录为‘正确的姊妹’第三十五至三十六篇。

#### 阶段 5（李四）

**李常受文集一九八五年第一册，实行新路的原则** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1985-1-1_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1985-1-1_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九八五年一月三日至九月二十一日，在美国加州安那翰与长老及负责弟兄的历次聚会中所释放的信息集成。

**李常受文集一九八五年第一册，召会生活是最高的社会生活** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1985-1-2_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1985-1-2_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九八五年一月五日，在美国加州尔湾（Irvine）对华语圣徒及福音朋友所释放的一篇信息。

**李常受文集一九八五年第一册，主恢复中划时代的带领，第四册—召会的扩增与开展** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1985-1-3_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1985-1-3_0.json" -Pattern "说明本段收录了李常受" -SimpleMatch -Encoding UTF8`

> 说明本段收录了李常受弟兄于一九八五年一月十四至十九日，在台湾带领召会实行神命定之路，所释放的十二篇信息；这系列信息讲于台北市召会特别聚会，特会总提为‘召会的扩增与开展’。第十二章之信息乃由余洁麟弟兄代讲。

#### 阶段 6（高峰）

**李常受文集一九九一至一九九二年第一册，对安那翰全时间受训者的交通** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1991-1992-1-2_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1991-1992-1-2_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九九一年二月四日至十二月十七日，在美国加州安那翰对全时间受训者所释放的信息集成。

**李常受文集一九九一至一九九二年第一册，在安那翰的多次聚会** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1991-1992-1-3_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1991-1992-1-3_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九九一年二月十七日至十二月十五日，在美国加州安那翰多次聚会中的交通集成。第四章的交通系以华语传讲，其余各章均以英语传讲。

**李常受文集一九九一至一九九二年第一册，长老训练，第十一册—长老职分与神命定之路（三）** · 篇题「说明」

- 路径：`reading_json/cwwl/cwwl_1991-1992-1-4_0.json`
- 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwl\cwwl_1991-1992-1-4_0.json" -Pattern "说明本段系李常受弟兄" -SimpleMatch -Encoding UTF8`

> 说明本段系李常受弟兄于一九九一年在美国加州安那翰所释放的信息集成，第一至十一章讲于二月二十三日至六月十五日，第十二至十三章讲于七月六日至七日。

### 2.2 说明类正文中的时间/地点原句（10 条，≤60 字）【已确认】

说明：探针按正则截取片段，可能前后粘连；下列去重后取前 10 条原始命中。

1. 「信封一张。国外自由。一九二五年十一月二十六日柝声于福州」
   - 路径：`reading_json/cwwn/cwwn_1-7_40.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_40.json" -Pattern "信封一张。国外自由。" -SimpleMatch -Encoding UTF8`

2. 「。国外自由。一九二五年十一月二十六日柝声于福州」
   - 路径：`reading_json/cwwn/cwwn_1-7_40.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_40.json" -Pattern "。国外自由。一九二五" -SimpleMatch -Encoding UTF8`

3. 「事圣徒的范围。至谢！一九二五年十二月十二日柝声于罗星塔」
   - 路径：`reading_json/cwwn/cwwn_1-7_41.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_41.json" -Pattern "事圣徒的范围。至谢！" -SimpleMatch -Encoding UTF8`

4. 「范围。至谢！一九二五年十二月十二日柝声于罗星塔」
   - 路径：`reading_json/cwwn/cwwn_1-7_41.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_41.json" -Pattern "范围。至谢！一九二五" -SimpleMatch -Encoding UTF8`

5. 「不要忘记为我们代祷。一九二六年二月十八日于梅花旅次」
   - 路径：`reading_json/cwwn/cwwn_1-7_44.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_44.json" -Pattern "不要忘记为我们代祷。" -SimpleMatch -Encoding UTF8`

6. 「为我们代祷。一九二六年二月十八日于梅花旅次」
   - 路径：`reading_json/cwwn/cwwn_1-7_44.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_44.json" -Pattern "为我们代祷。一九二六" -SimpleMatch -Encoding UTF8`

7. 「于前三天动身到此。现在，在福音堂里，为学生‘教友’传说主的福音。我在此处和其他地方所得的印象」
   - 路径：`reading_json/cwwn/cwwn_1-7_45.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_45.json" -Pattern "于前三天动身到此。现" -SimpleMatch -Encoding UTF8`

8. 「徒报第十二期现今已经一年终了，我们这一年中所作的工作，我们承认有许多缺乏的地方。我们」
   - 路径：`reading_json/cwwn/cwwn_1-7_50.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_50.json" -Pattern "徒报第十二期现今已经" -SimpleMatch -Encoding UTF8`

9. 「已经一年终了，我们这一年中所作的工作，我们承认有许多缺乏的地方。我们求主饶恕我们的失」
   - 路径：`reading_json/cwwn/cwwn_1-7_50.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_50.json" -Pattern "已经一年终了，我们这" -SimpleMatch -Encoding UTF8`

10. 「们感谢神，因为祂在这一年中祝福我们，叫我们在凡事上都看见祂的手。我们更感谢祂，因为祂」
   - 路径：`reading_json/cwwn/cwwn_1-7_50.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-7_50.json" -Pattern "们感谢神，因为祂在这" -SimpleMatch -Encoding UTF8`

---

## 3. 各篇开头前 3 块：「年月日+地点」宽松模式

模式【已确认】：中文/数字年 + 可选月日 + `于|在|讲于` + 后续字符（见探针 `RE_HEAD_TP`）。只扫前 3 个 block 的 `zh` 拼接。

| 阶段 | 篇数 | 命中篇数 | 比例 |
|------|------|----------|------|
| 倪柝声弟兄职事 | 1366 | 51 | 3.73% |
| 李常受第一阶段（1932-1960） | 755 | 13 | 1.72% |
| 李常受第二阶段（1961-1973） | 2598 | 312 | 12.01% |
| 李常受第三阶段（1974-1984） | 1764 | 246 | 13.95% |
| 李常受第四阶段（1985-1990） | 1457 | 234 | 16.06% |
| 高峰阶段（1991-1997） | 882 | 150 | 17.01% |

【推测】李二以后比例升高，与大量「说明」篇写「于…年…月…在…安那翰」有关；倪与李一说明体例不同。

### 3.1 原句例子（10）【已确认】

1. 「一九二五年五月，倪柝声弟兄在福州海边罗星塔租房住下，除着手写属灵人外」
   - 书/篇：倪柝声文集第一辑第三册，基督徒报（卷一） / 倪柝声文集第一辑第三册，基督徒报 (卷一)
   - 路径：`reading_json/cwwn/cwwn_1-3_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-3_0.json" -Pattern "一九二五年五月，倪柝" -SimpleMatch -Encoding UTF8`

2. 「一九二五年下，脱稿于一九二七年六月。」
   - 书/篇：倪柝声文集第一辑第十二册，属灵人（上册） / 倪柝声文集第一辑第十二册，属灵人（上册），
   - 路径：`reading_json/cwwn/cwwn_1-12_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-12_0.json" -Pattern "一九二五年下，脱稿于" -SimpleMatch -Encoding UTF8`

3. 「一九二八年以前，倪柝声弟兄曾在上海带领少数信徒查读启示录，本书系根据当」
   - 书/篇：倪柝声文集第一辑第十六册，启示录的研究 / 倪柝声文集第一辑第十六册，启示录的研究
   - 路径：`reading_json/cwwn/cwwn_1-16_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-16_0.json" -Pattern "一九二八年以前，倪柝" -SimpleMatch -Encoding UTF8`

4. 「一九三四年左右所编撰。而《复兴报》一书，于一九三四年六月第三十五期封底，载有以下公」
   - 书/篇：倪柝声文集第一辑第二十册，福音问题 / 倪柝声文集第一辑第二十册，福音问题
   - 路径：`reading_json/cwwn/cwwn_1-20_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_1-20_0.json" -Pattern "一九三四年左右所编撰" -SimpleMatch -Encoding UTF8`

5. 「一九三四年七月，基督徒报重新出刊，在第一期中有一段启事记着：基督徒报复刊后的」
   - 书/篇：倪柝声文集第二辑第一册，复刊基督徒报 / （空篇题）
   - 路径：`reading_json/cwwn/cwwn_2-1_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-1_0.json" -Pattern "一九三四年七月，基督" -SimpleMatch -Encoding UTF8`

6. 「一九三四年二月十九至二十六日在上海聚会查经记录）」
   - 书/篇：倪柝声文集第二辑第二册，聚会的生活、教会祷告的职事 / 引言--聚会的生活　教会祷告的职事
   - 路径：`reading_json/cwwn/cwwn_2-2_2.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-2_2.json" -Pattern "一九三四年二月十九至" -SimpleMatch -Encoding UTF8`

7. 「一九三五年五月间，在杭州同几位弟兄姊妹查读雅歌的记录，论到属」
   - 书/篇：倪柝声文集第二辑第三册，歌中的歌 / 倪柝声文集第二辑，第三册 歌中的歌　诗歌
   - 路径：`reading_json/cwwn/cwwn_2-3_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-3_0.json" -Pattern "一九三五年五月间，在" -SimpleMatch -Encoding UTF8`

8. 「一九三五年所传讲之信息，除第四篇外，均系该年九、十月间在上海所讲者；第四篇则系该年十一月讲于福建」
   - 书/篇：倪柝声文集第二辑第四册，得胜的生命 / 倪柝声文集第二辑 第四册  得胜的生命
   - 路径：`reading_json/cwwn/cwwn_2-4_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-4_0.json" -Pattern "一九三五年所传讲之信" -SimpleMatch -Encoding UTF8`

9. 「一九三五年七月，共出了十二期。今将一至九期编为卷一，列于本文集第二辑第五册，十至十二期编为卷二，」
   - 书/篇：倪柝声文集第二辑第五册，通问汇刊（卷一） / 倪柝声文集第二辑 第五册  通问汇刊（卷一）
   - 路径：`reading_json/cwwn/cwwn_2-5_0.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-5_0.json" -Pattern "一九三五年七月，共出" -SimpleMatch -Encoding UTF8`

10. 「一九三六年十月间，在中国福建省东南部鼓浪屿岛，于同工聚会中所」
   - 书/篇：倪柝声文集第二辑第六册，通问汇刊（卷二）、倪柝声弟兄三次公开的见证 / 介言--通问汇刊（卷二）
   - 路径：`reading_json/cwwn/cwwn_2-6_4.json`
   - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-6_4.json" -Pattern "一九三六年十月间，在" -SimpleMatch -Encoding UTF8`

---

## 4. 篇题自带时间地点

### 4.1 倪柝声：括号「年月，地点」【已确认】

- 规则：`（…年…，…）` 或半角括号同类。
- 篇数 1366，命中 **0**（**0.0%**）。
- **没有** 符合该严格括号模式的篇题。

宽松补充（年+月+福州/上海/鼓岭/聚会/谈话）【已确认】：
- 命中 **1** / 1366（0.07%）。
  - 「倪柝声文集 第二辑第二十二册   特会、信息、及谈话记录（卷二） 伍  一九三六年十二月福州聚会及谈话记录」
    - 路径：`reading_json/cwwn/cwwn_2-22_34.json`
    - 复核：`Select-String -Path "G:\copypan\qa4\data\reading_json\cwwn\cwwn_2-22_34.json" -Pattern "倪柝声文集 第二辑第" -SimpleMatch -Encoding UTF8`

【已确认】倪篇题里「（作者名）」类括号很多，但**不是**年月地点；不可当作地点来源。

### 4.2 李常受：篇题含年 + 地名表词【已确认】

- 篇数 7456，命中 **0**（**0.0%**）。
- **没有** 同时含「年」与探针地名表词的篇题（说明篇的时间地点在正文，不在篇题）。
- 因此「各给 5 个例子」：严格条件下 **不够 5 个，实为 0**。

---

## 5. 书名：活动名 + 地名

规则【已确认】：书名匹配 `特会|训练|大会|研习|座谈会`，且含探针 `PLACE_TOKENS` 中任一字面地名。
- 命中书数：**8**（不足 20，下列全部）。

1. 倪柝声文集第三辑第十三册，鼓岭训练记录（卷一）（倪柝声弟兄职事）
2. 倪柝声文集第三辑第十四册，鼓岭训练记录（卷二）（倪柝声弟兄职事）
3. 李常受文集一九六五年第一册，旧金山夏季特会（李常受第二阶段（1961-1973））
4. 李常受文集一九六六年第一册，在俄亥俄州瓦伦的特会（李常受第二阶段（1961-1973））
5. 李常受文集一九六六年第二册，一九六六年洛杉矶夏季训练回应圣徒考试及见证附加的话（李常受第二阶段（1961-1973））
6. 李常受文集一九六七年第二册，沙加缅度特会（李常受第二阶段（1961-1973））
7. 李常受文集一九六九年第三册，旧金山秋季特会（李常受第二阶段（1961-1973））
8. 李常受文集一九九四至一九九七年第四册，对安那翰全时间训练的交通（高峰阶段（1991-1997））

【已确认】另有约 42 本书名含活动字眼但**无**表内地名（如「长老训练」「青年训练」「特会、信息、及谈话记录」）；本项不计入。

---

## 6. 按书聚合试算（开头模式）

方法【已确认】：对一书内各篇，取第 3 问命中片段；无命中则该篇不贡献标签。
- 有标签且全部相同 → 单一
- 有 ≥2 种不同标签 → 多时地/范围
- 全书无任何标签 → 没有

| 类型 | 书数 |
|------|------|
| 单一时间地点 | **757** |
| 多个/不一致 | **102** |
| 没有 | **121** |
| 合计 | 980 |

【推测】「单一」多数是一书仅一篇（常为说明/出版说明）命中；不代表全书每篇都有同一抬头。

### 例：单一 / 多个 / 没有各 3【已确认】

**单一**
- 倪柝声文集第一辑第三册，基督徒报（卷一）（命中篇 1/32）标签：一九二五年五月，倪柝声弟兄在福州海边罗星塔租房住下，除着手写属灵人外
- 倪柝声文集第一辑第十二册，属灵人（上册）（命中篇 1/15）标签：一九二五年下，脱稿于一九二七年六月。
- 倪柝声文集第一辑第十六册，启示录的研究（命中篇 1/12）标签：一九二八年以前，倪柝声弟兄曾在上海带领少数信徒查读启示录，本书系根据当

**多个**
- 倪柝声文集第二辑第二十一册，特会、信息、及谈话记录（卷一）（命中篇 6/32）不同标签数 6
- 倪柝声文集第二辑第二十二册，特会、信息、及谈话记录（卷二）（命中篇 8/35）不同标签数 8
- 倪柝声文集第二辑第二十三册，特会、信息、及谈话记录（卷三）（命中篇 13/26）不同标签数 8

**没有**
- 倪柝声文集第一辑第一册，灵修指微（20 篇皆未命中开头模式）
- 倪柝声文集第一辑第二册，十字架的道（38 篇皆未命中开头模式）
- 倪柝声文集第一辑第四册，基督徒报（卷二）（11 篇皆未命中开头模式）

---

## 7. 汇总三类（产品向试分）

倪李总书数【已确认】**980**。

分类规则【推测·本摸底自定，非产品定稿】：
1. **明确时间地点**：书名活动+地名，或篇题年地，或第 6 问「单一」开头聚合。
2. **只有时间**：不入 ①，但 catalog 有 `year`/`year_end`，或书名含年份字样。
3. **都没有**：其余（展示时只能用出处/书名兜底）。

| 类 | 书数 |
|----|------|
| ① 明确时间地点 | **759** |
| ② 只有时间 | **179** |
| ③ 都没有 | **42** |

### ① 例（来源见 reasons）【已确认数据 / 归类为推测】
- 倪柝声文集第一辑第三册，基督徒报（卷一） ← 各篇开头模式聚合为单一时间地点
- 倪柝声文集第一辑第十二册，属灵人（上册） ← 各篇开头模式聚合为单一时间地点
- 倪柝声文集第一辑第十六册，启示录的研究 ← 各篇开头模式聚合为单一时间地点

### ② 例【已确认】
- 李常受文集一九三二至一九四九年第三册，什么是新约（year=1932, year_end=1949）
- 李常受文集一九三二至一九四九年第三册，圣经要道（卷一）（year=1932, year_end=1949）
- 李常受文集一九三二至一九四九年第三册，圣经要道（卷二）（year=1932, year_end=1949）

### ③ 例【已确认】
- 倪柝声文集第一辑第一册，灵修指微（year 空；开头模式无命中；书名无活动+地名）
- 倪柝声文集第一辑第二册，十字架的道（year 空；开头模式无命中；书名无活动+地名）
- 倪柝声文集第一辑第四册，基督徒报（卷二）（year 空；开头模式无命中；书名无活动+地名）

---

## 8. 结论要点

- 【已确认】正文块类型主要是 `text`/`heading`/`title`/`b_read`；李文集大量「说明」篇用 `heading+text` 写清「于…年…月…在…」。
- 【已确认】说明类篇覆盖约 **90%** 的书；其中绝大多数说明正文能被宽松时间/地点正则扫到。
- 【已确认】**篇题**几乎不承载「年月，地点」（倪严格括号 0；李年+地名 0）。
- 【已确认】书名同时带活动名与表内地名的只有 **8** 本。
- 【已确认】按篇开头模式聚书：单一 757 / 多值 102 / 无 121。
- 【推测】产品若要「一书一时间地点」，优先解析各书「说明/介言」正文，其次书名活动+地名，再次 catalog 年份；篇题不可依赖。
- 【已确认】本笔记引用句均附路径与 `Select-String … -SimpleMatch -Encoding UTF8` 复核命令。

