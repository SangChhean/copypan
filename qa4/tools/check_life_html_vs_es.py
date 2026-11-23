# -*- coding: utf-8 -*-
"""只读：核对 qa4/data/zhi_shi_html/read_life_v2 与 ES qa4_text_life 内容覆盖。

不写 ES、不改源文件。密码只从环境变量读取，不打印、不落盘。

环境变量:
  QA4_ES_URL       默认 http://127.0.0.1:9202
  QA4_ES_USER      默认 elastic
  QA4_ES_PASSWORD  必填
  QA4_ENV_FILE     可选，注入未设置的 KEY=VALUE（不覆盖已有）

用法:
  python qa4/tools/check_life_html_vs_es.py
  python qa4/tools/check_life_html_vs_es.py --html-dir qa4/data/zhi_shi_html/read_life_v2
  python qa4/tools/check_life_html_vs_es.py --miss-classify
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Optional
from urllib.request import Request, urlopen

_STRIP_FOR_QUOTE = re.compile(r"[\s\u3000\W_]+", re.UNICODE)
_DIV_RE = re.compile(r"<div([^>]*)>(.*?)</div>", re.I | re.S)
_H3_RE = re.compile(r"<h3([^>]*)>(.*?)</h3>", re.I | re.S)
_STYLE_RE = re.compile(r'style\s*=\s*"([^"]*)"', re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_FILE_RE = re.compile(r"^life_(\d+)-(\d+)\.json$")

# 纲目行首编号（NFKC 前在原文上匹配）
_OUTLINE_HEAD_PATTERNS = [
    ("天干大写壹贰…", re.compile(r"^[壹贰叁肆伍陆柒捌玖拾百千〇零貳参]+[　\s]")),
    ("汉字一二十…", re.compile(r"^[一二三四五六七八九十百千]+[　\s]")),
    ("全角数字１２…", re.compile(r"^[０-９]+[　\s]")),
    ("半角数字12…", re.compile(r"^[0-9]+[　\s]")),
    ("字母a/ａ…", re.compile(r"^[a-zａ-ｚ]+[　\s]", re.I)),
    ("括号（一）", re.compile(r"^[（(][一二三四五六七八九十百千]+[)）]")),
]


def norm_for_quote(s: str) -> str:
    """与 pipeline.textutil.norm_for_quote 一致：NFKC + 去空白标点。"""
    s = unicodedata.normalize("NFKC", s or "")
    return _STRIP_FOR_QUOTE.sub("", s)


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip())


def _es_search(url: str, auth: str, index: str, body: dict) -> dict:
    req = Request(
        f"{url.rstrip('/')}/{index}/_search",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
    )
    req.add_header("Authorization", f"Basic {auth}")
    req.add_header("Content-Type", "application/json")
    with urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def strip_tags(html: str) -> str:
    return _TAG_RE.sub("", html or "")


def parse_html_divs(html: str) -> list[dict[str, Any]]:
    """按 <div> 切段；center+bold → 纲目小标题；justify → 正文；其余 other。"""
    segs: list[dict[str, Any]] = []
    for m in _DIV_RE.finditer(html or ""):
        attrs, inner = m.group(1) or "", m.group(2) or ""
        plain = strip_tags(inner).strip()
        if not plain:
            continue
        style = ""
        sm = _STYLE_RE.search(attrs)
        if sm:
            style = sm.group(1).lower().replace(" ", "")
        if "font-weight:bold" in style and "text-align:center" in style:
            kind = "outline"
        elif "text-align:justify" in style:
            kind = "body"
        else:
            kind = "other"
        segs.append({"kind": kind, "text": plain, "norm": norm_for_quote(plain)})
    return segs


def html_titles(html: str) -> tuple[str, str]:
    """前两个 h3：书名、篇题。"""
    titles = []
    for m in _H3_RE.finditer(html or ""):
        titles.append(strip_tags(m.group(2) or "").strip())
        if len(titles) >= 2:
            break
    book = titles[0] if titles else ""
    msg = titles[1] if len(titles) > 1 else ""
    return book, msg


def strip_es_chunk_prefix(
    text: str,
    *,
    book_title: str,
    message_title: str,
    section_title: Optional[str] = None,
) -> str:
    """去掉 ES 块开头的出处前缀。

    规则（按优先级尝试最长匹配，成功则去掉并剥行首空白）：
    1. 「{book_title}　{message_title}　{section_title}」（三者皆非空）
    2. 「{book_title}　{message_title}」
    3. 「{book_title}」
    另接受半角空格分隔的等价形式。
    前缀后常见「\\n\\n」或空白，一律 lstrip。
    """
    t = text or ""
    bt = book_title or ""
    mt = message_title or ""
    st = (section_title or "").strip()
    candidates: list[str] = []
    if bt and mt and st:
        candidates += [f"{bt}\u3000{mt}\u3000{st}", f"{bt} {mt} {st}"]
    if bt and mt:
        candidates += [f"{bt}\u3000{mt}", f"{bt} {mt}"]
    if bt:
        candidates.append(bt)
    for pref in candidates:
        if pref and t.startswith(pref):
            t = t[len(pref) :]
            break
    return t.lstrip("\r\n \t\u3000")


def trailing_int(cid: str) -> int:
    m = re.search(r"(\d+)$", str(cid or ""))
    return int(m.group(1)) if m else 0


def fetch_es_chunks(
    url: str, auth: str, book_title: str, message_number: int
) -> list[dict[str, Any]]:
    body = {
        "size": 5000,
        "query": {
            "bool": {
                "filter": [
                    {"term": {"book_title.keyword": book_title}},
                    {"term": {"message_number": int(message_number)}},
                ]
            }
        },
        "_source": [
            "text",
            "chunk_id",
            "book_title",
            "message_title",
            "section_title",
            "message_number",
        ],
    }
    try:
        resp = _es_search(url, auth, "qa4_text_life", body)
    except Exception:
        body["query"]["bool"]["filter"][0] = {"term": {"book_title": book_title}}
        resp = _es_search(url, auth, "qa4_text_life", body)
    hits = resp.get("hits", {}).get("hits") or []
    hits.sort(
        key=lambda h: trailing_int(
            str((h.get("_source") or {}).get("chunk_id") or h.get("_id") or "")
        )
    )
    return [h.get("_source") or {} for h in hits]


def classify_diff(
    *,
    es_miss_samples: list[str],
    html_miss_samples: list[str],
    es_total: int,
    es_hit: int,
    body_total: int,
    body_hit: int,
) -> list[str]:
    kinds: list[str] = []
    if es_total == 0:
        kinds.append("ES缺篇")
    elif es_hit < es_total:
        kinds.append("ES块未覆盖")
    if body_total and body_hit < body_total:
        kinds.append("HTML正文段未覆盖")
    blob = "\n".join(es_miss_samples + html_miss_samples)
    if re.search(r"[0-9]", blob) and re.search(r"[０-９壹贰叁]|读经", blob):
        pass
    joined_miss = "".join(es_miss_samples)
    if "读经" in joined_miss or any("读经" in x for x in html_miss_samples):
        kinds.append("读经行")
    if re.search(r"[０-９]", "".join(es_miss_samples + html_miss_samples)):
        kinds.append("全半角数字")
    if re.search(r"[壹贰叁肆伍陆柒捌玖拾一二三四五六七八九十]", blob):
        kinds.append("纲目号")
    if es_total and es_hit < es_total and "缺段" not in kinds:
        kinds.append("缺段")
    if body_total and body_hit < body_total:
        kinds.append("多段或未命中正文")
    return kinds or ["其他"]


def is_dujing_only(stripped: str) -> bool:
    """去前缀后是否只剩「读经：…」行（可含经文串，无正文论述）。"""
    t = (stripped or "").strip()
    if not re.match(r"^读[经經]\s*[：:]?", t):
        return False
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    if not lines:
        return False
    # 首行必须是读经；其后若有，不得出现明显论述句
    for ln in lines[1:]:
        if re.search(r"(我们|他们|乃是|所以|就是|可以|应当|需要|看见|说到)", ln):
            return False
        if re.search(r"[。！？].{15,}", ln):
            return False
    return True


def is_outline_only(stripped: str) -> bool:
    """去前缀后是否只是小节/纲目标题行。"""
    t = (stripped or "").strip()
    if not t or "\n" in t:
        return False
    if len(t) > 80:
        return False
    if re.match(r"^读[经經]", t):
        return False
    for _, rx in _OUTLINE_HEAD_PATTERNS:
        if rx.search(t):
            return True
    # 短标题无句号、无论述
    if len(t) <= 40 and not re.search(r"[。！？]", t):
        if not re.search(r"(我们|他们|乃是|所以)", t):
            return True
    return False


def classify_miss_chunk(stripped: str) -> str:
    """互斥优先：(a) 读经行 → (b) 纲目行 → (c) 含正文。"""
    if is_dujing_only(stripped):
        return "a_读经行"
    if is_outline_only(stripped):
        return "b_纲目行"
    return "c_含正文"


def longest_common_substr_len(needle: str, hay: str) -> int:
    """needle 与 hay 的最长公共子串长度（连续）。对 needle 长度二分 + 子串 in。"""
    n = len(needle or "")
    if n == 0 or not hay:
        return 0
    if needle in hay:
        return n
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        ok = False
        # 步长：长 needle 时略跳，加速
        step = 1 if n < 400 else max(1, mid // 40)
        for i in range(0, n - mid + 1, step):
            if needle[i : i + mid] in hay:
                ok = True
                break
        if not ok and step > 1:
            for i in range(n - mid + 1):
                if needle[i : i + mid] in hay:
                    ok = True
                    break
        if ok:
            lo = mid
        else:
            hi = mid - 1
    return lo


def _html_window_for_norm_hit(html_plain: str, hit_norm: str, *, width: int = 150) -> str:
    """把 norm 命中子串映回 html_plain 附近窗口。"""
    if not hit_norm or not html_plain:
        return ""
    # 建 html 下标 → norm 下标映射，找 hit 起点
    mapping: list[int] = []
    buf: list[str] = []
    for i, ch in enumerate(html_plain):
        n = norm_for_quote(ch)
        if not n:
            continue
        for _ in n:
            mapping.append(i)
            buf.append(n)
    joined = "".join(buf)
    pos = joined.find(hit_norm)
    if pos < 0 or pos >= len(mapping):
        return ""
    center = mapping[pos]
    a = max(0, center - width // 2)
    b = min(len(html_plain), a + width + 40)
    return re.sub(r"\s+", " ", html_plain[a:b]).strip()[:width]


def locate_approx(
    html_norm: str,
    es_stripped: str,
    *,
    ratio: float = 0.8,
    html_plain: str = "",
    want_snippet: bool = False,
) -> tuple[str, str, float]:
    """在 HTML 纯文本中定位近似段。返回 (类别, html片段, lcs_ratio)。

    - LCS/块长 ≥ ratio → 措辞不同但有对应
    - LCS/块长 < 0.3 → HTML里缺这段
    - 其余 → 找不到对应
    """
    hn = html_norm
    en = norm_for_quote(es_stripped)
    if not en:
        return "找不到对应", "", 0.0
    lcs = longest_common_substr_len(en, hn)
    r = lcs / len(en) if en else 0.0
    snippet = ""
    if want_snippet and lcs > 0 and html_plain:
        hit = None
        step = 1 if len(en) < 400 else max(1, lcs // 40)
        for i in range(0, len(en) - lcs + 1, step):
            sub = en[i : i + lcs]
            if sub in hn:
                hit = sub
                break
        if hit is None:
            for i in range(len(en) - lcs + 1):
                sub = en[i : i + lcs]
                if sub in hn:
                    hit = sub
                    break
        if hit:
            anchor = hit[: min(40, len(hit))]
            snippet = _html_window_for_norm_hit(html_plain, anchor, width=150)
    if r >= ratio:
        return "措辞不同但有对应", snippet, r
    if r < 0.3:
        return "HTML里缺这段", snippet, r
    return "找不到对应", snippet, r


def run_miss_classify(
    *,
    html_dir: Path,
    es_url: str,
    auth: str,
    limit: int,
) -> int:
    files = sorted(html_dir.glob("life_*.json"), key=lambda p: p.name)
    if limit and limit > 0:
        files = files[:limit]
    bid_book: dict[str, str] = {}
    for f in html_dir.glob("life_*-1.json"):
        m = _FILE_RE.match(f.name)
        if not m:
            continue
        book, _ = html_titles(f.read_text(encoding="utf-8"))
        if book:
            bid_book[m.group(1)] = book

    def canon_book(t: str) -> str:
        return "雅歌生命读经" if t == "雅歌书生命读经" else t

    # (a)(b)(c) 计数与字符数（去前缀后原文长度）
    cat_n = Counter()
    cat_chars = Counter()
    # (c) 子类
    c_sub_n = Counter()
    c_samples: dict[str, list[dict[str, Any]]] = defaultdict(list)
    # 指定篇举例缓存
    want_examples = {
        ("创世记生命读经", 1),
        ("创世记生命读经", 100),
        ("创世记生命读经", 104),
    }
    example_c: dict[tuple[str, int], dict[str, Any]] = {}
    html_only_song: Optional[dict[str, Any]] = None
    missing_msg_keys: set[tuple[str, int]] = set()

    n_files = len(files)
    miss_total = 0
    for i, fpath in enumerate(files, 1):
        m = _FILE_RE.match(fpath.name)
        if not m:
            continue
        bid, msg_no = m.group(1), int(m.group(2))
        html = fpath.read_text(encoding="utf-8")
        book_h3, msg_h3 = html_titles(html)
        book = canon_book(book_h3 or bid_book.get(bid) or "")
        html_plain = strip_tags(html)
        html_full_norm = norm_for_quote(html_plain)
        segs = parse_html_divs(html)
        body_segs = [s for s in segs if s["kind"] == "body" and s["norm"]]

        chunks = fetch_es_chunks(es_url, auth, book, msg_no)
        es_join_parts: list[str] = []
        for ch in chunks:
            stripped = strip_es_chunk_prefix(
                ch.get("text") or "",
                book_title=str(ch.get("book_title") or book),
                message_title=str(ch.get("message_title") or msg_h3 or ""),
                section_title=ch.get("section_title"),
            )
            nrm = norm_for_quote(stripped)
            es_join_parts.append(nrm)
            if not nrm or nrm in html_full_norm:
                continue
            miss_total += 1
            kind = classify_miss_chunk(stripped)
            cat_n[kind] += 1
            cat_chars[kind] += len(stripped)
            if kind == "c_含正文":
                key = (book, msg_no)
                # 仅创世记指定篇样例建 HTML 窗口
                label, snip, ratio = locate_approx(
                    html_full_norm,
                    stripped,
                    html_plain=html_plain,
                    want_snippet=(key in want_examples and key not in example_c),
                )
                c_sub_n[label] += 1
                if label == "HTML里缺这段":
                    missing_msg_keys.add((book, msg_no))
                rec = {
                    "book": book,
                    "message_number": msg_no,
                    "es": stripped[:150],
                    "html": snip[:150],
                    "ratio": round(ratio, 3),
                    "section_title": ch.get("section_title"),
                }
                if len(c_samples[label]) < 5:
                    c_samples[label].append(rec)
                if key in want_examples and key not in example_c:
                    example_c[key] = rec

        # 雅歌第1篇 HTML 有 ES 无
        if book == "雅歌生命读经" and msg_no == 1 and html_only_song is None:
            es_join = "".join(es_join_parts)
            for s in body_segs:
                if s["norm"] and s["norm"] not in es_join:
                    # ES 侧贴开篇附近
                    es_head = ""
                    if chunks:
                        es_head = strip_es_chunk_prefix(
                            chunks[0].get("text") or "",
                            book_title=str(chunks[0].get("book_title") or book),
                            message_title=str(chunks[0].get("message_title") or msg_h3 or ""),
                            section_title=chunks[0].get("section_title"),
                        )[:100]
                    html_only_song = {
                        "html": s["text"][:100],
                        "es": es_head,
                    }
                    break

        if i % 100 == 0 or i == n_files:
            print(f"… miss-classify {i}/{n_files}", flush=True)

    print("\n=== 未覆盖 ES 块分类（互斥）===")
    print(f"未覆盖块总数={miss_total}")
    for k in ("a_读经行", "b_纲目行", "c_含正文"):
        print(f"{k}: 块数={cat_n[k]} 字符数={cat_chars[k]}")

    print("\n=== (c) 含正文 × HTML 近似 ===")
    for k in ("HTML里缺这段", "措辞不同但有对应", "找不到对应"):
        print(f"{k}: {c_sub_n[k]}")

    print("\n=== 创世记第1/100/104篇各一 (c) 例 ===")
    for key in sorted(want_examples, key=lambda x: x[1]):
        rec = example_c.get(key)
        if not rec:
            print(f"- {key[0]} 第{key[1]}篇：本跑次无 (c) 未覆盖块或未采到")
            continue
        print(f"- {key[0]} 第{key[1]}篇 ratio={rec['ratio']} section={rec.get('section_title')}")
        print(f"  ES: {rec['es']}")
        print(f"  HTML: {rec['html']}")

    print("\n=== 雅歌第1篇 HTML有ES无 ===")
    if html_only_song:
        print(f"HTML: {html_only_song['html']}")
        print(f"ES:   {html_only_song['es']}")
    else:
        print("未找到 HTML 独有正文段")

    print("\n=== 一句话结论 ===")
    miss_msgs = len(missing_msg_keys)
    c_n = cat_n["c_含正文"]
    lack = c_sub_n["HTML里缺这段"]
    close = c_sub_n["措辞不同但有对应"]
    weak = c_sub_n["找不到对应"]
    print(
        f"未覆盖以「含正文」为主（{c_n}块）；其中 HTML 明显缺段 {lack} 块"
        f"（涉及 {miss_msgs} 篇），措辞不同但可对应 {close} 块，弱/无对应 {weak} 块；"
        f"另有读经行 {cat_n['a_读经行']}、纲目行 {cat_n['b_纲目行']}。"
        + (
            " 总体：HTML 相对 ES 存在缺段（不只是格式差）。"
            if lack > close
            else " 总体：多为措辞/切分差异，缺段为次。"
        )
    )
    if missing_msg_keys and miss_msgs <= 40:
        print("缺段涉及篇：" + "；".join(f"{b}第{n}篇" for b, n in sorted(missing_msg_keys)[:40]))
    elif miss_msgs > 40:
        print(f"缺段涉及篇数={miss_msgs}（过多不逐列）")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="核对 read_life_v2 HTML 与 qa4_text_life")
    ap.add_argument(
        "--html-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "data" / "zhi_shi_html" / "read_life_v2",
    )
    ap.add_argument("--limit", type=int, default=0, help="仅处理前 N 篇（调试用，0=全部）")
    ap.add_argument(
        "--miss-classify",
        action="store_true",
        help="量化未覆盖 ES 块：读经行/纲目行/含正文，并对含正文做 HTML 近似定位",
    )
    args = ap.parse_args()

    env_file = os.environ.get("QA4_ENV_FILE") or str(
        Path(__file__).resolve().parents[1] / "backend" / ".env"
    )
    _load_env_file(Path(env_file))

    es_url = (os.environ.get("QA4_ES_URL") or "http://127.0.0.1:9202").rstrip("/")
    es_user = os.environ.get("QA4_ES_USER") or "elastic"
    es_password = os.environ.get("QA4_ES_PASSWORD") or ""
    if not es_password:
        print("缺少 QA4_ES_PASSWORD", file=sys.stderr)
        return 2

    import base64

    auth = base64.b64encode(f"{es_user}:{es_password}".encode()).decode()

    html_dir: Path = args.html_dir
    if not html_dir.is_dir():
        print(f"无 HTML 目录: {html_dir}", file=sys.stderr)
        return 2
    if args.miss_classify:
        return run_miss_classify(
            html_dir=html_dir,
            es_url=es_url,
            auth=auth,
            limit=args.limit,
        )

    files = sorted(html_dir.glob("life_*.json"), key=lambda p: p.name)
    if args.limit and args.limit > 0:
        files = files[: args.limit]
    if not files:
        print(f"无 HTML 文件: {html_dir}", file=sys.stderr)
        return 2

    # 书号 → 书名（取各书第 1 篇 h3）
    bid_book: dict[str, str] = {}
    for f in html_dir.glob("life_*-1.json"):
        m = _FILE_RE.match(f.name)
        if not m:
            continue
        html = f.read_text(encoding="utf-8")
        book, _ = html_titles(html)
        if book:
            bid_book[m.group(1)] = book

    def canon_book(t: str) -> str:
        return "雅歌生命读经" if t == "雅歌书生命读经" else t

    total_es = total_es_hit = 0
    total_body = total_body_hit = 0
    both_ok = 0
    diff_rows: list[dict[str, Any]] = []

    outline_n = body_n = other_n = 0
    outline_kind_examples: dict[str, list[str]] = defaultdict(list)

    n_files = len(files)
    for i, fpath in enumerate(files, 1):
        m = _FILE_RE.match(fpath.name)
        if not m:
            continue
        bid, msg_no = m.group(1), int(m.group(2))
        html = fpath.read_text(encoding="utf-8")
        book_h3, msg_h3 = html_titles(html)
        book = canon_book(book_h3 or bid_book.get(bid) or "")
        segs = parse_html_divs(html)
        for s in segs:
            if s["kind"] == "outline":
                outline_n += 1
                raw = s["text"]
                for label, rx in _OUTLINE_HEAD_PATTERNS:
                    if rx.search(raw):
                        if len(outline_kind_examples[label]) < 3:
                            outline_kind_examples[label].append(raw[:60])
                        break
                else:
                    if len(outline_kind_examples["其他行首"]) < 3:
                        outline_kind_examples["其他行首"].append(raw[:60])
            elif s["kind"] == "body":
                body_n += 1
            else:
                other_n += 1

        html_full_norm = norm_for_quote(strip_tags(html))
        body_segs = [s for s in segs if s["kind"] == "body" and s["norm"]]

        chunks = fetch_es_chunks(es_url, auth, book, msg_no)
        es_norms: list[str] = []
        es_raw_stripped: list[str] = []
        for ch in chunks:
            stripped = strip_es_chunk_prefix(
                ch.get("text") or "",
                book_title=str(ch.get("book_title") or book),
                message_title=str(ch.get("message_title") or msg_h3 or ""),
                section_title=ch.get("section_title"),
            )
            es_raw_stripped.append(stripped)
            es_norms.append(norm_for_quote(stripped))

        es_join_norm = "".join(es_norms)
        es_hit = sum(1 for n in es_norms if n and n in html_full_norm)
        body_hit = sum(1 for s in body_segs if s["norm"] in es_join_norm)

        total_es += len(es_norms)
        total_es_hit += es_hit
        total_body += len(body_segs)
        total_body_hit += body_hit

        es_ok = len(es_norms) > 0 and es_hit == len(es_norms)
        body_ok = (not body_segs) or body_hit == len(body_segs)
        if es_ok and body_ok:
            both_ok += 1
        else:
            es_miss = [es_raw_stripped[j][:60] for j, n in enumerate(es_norms) if n and n not in html_full_norm][:5]
            html_miss = [s["text"][:60] for s in body_segs if s["norm"] not in es_join_norm][:5]
            kinds = classify_diff(
                es_miss_samples=es_miss,
                html_miss_samples=html_miss,
                es_total=len(es_norms),
                es_hit=es_hit,
                body_total=len(body_segs),
                body_hit=body_hit,
            )
            if len(diff_rows) < 200:
                diff_rows.append(
                    {
                        "book": book,
                        "message_number": msg_no,
                        "file": fpath.name,
                        "es_total": len(es_norms),
                        "es_hit": es_hit,
                        "body_total": len(body_segs),
                        "body_hit": body_hit,
                        "kinds": kinds,
                        "es_miss": es_miss[:3],
                        "html_miss": html_miss[:3],
                    }
                )

        if i % 100 == 0 or i == n_files:
            print(f"… {i}/{n_files}", flush=True)

    # ---- 报告 ----
    print("\n=== 复制后目录（工具侧）===")
    print(f"html_dir={html_dir}")
    print(f"files_processed={n_files}")

    print("\n=== 前缀剥离规则 ===")
    print(
        "ES 每块 text 常见前缀：{book_title}　{message_title}[　{section_title}]\\n\\n{正文}。\n"
        "剥离顺序（最长优先）：\n"
        "  1) book_title＋全角空格＋message_title＋全角空格＋section_title（若 section_title 非空）\n"
        "  2) book_title＋全角空格＋message_title\n"
        "  3) book_title\n"
        "  另接受半角空格分隔的等价形式；去掉前缀后 lstrip 空白/换行/全角空格。"
    )

    print("\n=== HTML div 统计（全书）===")
    print(f"纲目小标题_div={outline_n}")
    print(f"正文_div={body_n}")
    print(f"其他_div={other_n}")
    print("纲目行首编号种类举例：")
    for label, exs in outline_kind_examples.items():
        print(f"  [{label}]")
        for e in exs:
            print(f"    - {e}")

    print("\n=== 覆盖率统计 ===")
    print(
        f"ES块覆盖率={total_es_hit}/{total_es}"
        + (f" ({total_es_hit / total_es:.4%})" if total_es else "")
    )
    print(
        f"HTML正文段覆盖率={total_body_hit}/{total_body}"
        + (f" ({total_body_hit / total_body:.4%})" if total_body else "")
    )
    print(f"两边都100%的篇数={both_ok}/{n_files}")

    print("\n=== 有差异的篇（前 10）===")
    for row in diff_rows[:10]:
        print(
            f"- {row['book']} 第{row['message_number']}篇 "
            f"ES {row['es_hit']}/{row['es_total']} 正文 {row['body_hit']}/{row['body_total']} "
            f"类型={','.join(row['kinds'])}"
        )

    # 按类型举例
    print("\n=== 差异类型举例（每类最多 3）===")
    by_kind: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in diff_rows:
        for k in row["kinds"]:
            if len(by_kind[k]) < 3:
                by_kind[k].append(row)
    for k, rows in by_kind.items():
        print(f"[{k}]")
        for row in rows:
            sample = (row["es_miss"] or row["html_miss"] or [""])[0]
            print(
                f"  - {row['book']} 第{row['message_number']}篇：{sample[:60]}"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
