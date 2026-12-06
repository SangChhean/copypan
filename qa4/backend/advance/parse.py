# -*- coding: utf-8 -*-
"""进展触发与主题抽取（规则层，不调模型）。

- 含「进展」→ 候选（行为不变）。
- 仅含「发展」（无「进展」）→ 须处于收尾位置才触发：其后去掉「的/了/语气词/标点」后
  为空；或以 情况/历史/过程/脉络/概况 开头；或为 怎么样/怎样/如何；或是
  过来/起来/讲讲/说说/请…这类软收尾；后面接方向/趋势/前景等 → 不触发。
- 不含「汇集」；疑问开头（什么是/为什么/怎么/如何；「如何看/怎么看」放行）/ 主题空 →
  不触发。主题长度：原始 ≤80，超过 30 时须去掉框架/噪声后 ≤30（口语长问句）。
- 主题：礼貌词 / 有关关于相关方面 / 所有全部 剥除；再去进展/发展字眼。
  不剥「的启示」（留给 resolve B 层，避免「神圣的启示」被误剥）。
- B 层修饰语：ADVANCE_TOPIC_MODIFIERS（含「这个启示/的启示」；仅 A 零命中后使用）。
- 口语框架（仅 A 零命中后用，A 不变）：strip_question_frame 去「已过的信息当中，」
  「从倪弟兄到李弟兄，」这类框架子句与请求语；strip_question_tail 去「一步步/各个阶段/
  亮光/的真理」收尾；iter_modifier_stages 让 B 逐步剥、每步先试正向，避免剥过头
  （「神圣的启示」不被剥成「神圣」）。
"""
from __future__ import annotations

import re
from typing import Optional

from collection.parse import (
    _ABOUT,
    _ALL,
    _PUNCT_EDGE,
)

# 疑问开头不走规则（沿用汇集的 _QUESTION_START）；「如何看/怎么看X的进展」是问看法，放行
_ADV_QUESTION_START = re.compile(r"^(?:什么是|为什么|怎么(?!看)|如何(?!看))")
_TOPIC_MAX_LEN = 30
# 口语长问句：原始主题最长 80；超过 30 时须剥掉框架/噪声后 ≤30
_TOPIC_MAX_RAW = 80

# 较长优先；「进展」「发展」同等剥除；收尾允许词（情况/历史/…）一并剥
# 顺带剥句末「如何/怎样」（非开头疑问，开头仍由 _ADV_QUESTION_START 拦）
_ADVANCE_PHRASE = re.compile(
    r"(?:的?(?:进展|发展)(?:情况|历史|过程|脉络|概况)"
    r"|的(?:进展|发展)|(?:进展|发展))"
    r"(?:如何|怎样|怎么样)?"
)
# 句末疑问/动词尾巴（含「怎么」与「这个真理」）；较长优先，可叠剥
_TRAIL_ASK = re.compile(
    r"(?:"
    r"这个真理|"
    r"是怎么样的?|是怎样的?|是怎么的?|是如何的?|"
    r"怎么样|怎样|怎么|如何|"
    r"呢|吗"
    r")+$"
)
# 汇集 _COURTESY 含「请」会把「请问」剩「问」；进展补剥
_ADVANCE_COURTESY = re.compile(
    r"(?:请问|请你|请把|请告诉我|告诉我|帮我|麻烦|我想|我要|能否|可以|请|把)"
)
_LOOK = re.compile(r"(?:看一下|看一看|看看)")

# 「发展」收尾：其后清掉「的」/空白/句末标点，只允许空或下列词之一
_FAZHAN_TAIL_OK = frozenset({"情况", "历史", "过程", "脉络", "概况"})

