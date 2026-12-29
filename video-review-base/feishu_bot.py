"""Feishu single-chat and group-topic bridge to the published review agent."""
import asyncio
import json
import logging
import os
import re
import sqlite3
import tempfile
import time
import uuid
from contextlib import suppress
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote

from lark_channel import FeishuChannel, PolicyConfig, SafetyConfig
from lark_channel.api.im.v1.model.list_message_request import ListMessageRequest
import pilot
import review_trace as diag
from review_display import Preview, display_md, session_link

FORMATS = "图片 JPG/PNG/WebP、视频 MP4、音频 MP3/WAV/M4A/OGG/OPUS/FLAC、文本 TXT/MD"
RULE_HINT = "普通 TXT/MD 是待评正文；量表请命名为「评分表.md」「量表.txt」或 rules.md 等。"
HELP = ("① 在单聊发送「新建任务：作品评分」，或直接发一份待评素材。\n"
        "② 点开这条消息下方的「话题回复」，在话题里发素材和可选的评分表。\n"
        "③ 直接说你想看什么。也可在同一条消息里发图片、评审要求和可选量表。进度和结果都在本话题看。\n\n"
        f"支持{FORMATS}。{RULE_HINT}另开任务请回到单聊。")
THREAD_HELP = (f"在本话题发一份素材（{FORMATS}），可再发一份量表。{RULE_HINT}"
               "然后直接说要求，例如「评价这个视频的质量」或「按量表逐项打分」。评分表不是必需的。")
KIND_BY_EXT = {ext:kind for kind, formats in pilot.INPUT_TYPES.items() for ext in formats}

def is_rubric(name):
    path = Path(name or "")
    return (path.suffix.lower() in pilot.INPUT_TYPES["text"] and
            re.search(r"(?:量表|评分表|评分标准|(?:^|[ _.-])(?:rules?|rubrics?))$", path.stem, re.I) is not None)
QUOTA_NOTICE = ("素材已收到，但方舟在指定私有 TOS 后仍返回文件配额不足。"
                "请维护者核对存储配置和配额；素材已保留，无需重传。")


def card(title, body, sid="", color="blue"):
    def text(value):
        return {"tag": "plain_text", "content": value}
    header = {"title": text(title), "template": color}
    elements = [{"tag":"markdown","content":display_md(body)}]
    if sid:
        elements.extend([{"tag":"hr"}, {"tag":"markdown","text_size":"notation",
                         "content":"方舟会话 · " + session_link(sid)}])
    return {"schema": "2.0", "config": {"update_multi": True}, "header": header,
            "body": {"elements": elements}}


def snapshot(sid):
    """Newest events first; never expose internal prompts, tool args or thinking."""
    root = next((t["id"] for t in pilot.req("GET", f"sessions/{sid}/threads?limit=100")["data"]
                 if not t.get("parent_thread_id")), None)
    path = f"sessions/{sid}/events?order=desc&limit=100"
    page = reason = message = progress = None
    while True:
        data = pilot.req("GET", path + ("&page=" + quote(page, safe="") if page else ""))
        for event in data["data"]:
            kind = event["type"]
            main_thread = event.get("session_thread_id") in (None, root)
            if kind == "user.message" and main_thread:
                if reason == "end_turn":
                    if message:
                        for suffix,title,color in (("[[review:done]]","评审完成","green"),
                                                   ("[[review:incomplete]]","评审未完成","orange")):
                            if message.splitlines()[-1].strip() == suffix:
                                body = message.rsplit(suffix,1)[0].strip()
                                if body:
                                    return title,body,color
                                break
                        else:
                            return "Agent 已回复",message,"grey"
                    return "未收到评审结果", "本轮已结束，但主线程没有返回评审正文。", "orange"
                if reason:
                    return "评审未完成", {
                        "requires_action": "需要外部操作，请联系维护者查看会话。",
                        "retries_exhausted": "MA 重试次数已用尽。",
                    }.get(reason, "MA 会话已停止。"), "orange"
                return "评审中", progress or "主 Agent 已收到评审要求。", "blue"
            if kind.startswith("session.status_") and reason is None:
                reason = ((event.get("stop_reason") or {}).get("type", "unknown")
                          if kind == "session.status_idle" else
                          "stopped" if kind == "session.status_terminated" else "")
            if kind == "agent.message" and main_thread and not message:
                message = "\n".join(x["text"] for x in event.get("content", [])
                                    if x.get("type") == "text" and x.get("text")).strip()
            if progress is None:
                if kind == "agent.tool_use":
                    progress = {"read":"正在读取评审材料。","bash":"正在执行校验。",
                                "glob":"正在查找评审文件。","skill":"正在读取评审方法。",
                                "task_list":"正在核对评审任务。"
                                }.get(event.get("name"),"正在使用评审工具。")
                elif kind == "session.thread_status_running" and not main_thread:
                    progress = "独立评审线程已启动。"
                elif kind == "agent.message":
                    progress = message[:900] if main_thread and message else "独立评审已返回阶段性回复。"
        page = data.get("next_page")
        if not page or (not reason and progress):
            return "评审中", progress or "等待 MA 返回评审事件。", "blue"


