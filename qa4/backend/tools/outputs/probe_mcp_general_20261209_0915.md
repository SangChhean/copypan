# 一般问答 MCP 化：数据摸底（2026-12-09 09:15）

## 一、图谱
### 1. 关系类型与数量
- SUPPORTED_BY: 9803
- EXPERIENCES_ENJOYS: 7854
- PRACTICED_AS: 3668
- LEADS_TO: 2797
- BELONGS_TO_TRUNK: 2380
- OF_BRANCH_DIRECTLY: 2380
- EXPRESSES: 2174
- DISPENSED_INTO: 2155
- BY_MEANS_OF: 2044
- OF_BRANCH_INDIRECTLY: 1676
- REVEALS: 1385
- CO_WITH: 1376
- INDWELLS: 1194
- EQUIVALENT_TO: 1189
- CAUSES: 1097
- IN: 1059
- UNITED_WITH: 929
- SPREADS: 904
- OPPOSES_CONTRASTS_WITH: 733
- OUT_OF: 728
- TYPIFIES: 663
- LOCATED_IN: 657
- PROCESSED_THROUGH: 532
- CONTAINS: 491
- BECOMES: 470
- BUILT_INTO: 451
- MINGLED_WITH: 295
- COINHERES_WITH: 278
- IS_A: 226
- SIMULTANEOUS_WITH: 220
- EMBODIED_IN_REALIZED_AS: 196
- CONSUMMATED_IN: 190
- INCORPORATED_WITH: 141
- GRAFTING: 91