# B 层：固定修饰语（集中常量；在已抽出主题上剥除，不另写主题提取）
# 顺序：较长/较完整优先；「在…中/里/当中/之中」用非贪婪跨段
# 「这个启示/的启示」仅 B 用：A 已命中「神圣的启示」时不会走到这里
ADVANCE_TOPIC_MODIFIERS: tuple[re.Pattern[str], ...] = (
    re.compile(r"在.{0,48}?(?:当中|之中)"),
    re.compile(r"在.{0,48}?(?:中|里)"),
    re.compile(r"(?:有什么|有哪些|是怎样的|怎么样|如何|怎样)"),
    re.compile(r"在?(?:各个时期|不同时期)"),
    re.compile(r"(?:各个时期|不同时期|历来|一直|逐步|逐渐|一路)"),
    re.compile(r"这个启示"),
    re.compile(r"的启示"),
)
_DANGLING = re.compile(r"^[在是的]+|[在是的]+$")


# ── 口语「框架」处理：只在 A 零命中后使用（见 resolve_advance），不改 A ──
# 框架子句：逗号切分后，整句只由这些词组成，且至少含一个「强提示词」（避免把
# 「职事」「主恢复」这类本身也可能是主题的词当成框架）。
_FRAME_WORDS = (
    "请问|我想了解一下|想了解一下|了解一下|我想知道|想知道|能不能|能否|可不可以|说说|讲讲|谈谈|一下|"
    "从|到|在|的|和|与|及|已过|过去|历来|所有|全部|主恢复|职事|倪弟兄|李弟兄|倪柝声|李常受|倪李|"
    "信息|节期纲目|纲目|文集|资料|里面|里|当中|之中|中"
)
_FRAME_STRONG = re.compile(
    r"信息|纲目|文集|资料|已过|过去|历来|倪弟兄|李弟兄|倪柝声|李常受|倪李|里面|当中|之中|"
    r"了解|请问|说说|讲讲|谈谈|能不能|能否|可不可以|想知道"
)
_FRAME_CLAUSE = re.compile(rf"^(?:{_FRAME_WORDS})+$")
_CLAUSE_SPLIT = re.compile(r"[，,、；;]")
# 开头的礼貌/请求语（无逗号时也要剥）
_FRAME_LEAD = re.compile(
    r"^(?:请问|我想了解一下|想了解一下|了解一下|我想知道|想知道|"
    r"能不能|能否|可不可以)?(?:说说|讲讲|谈谈|讲一讲|说一说)?"
)
# 口语收尾：「…是怎样一步步」「…在各个阶段」「…的亮光一路」「…的真理」
# 「真理」前须有字（单独的「真理」是篇题，不剥）；「的启示」仍留给 B 层
_QUESTION_TAIL = (
    re.compile(r"是?(?:怎么样|怎样|怎么|如何)?(?:一步一步|一步步)$"),
    re.compile(r"在?(?:各个|各|不同)?(?:阶段|时期)$"),
    re.compile(r"的?亮光(?:一路|一直)?$"),
    re.compile(r"(?<=.)的?真理$"),
)


def is_frame_clause(clause: str) -> bool:
    c = (clause or "").strip()
    if not c:
        return False
    if _FRAME_CLAUSE.match(c) and _FRAME_STRONG.search(c):
        return True
    return strip_noise(c) == ""


def strip_question_frame(topic: str) -> str:
    """去掉口语框架子句（已过的信息当中/从倪弟兄到李弟兄/在职事信息和节期纲目里…）
    与开头请求语。只在逗号切出多个子句时丢弃框架子句，且至少保留一句。"""
    s = (topic or "").strip()
    if not s:
        return s
    parts = [p.strip() for p in _CLAUSE_SPLIT.split(s) if p.strip()]
    if len(parts) > 1:
        keep = [p for p in parts if not is_frame_clause(p)]
        if keep:
            parts = keep
    s = "".join(parts)
    return _FRAME_LEAD.sub("", s).strip()


def strip_question_tail(topic: str) -> str:
    """去掉口语收尾（一步步/各个阶段/亮光/的真理）；可叠剥。"""
    s = (topic or "").strip()
    prev = None
    while prev != s:
        prev = s
        for rx in _QUESTION_TAIL:
            s = rx.sub("", s).strip()
    return s