def checked(result):
    if not result.success:
        raise RuntimeError("飞书消息发送或更新失败")
    return result.message_id


def input_parts(msg):
    """Keep attachment keys paired with the source message they belong to."""
    kind = getattr(msg, "raw_content_type", "")
    text = (getattr(msg, "body_text", "") or "").strip() if kind in ("post","text") else ""
    incoming = {}
    unique = {(r.type,r.file_key):r for r in msg.resources}
    if kind == "media":
        unique = {k:r for k,r in unique.items() if r.type == "video"} or unique
    for r in unique.values():
        suffix = Path(r.file_name or "").suffix.lower() or {"video":".mp4","image":".jpg","audio":".opus"}.get(r.type,"")
        if r.type not in {"image","video","audio","file"} or suffix not in KIND_BY_EXT:
            raise ValueError(f"文件格式不支持。可发送{FORMATS}。")
        slot = "rules" if is_rubric(r.file_name) else "media"
        if slot in incoming:
            raise ValueError("一项任务支持一份素材和一份可选量表，请分别只选一份。")
        incoming[slot] = [msg.message_id,r.file_key,r.type,suffix]
        if kind == "post":
            text = text.replace(f"![image]({r.file_key})","").replace(f"[media:{r.file_key}]","")
            text = re.sub(r'<file key="'+re.escape(r.file_key)+r'"(?: name="[^"]*")?/>',"",text).strip()
    return text,incoming


