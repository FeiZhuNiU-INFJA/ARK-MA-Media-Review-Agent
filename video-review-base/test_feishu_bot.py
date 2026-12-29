import asyncio
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock, patch

import feishu_bot as bridge


def channel(**kwargs):
    async def add(mid, emoji):
        return Obj(success=True,raw={"data":{"reaction_id":"rid-"+mid}})
    return Obj(add_reaction=AsyncMock(side_effect=add),
               remove_reaction=AsyncMock(return_value=Obj(success=True)), **kwargs)


class SnapshotTest(unittest.TestCase):
    def test_incremental_preview_excludes_other_threads_and_thinking(self):
        p = bridge.Preview()
        def start(kind, eid, thread):
            p.apply({"type":"event_start", "event":{"type":kind,"id":eid,"session_thread_id":thread}}, "main")
        def delta(eid, text):
            p.apply({"type":"event_delta","event_id":eid,"delta":{"type":"content_delta",
                    "index":0,"content":{"type":"text","text":text}}}, "main")
        start("agent.message","a","main"); delta("a","已读"); delta("a","取素材")
        start("agent.message","b","child"); delta("b","内部意见")
        start("agent.thinking","c","main"); delta("c","思考")
        self.assertEqual(p.text,"已读取素材")
        c = bridge.card("评审中","**已读取素材**","sesn-example")
        elems = c["body"]["elements"]
        self.assertEqual(elems[0],{"tag":"markdown","content":"**已读取素材**"})
        self.assertIn("[sesn-example](https://console.volcengine.com/ark/region:cn-beijing/managed-agents/sessions/sesn-example/view)",elems[-1]["content"])
    def read(self, reason, messages):
        with patch.object(bridge.pilot, "req", side_effect=[
            {"data": [{"id": "root"}]},
            {"data": [{"type": "session.status_idle", "stop_reason": {"type": reason}}], "next_page": "page"},
            {"data": messages + [{"type": "user.message"}]},
        ]):
            return bridge.snapshot("s")

    def test_wait_or_missing_final_is_not_success(self):
        partial = {"type": "agent.message", "content": [{"type": "text", "text": "checking"}]}
        self.assertEqual(self.read("requires_action", [partial])[2], "orange")
        self.assertEqual(self.read("retries_exhausted", [partial])[2], "orange")
        self.assertEqual(self.read("end_turn", [dict(partial, session_thread_id="child")])[2], "orange")
        self.assertEqual(self.read("end_turn", [partial])[1:], ("checking", "grey"))
        for answer,mark,color in [('无法打分，请提供图片','incomplete','orange'),('按量表评分为82分','done','green')]:
            msg=dict(partial,content=[{'type':'text','text':answer+'\n[[review:'+mark+']]'}])
            self.assertEqual(self.read("end_turn",[msg])[1:],(answer,color))


