import io
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from taskcatch.assistant import cli, context, endpoint, prompt, request_ai, workspace
from taskcatch.rules import deadline
from taskcatch.sources import Monitor, decode
from taskcatch.store import Inbox

NOW = datetime(2026, 3, 2, 10, 15)


class Scenario(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.db = Inbox(self.home)
        self.addCleanup(self.db.db.close)
        self.db.configure(groups="工作群\n项目群", authors="林老师")

    def incoming(self, text, g="工作群", a="林老师", **opts):
        return self.db.receive(text, g, a, "微信通知", NOW, **opts)[0]

    def test_deadlines(self):
        for text, expected in [
            ("明天下午三点半", "03-03 15:30"),
            ("下周五下午2:30", "03-13 14:30"),
            ("后天上午十点", "03-04 10:00"),
            ("半小时内", "03-02 10:45"),
            ("3月20日", "03-20 18:00"),
            ("明晚八点", "03-03 20:00"),
        ]:
            with self.subTest(text=text):
                due, _, warning = deadline(text, NOW)
                self.assertEqual(due.strftime("%m-%d %H:%M"), expected)
                self.assertFalse(warning)
        for text in ("明天或后天", "2月31号", "今晚25:61"):
            self.assertTrue(deadline(text, NOW)[2])

    def test_cross_group(self):
        uid = self.incoming("明天下午三点前请整理【实验报告】")
        self.assertEqual(self.incoming("【实验报告】再加样本说明", "项目群"), uid)
        self.assertEqual(self.incoming("【实验报告】改到周五上午十点"), uid)
        t = self.db.get(uid)
        self.assertEqual(t["due"], "2026-03-06 10:00")
        self.assertEqual(len(t["events"]), 3)
        self.assertNotIn("明天", t["title"])
        self.assertIn("样本说明", prompt(t))
        self.assertNotIn("林老师", prompt(t))
        self.db.undo(uid)
        self.assertEqual(self.db.get(uid)["due"], "2026-03-03 15:00")
        self.assertEqual(self.incoming("【实验报告】已提交"), uid)
        self.assertEqual(self.db.get(uid)["state"], "done")

    def test_dedupe(self):
        uid = self.incoming("请整理数据统计")
        self.assertEqual(self.incoming("请整理数据统计"), uid)
        self.assertEqual(len(self.db.get(uid)["events"]), 1)
        self.assertEqual(self.incoming("请整理数据统计", "项目群"), uid)
        self.assertEqual(len(self.db.get(uid)["events"]), 2)

    def test_unknown(self):
        for text in ("今天天气不错", "请查收验证码 123456", "谢谢", ""):
            self.assertIsNone(self.incoming(text))
        self.assertIsNone(self.incoming("请整理数据", "其他群"))
        self.assertIsNone(self.incoming("请整理数据", a="其他人"))

    def test_conflicting(self):
        uid = self.incoming("请整理【研究周报】")
        for text in (
            "【研究周报】取消吗？",
            "【研究周报】不用交了吗",
            "【研究周报】请制作图表",
            "请转账给我",
            "改到下周二",
            "【研究周报】改到周五或周六",
        ):
            with self.subTest(text=text):
                review = self.incoming(text)
                self.assertEqual(self.db.get(review)["state"], "review")
        self.assertEqual(len(self.db.get(uid)["events"]), 1)
        self.assertEqual(self.incoming("【研究周报】取消"), uid)
        self.assertEqual(self.db.get(uid)["state"], "canceled")

    def test_natural_subject(self):
        uid = self.incoming("请在周五前整理用户访谈记录")
        self.assertEqual(self.incoming("用户访谈记录改到明天下午三点", "项目群"), uid)
        self.assertEqual(self.db.get(uid)["due"], "2026-03-03 15:00")

    def test_manual_merge(self):
        uid = self.incoming("请准备技术说明")
        other = self.incoming("改到周四下午两点")
        self.db.merge(other, uid, "reschedule")
        self.assertEqual(self.db.get(uid)["due"], "2026-03-05 14:00")
        self.assertIsNone(self.db.get(other))
        self.db.undo(uid)
        self.assertEqual(self.db.get(other)["state"], "review")
        self.assertFalse(self.db.get(uid)["due"])

    def test_end_needs_author(self):
        self.db.configure(authors="")
        uid = self.incoming("请准备【技术说明】")
        self.assertNotEqual(uid, self.incoming("【技术说明】已完成", a="小李"))
        self.assertEqual(self.db.get(uid)["state"], "active")

    def test_reminders(self):
        self.incoming("请半小时内整理项目计划")
        self.assertEqual([level for t, level in self.db.reminders(NOW)], [1])
        self.assertFalse(list(self.db.reminders(NOW)))
        self.assertEqual([level for t, level in self.db.reminders(NOW + timedelta(minutes=31))], [2])

    def test_ai(self):
        uid = self.incoming("请做一版界面草图")
        candidates = context(self.db.candidates())
        data = {
            "kind": "update",
            "target": uid,
            "summary": "新增暗色主题",
            "title": "设计界面",
            "due": "",
        }

        def mock_call(data):
            reply = {"choices": [{"message": {"content": json.dumps(data)}}]}
            opener = Mock()
            opener.open.return_value = io.BytesIO(json.dumps(reply).encode())
            with patch("urllib.request.build_opener", return_value=opener):
                return request_ai(
                    "https://example.invalid/v1", "demo", "test", "还差一个深色模式", candidates, NOW
                )

        out = mock_call(data)
        self.assertEqual(uid, self.incoming("还差一个深色模式", "项目群", ai=out))
        self.assertIn("新增暗色主题", prompt(self.db.get(uid)))
        with self.assertRaises(ValueError):
            mock_call(dict(data, target="bogus"))
        with self.assertRaises(ValueError):
            endpoint("http://example.invalid/v1")
        self.assertTrue(endpoint("http://127.0.0.1:8080/v1").endswith("/chat/completions"))

    def test_monitor(self):
        item = decode("x", ["工作群", "林老师：请准备周报"])
        self.assertEqual((item.group, item.author, item.body), ("工作群", "林老师", "请准备周报"))
        self.assertIsNone(decode("x", ["微信"]))
        monitor = Monitor()
        self.assertFalse(monitor.fresh([item]))
        new = decode("y", ["项目群", "小林: 明天请整理材料"])
        self.assertEqual(monitor.fresh([item, new, new]), [new])
        self.assertFalse(monitor.fresh([new]))

    def test_workspace(self):
        msg = "请准备项目周报"
        uid = self.incoming(msg)
        f = self.home / "材料.txt"
        f.write_text("原始记录", encoding="utf-8")
        text = prompt(self.db.get(uid), [f])
        root = workspace(self.home, uid, text, [f])
        self.assertTrue((root / "outputs").is_dir())
        self.assertEqual((root / "inputs" / f.name).read_bytes(), f.read_bytes())
        self.assertEqual((root / "PROMPT.md").read_text(encoding="utf-8"), text)
        self.assertNotIn(str(self.home), text)
        with self.assertRaises(ValueError):
            workspace(self.home, uid, text, [f, f])
        with self.assertRaises(ValueError):
            cli("来自消息的命令")
