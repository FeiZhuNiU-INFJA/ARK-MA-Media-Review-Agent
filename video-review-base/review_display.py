"""Feishu display and read-only, main-thread MA message previews."""
import asyncio
import json
import logging
import os
import re
from urllib.parse import quote

import httpx
import pilot


def display_md(text):
    # Model output is content, not a Feishu mention/person/HTML command.
    return re.sub(r"<(?=[/!?A-Za-z])", "&lt;", text)


def session_link(sid):
    url = "https://console.volcengine.com/ark/region:cn-beijing/managed-agents/sessions/"
    return f"[{sid}]({url}{quote(sid, safe='')}/view)"


class Preview:
    def __init__(self):
        self.eid = None
        self.blocks = {}
        self.text = ""
        self.listener = None

    def apply(self, frame, root):
        kind = frame.get("type")
        item = frame.get("event") or {}
        if any(t and t != root for t in (frame.get("session_thread_id"), item.get("session_thread_id"))):
            return
        if kind == "event_start" and item.get("type") == "agent.message":
            self.eid = item.get("id")
            self.blocks = {i:b.get("text", "") for i,b in enumerate(item.get("content", []))
                           if b.get("type") == "text"}
        elif kind == "event_delta" and self.eid and frame.get("event_id") == self.eid:
            d = frame.get("delta") or {}
            c = d.get("content") or {}
            if d.get("type") != "content_delta" or c.get("type") != "text":
                return
            i = d.get("index", 0)
            self.blocks[i] = (self.blocks.get(i,"") + c.get("text",""))[:1600]
        elif kind == "agent.message":
            self.eid = None
            self.blocks = {i:b.get("text","") for i,b in enumerate(frame.get("content", []))
                           if b.get("type") == "text"}
        else:
            return
        self.text = "".join(self.blocks[i] for i in sorted(self.blocks))[:1600]

    async def listen(self, sid):
        async with httpx.AsyncClient(timeout=45) as client:
            while True:
                try:
                    threads = await asyncio.to_thread(pilot.req, "GET", f"sessions/{sid}/threads?limit=100")
                    root = next(t["id"] for t in threads["data"] if not t.get("parent_thread_id"))
                    url = f"https://ark.cn-beijing.volces.com/api/v3/sessions/{sid}/threads/{root}/stream"
                    async with client.stream("GET", url, params={"event_deltas":"agent.message"},
                            headers={"Authorization":"Bearer "+os.environ["ARK_API_KEY"]}) as resp:
                        resp.raise_for_status()
                        lines = []
                        async for line in resp.aiter_lines():
                            if line.startswith("data:"):
                                lines.append(line[5:].lstrip())
                            elif not line and lines:
                                self.apply(json.loads("\n".join(lines)), root)
                                lines.clear()
                except (httpx.HTTPError, ValueError, RuntimeError, KeyError, StopIteration) as exc:
                    logging.info("主线程预览暂不可用 %s: %s", sid, type(exc).__name__)
                self.eid, self.text, self.blocks = None, "", {}
                await asyncio.sleep(5)
