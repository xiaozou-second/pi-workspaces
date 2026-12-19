"""Headless tests for rank.py: tokenizer, BM25 ranking, cache and related."""

import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rank

tmp = Path(tempfile.mkdtemp(prefix="pi-rank-test-"))
rank.set_cache_path(tmp / "index.json")


class S:
    def __init__(self, path, title="", name="", model=""):
        self.path = str(path)
        self.title = title
        self.name = name
        self.model = model
        self.updated = 1.0


def write(name, lines, title=""):
    path = tmp / name
    path.write_text(
        "\n".join(json.dumps({"type": "message", "message": {
            "role": "user", "content": [{"type": "text", "text": text}],
        }}, ensure_ascii=False) for text in lines),
        encoding="utf-8",
    )
    return S(path, title=title)


# --- tokenizer
assert rank.tokens("修复 webhook 重试") == ["webhook", "修复", "重试"], rank.tokens("修复 webhook 重试")
assert rank.tokens("a 中") == ["中"], rank.tokens("a 中")

# --- ranking: focused doc beats a long doc that mentions the word once
focused = write("a.jsonl", ["修复 webhook 重试 修复 webhook 重试"], title="webhook retry fix")
noise = write("b.jsonl", [f"填充内容 {i} " * 40 for i in range(4)] + ["顺便提到 webhook"])
noise2 = write("c.jsonl", ["晚餐吃什么"], title="晚饭")
sessions = [focused, noise, noise2]

hits = rank.search("webhook 重试", sessions)
assert hits and hits[0][0] == focused.path, hits
assert all(path != noise2.path for path, _s, _sn in hits)
assert hits[0][2], "snippet should not be empty"

# short queries (< 2 chars) still work at rank level but empty query returns nothing
assert rank.search("", sessions) == []

# --- Chinese bigram search
cjk = write("d.jsonl", ["数据库连接池超时问题排查"], title="连接池")
hits = rank.search("连接池", [cjk, noise2])
assert hits and hits[0][0] == cjk.path, hits

# --- alias extras are searchable and boost the hit
alias_only = write("e.jsonl", ["无关文本"], title="普通标题")
hits = rank.search("特殊别名", [alias_only, cjk], extras={alias_only.path: "特殊别名"})
assert hits and hits[0][0] == alias_only.path, hits

# --- persistence: index is reused when mtime/size are unchanged
data = json.loads((tmp / "index.json").read_text(encoding="utf-8"))
assert data["version"] == rank.INDEX_VERSION
before = data["docs"][focused.path]["mtime_ns"]
rank.invalidate()
rank.search("webhook", sessions)
again = json.loads((tmp / "index.json").read_text(encoding="utf-8"))
assert again["docs"][focused.path]["mtime_ns"] == before

# changed file is re-ingested
time.sleep(0.01)
focused2 = write("a.jsonl", ["completely different topic now"], title="webhook retry fix")
rank.search("different", [focused2, noise])
fresh = json.loads((tmp / "index.json").read_text(encoding="utf-8"))
assert "different" in fresh["docs"][focused.path]["tf"]

# --- related: neighbour shares vocabulary with the source
src = write("r1.jsonl", ["postgres 索引 优化 explain analyze 索引扫描"], title="pg index tuning")
near = write("r2.jsonl", ["postgres 索引 explain 慢查询"], title="pg slow query")
far = write("r3.jsonl", ["frontend css 动画 布局"], title="css")
rel = rank.related(src, [src, near, far], limit=2)
assert rel, rel
assert rel[0][0] == near.path, rel
assert all(path != src.path for path, _score in rel)

print("[ok] rank")