class Bot:
    async def thread_rules(self, room, thread, trigger):
        """Read only this thread, up to and excluding the instruction message."""
        token, latest = "", None
        while True:
            q = (ListMessageRequest.builder().container_id_type("thread").container_id(thread)
                 .sort_type("ByCreateTimeAsc").page_size(50))
            if token:
                q.page_token(token)
            res = await self.ch.client.im.v1.message.alist(q.build())
            if not res.success():
                raise RuntimeError(f"thread history: {res.code}")
            for item in res.data.items or []:
                if item.message_id == trigger:
                    return latest
                if (item.deleted or item.chat_id != room or item.thread_id not in (None,thread)
                        or not item.sender or item.sender.sender_type != "user"):
                    continue
                body = json.loads(item.body.content)
                if item.msg_type == "text" and body.get("text","").strip() == "清空":
                    latest = None
                candidates = ([body] if item.msg_type == "file" else
                              body.get("files",[]) if item.msg_type == "post" else [])
                for f in candidates:
                    ext = Path(f.get("file_name") or "").suffix.lower()
                    if is_rubric(f.get("file_name")) and f.get("file_key"):
                        latest = [item.message_id,f["file_key"],"file",ext]
            if not res.data.has_more or not res.data.page_token or res.data.page_token == token:
                raise RuntimeError("thread history did not include the scoring message")
            token = res.data.page_token

    def __init__(self, channel, db):
        self.ch = channel
        self.db = db
        db.executescript("""
            CREATE TABLE IF NOT EXISTS drafts(chat TEXT,slot TEXT,meta TEXT,PRIMARY KEY(chat,slot));
            CREATE TABLE IF NOT EXISTS pending_instructions(root TEXT PRIMARY KEY,text TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(chat TEXT PRIMARY KEY,card TEXT,sid TEXT);
            CREATE TABLE IF NOT EXISTS seen(id TEXT PRIMARY KEY, ts INTEGER DEFAULT (unixepoch()));
            CREATE TABLE IF NOT EXISTS topics(root TEXT PRIMARY KEY, room TEXT NOT NULL, closed INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS topic_refs(room TEXT,ref TEXT,root TEXT,PRIMARY KEY(room,ref));
            CREATE TABLE IF NOT EXISTS welcomed(room TEXT PRIMARY KEY);
            CREATE TABLE IF NOT EXISTS deliveries(sid TEXT,part TEXT,mid TEXT,PRIMARY KEY(sid,part));
            CREATE TABLE IF NOT EXISTS report_revisions(sid TEXT PRIMARY KEY,revision TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS bot_reactions(mid TEXT PRIMARY KEY,rid TEXT NOT NULL,job TEXT);
            DELETE FROM seen WHERE ts < unixepoch()-86400;
        """)
        self.tasks = set()
        self.loop = asyncio.get_running_loop()
        self.receiving = set()
        self.removing = set()

    async def mark(self, mid, emoji, job=None):
        if self.db.execute("SELECT 1 FROM bot_reactions WHERE mid=?", (mid,)).fetchone():
            return
        try:
            result = await self.ch.add_reaction(mid, emoji)
            rid = ((result.raw or {}).get("data") or {}).get("reaction_id")
            if not result.success or not rid:
                raise RuntimeError((result.raw or {}).get("code", "no reaction id"))
            self.db.execute("INSERT INTO bot_reactions VALUES(?,?,?)", (mid,rid,job))
        except Exception as exc:
            logging.warning("添加飞书表情 %s 失败: %s", emoji, str(exc)[:120])

    async def unmark(self, mid, rid):
        if rid in self.removing:
            return
        self.removing.add(rid)
        try:
            result = await self.ch.remove_reaction(mid, rid)
            if not result.success:
                raise RuntimeError((result.raw or {}).get("code","unknown"))
            self.db.execute("DELETE FROM bot_reactions WHERE mid=? AND rid=?", (mid,rid))
        except Exception as exc:
            logging.warning("撤回飞书表情失败: %s", str(exc)[:120])
        finally:
            self.removing.discard(rid)

    async def clear_finished_marks(self):
        rows = self.db.execute("""SELECT mid,rid FROM bot_reactions r WHERE
            NOT EXISTS (SELECT 1 FROM jobs j WHERE j.chat=r.job)""").fetchall()
        for mid, rid in rows:
            if mid not in self.receiving:
                await self.unmark(mid, rid)

    async def retry_cleanup(self):
        while True:
            await asyncio.sleep(60)
            await self.clear_finished_marks()

    async def receive(self, msg):
        """The SDK dispatches messages on its own loop; keep bot state on ours."""
        return await self.on_owner(self.handle(msg))

    async def on_owner(self, coro):
        if asyncio.get_running_loop() is self.loop:
            return await coro
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return await asyncio.wrap_future(future)

    async def entered(self, payload):
        room = (payload.get("event") or {}).get("chat_id")
        if room:
            await self.on_owner(self.welcome(room))

    async def welcome(self, room):
        if self.db.execute("INSERT OR IGNORE INTO welcomed VALUES(?)", (room,)).rowcount:
            try:
                checked(await self.ch.send(room, {"card": card("第一次评审？从这里开始", HELP)}))
            except Exception:
                self.db.execute("DELETE FROM welcomed WHERE room=?", (room,))
                raise

    def spawn(self, coro):
        task = asyncio.create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def say(self, chat, text):
        await self.deliver(chat, {"text": text})

    async def deliver(self, key, payload, delivery_id=None):
        opts = {"uuid": delivery_id} if delivery_id else {}
        row = self.db.execute("SELECT room FROM topics WHERE root=?", (key,)).fetchone()
        if not row:  # Pre-topic jobs retain their original destination on recovery.
            return checked(await self.ch.send(key, payload, opts))
        result = await self.ch.send(row[0], payload, {
            **opts, "reply_to": key, "reply_in_thread": True, "reply_target_gone": "fail"})
        mid = checked(result)
        raw = getattr(result, "raw", None) or {}
        for ref in (mid, (raw.get("data") or {}).get("thread_id")):
            if ref:
                self.db.execute("INSERT OR IGNORE INTO topic_refs VALUES(?,?,?)", (row[0], ref, key))
        return mid

    def topic_for(self, msg):
        raw = getattr(msg, "raw", None) or {}
        return next((row for key in ("root_id","thread_id","parent_id") if raw.get(key)
                     for row in self.db.execute("SELECT root FROM topic_refs WHERE room=? AND ref=?",
                                                (msg.chat_id,raw[key]))),None)

    async def handle(self, msg):
        if msg.chat_type not in ("p2p","group","topic") or msg.sender_is_bot:
            return
        token = diag.trace.set(diag.ref(msg.message_id))
        try:
            return await self.handle_traced(msg)
        finally:
            diag.trace.reset(token)

    async def handle_traced(self, msg):
        if msg.chat_type != "p2p" and not msg.mentioned_bot and not self.topic_for(msg):
            return  # Ignore unrelated group traffic before dedup, reactions or replies.
        diag.event("received", chat_type=msg.chat_type, mention=bool(getattr(msg,"mentioned_bot",False)))
        if not self.db.execute("INSERT OR IGNORE INTO seen(id) VALUES(?)", (msg.message_id,)).rowcount:
            diag.event("duplicate")
            return
        self.receiving.add(msg.message_id)
        try:
            await self.mark(msg.message_id, "OneSecond")
            return await self.route(msg)
        finally:
            self.receiving.discard(msg.message_id)
            await self.clear_finished_marks()

    async def route(self, msg):
        room = msg.chat_id
        raw = getattr(msg, "raw", None) or {}
        refs = [raw.get(k) for k in ("root_id", "thread_id", "parent_id")]
        topic = self.topic_for(msg)
        existing_topic = bool(topic)
        group = msg.chat_type != "p2p"
        kind = getattr(msg, "raw_content_type", "")
        # Reply inside an existing thread; otherwise turn the @ message into a thread.
        # A regular quoted reply may have root_id but no thread_id: only fetch its
        # parent for context, do not bind unrelated replies to that old group file.
        if group and not topic:
            anchor = raw.get("root_id") if raw.get("thread_id") else None
            chat = anchor or msg.message_id
            self.db.execute("INSERT OR IGNORE INTO topics(root,room) VALUES(?,?)",(chat,room))
            for ref in (chat,msg.message_id,raw.get("thread_id")):
                if ref:
                    self.db.execute("INSERT OR IGNORE INTO topic_refs VALUES(?,?,?)",(room,ref,chat))
            topic = (chat,)
        quoted = None
        source_id = raw.get("parent_id") or raw.get("root_id")
        if group and msg.mentioned_bot and source_id and source_id != msg.message_id:
            try:
                quoted = await self.ch.fetch_inbound_message(source_id)
                if not quoted or quoted.chat_id != room or quoted.message_id != source_id:
                    raise ValueError("source unavailable")
            except Exception:
                return await self.say(topic[0],"未能读取你回复的原消息。请把素材或要求直接发在本话题。")
        try:
            cmd,incoming = input_parts(msg)
            diag.event("route", topic=diag.ref(topic[0] if topic else msg.message_id),
                       command="continue" if cmd.strip()=="继续" else "text" if cmd else "none",
                       attachments=len(incoming))
            if quoted and not quoted.sender_is_bot:
                ctx,source = input_parts(quoted)
                if incoming.keys() & source.keys():
                    raise ValueError("原消息和回复中有两份同类材料。请在话题里单独发要采用的那一份。")
                incoming.update(source)
                cmd = "\n".join(x for x in (ctx,cmd) if x)
                if cmd:
                    kind = "text"
        except ValueError as err:
            return await self.say(topic[0] if topic else room,str(err))
        attachment = bool(incoming)
        if not topic:
            if not group and (any(refs) or not (attachment or cmd.split("：")[0].split(":")[0].strip() == "新建任务")):
                return checked(await self.ch.send(room, {"card": card("怎样开始一次评审", HELP)}))
            chat = msg.message_id
            self.db.execute("INSERT INTO topics(root,room) VALUES(?,?)", (chat, room))
            self.db.execute("INSERT INTO topic_refs VALUES(?,?,?)", (room, chat, chat))
            if not attachment:
                return await self.deliver(chat, {"card": card("任务已建好 · 待收素材", THREAD_HELP)})
        else:
            chat = topic[0]
            if self.db.execute("SELECT closed FROM topics WHERE root=?", (chat,)).fetchone()[0]:
                return await self.say(chat, "本话题的评审已结束。另开任务请回到群主聊天 @机器人，或在单聊发「新建任务」。")
            job = self.db.execute("SELECT sid FROM jobs WHERE chat=?", (chat,)).fetchone()
            if job:
                diag.event("existing_job", phase="monitor" if job[0] else "submit")
                return await self.say(chat, "评审正在运行，请查看本话题的进度卡片。")
        if attachment:
            self.db.executemany("INSERT OR REPLACE INTO drafts VALUES(?,?,?)",
                                [(chat,slot,json.dumps(meta)) for slot,meta in incoming.items()])
            slots = {row[0] for row in self.db.execute("SELECT slot FROM drafts WHERE chat=?", (chat,))}
            if slots == {"media", "rules"}:
                receipt = "素材和评分量表都收到了。现在可以说「按量表逐项打分」，也可以提出其他评审要求。"
            elif "media" in slots:
                receipt = ("素材已收到。评分量表是可选的。\n"
                           f"{RULE_HINT}有量表可上传后说「按量表打分」。\n"
                           "没有量表：直接说你想评什么，例如「评价这个视频的质量」。")
            else:
                receipt = "评分量表已收到。请在本话题再发一份图片、视频、音频或文本素材。"
            pending = self.db.execute("SELECT text FROM pending_instructions WHERE root=?", (chat,)).fetchone()
            if not cmd and pending and "media" in slots:
                cmd,kind = pending[0],"text"
            if not cmd:
                return await self.say(chat, receipt)
        if cmd == "清空":
            self.db.execute("DELETE FROM drafts WHERE chat=?", (chat,))
            self.db.execute("DELETE FROM pending_instructions WHERE root=?", (chat,))
            return await self.say(chat, "已清空待评材料。")
        if (kind not in ("text","post") or not cmd or
                cmd.strip(" ！!。？?") in {"帮助", "你好", "谢谢", "收到", "状态", "怎么用", "使用说明"}):
            return await self.say(chat, THREAD_HELP)
        if self.db.execute("SELECT 1 FROM jobs WHERE chat=?", (chat,)).fetchone():
            return await self.say(chat, "本次评审还在处理，请查看进度卡片。")
        files = {slot: json.loads(meta) for slot, meta in self.db.execute(
            "SELECT slot,meta FROM drafts WHERE chat=?", (chat,))}
        instruction = cmd.removeprefix("开始评审").lstrip(" ：:\n")
        if "media" not in files:
            diag.event("await_media")
            if group:
                self.db.execute("INSERT OR REPLACE INTO pending_instructions VALUES(?,?)",(chat,instruction or "请评审这份素材。"))
                return await self.say(chat,"已记下要求。请在本话题发一份图片、视频、音频或文本文件；有量表可以先发，收到素材后就会评审。")
            return await self.say(chat, "还没收到本话题的素材。请先发图片、视频、音频或文本文件，再告诉我想评什么。")
        if not instruction and "rules" not in files:
            instruction = "请对本次素材的整体质量做主观评价，给出优点、不足和依据。"
        no_rules = re.search(r"(?:不使用|不需要|不按|不用|无|没有)(?:评分)?(?:量表|评分表)",instruction)
        if group and existing_topic and raw.get("thread_id") and "rules" not in files and not no_rules:
            try:
                rules = await self.thread_rules(room,raw["thread_id"],msg.message_id)
            except Exception as exc:
                logging.warning("群话题附件核对失败: %s",exc)
                return await self.say(chat,"没能核对本话题先前上传的量表，尚未开始。请直接回复量表文件并 @我说「打分」；如果确实不用量表，请说「不用量表，直接评」。")
            if rules:
                files["rules"] = rules
                self.db.execute("INSERT OR REPLACE INTO drafts VALUES(?,?,?)",(chat,"rules",json.dumps(rules)))
            if self.db.execute("SELECT 1 FROM jobs WHERE chat=?", (chat,)).fetchone():
                return
        if "rules" not in files and not no_rules and re.search(r"按.{0,6}(量表|评分表)",instruction):
            return await self.say(chat,"还没收到要求使用的量表，尚未开始。"+RULE_HINT)
        self.db.execute("INSERT INTO jobs VALUES(?,?,?)", (chat, "", ""))
        self.db.execute("DELETE FROM pending_instructions WHERE root=?", (chat,))
        self.db.execute("UPDATE bot_reactions SET job=? WHERE mid=?", (chat,msg.message_id))
        diag.event("submit_queued", rules="rules" in files)
        self.spawn(self.submit(chat, files, instruction))

    async def submit(self, chat, files, instruction):
        mid = sid = ""
        try:
            with diag.step("prepare_card"):
                mid = await self.deliver(chat, {"card": card("准备评审", "正在读取飞书附件并提交给 Agent。")})
            self.db.execute("UPDATE jobs SET card=? WHERE chat=?", (mid, chat))
            with diag.step("mark_card"):
                await self.mark(mid, "STRIVE", chat)
            with tempfile.TemporaryDirectory() as tmp:
                paths = {}
                for slot, (msg_id, key, typ, ext) in files.items():
                    with diag.step("download", slot=slot):
                        paths[slot] = await self.ch.download_resource_to_file(
                            key, resource_type="image" if typ == "image" else "file", message_id=msg_id,
                            dest_dir=Path(tmp), file_name=slot+ext)
                        diag.event("downloaded", slot=slot, bytes=paths[slot].stat().st_size)
                media = paths["media"]
                if files["media"][2] == "image":
                    # Inline images often have no name. Determine actual format from bytes.
                    with media.open("rb") as f:
                        h = f.read(12)
                    ext = (".png" if h.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if h.startswith(b"\xff\xd8")
                           else ".webp" if h[:4] == b"RIFF" and h[8:] == b"WEBP" else None)
                    if not ext:
                        raise ValueError("图片格式不支持")
                    media = media.rename(media.with_suffix(ext))
                args = SimpleNamespace(state=pilot.HERE/"pilot-state.json",
                    **{KIND_BY_EXT[media.suffix.lower()]:media}, rules=paths.get("rules"),
                    instruction=instruction, private_tos=True, report_status=True, mediakit=os.getenv("REVIEW_MEDIAKIT") == "1", title="飞书评审")
                with diag.step("pilot"):
                    sid = await asyncio.to_thread(pilot.run, args)
            self.db.execute("UPDATE jobs SET sid=? WHERE chat=?", (sid, chat))
            for slot, meta in files.items():
                self.db.execute("DELETE FROM drafts WHERE chat=? AND slot=? AND meta=?", (chat, slot, json.dumps(meta)))
        except Exception as exc:
            logging.error("提交失败 trace=%s: %s", diag.trace.get(), type(exc).__name__)
            self.db.execute("DELETE FROM jobs WHERE chat=?", (chat,))
            await self.clear_finished_marks()
            text = "提交未确认。材料已保留，请检查文件和服务配置后重试。"
            if "OperationDenied.FileQuotaExceeded" in str(exc):
                text = QUOTA_NOTICE
            if mid:
                if (await self.ch.update_card(mid, card("提交未确认", text, color="orange"))).success:
                    return
            return await self.say(chat, text)
        diag.event("monitor_started", sid=sid)
        await self.monitor(chat, mid, sid)

    async def deliver_once(self, chat, sid, part, payload):
        revision = self.db.execute("SELECT revision FROM report_revisions WHERE sid=?", (sid,)).fetchone()
        if revision:
            part = revision[0]+":"+part
        if self.db.execute("SELECT 1 FROM deliveries WHERE sid=? AND part=?", (sid, part)).fetchone():
            return
        mid = await self.deliver(chat, payload, str(uuid.uuid5(uuid.NAMESPACE_URL, f"{sid}/{part}")))
        self.db.execute("INSERT OR IGNORE INTO deliveries VALUES(?,?,?)", (sid,part,mid))

    async def monitor(self, chat, mid, sid):
        preview = Preview()
        try:
            await self.observe(chat, mid, sid, preview)
        finally:
            listener = preview.listener
            if listener:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener

    async def observe(self, chat, mid, sid, preview):
        last, due = None, 0
        failures = 0
        while True:
            try:
                if time.monotonic() >= due:
                    title, body, color = await asyncio.to_thread(snapshot, sid)
                    due = time.monotonic()+5
                    if color != "blue":
                        # MA is done even if delivering its report needs a retry.
                        self.db.execute("UPDATE bot_reactions SET job=NULL WHERE job=?", (chat,))
                        await self.clear_finished_marks()
                shown = body
                if color == "blue":
                    if not preview.listener:
                        preview.listener = asyncio.create_task(preview.listen(sid))
                    if preview.text:
                        visible = preview.text.split("[[review:",1)[0].rstrip()
                        shown = visible if visible.startswith(body) else body+"\n\n**Agent 回复预览**\n"+visible
                elif color in ("green","grey"):
                    long = len(body) > 2400
                    summary = body[:2400].rstrip() + ("\n\n… 完整报告见本话题附件。" if long else "")
                    await self.deliver_once(chat, sid, "report", {"markdown":display_md(summary)})
                    if long:
                        await self.deliver_once(chat, sid, "file", {"file":{
                            "source":body.encode(), "file_name":"评审结果.md"}})
                    shown = ("评审报告已发到本话题。" if color == "green" else "主 Agent 的回复已发到本话题，未确认评审完成。") + (" 完整原文见附件。" if long else "")
                if (title, shown) != last:
                    checked(await self.ch.update_card(mid, card(title, shown, sid, color)))
                    last = title, shown
                if color != "blue":
                    self.db.execute("UPDATE topics SET closed=1 WHERE root=?", (chat,))
                    self.db.execute("DELETE FROM jobs WHERE chat=?", (chat,))
                    await self.clear_finished_marks()
                    return
                failures = 0
            except Exception as exc:
                due = 0
                failures += 1
                logging.warning("读取或展示进度失败 %s: %s", sid, type(exc).__name__)
                if failures == 3:
                    try:
                        await self.ch.update_card(mid, card("进度更新延迟", "正在重试，尚未确认评审结果。", sid, "orange"))
                    except Exception:
                        pass  # Keep polling even if Feishu itself is temporarily unavailable.
                    last = None
            await asyncio.sleep(min(60, 5 * failures) if failures else 2)

    async def resume(self):
        for chat, mid, sid in self.db.execute("SELECT chat,card,sid FROM jobs").fetchall():
            if sid:
                await self.mark(mid, "STRIVE", chat)
                self.spawn(self.monitor(chat, mid, sid))
            else:
                await self.say(chat, "服务重启，无法确认上次提交。材料已保留，请核对后重试。")
                self.db.execute("DELETE FROM jobs WHERE chat=?", (chat,))
        await self.clear_finished_marks()