_FAZHAN_SOFT_TAIL = (
    "过来", "起来", "出来", "下来", "到今天", "到现在", "至今",
    "讲", "说", "谈", "介绍", "给我", "帮我", "请", "麻烦", "拜托", "谢谢", "该从",
    "能给", "能不能", "能否给", "可以给", "能简单", "能详细", "能概括",
)
_FAZHAN_ASK_OK = ("怎么样", "怎样", "如何", "是怎么样", "是怎样", "是如何")
_FAZHAN_PARTICLE = re.compile(r"[的了吧呢吗啊呀嘛\s？?。！!，,、；;：:\.…]")


def fazhan_at_terminal(question: str) -> bool:
    """「发展」是否处于收尾位置（只用于无「进展」时的门闩）。

    其后去掉「的/了/语气词/标点/空白」后：为空；或以 情况/历史/过程/脉络/概况 开头
    （其后可再接别的子句，如「发展过程，从倪弟兄那时到现在」）；或为 怎么样/怎样/如何。
    后面接方向/趋势/前景等 → 不触发（「召会的发展方向是什么」不拦不行）。
    """
    q = question or ""
    idx = q.rfind("发展")
    if idx < 0:
        return False
    after = _FAZHAN_PARTICLE.sub("", q[idx + len("发展") :])
    if after == "" or after in _FAZHAN_ASK_OK:
        return True
    if any(after.startswith(w) for w in _FAZHAN_TAIL_OK):
        return True
    # 「发展过来的/发展起来的」「发展，讲讲」「发展，该从哪里看起」
    return any(after.startswith(w) for w in _FAZHAN_SOFT_TAIL)


def extract_advance_topic(raw: str) -> str:
    """礼貌词/有关/所有 + 进展/发展字眼；不剥「的启示/的话」类结尾。"""
    s = (raw or "").strip()
    prev = None
    while prev != s:
        prev = s
        s = _ADVANCE_PHRASE.sub("", s)
        s = _ADVANCE_COURTESY.sub("", s)
        s = _LOOK.sub("", s)
        s = _ABOUT.sub("", s)
        s = _ALL.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
    s = _TRAIL_ASK.sub("", s).strip()
    s = re.sub(r"的+$", "", s).strip()
    return s.strip()


def strip_advance_modifiers(topic: str) -> str:
    """B 层：在已抽出主题上剥 ADVANCE_TOPIC_MODIFIERS（含的启示）。"""
    s = (topic or "").strip()
    prev = None
    while prev != s:
        prev = s
        for rx in ADVANCE_TOPIC_MODIFIERS:
            s = rx.sub("", s)
        s = _DANGLING.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
        s = s.strip()
    return s


