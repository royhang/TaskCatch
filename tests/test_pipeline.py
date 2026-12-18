"""Exercise synthetic OS notifications and loopback-only AI responses."""

import asyncio
import json
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from taskcatch.assistant import context, request_ai
from taskcatch.sources import windows
from taskcatch.store import Inbox


class Pipeline(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows adapter only")
    def test_synthetic_toasts(self):
        from winrt.windows.ui.notifications import management

        now = datetime.now()

        def toast(i, name, group, message):
            def binding(key):
                if name != "WeChat":
                    self.fail("unrelated notification opened")
                self.assertEqual(key, "ToastGeneric")
                return SimpleNamespace(
                    get_text_elements=lambda: [SimpleNamespace(text=v) for v in (group, message)]
                )

            return SimpleNamespace(
                id=i,
                creation_time=now + timedelta(seconds=i),
                app_info=SimpleNamespace(display_info=SimpleNamespace(display_name=name)),
                notification=SimpleNamespace(visual=SimpleNamespace(get_binding=binding)),
            )

        async def get(_):
            return [
                toast(2, "WeChat", "资料群", "林老师：【调研计划】改到明天上午十一点"),
                toast(1, "WeChat", "工作群", "林老师：请整理【调研计划】"),
                toast(3, "Other", "其他", "无关通知"),
            ]

        fake = SimpleNamespace(
            current=SimpleNamespace(
                get_access_status=lambda: management.UserNotificationListenerAccessStatus.ALLOWED,
                get_notifications_async=get,
            )
        )
        with patch.object(management, "UserNotificationListener", fake):
            items = asyncio.run(windows())
        self.assertEqual([p.group for p in items], ["工作群", "资料群"])
        with tempfile.TemporaryDirectory() as tmp:
            inbox = Inbox(Path(tmp))
            inbox.configure(groups="工作群\n资料群", authors="林老师")
            for item in items:
                inbox.receive(item.body, item.group, item.author, "微信通知")
            self.assertEqual(len(inbox.all()), 1)
            self.assertEqual(len(inbox.all()[0]["events"]), 2)
            inbox.db.close()

    def test_ai_loopback(self):
        seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append(
                    (
                        self.path,
                        self.headers.get("Authorization"),
                        json.loads(body["messages"][1]["content"]),
                    )
                )
                result = dict(kind="new", title="整理样本清单", summary="列出样本", due="", target="")
                payload = json.dumps(
                    {"choices": [{"message": {"content": json.dumps(result)}}]}
                ).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        with HTTPServer(("127.0.0.1", 0), Handler) as stub:
            server = threading.Thread(target=stub.serve_forever, daemon=True)
            server.start()
            try:
                with patch.dict("os.environ", {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}):
                    res = request_ai(
                        f"http://127.0.0.1:{stub.server_port}/v1",
                        "test-model",
                        "test-key",
                        "请列出样本",
                        context([]),
                        datetime.now(),
                    )
            finally:
                stub.shutdown()
                server.join(3)
        self.assertEqual(res["title"], "整理样本清单")
        self.assertEqual(seen[0][:2], ("/v1/chat/completions", "Bearer test-key"))
        self.assertEqual(set(seen[0][2]), {"now", "message", "candidates"})

    def test_local_data_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            db = Inbox(home)
            uid, _ = db.receive("请整理【项目记录】")
            db.receive("【项目记录】再加一列日期")
            db.db.close()
            db = Inbox(home)
            self.assertEqual(len(db.get(uid)["events"]), 2)
            db.undo(uid)
            self.assertEqual(len(db.get(uid)["events"]), 1)
            db.remove(uid)
            self.assertFalse(db.all())
            db.db.close()
