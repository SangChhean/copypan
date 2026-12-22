# -*- coding: utf-8 -*-
"""对话记录接口自测：用临时数据库，不碰真实用户数据。输出 tools/outputs/test_conv_api.md"""
import os, sys, tempfile
from pathlib import Path
B = Path(__file__).resolve().parents[1]; sys.path.insert(0, str(B))
if not os.environ.get("QA4_ENV_FILE") and (B/".env").is_file(): os.environ["QA4_ENV_FILE"]=str(B/".env")
from fastapi.testclient import TestClient
from main import create_app
from api.deps import require_user
from core.conversations import ConversationStore
app = create_app()
app.state.conversations = ConversationStore(Path(tempfile.mkdtemp()) / "t.db")
who = {"u": "alice"}
app.dependency_overrides[require_user] = lambda: who["u"]
c = TestClient(app)
out = []
def chk(name, cond, extra=""):
    out.append(f"- {'通过' if cond else '失败'}：{name} {extra}")
r = c.post("/api/conv", json={"title": ""}); cid = r.json()["id"]; chk("新建", r.status_code == 200, r.json().get("title"))
r = c.post(f"/api/conv/{cid}/messages", json={"items": [{"role": "user", "content": "神的经纶是什么？", "data": {}}, {"role": "assistant", "content": "答", "data": {"html": "<p>x</p>", "sourceItems": [{"n": 1}]}}]})
chk("追加消息", r.status_code == 200 and r.json()["count"] == 2)
r = c.get("/api/conv"); items = r.json()["items"]; chk("列表与标题取第一个问题", items and items[0]["title"] == "神的经纶是什么？", items[0]["title"] if items else "")
r = c.get(f"/api/conv/{cid}"); d = r.json(); chk("取对话", len(d["messages"]) == 2 and d["messages"][1]["data"]["html"] == "<p>x</p>")
r = c.patch(f"/api/conv/{cid}", json={"title": "改名测试"}); chk("改名", r.status_code == 200 and c.get("/api/conv").json()["items"][0]["title"] == "改名测试")
who["u"] = "bob"
chk("别人看不到", c.get(f"/api/conv/{cid}").status_code == 404 and c.get("/api/conv").json()["items"] == [])
chk("别人不能写", c.post(f"/api/conv/{cid}/messages", json={"items": []}).status_code == 404)
chk("别人不能删", c.delete(f"/api/conv/{cid}").status_code == 404)
who["u"] = "alice"
chk("删除", c.delete(f"/api/conv/{cid}").status_code == 200 and c.get("/api/conv").json()["items"] == [])
(B / "tools" / "outputs" / "test_conv_api.md").write_text("\n".join(out), encoding="utf-8")
print("\n".join(out))