# ── 口语噪声词（只在 A 零命中后用）──────────────────────────────
# 约束：每条至少 2 字或带固定结构；不含任何篇题/别名的字面（见单测：83 篇题剥后不变）
_PERSON = r"(?:倪弟兄|李弟兄|倪柝声|李常受|倪李|弟兄们|圣徒们|神的子民|众圣徒)"
_NOISE: tuple[re.Pattern[str], ...] = tuple(
    re.compile(x)
    for x in (
        # 「在倪柝声和李常受的职事里/中」整体
        rf"在?{_PERSON}(?:(?:和|与|及|、){_PERSON})*的?职事(?:里面|里|当中|之中|中)",
        # 称谓+后期/早期+对/关于（含「倪弟兄和李弟兄关于」「李弟兄后期对」「弟兄们对」）
        rf"{_PERSON}(?:(?:和|与|及|、){_PERSON})*(?:的)?(?:后期|早期|晚年|早年)?(?:对于|对|关于)?",
        # 寒暄/请求
        r"想请教一下|请教一下|能不能帮我整理一下|能不能帮我|帮我整理一下|整理一下|"
        r"能不能讲讲|能不能说说|能不能|可不可以|能否|你能告诉我|你能|告诉我|给我讲讲|"
        r"我想知道|想知道|我想了解一下|想了解一下|想了解|了解一下|我最近在读|最近在读|"
        r"我对|很有兴趣|有兴趣|先说|讲讲|说说|谈谈|请问",
        # 引入
        r"关于|对于|有关|讲到|说到|谈到|提到|至于",
        # 范围
        r"主恢复历史上|主恢复里面|主恢复里|主恢复(?:在|对于|对)|在主恢复(?:里面|里|中)|历史上|已过的?年代里?|已过|过去|历来|历年来|历年",
        r"(?:职事信息|节期信息|节期纲目|信息|文集)(?:和(?:职事信息|节期信息|节期纲目|信息|纲目))?"
        r"(?:里面|里|当中|之中|中)?",
        # 时间
        r"比早期|比后期",
        r"(?:从)?(?:早期|早年|最初|起初|前期|开始|那时)(?:到|至|直到)?(?:后期|后来|现在|今天|至今|晚年)?",
        r"到今天|到现在|至今|一路上|一路|一直|逐步|逐渐|一步一步|一步步",
        r"(?:不同的?|各个|各|每个)(?:时期|阶段)",
        # 后缀
        r"(?<!生命)的认识|的(?:看见|讲述)|亮光",
        r"这个(?:真理|题目|问题|主题|启示)|这方面|这一点|方面",
        r"有什么|有哪些|有没有什么|有没有|到底|是怎样的?|是怎么样的?|是怎么的?|是如何的?|"
        r"怎么样|怎样|怎么|如何|哪些|什么|是否",
        r"(?:进展|发展)(?:情况|历史|过程|脉络|概况)?",
        # 语气/代词
        r"[吧呢吗啊呀嘛它]",
    )
)
_NOISE_EDGE = re.compile(r"^[的在是对上\s，,、；;：:？?。！!]+|[的在是对上\s，,、；;：:？?。！!]+$")


def strip_noise(text: str) -> str:
    """逐个剥除口语噪声词，剩下的是主题候选；可能为空（整句都是噪声）。"""
    s = (text or "").strip()
    prev = None
    while prev != s:
        prev = s
        for rx in _NOISE:
            s = rx.sub("", s)
        s = _NOISE_EDGE.sub("", s)
    return s


def iter_modifier_stages(topic: str):
    """B 层逐步剥修饰语：每应用一条修饰语（有变化）就产出一个中间主题，
    让调用方在「剥过头」之前先试正向（例如「神圣的启示」不被剥成「神圣」）。
    末尾产出的就是 strip_advance_modifiers 的完整结果。"""
    s = (topic or "").strip()
    seen = {s}
    prev = None
    while prev != s:
        prev = s
        for rx in ADVANCE_TOPIC_MODIFIERS:
            n = rx.sub("", s)
            if n == s:
                continue
            s = n
            c = _DANGLING.sub("", s).strip(_PUNCT_EDGE)
            c = re.sub(r"^的+|的+$", "", c).strip(_PUNCT_EDGE).strip()
            if c and c not in seen:
                seen.add(c)
                yield c
        s = _DANGLING.sub("", s)
        s = s.strip(_PUNCT_EDGE)
        s = re.sub(r"^的+|的+$", "", s).strip(_PUNCT_EDGE)
        s = s.strip()


def match_advance_question(question: str) -> Optional[str]:
    """含「进展」，或收尾位置的「发展」，且抽出非空主题 → 主题；否则 None。"""
    q0 = (question or "").strip()
    if not q0:
        return None
    if "汇集" in q0:
        return None
    has_jinzhan = "进展" in q0
    has_fazhan = "发展" in q0
    if not has_jinzhan and not has_fazhan:
        return None
    # 仅靠「发展」触发时须收尾；有「进展」则不施加此限制
    if has_fazhan and not has_jinzhan and not fazhan_at_terminal(q0):
        return None
    if _ADV_QUESTION_START.match(q0):
        return None
    topic = extract_advance_topic(q0)
    if not topic:
        return None
    if len(topic) > _TOPIC_MAX_LEN:
        if len(topic) > _TOPIC_MAX_RAW:
            return None
        cleaned = strip_noise(strip_question_frame(topic))
        if not cleaned or len(cleaned) > _TOPIC_MAX_LEN:
            return None
    return topic
