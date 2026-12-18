"""Generate a synthetic screenshot and exercise widgets without reading notifications."""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import QApplication

from taskcatch.app import STYLE, Edit, Handoff, Import, Inbox, Merge, Settings, Window
from taskcatch.assistant import timeline
from taskcatch.ui import icon


def smoke(folder):
    app = QApplication([])
    if sys.platform == "win32":
        for f in ("msyh.ttc", "msyhbd.ttc"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / f))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    with TemporaryDirectory() as tmp:
        db = Inbox(Path(tmp))
        window = Window(db)
        window.show()
        app.processEvents()
        sample = Import(window)
        sample.sample()
        sample.submit()
        assert len(sample.items) == 3
        for g, a, b in sample.items:
            uid, _ = db.receive(b, g, a)
        t = db.get(uid)
        assert len(db.all()) == 1 and len(timeline(t["events"])) == 3, t
        db.receive("请在下周二前更新项目进度表", "产品交流", "陈悦")
        db.receive("用户访谈能否推迟到周五？", "访谈小组", "王琳")
        db.receive("明天下午两点参加方案评审", "设计讨论", "周扬")
        window.active = uid
        window.refresh()
        app.processEvents()
        assert window.list.count() == 4
        if folder:
            folder.mkdir(exist_ok=True)
            window.grab().save(str(folder / "overview.png"))
            icon().pixmap(128, 128).save(str(folder / "icon.ico"))
        for dlg in [
            Edit(window, t),
            Handoff(window, t),
            Settings(window),
            Merge(window, t, db.candidates()),
        ]:
            dlg.show()
            app.processEvents()
            if folder:
                dlg.grab().save(str(folder / (type(dlg).__name__ + ".png")))
            dlg.close()
        test_agent = Handoff(window, t)
        attachment = Path(tmp) / "调研数据.txt"
        attachment.write_text("测试输入", encoding="utf-8")
        test_agent.set_files([str(attachment)])
        command = [
            sys.executable,
            "-c",
            "import sys,pathlib; assert pathlib.Path('inputs/调研数据.txt').is_file(); sys.stdout.buffer.write(sys.stdin.buffer.read())",
        ]
        with patch("taskcatch.ui.cli", return_value=command):
            test_agent.send.click()
            assert test_agent.process.waitForFinished(12000)
            assert test_agent.process.exitCode() == 0
            assert (test_agent.root / "AGENT.txt").read_text(
                encoding="utf-8"
            ) == test_agent.text.toPlainText()
        test_agent.close()
        window.action("toggle")
        assert db.get(uid)["state"] == "done"
        window.active = uid
        window.action("undo")
        assert db.get(uid)["state"] == "active"
        window.close()
        db.db.close()
    print("Desktop smoke passed")


if __name__ == "__main__":
    smoke(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