async def main():
    diag.configure()
    for key in ("FEISHU_APP_ID", "FEISHU_APP_SECRET", "ARK_API_KEY"):
        if not os.getenv(key):
            raise SystemExit("缺少环境变量：" + key)
    safety = SafetyConfig()
    safety.text_batch.max_messages = 1
    safety.chat_queue.merge_while_busy = False
    ch = FeishuChannel(app_id=os.environ["FEISHU_APP_ID"], app_secret=os.environ["FEISHU_APP_SECRET"], safety=safety,
                       policy=PolicyConfig(dm_policy="open", group_policy="open", require_mention=False))
    state_dir = os.getenv("REVIEW_BOT_DIR")
    if not state_dir:
        config = pilot.HERE / "pilot-state.json"
        settings = json.loads(config.read_text()) if config.exists() else {}
        state_dir = settings.get("bot_state_dir") or "~/.local/state/media-review"
    state = Path(state_dir).expanduser()
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    bot = Bot(ch, sqlite3.connect(state/"bot.sqlite3", isolation_level=None))
    ch.on("message", bot.receive)
    ch.on_raw_event("im.chat.access_event.bot_p2p_chat_entered_v1", bot.entered)
    await bot.resume()
    bot.spawn(bot.retry_cleanup())
    diag.event("gateway_connecting", pid=os.getpid())
    await ch.connect()


if __name__ == "__main__":
    asyncio.run(main())