class ConversationTest(unittest.IsolatedAsyncioTestCase):
    async def test_missing_file_event_reconciled_or_submission_blocked(self):
        for denied in (False,True):
            with self.subTest(denied=denied):
                db=sqlite3.connect(":memory:",isolation_level=None)
                self.addCleanup(db.close)
                msg=Obj(message_id="go",chat_id="room",chat_type="group",sender_is_bot=False,
                        mentioned_bot=False,resources=[],raw_content_type="text",body_text="打分",
                        raw={"thread_id":"thread","root_id":"root"})
                def item(mid, name="投篮量表.md",room="room"):
                    return Obj(message_id=mid,deleted=False,chat_id=room,thread_id="thread",msg_type="file",
                        sender=Obj(sender_type="user"),body=Obj(content=bridge.json.dumps({"file_name":name,"file_key":mid+"-key"})))
                def page(items,token=None):
                    return Obj(success=lambda:True,data=Obj(items=items,has_more=bool(token),page_token=token))
                pages=[Obj(success=lambda:False,code=230027)] if denied else [
                    page([item("rule")],"next"),page([item("essay","讲稿.txt"),item("other",room="another"),item("go"),item("later")])]
                api=AsyncMock(side_effect=pages)
                ch=channel(client=Obj(im=Obj(v1=Obj(message=Obj(alist=api)))),
                           send=AsyncMock(return_value=Obj(success=True,message_id="notice")))
                bot=bridge.Bot(ch,db);bot.submit=AsyncMock()
                db.execute("INSERT INTO topics(root,room) VALUES('root','room')")
                db.execute("INSERT INTO topic_refs VALUES('room','thread','root')")
                media=["video","key","video",".mp4"]
                db.execute("INSERT INTO drafts VALUES('root','media',?)",(bridge.json.dumps(media),))
                await bot.handle(msg)
                await asyncio.gather(*bot.tasks)
                if denied:
                    bot.submit.assert_not_awaited()
                    self.assertIn("尚未开始",ch.send.await_args.args[1]["text"])
                else:
                    bot.submit.assert_awaited_once_with("root",{"media":media,"rules":["rule","rule-key","file",".md"]},"打分")

    async def test_bare_mention_on_video_waits_for_user_request(self):
        ch=channel(send=AsyncMock(return_value=Obj(success=True,message_id="receipt")))
        db=sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(db.close)
        bot=bridge.Bot(ch,db)
        bot.submit=AsyncMock()
        base=dict(chat_type="group",chat_id="room",sender_is_bot=False)
        ch.fetch_inbound_message=AsyncMock(return_value=Obj(**base,message_id="video",
            raw_content_type="media",resources=[Obj(type="video",file_key="v",file_name="video.mp4")]))
        await bot.handle(Obj(**base,message_id="mention",mentioned_bot=True,body_text="",raw_content_type="text",
                             resources=[],raw={"parent_id":"video"}))
        self.assertIn("评分量表是可选的",ch.send.await_args.args[1]["text"])
        self.assertEqual(db.execute("SELECT count(*) FROM jobs").fetchone()[0],0)
        await bot.handle(Obj(**base,message_id="instruction",mentioned_bot=False,body_text="看一下投篮动作",
                             raw_content_type="text",resources=[],raw={"root_id":"mention"}))
        await asyncio.gather(*bot.tasks)
        bot.submit.assert_awaited_once_with("mention",{"media":["video","v","video",".mp4"]},"看一下投篮动作")

    async def test_group_quote_and_user_started_thread(self):
        for threaded in (False,True):
            with self.subTest(threaded=threaded):
                ch=channel(send=AsyncMock(return_value=Obj(success=True,message_id="receipt")))
                db=sqlite3.connect(":memory:",isolation_level=None)
                self.addCleanup(db.close)
                bot=bridge.Bot(ch,db)
                bot.submit=AsyncMock()
                base=dict(chat_type="group",chat_id="room",sender_is_bot=False)
                source=Obj(**base,message_id="file",mentioned_bot=False,raw={},raw_content_type="image",
                           resources=[Obj(type="image",file_key="img",file_name=None)])
                await bot.handle(source)
                ch.send.assert_not_awaited()
                ch.fetch_inbound_message=AsyncMock(return_value=source)
                refs={"root_id":"file","thread_id":"omt"} if threaded else {"parent_id":"file"}
                await bot.handle(Obj(**base,message_id="mention",mentioned_bot=True,raw=refs,
                    raw_content_type="text",resources=[],body_text="评价这个户型"))
                await asyncio.gather(*bot.tasks)
                ch.fetch_inbound_message.assert_awaited_once_with("file")
                bot.submit.assert_awaited_once_with("file" if threaded else "mention",
                            {"media":["file","img","image",".jpg"]},"评价这个户型")

    async def test_direct_group_request_then_another_members_image(self):
        ch=channel(send=AsyncMock(return_value=Obj(success=True,message_id="receipt")))
        db=sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(db.close)
        bot=bridge.Bot(ch,db)
        bot.submit=AsyncMock()
        base=dict(chat_type="group",chat_id="room",sender_is_bot=False)
        await bot.handle(Obj(**base,message_id="ask",sender_id="member1",mentioned_bot=True,raw={},
                    raw_content_type="text",resources=[],body_text="按动线打分"))
        self.assertEqual(ch.send.await_args.args[2]["reply_to"],"ask")
        await bot.handle(Obj(**base,message_id="image",sender_id="member2",mentioned_bot=False,
                    raw={"root_id":"ask"},raw_content_type="image",
                    resources=[Obj(type="image",file_key="key",file_name=None)]))
        await asyncio.gather(*bot.tasks)
        bot.submit.assert_awaited_once_with("ask",{"media":["image","key","image",".jpg"]},"按动线打分")

    async def test_group_mentions_open_tasks_and_only_known_topic_continues(self):
        ch=channel(send=AsyncMock(return_value=Obj(success=True,message_id="reply")))
        db=sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(db.close)
        bot=bridge.Bot(ch,db)
        bot.submit=AsyncMock()
        def msg(mid,*,mention=False,room="group-a",raw=None,assets=None):
            return Obj(chat_type="group",sender_is_bot=False,chat_id=room,message_id=mid,
                       raw=raw or {},mentioned_bot=mention,resources=assets or [],
                       raw_content_type="image" if assets else "text",body_text="评测这个户型")
        image=[Obj(type="image",file_key="image-key",file_name=None)]
        await bot.handle(msg("noise",assets=image))
        ch.add_reaction.assert_not_awaited()
        await bot.handle(msg("task",mention=True,assets=image))
        await bot.handle(msg("other-group",room="group-b",raw={"root_id":"task"}))
        await bot.handle(msg("review",raw={"root_id":"task"}))
        await asyncio.gather(*bot.tasks)
        bot.submit.assert_awaited_once_with("task",{"media":["task","image-key","image",".jpg"]},"评测这个户型")
        self.assertEqual(db.execute("SELECT count(*) FROM seen").fetchone()[0],2)

    async def test_resume_cleans_orphan_after_transient_remove_failure(self):
        ch = channel()
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        bot = bridge.Bot(ch, db)
        await bot.mark("card","STRIVE","finished")
        ch.remove_reaction.side_effect = [Obj(success=False,raw={"code":999}), Obj(success=True)]
        with self.assertLogs(level="WARNING"):
            await bot.clear_finished_marks()
        self.assertEqual(db.execute("SELECT rid FROM bot_reactions").fetchone(),("rid-card",))
        await bridge.Bot(ch, db).resume()
        self.assertFalse(db.execute("SELECT 1 FROM bot_reactions").fetchone())

    async def test_sdk_callback_from_another_thread_records_file_and_replies_once(self):
        ch = channel(send=AsyncMock(return_value=Obj(success=True, message_id="reply")))
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        bot = bridge.Bot(ch, db)
        msg = Obj(chat_type="p2p", chat_id="chat", sender_is_bot=False, message_id="msg",
                  raw_content_type="file", resources=[Obj(type="file", file_key="key", file_name="作业.mp4")])
        async def sdk_deliver():
            await bot.receive(msg)
            await bot.receive(msg)
        await asyncio.wait_for(asyncio.to_thread(lambda: asyncio.run(sdk_deliver())), 5)
        self.assertEqual(db.execute("SELECT chat,slot FROM drafts").fetchall(), [("msg", "media")])
        ch.send.assert_awaited_once()
        ch.add_reaction.assert_awaited_once_with("msg","OneSecond")
        ch.remove_reaction.assert_awaited_once_with("msg","rid-msg")
        self.assertEqual(ch.send.await_args.args[2]["reply_to"], "msg")
        receipt = ch.send.await_args.args[1]["text"]
        for hint in ("可选", ".md", ".txt", "没有量表"):
            self.assertIn(hint, receipt)

    async def test_welcome_once_and_help_without_enter_event(self):
        ch = channel(send=AsyncMock(return_value=Obj(success=True, message_id="guide")))
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        bot = bridge.Bot(ch, db)
        for _ in range(2):
            await bot.entered({"event": {"chat_id": "chat"}})
        ch.send.assert_awaited_once()
        await bot.handle(Obj(chat_type="p2p", chat_id="other", sender_is_bot=False, message_id="hello",
                             body_text="你好", resources=[]))
        self.assertIn("新建任务", str(ch.send.await_args.args[1]["card"]))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM topics").fetchone()[0], 0)

    async def test_files_then_start_and_return_long_result(self):
        replies = []
        async def send(chat, payload, opts):
            replies.append((chat, payload, opts))
            return Obj(success=True, message_id=f"reply-{len(replies)}",
                       raw={"data": {"thread_id": "thread-"+opts["reply_to"]}})
        async def download(key, *, dest_dir, file_name, **kw):
            p = Path(dest_dir)/file_name
            p.write_bytes(key.encode())
            return p
        ch = channel(send=send, download_resource_to_file=download,
                 update_card=AsyncMock(return_value=Obj(success=True, message_id="card-id")))
        db = sqlite3.connect(":memory:", isolation_level=None)
        bot = bridge.Bot(ch, db)
        async def inbound(chat, mid, name="", text="", **refs):
            await bot.handle(Obj(chat_type="p2p", chat_id=chat, sender_is_bot=False, message_id=mid,
                resources=[Obj(type="file", file_key=mid, file_name=name)] if name else [],
                raw_content_type="file" if name else "text", body_text=text, raw=refs))
        def run(args):
            self.assertTrue(args.private_tos)
            self.assertEqual(args.rules.read_bytes(), b"r")
            self.assertEqual(args.video.read_bytes(), b"v")
            self.assertEqual(args.instruction, "按量表打分")
            return "session-id"
        await inbound("a", "task", text="新建任务：投篮")
        await inbound("a", "v", "video.mp4")
        await inbound("a", "x", "other.mp4", root_id="task")
        await inbound("a", "r", "rules.md", thread_id="thread-v")
        self.assertIn("素材和评分量表都收到了", replies[-1][1]["text"])
        with patch.object(bridge.pilot, "run", side_effect=run) as start, patch.object(
                bridge, "snapshot", return_value=("已收到评审结果", "结论"*2000, "green")):
            await inbound("a", "go", text="按量表打分", root_id="v")
            self.assertTrue(db.execute("SELECT 1 FROM bot_reactions WHERE mid='go' AND job='v'").fetchone())
            await inbound("a", "go", text="按量表打分", root_id="v")
            await asyncio.gather(*bot.tasks)
            start.assert_called_once()
        self.assertEqual(db.execute("SELECT chat FROM drafts").fetchall(), [("task",)])
        self.assertFalse(db.execute("SELECT * FROM jobs").fetchall())
        self.assertFalse(db.execute("SELECT * FROM bot_reactions").fetchall())
        ch.add_reaction.assert_any_await("reply-5", "STRIVE")
        ch.remove_reaction.assert_any_await("reply-5", "rid-reply-5")
        ch.remove_reaction.assert_any_await("go", "rid-go")
        ch.update_card.assert_awaited_once()
        self.assertEqual(ch.update_card.await_args.args[0], "reply-5")
        self.assertEqual([opts["reply_to"] for _, _, opts in replies], ["task","v","task","v","v","v","v"])
        self.assertTrue(all(opts["reply_in_thread"] for _, _, opts in replies))
        self.assertIn("markdown",replies[-2][1])
        self.assertEqual(replies[-1][1]["file"]["source"].decode(), "结论"*2000)
        await bot.deliver_once("v","session-id","report",{"markdown":"重复的正文"})
        self.assertEqual(len(replies),7)
        await inbound("a", "again", text="开始评审：再跑一次", root_id="v")
        self.assertIn("已结束", replies[-1][1]["text"])
        db.close()

    async def test_plain_request_without_rubric(self):
        ch = channel(send=AsyncMock(return_value=Obj(success=True, message_id="reply")))
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        bot = bridge.Bot(ch, db)
        bot.submit = AsyncMock()
        base = dict(chat_type="p2p", chat_id="chat", sender_is_bot=False)
        await bot.handle(Obj(**base, message_id="video", raw_content_type="media",
                             resources=[Obj(type="video", file_key="v", file_name="a.mp4")]))
        async def text(mid, body):
            await bot.handle(Obj(**base, message_id=mid, raw_content_type="text", resources=[],
                                 raw={"root_id":"video"}, body_text=body))
        await text("help", "帮助")
        self.assertFalse(bot.tasks)
        await text("request", "评价这个视频的质量")
        await asyncio.gather(*bot.tasks)
        bot.submit.assert_awaited_once_with("video", {"media":["video","v","video",".mp4"]}, "评价这个视频的质量")

    async def test_audio_and_text_topic_submissions(self):
        for typ,name,ext in [('file','essay.md','.md'),('file','访谈.MP3','.mp3'),('audio',None,'.opus')]:
            with self.subTest(name=name):
                ch=channel(send=AsyncMock(return_value=Obj(success=True,message_id="ok")))
                db=sqlite3.connect(":memory:",isolation_level=None)
                self.addCleanup(db.close)
                bot=bridge.Bot(ch,db);bot.submit=AsyncMock()
                base=dict(chat_type="p2p",sender_is_bot=False,chat_id="room")
                await bot.handle(Obj(**base,message_id="src",raw_content_type=typ,
                    resources=[Obj(type=typ,file_name=name,file_key="s")]))
                await bot.handle(Obj(**base,message_id="rule",raw={"root_id":"src"},raw_content_type="file",
                    resources=[Obj(type="file",file_name="评分表.txt",file_key="r")]))
                await bot.handle(Obj(**base,message_id="go",raw={"root_id":"src"},raw_content_type="text",
                    resources=[],body_text="按量表评"))
                await asyncio.gather(*bot.tasks)
                bot.submit.assert_awaited_once_with("src",{"media":["src","s",typ,ext],
                    "rules":["rule","r","file",".txt"]},"按量表评")

    async def test_rich_image_and_text_with_existing_rubric(self):
        from lark_channel.channel.normalize.converters.post import convert
        from lark_channel import PostContent
        ch = channel(send=AsyncMock(return_value=Obj(success=True,message_id="receipt")))
        db = sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(db.close)
        bot = bridge.Bot(ch,db)
        bot.submit = AsyncMock()
        base = dict(chat_id="chat", chat_type="p2p", sender_is_bot=False)
        await bot.handle(Obj(**base,message_id="rules",raw_content_type="file",
                             resources=[Obj(type="file",file_key="f",file_name="量表.md")]))
        rows = [[{"tag":"img","image_key":"img_example"}],[{"tag":"text","text":"评测这个户型"}]]
        text,resources = convert(PostContent(post={"title":"","content":rows,"content_v2":rows}))
        msg = Obj(**base,message_id="combo",raw_content_type="post",raw={"root_id":"rules"},
                  resources=resources,body_text=text)
        await bot.handle(msg)
        await bot.handle(msg)
        await asyncio.gather(*bot.tasks)
        bot.submit.assert_awaited_once_with("rules",{"rules":["rules","f","file",".md"],
            "media":["combo","img_example","image",".jpg"]},"评测这个户型")

    async def test_top_level_post_with_image_caption_and_rubric(self):
        from lark_channel.channel.normalize.converters.post import convert
        from lark_channel import PostContent
        ch = channel(send=AsyncMock(return_value=Obj(success=True,message_id="reply")))
        db = sqlite3.connect(":memory:",isolation_level=None)
        self.addCleanup(db.close)
        bot = bridge.Bot(ch,db)
        bot.submit = AsyncMock()
        rows=[[{"tag":"img","image_key":"img_key"}],[{"tag":"text","text":"评测这个户型"}]]
        file={"file_key":"f","file_name":"住宅户型评价量表.md","is_folder":False}
        def message(mid,files):
            text,res=convert(PostContent(post={"content":rows,"content_v2":rows,"files":files}))
            return Obj(chat_type="p2p",sender_is_bot=False,chat_id="room",message_id=mid,
                       raw_content_type="post",raw={},resources=res,body_text=text)
        await bot.handle(message("invalid",[file,dict(file,file_key="another")]))
        self.assertFalse(db.execute("select 1 from drafts").fetchone())
        await bot.handle(message("combo",[file]))
        await asyncio.gather(*bot.tasks)
        bot.submit.assert_awaited_once_with("combo",{"rules":["combo","f","file",".md"],
            "media":["combo","img_key","image",".jpg"]},"评测这个户型")


if __name__ == "__main__":
    unittest.main()
