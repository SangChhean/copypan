# -*- coding: utf-8 -*-
"""语义书名检索探针（实验，不改 run / candidates）。

对倪李 980 本书做 A/B/C 文本、对 83 个 title 做 Q1/Q2，
用仓库现有 EmbeddingClient（qwen/qwen3-embedding-8b，1024 维）嵌入，
按 semantic_pairs.csv 与噪音题报告排名，写入 qa4/notes/survey_semantic_books.md。

环境变量（与 qa4/backend/core/embedding_client.py 一致）：
  QA4_EMBED_BASE_URL   例 https://openrouter.ai/api/v1
  QA4_EMBED_API_KEY    密钥（本脚本不读 .env、不打印密钥）
  QA4_EMBED_MODEL      默认 qwen/qwen3-embedding-8b

用法：
  python qa4/tools/_diag_semantic_books.py --estimate-only
  python qa4/tools/_diag_semantic_books.py
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import math
import os
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_TOOLS = Path(__file__).resolve().parent
_QA4 = _TOOLS.parent
_BACKEND = _QA4 / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from collection.title_strip import strip_fixed_title_words  # noqa: E402
from core.embedding_client import (  # noqa: E402
    EMBED_DIMS,
    EmbeddingClient,
    EmbeddingError,
    cosine,
)
import build_advance_books as bab  # noqa: E402

COLLECTION_CATALOG = _QA4 / "data" / "collection" / "collection_catalog.jsonl"
KEYWORDS_CSV = _QA4 / "data" / "advance_books" / "keywords_by_title.csv"
PAIRS_CSV = _QA4 / "data" / "advance_books" / "semantic_pairs.csv"
CANDIDATES_TXT = _QA4 / "data" / "advance_books" / "candidates_txt"
EMB_DIR = _QA4 / "data" / "advance_books" / "embeddings"
NOTE_PATH = _QA4 / "notes" / "survey_semantic_books.md"
READING_DATA = _QA4 / "data"

DEFAULT_MODEL = "qwen/qwen3-embedding-8b"
DEFAULT_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_BATCH = 32
# OpenRouter qwen3-embedding-8b 公开标价口径（与 hymns 报告一致）【待核实】
USD_PER_MTOK = 0.01
# 估 token：chars/1.5；校准 ×1.155（既有 trial）
TOKEN_CHARS = 1.5
TOKEN_CALIB = 1.155

BOOK_VARIANTS = ("A", "B", "C")
QUERY_VARIANTS = ("Q1", "Q2")
COMBOS = [(b, q) for b in BOOK_VARIANTS for q in QUERY_VARIANTS]

FOCUS_TITLE = "读经之路"
NOISE_TITLES = ("召会生活", "神的经纶", "基督的丰满", "属灵的争战", "祷告")


@dataclass
class BookTexts:
    book_title: str
    kind: str
    A: str
    B: str
    C: str
    n_msgs: int
    note_chars: int


@dataclass
class TitleTexts:
    title: str
    Q1: str
    Q2: str
    synonym_raw: str
    names_raw: str


@dataclass
class EmbedStats:
    model: str
    dims: int
    batch_size: int
    unique_texts: int
    cache_hits: int = 0
    api_calls: int = 0
    api_texts: int = 0
    total_chars: int = 0


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def estimate_tokens(chars: int) -> tuple[int, int]:
    raw = int(chars / TOKEN_CHARS) if chars else 0
    cal = int(raw * TOKEN_CALIB)
    return raw, cal


def estimate_usd(calib_tokens: int) -> float:
    return calib_tokens / 1_000_000 * USD_PER_MTOK


def clean_q2_parts(*parts: str) -> str:
    """去掉 +/＋/、，用空格连接，压空白。"""
    chunks: list[str] = []
    for p in parts:
        s = str(p or "")
        s = s.replace("+", " ").replace("＋", " ").replace("、", " ")
        s = re.sub(r"\s+", " ", s).strip()
        if s:
            chunks.append(s)
    # 再拼一次，去掉重复空段
    return " ".join(chunks)


def load_books() -> list[BookTexts]:
    rows = bab.load_ni_li_rows(COLLECTION_CATALOG)
    by_book: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    order: list[tuple[str, str]] = []
    for r in rows:
        key = (str(r.get("kind") or ""), str(r.get("book_title") or ""))
        if key not in by_book:
            order.append(key)
        by_book[key].append(r)

    out: list[BookTexts] = []
    for key in order:
        kind, bt = key
        msgs = by_book[key]
        a = strip_fixed_title_words(bt)
        titles = [str(m.get("message_title") or "").strip() for m in msgs]
        titles = [t for t in titles if t]
        joined = "；".join(titles)
        b_full = f"{a}；{joined}" if joined else a
        b = b_full[:500]
        notes = bab.build_book_notes(msgs, data_dir=READING_DATA)
        note_body = "".join(n.txt_body for n in notes)
        note_head = note_body[:200]
        c = b if not note_head else (b + note_head)  # B 已截断；再接说明前 200 字
        # C = B＋说明前 200；若无说明则同 B
        out.append(
            BookTexts(
                book_title=bt,
                kind=kind,
                A=a,
                B=b,
                C=c,
                n_msgs=len(msgs),
                note_chars=len(note_body),
            )
        )
    return out


def load_titles() -> list[TitleTexts]:
    rows = bab.load_keywords_by_title(KEYWORDS_CSV)
    out: list[TitleTexts] = []
    for r in rows:
        title = str(r.get("title") or "").strip()
        syn = str(r.get("同义词_raw") or "").strip()
        names = str(r.get("对应name") or "").strip()
        out.append(
            TitleTexts(
                title=title,
                Q1=title,
                Q2=clean_q2_parts(title, syn, names),
                synonym_raw=syn,
                names_raw=names,
            )
        )
    return out


def load_pairs(path: Path = PAIRS_CSV) -> list[tuple[str, str]]:
    if not path.is_file():
        raise SystemExit(f"缺少 {path}")
    pairs: list[tuple[str, str]] = []
    with path.open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            q = str(row.get("题目") or "").strip()
            bt = str(row.get("应命中书名") or "").strip()
            if q and bt:
                pairs.append((q, bt))
    return pairs


def find_candidate_txt(title: str) -> Optional[Path]:
    """candidates_txt 下「序号. 题目.txt」；只读，不改。"""
    if not CANDIDATES_TXT.is_dir():
        return None
    # 精确后缀匹配
    for p in CANDIDATES_TXT.glob("*.txt"):
        # 「12. 题目.txt」
        name = p.name
        if name.endswith(f". {title}.txt") or name == f"{title}.txt":
            return p
    # 宽松：文件名含题目
    for p in CANDIDATES_TXT.glob("*.txt"):
        if title in p.stem:
            return p
    return None


def literal_hit_book(title: str, book_title: str) -> bool:
    """字面检索是否命中：candidates_txt 对应文件是否出现该书名（完整或片段）。"""
    path = find_candidate_txt(title)
    if path is None or not path.is_file():
        return False
    text = path.read_text(encoding="utf-8-sig")
    return book_title in text


def match_books_by_needle(books: list[BookTexts], needle: str) -> list[BookTexts]:
    n = needle.strip()
    if not n:
        return []
    return [b for b in books if n in b.book_title]


class EmbeddingCache:
    def __init__(self, root: Path, *, model: str, dims: int) -> None:
        self.root = root
        self.model = model
        self.dims = dims
        self.root.mkdir(parents=True, exist_ok=True)
        self.hits = 0
        self.misses = 0

    def _path(self, text: str) -> Path:
        return self.root / f"{_sha(text)}.json"

    def get(self, text: str) -> Optional[list[float]]:
        p = self._path(text)
        if not p.is_file():
            self.misses += 1
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self.misses += 1
            return None
        if data.get("model") != self.model or int(data.get("dims") or 0) != self.dims:
            self.misses += 1
            return None
        vec = data.get("vec")
        if not isinstance(vec, list) or len(vec) != self.dims:
            self.misses += 1
            return None
        self.hits += 1
        return [float(x) for x in vec]

    def put(self, text: str, vec: list[float]) -> None:
        p = self._path(text)
        payload = {
            "sha256": _sha(text),
            "model": self.model,
            "dims": self.dims,
            "chars": len(text),
            "vec": vec,
        }
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def make_client() -> EmbeddingClient:
    base = (os.environ.get("QA4_EMBED_BASE_URL") or "").strip() or DEFAULT_BASE_URL
    key = (os.environ.get("QA4_EMBED_API_KEY") or "").strip()
    model = (os.environ.get("QA4_EMBED_MODEL") or "").strip() or DEFAULT_MODEL
    return EmbeddingClient(base, key, model, dims=EMBED_DIMS, timeout_s=120.0)


async def embed_all(
    texts: list[str],
    *,
    client: EmbeddingClient,
    cache: EmbeddingCache,
    batch_size: int,
    estimate_only: bool,
) -> tuple[dict[str, list[float]], EmbedStats]:
    # 去重保序
    unique: list[str] = []
    seen: set[str] = set()
    for t in texts:
        if t not in seen:
            seen.add(t)
            unique.append(t)

    stats = EmbedStats(
        model=client.model,
        dims=client.dims,
        batch_size=batch_size,
        unique_texts=len(unique),
        total_chars=sum(len(t) for t in unique),
    )
    out: dict[str, list[float]] = {}
    missing: list[str] = []
    for t in unique:
        cached = cache.get(t)
        if cached is not None:
            out[t] = cached
            stats.cache_hits += 1
        else:
            missing.append(t)

    if estimate_only:
        return out, stats

    if missing and not client.configured:
        raise SystemExit(
            "嵌入未配置：请设置 QA4_EMBED_API_KEY（及可选 QA4_EMBED_BASE_URL / QA4_EMBED_MODEL）。"
            "本脚本不读 .env。"
        )

    for i in range(0, len(missing), batch_size):
        batch = missing[i : i + batch_size]
        vecs = await client.embed(batch)
        stats.api_calls += 1
        stats.api_texts += len(batch)
        for t, v in zip(batch, vecs):
            cache.put(t, v)
            out[t] = v
        print(f"  embed batch {i // batch_size + 1}: {len(batch)} texts", flush=True)

    return out, stats


def book_text(b: BookTexts, variant: str) -> str:
    return getattr(b, variant)


def title_text(t: TitleTexts, variant: str) -> str:
    return getattr(t, variant)


def rank_books(
    query_vec: list[float],
    books: list[BookTexts],
    book_variant: str,
    vecs: dict[str, list[float]],
) -> list[tuple[BookTexts, float, int]]:
    scored: list[tuple[BookTexts, float]] = []
    for b in books:
        t = book_text(b, book_variant)
        v = vecs.get(t)
        if v is None:
            continue
        scored.append((b, cosine(query_vec, v)))
    scored.sort(key=lambda x: (-x[1], x[0].book_title))
    return [(b, s, i) for i, (b, s) in enumerate(scored, start=1)]


def md_escape(s: str) -> str:
    return s.replace("|", "\\|")


def write_note(
    *,
    books: list[BookTexts],
    titles: list[TitleTexts],
    pairs: list[tuple[str, str]],
    vecs: dict[str, list[float]],
    stats: EmbedStats,
    estimate_only: bool,
) -> None:
    by_title = {t.title: t for t in titles}
    lines: list[str] = []
    lines.append("# 语义书名检索探针（向量 vs 字面）")
    lines.append("")
    lines.append(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}。")
    lines.append("探针：`qa4/tools/_diag_semantic_books.py`。")
    lines.append("已知答案：`qa4/data/advance_books/semantic_pairs.csv`。")
    lines.append("向量缓存：`qa4/data/advance_books/embeddings/`（按文本 sha256；不进 git：`qa4/data/`）。")
    lines.append("只读 `candidates_txt/` 判断字面命中；**不改** run 输出与 `candidates/`。")
    lines.append("")
    lines.append("## 0. 模型与配置")
    lines.append("")
    lines.append("| 项 | 值 |")
    lines.append("|----|----|")
    lines.append(f"| 模型 | `{stats.model}`（【待核实】与索引一致） |")
    lines.append(f"| 维度 | {stats.dims} |")
    lines.append(f"| 批大小 | {stats.batch_size} |")
    lines.append("| 环境变量 | `QA4_EMBED_BASE_URL` / `QA4_EMBED_API_KEY` / `QA4_EMBED_MODEL` |")
    lines.append("| 默认 Base URL | `https://openrouter.ai/api/v1`（若未设 BASE_URL） |")
    lines.append("| 复用代码 | `qa4/backend/core/embedding_client.py` |")
    lines.append("")
    lines.append("### 文本定义")
    lines.append("")
    lines.append("- 书 **A**：`strip_fixed_title_words(书名)`")
    lines.append("- 书 **B**：A＋全部篇题（`；` 连接），总长截断 500 字")
    lines.append("- 书 **C**：B＋说明正文前 200 字（无说明则同 B）")
    lines.append("- 题 **Q1**：题目")
    lines.append("- 题 **Q2**：题目＋同义词＋对应 name（去掉 `+`/`＋`/`、`，空格连接）")
    lines.append("")
    lines.append(f"书数={len(books)}（倪李），题目数={len(titles)}。")
    if estimate_only:
        lines.append("")
        lines.append("> **本次为 `--estimate-only`**：未调用嵌入 API，下列排名区为空；费用仅为估算。")
    lines.append("")

    # --- pairs ---
    lines.append("## 1. semantic_pairs 各组合排名")
    lines.append("")
    for q_title, needle in pairs:
        tt = by_title.get(q_title)
        matched = match_books_by_needle(books, needle)
        lines.append(f"### 题目「{q_title}」→ 应命中含「{needle}」")
        lines.append("")
        if tt is None:
            lines.append("（keywords_by_title.csv 中无此题目）")
            lines.append("")
            continue
        if not matched:
            lines.append("（980 本书中无书名包含该片段）")
            lines.append("")
            continue
        lines.append(f"匹配到 {len(matched)} 本：")
        for b in matched:
            lit = literal_hit_book(q_title, b.book_title)
            lines.append(f"- `{b.book_title}`；字面命中={'是' if lit else '否'}")
        lines.append("")
        lines.append("| 组合 | 书名 | 分数 | 排名(/980) | 字面命中 |")
        lines.append("|------|------|------|------------|----------|")
        if estimate_only or not vecs:
            for bv, qv in COMBOS:
                for b in matched:
                    lit = "是" if literal_hit_book(q_title, b.book_title) else "否"
                    lines.append(
                        f"| {bv}×{qv} | {md_escape(b.book_title)} | — | — | {lit} |"
                    )
        else:
            for bv, qv in COMBOS:
                qvec = vecs.get(title_text(tt, qv))
                if qvec is None:
                    continue
                ranked = rank_books(qvec, books, bv, vecs)
                rank_map = {b.book_title: (score, rank) for b, score, rank in ranked}
                for b in matched:
                    score, rank = rank_map.get(b.book_title, (float("nan"), -1))
                    lit = "是" if literal_hit_book(q_title, b.book_title) else "否"
                    lines.append(
                        f"| {bv}×{qv} | {md_escape(b.book_title)} | {score:.4f} | {rank} | {lit} |"
                    )
        lines.append("")

    # --- focus top20 ---
    lines.append(f"## 2. 「{FOCUS_TITLE}」六种组合 Top 20")
    lines.append("")
    tt = by_title.get(FOCUS_TITLE)
    if tt is None:
        lines.append("（无此题目）")
    elif estimate_only or not vecs:
        lines.append("（estimate-only / 无向量，略）")
    else:
        for bv, qv in COMBOS:
            lines.append(f"### {bv}×{qv}")
            lines.append("")
            lines.append("| 排名 | 书名 | 分数 | 字面命中 |")
            lines.append("|------|------|------|----------|")
            qvec = vecs[title_text(tt, qv)]
            ranked = rank_books(qvec, books, bv, vecs)[:20]
            for b, score, rank in ranked:
                lit = "是" if literal_hit_book(FOCUS_TITLE, b.book_title) else "否"
                lines.append(
                    f"| {rank} | {md_escape(b.book_title)} | {score:.4f} | {lit} |"
                )
            lines.append("")

    # --- noise ---
    lines.append("## 3. 噪音题（B×Q2，Top 15）")
    lines.append("")
    for noise in NOISE_TITLES:
        lines.append(f"### {noise}")
        lines.append("")
        nt = by_title.get(noise)
        if nt is None:
            lines.append("（keywords 中无此题）")
            lines.append("")
            continue
        if estimate_only or not vecs:
            lines.append("（estimate-only / 无向量，略）")
            lines.append("")
            continue
        qvec = vecs[title_text(nt, "Q2")]
        ranked = rank_books(qvec, books, "B", vecs)[:15]
        scores = [s for _, s, _ in ranked]
        lines.append("| 排名 | 书名 | 分数 | 字面命中 |")
        lines.append("|------|------|------|----------|")
        lit_ranks: list[int] = []
        for b, score, rank in ranked:
            lit = literal_hit_book(noise, b.book_title)
            if lit:
                lit_ranks.append(rank)
            lines.append(
                f"| {rank} | {md_escape(b.book_title)} | {score:.4f} | {'是' if lit else '否'} |"
            )
        lines.append("")
        if scores:
            lines.append(
                f"- Top15 分数：max={max(scores):.4f}，min={min(scores):.4f}"
            )
        # 字面命中书在全库向量排名中的位置
        all_ranked = rank_books(qvec, books, "B", vecs)
        lit_in_corpus: list[tuple[str, int, float]] = []
        for b, score, rank in all_ranked:
            if literal_hit_book(noise, b.book_title):
                lit_in_corpus.append((b.book_title, rank, score))
        lines.append(f"- 字面命中书总数（candidates_txt）：{len(lit_in_corpus)}")
        if lit_in_corpus:
            ranks_only = [r for _, r, _ in lit_in_corpus]
            lines.append(
                f"- 字面命中书的向量排名分布：min={min(ranks_only)}，"
                f"median={sorted(ranks_only)[len(ranks_only)//2]}，max={max(ranks_only)}"
            )
            show = lit_in_corpus[:20]
            lines.append("- 字面命中书向量排名（最多列 20）：")
            for bt, r, s in show:
                lines.append(f"  - #{r} {bt}（{s:.4f}）")
        # Top15 内字面命中
        lines.append(f"- Top15 内字面命中条数：{len(lit_ranks)}；排名={lit_ranks or '（无）'}")
        lines.append("")

    # --- cost ---
    raw_tok, cal_tok = estimate_tokens(stats.total_chars)
    usd = estimate_usd(cal_tok)
    lines.append("## 4. 嵌入用量与费用估算")
    lines.append("")
    lines.append(f"- 本次唯一文本条数：**{stats.unique_texts}**")
    lines.append(f"- 缓存命中：{stats.cache_hits}；本跑 API 批次数：{stats.api_calls}；本跑新嵌入条数：{stats.api_texts}")
    lines.append(f"- 唯一文本总字符：{stats.total_chars}")
    lines.append(f"- 估 token（chars/{TOKEN_CHARS}）：{raw_tok}；校准 ×{TOKEN_CALIB}：{cal_tok}")
    lines.append(
        f"- 估费用（校准 token × ${USD_PER_MTOK}/百万）：**~${usd:.6f}**（全量唯一文本口径；已缓存则实际更低）"
    )
    lines.append(f"- 模型：`{stats.model}`；维度：{stats.dims}；批大小：{stats.batch_size}")
    lines.append("")
    lines.append("## 5. 运行命令（PowerShell）")
    lines.append("")
    lines.append("```powershell")
    lines.append('$env:QA4_EMBED_BASE_URL = "https://openrouter.ai/api/v1"')
    lines.append('$env:QA4_EMBED_API_KEY = "在这里输入你的密钥"')
    lines.append('$env:QA4_EMBED_MODEL = "qwen/qwen3-embedding-8b"')
    lines.append("Set-Location G:\\copypan")
    lines.append("& G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe qa4\\tools\\_diag_semantic_books.py")
    lines.append("```")
    lines.append("")
    lines.append("仅估算、不调 API：")
    lines.append("")
    lines.append("```powershell")
    lines.append("Set-Location G:\\copypan")
    lines.append("& G:\\copypan\\qa4\\backend\\.venv\\Scripts\\python.exe qa4\\tools\\_diag_semantic_books.py --estimate-only")
    lines.append("```")
    lines.append("")

    NOTE_PATH.parent.mkdir(parents=True, exist_ok=True)
    NOTE_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {NOTE_PATH}")


def collect_all_texts(books: list[BookTexts], titles: list[TitleTexts]) -> list[str]:
    texts: list[str] = []
    for b in books:
        texts.extend([b.A, b.B, b.C])
    for t in titles:
        texts.extend([t.Q1, t.Q2])
    return texts


def main(argv: Optional[list[str]] = None) -> int:
    p = argparse.ArgumentParser(description="语义书名检索探针")
    p.add_argument(
        "--estimate-only",
        action="store_true",
        help="只构建文本并写笔记骨架/费用估算，不调用嵌入 API",
    )
    p.add_argument("--batch-size", type=int, default=DEFAULT_BATCH)
    args = p.parse_args(argv)

    print("loading books…", flush=True)
    books = load_books()
    print(f"  books={len(books)}", flush=True)
    print("loading titles…", flush=True)
    titles = load_titles()
    print(f"  titles={len(titles)}", flush=True)
    pairs = load_pairs()
    print(f"  pairs={len(pairs)}", flush=True)

    all_texts = collect_all_texts(books, titles)
    client = make_client()
    # 不打印 key；只报是否已配置
    base_set = bool((os.environ.get("QA4_EMBED_BASE_URL") or "").strip())
    print(
        f"embed model={client.model} dims={client.dims} "
        f"base_url_env_set={base_set} key_present={client.key_present} "
        f"(default_base={DEFAULT_BASE_URL})",
        flush=True,
    )
    cache = EmbeddingCache(EMB_DIR, model=client.model, dims=client.dims)

    print("embedding / cache…", flush=True)
    vecs, stats = asyncio.run(
        embed_all(
            all_texts,
            client=client,
            cache=cache,
            batch_size=max(1, int(args.batch_size)),
            estimate_only=bool(args.estimate_only),
        )
    )
    raw_tok, cal_tok = estimate_tokens(stats.total_chars)
    print(
        f"unique={stats.unique_texts} cache_hits={stats.cache_hits} "
        f"api_texts={stats.api_texts} chars={stats.total_chars} "
        f"est_tokens~{cal_tok} est_usd~${estimate_usd(cal_tok):.6f}",
        flush=True,
    )

    write_note(
        books=books,
        titles=titles,
        pairs=pairs,
        vecs=vecs,
        stats=stats,
        estimate_only=bool(args.estimate_only),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