### 2. 词名是否存在（精确），以及包含该字的词（前 15 个）
- 「主的桌子」精确=无；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("人成为神")} {gql_status: 22G03} {gql_status_description: e｜参数={'word': '人成为神'}）
- 「人成为神」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("召会是基督的身体")} {gql_status: 22G03} {gql_status_descriptio｜参数={'word': '基督的身体'}）
- 「基督的身体」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("擘饼")} {gql_status: 22G03} {gql_status_description: err｜参数={'word': '擘饼'}）
- 「擘饼」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("作出新耶路撒冷")} {gql_status: 22G03} {gql_status_description｜参数={'word': '新耶路撒冷'}）
- 「新耶路撒冷」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("三一的构成")} {gql_status: 22G03} {gql_status_description: ｜参数={'word': '构成'}）
- 「构成」精确=有；包含：（无）
- 「混合」精确=无；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("人的生命")} {gql_status: 22G03} {gql_status_description: e｜参数={'word': '生命'}）
- 「生命」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("神人调和")} {gql_status: 22G03} {gql_status_description: e｜参数={'word': '神人调和'}）
- 「神人调和」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("神格")} {gql_status: 22G03} {gql_status_description: err｜参数={'word': '神格'}）
- 「神格」精确=有；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("神的经纶")} {gql_status: 22G03} {gql_status_description: e｜参数={'word': '神的经纶'}）
- 「神的经纶」精确=有；包含：（无）
- 「离婚」精确=无；包含：（无）
  （查询出错：CypherTypeError: {neo4j_code: Neo.ClientError.Statement.TypeError} {message: Type mismatch: expected a map but was String("一个身体")} {gql_status: 22G03} {gql_status_description: e｜参数={'word': '身体'}）
- 「身体」精确=有；包含：（无）

### 3. 词组内两两之间：直接关系、最短路径（只走 29 种语义关系，最多 3 步）

**生命 / 构成 / 基督的身体 / 新耶路撒冷**
- 生命 ↔ 构成：直接=构成 -BY_MEANS_OF-> 生命；最短路径=生命 -BY_MEANS_OF- 构成
- 生命 ↔ 基督的身体：直接=基督的身体 -EXPERIENCES_ENJOYS-> 生命；最短路径=生命 -EXPERIENCES_ENJOYS- 基督的身体
- 生命 ↔ 新耶路撒冷：直接=无；最短路径=生命 -OUT_OF- 生命水 -CONTAINS- 新耶路撒冷
- 构成 ↔ 基督的身体：直接=无；最短路径=构成 -BY_MEANS_OF- 对付 -LEADS_TO- 基督的身体
- 构成 ↔ 新耶路撒冷：直接=无；最短路径=构成 -BY_MEANS_OF- 膏油涂抹 -LEADS_TO- 新耶路撒冷
- 基督的身体 ↔ 新耶路撒冷：直接=基督的身体 -EQUIVALENT_TO-> 新耶路撒冷；基督的身体 -EXPERIENCES_ENJOYS-> 新耶路撒冷；基督的身体 -CONSUMMATED_IN-> 新耶路撒冷；最短路径=基督的身体 -EQUIVALENT_TO- 新耶路撒冷

**神的经纶 / 基督的身体**
- 神的经纶 ↔ 基督的身体：直接=神的经纶 -LEADS_TO-> 基督的身体；最短路径=神的经纶 -LEADS_TO- 基督的身体

**神人调和 / 混合**
- 神人调和 ↔ 混合：直接=无；最短路径=（无）

**人成为神 / 神格**
- 人成为神 ↔ 神格：直接=无；最短路径=人成为神 -LEADS_TO- 神的经纶 -REVEALS- 基督 -EMBODIED_IN_REALIZED_AS- 神格

### 4. 每个词的主干、枝子、语义关系数、标注
- 人成为神：最内在；主干=神的经纶；枝子=高峰的真理；语义关系 29 条；辩证=有；互相性=无；高峰=无
- 基督的身体：内在；主干=召会（基督的身体）；枝子=基督的身体；语义关系 594 条；辩证=有；互相性=无；高峰=无
- 新耶路撒冷：最内在；主干=新耶路撒冷；枝子=新耶路撒冷；语义关系 298 条；辩证=有；互相性=无；高峰=有
- 构成：最内在；主干=神的分赐；枝子=神人调和；语义关系 58 条；辩证=无；互相性=无；高峰=无
- 混合：不是图谱词条
- 生命：内在；主干=生命；枝子=生命的认识；语义关系 233 条；辩证=无；互相性=无；高峰=无
- 神人调和：最内在；主干=神的分赐；枝子=神人调和；语义关系 0 条；辩证=有；互相性=无；高峰=有
- 神格：内在；主干=三一神；枝子=神；语义关系 4 条；辩证=有；互相性=无；高峰=无
- 神的经纶：内在；主干=神的经纶；枝子=神的经纶；语义关系 201 条；辩证=有；互相性=无；高峰=有

### 5. 辩证资料（devine_argument）：形态与样例
- 有辩证资料的词：189；不同的篇：72
- 字段：['description', 'outline', 'title']

样例 1（挂在：巴路西亚、基督的再来）
- title：基督的再来
- description：公开一面，基督驾云降临时，全地都要看见祂
- outline 字数：2079；开头：读经：太二四27、30，帖前四16~17，帖后二8，启一7，二28，十1，十二5，十四1，十九7~9，二十4、6
壹　基督的再来乃是基督所应许的巴路西亚，意思是同在，就是基督第二次的来临与祂信徒完全的同在—太二四3、27：
一　巴路西亚是"来临"一辞的希腊文，原文这字用在说到尊贵之人的来临，主耶稣在

样例 2（挂在：被圣灵充满、被圣灵充溢、那灵的浇灌、圣灵的浇灌）
- title：圣灵里面的充满与外面的充溢
- description：素质与经纶两面并重，同时注重里外两面
- outline 字数：2045；开头：读经：太三16~17，路三21~22，约七38~39，徒一8，二2~4、17，罗五5，八2，弗四13，五18，加三14
壹　新约启示那灵的两面—生命的灵和能力的灵；生命的灵在我们里面，能力的灵在我们外面；生命的灵是素质的，能力的灵是经纶的—太三16~17，罗八2，徒一8：
一　那灵有素质与经纶这两面

样例 3（挂在：被提、产生男孩子、产生得胜者、初熟的果子、得胜者、等候主来、男孩子）
- title：信徒的被提
- description：信徒不是全体一次被提，乃是多次被提
- outline 字数：2434；开头：读经：创五24，王下二1、11，太二四40~41，路二一36，帖前四17，启三10，十二5，十四1~5、14~16，帖后二1
壹　被提在圣经中是个大题目；圣经里虽然没有被提（rapture）一辞，却有力的强调被提的思想；新约也多次提及这事，说到信徒要被神取去—创五24，王下二1、11，太二四40～4

样例 4（挂在：标准、圣经）
- title：对圣经的态度
- description：圣经是我们独一无二的标准
- outline 字数：2267；开头：读经：提后三16，彼后一21，提前一4，弗三9、16~17，启二一2，约六63，约壹一1~3
壹　在人类中间，有一本特别的书，就是圣经；在拉丁文里，就称圣经为书中之书，就是独一的书，超特的书—提后三16，彼后一21：
一　圣经是神的呼出；圣经不是出于人的意思，不是出于人的思想，乃是神将祂的意思，将祂

- description 字数：最短 5，中位 17，最长 45；空的 0 篇

### 6. 互相性（mutuality）样例