"""TaskCatch standalone desktop application."""

import html
import os
import queue
import sys
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtCore import QLockFile, QSize, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from . import sources
from .assistant import context, request_ai
from .store import LABELS, OPS, Inbox, stamp, valid_message
from .ui import (
    STYLE,
    Edit,
    Handoff,
    Import,
    Merge,
    Settings,
    area,
    button,
    entry,
    explain,
    icon,
    label,
    row,
)


def background(results, kind, fn):
    def task():
        try:
            results.put((kind, fn(), None))
        except Exception as e:
            results.put((kind, None, e))

    threading.Thread(target=task, daemon=True).start()


def panel(name="card", margin=20):
    widget = QWidget()
    widget.setObjectName(name)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(13)
    return widget, layout


def due_text(t):
    if not t["due"]:
        return "无截止时间"
    tag = "推定 " if t["estimated"] else ""
    if t["state"] == "active" and t["due"] < stamp(datetime.now()):
        tag = "已逾期 · " + tag
    return tag + t["due"][5:]


class Window(QMainWindow):
    def __init__(self, db):
        super().__init__()
        self.db = db
        self.active = None
        self.section = "all"
        self.key = (
            os.environ.get("TASKCATCH_API_KEY", "")
            if db.setting("base", "https://api.openai.com/v1") == "https://api.openai.com/v1"
            else ""
        )
        self.ai_enabled = False
        self.listening = False
        self.monitor = sources.Monitor()
        self.generation = 0
        self.reading = False
        self.permission = None
        self.jobs = deque()
        self.queue = queue.Queue()
        self.current = None
        self.setWindowTitle("拾事  ·  TaskCatch")
        self.resize(1190, 765)
        self.setMinimumSize(1000, 640)
        base = QWidget()
        base.setObjectName("base")
        self.setCentralWidget(base)
        root = QHBoxLayout(base)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        side, v = panel("side", 18)
        side.setFixedWidth(188)
        root.addWidget(side)
        v.addSpacing(12)
        brand = label("")
        brand.setPixmap(icon().pixmap(36, 36))
        v.addLayout(row(brand, label("拾事", "brand"), None))
        v.addWidget(label(" TASKCATCH   /   0.1", "light"))
        v.addSpacing(24)
        self.nav = {}
        self.sections = {
            "all": "任务总览",
            "active": "进行中",
            "review": "待确认",
            "done": "已完成",
            "canceled": "已取消",
        }
        for key in self.sections:
            btn = button("", lambda k=key: self.switch(k), "nav")
            btn.setCheckable(True)
            v.addWidget(btn)
            self.nav[key] = btn
        v.addStretch()
        self.mode = label("", "light", True)
        v.addWidget(self.mode)
        v.addWidget(button("接收与 AI 设置", self.settings, "nav"))
        main, m = panel("base", 26)
        root.addWidget(main, 1)
        self.header = label("任务总览", "head")
        self.status = label("本地模式", "badge")
        m.addLayout(
            row(self.header, None, self.status, button("＋  收录消息", self.capture, "primary"))
        )
        self.hint = label("可手动收录消息，或在左下角设置群通知。", "muted", True)
        m.addWidget(self.hint)
        self.stack = QStackedWidget()
        m.addWidget(self.stack, 1)
        self.split = QSplitter()
        self.split.setChildrenCollapsible(False)
        self.stack.addWidget(self.split)
        left, l = panel("base", 0)
        left.setMinimumWidth(275)
        self.split.addWidget(left)
        self.search = entry(placeholder="搜索任务、群名或发言人")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda: self.refresh())
        l.addWidget(self.search)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self.selected)
        l.addWidget(self.list, 1)
        self.detail, d = panel()
        self.detail.setMinimumWidth(440)
        self.split.addWidget(self.detail)
        self.split.setSizes([335, 560])
        self.badge = label("", "accent")
        self.due = label("", "muted")
        d.addLayout(row(self.badge, None, self.due))
        self.title = label("", "title", True)
        self.title.setMaximumHeight(96)
        d.addWidget(self.title)
        self.warn = label("", "warn", True)
        d.addWidget(self.warn)
        self.sources = label("", "muted", True)
        d.addWidget(self.sources)
        self.history = area()
        self.history.setReadOnly(True)
        self.history.setObjectName("log")
        d.addWidget(self.history, 1)
        self.undo = button("撤销上次", lambda: self.action("undo"))
        self.merge = button("关联", lambda: self.action("merge"))
        d.addLayout(
            row(
                button("编辑", lambda: self.action("edit")),
                self.merge,
                self.undo,
                None,
                button("删除", lambda: self.action("remove"), "danger"),
            )
        )
        self.complete = button("", lambda: self.action("toggle"))
        self.handoff = button("交给 Agent  →", lambda: self.action("handoff"), "primary")
        d.addLayout(row(self.complete, self.handoff))
        empty, e = panel()
        self.stack.addWidget(empty)
        e.addStretch()
        logo = label("")
        logo.setPixmap(icon().pixmap(64, 64))
        e.addLayout(row(None, logo, None))
        self.placeholder = label("", "title")
        e.addLayout(row(None, self.placeholder, None))
        e.addLayout(
            row(None, label("把分散的群消息整理成一项待办，保留每次补充与改期。", "muted"), None)
        )
        e.addSpacing(6)
        e.addLayout(
            row(
                None,
                button("试用跨群示例", lambda: self.capture(True)),
                button("收录第一条消息", self.capture, "primary"),
                None,
            )
        )
        e.addStretch()
        self.tray = QSystemTrayIcon(icon(), self)
        self.tray.setToolTip("拾事 · TaskCatch")
        menu = QMenu(self)
        menu.addAction("打开拾事", self.bring)
        menu.addAction("退出", self.close)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda why: self.bring() if why == QSystemTrayIcon.Trigger else None
        )
        self.tray.messageClicked.connect(self.bring)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()
        self.timers = []
        for delay, cb in ((160, self.drain), (2200, self.poll), (30000, self.remind)):
            timer = QTimer(self)
            timer.timeout.connect(cb)
            timer.start(delay)
            self.timers.append(timer)
        self.refresh()

    def bring(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def use_ai(self):
        return bool(self.key and self.db.setting("model", "gpt-4.1-mini"))

    def settings(self):
        dlg = Settings(self)
        if not dlg.exec():
            return
        self.db.configure(
            groups=dlg.groups.toPlainText().strip(),
            authors=dlg.authors.toPlainText().strip(),
            base=dlg.base.text().strip(),
            model=dlg.model.text().strip(),
        )
        self.key = dlg.key.text().strip()
        self.ai_enabled = dlg.ai.isChecked()
        self.generation += 1
        self.monitor = sources.Monitor()
        self.listening = dlg.listen.isChecked()
        self.permission = None
        self.hint.setText("设置已保存。通知接收和自动 AI 授权只在本次运行有效。")
        if self.listening:
            try:
                self.permission = sources.access()
                self.poll()
            except Exception as err:
                self.failed(err)
        self.refresh()

    def failed(self, err):
        self.listening = False
        msg = (
            str(err)
            if isinstance(err, PermissionError)
            else "通知接口不可用（" + type(err).__name__ + "），可改用手动导入。"
        )
        self.hint.setText(msg)
        self.refresh()

    def poll(self):
        if not self.listening or self.reading:
            return
        if self.permission is not None:
            if int(self.permission.status) == 0:
                return
            self.permission = None
        self.reading = True
        background(self.queue, ("read", self.generation), sources.read)

    def capture(self, sample=False):
        dlg = Import(self)
        if sample:
            dlg.sample()
        if not dlg.exec():
            return
        self.section = "all"
        self.search.clear()
        for group, author, body in dlg.items:
            self.jobs.append(
                (
                    body.strip(),
                    group.strip(),
                    author.strip(),
                    "手动",
                    datetime.now(),
                    dlg.ai.isChecked(),
                    self.generation,
                )
            )
        self.process()

    def drain(self):
        while not self.queue.empty():
            (kind, generation), res, err = self.queue.get()
            if kind == "read":
                self.reading = False
                if generation != self.generation:
                    continue
                if err:
                    self.failed(err)
                    continue
                if self.monitor.seen is None:
                    self.hint.setText("正在等待新微信通知。已跳过启动前的预览。")
                for item in self.monitor.fresh(res):
                    if self.db.in_scope(item.group, item.author):
                        self.jobs.append(
                            (
                                item.body,
                                item.group,
                                item.author,
                                "微信通知",
                                datetime.now(),
                                self.ai_enabled,
                                self.generation,
                            )
                        )
            elif kind == "ai":
                job = self.current
                self.current = None
                if generation == self.generation or job[3] == "手动":
                    self.commit(job, res, err)
        if self.jobs:
            self.process()

    def process(self):
        while self.current is None and self.jobs:
            job = self.jobs.popleft()
            body, g, a, origin, now, ai, gen = job
            if gen != self.generation and origin != "手动":
                continue
            if (
                ai
                and self.use_ai()
                and valid_message(body, g, a)
                and gen == self.generation
                and (origin == "手动" or self.db.in_scope(g, a))
            ):
                self.current = job
                args = (
                    self.db.setting("base", "https://api.openai.com/v1"),
                    self.db.setting("model", "gpt-4.1-mini"),
                    self.key,
                    body,
                    context(self.db.candidates()),
                    now,
                )
                self.hint.setText(f"AI 正在整理消息，另有 {len(self.jobs)} 条等待处理。")
                background(self.queue, ("ai", gen), lambda payload=args: request_ai(*payload))
                return
            self.commit(job)

    def commit(self, job, ai=None, err=None):
        uid, msg = self.db.receive(*job[:5], ai=ai)
        if uid and job[3] == "手动":
            self.active = uid
        if uid or job[3] == "手动" or err:
            self.hint.setText(("AI 不可用，已用本地规则 · " if err else "") + msg)
            self.refresh()

    def remind(self):
        for t, level in self.db.reminders():
            msg = "有待办已到期" if level == 2 else "有待办将在 30 分钟内到期"
            self.hint.setText(msg + " · " + t["title"][:36])
            if self.tray.isVisible():
                self.tray.showMessage("拾事", msg)
            self.refresh()

    def switch(self, key):
        self.section = key
        self.search.clear()
        self.refresh()

    def refresh(self):
        tasks = self.db.all()
        self.header.setText(self.sections[self.section])
        self.status.setText(
            ("接收中" if self.listening else "手动收录")
            + ("  ·  AI" if self.ai_enabled else "  ·  本地")
        )
        self.mode.setText(
            ("●  微信通知已开启" if self.listening else "○  通知接收已关闭")
            + "\n\n退出软件将停止接收与提醒"
        )
        for k, name in self.sections.items():
            n = sum(k == "all" or t["state"] == k for t in tasks)
            self.nav[k].setText(f"{name}    {n}")
            self.nav[k].setChecked(k == self.section)
        items = [t for t in tasks if self.section in ("all", t["state"])]
        if not items:
            self.stack.setCurrentIndex(1)
            self.placeholder.setText("从一条群消息开始" if not tasks else "这里还没有任务")
            return
        self.stack.setCurrentIndex(0)
        q = self.search.text().strip().casefold()
        self.list.blockSignals(True)
        self.list.clear()
        selected = 0
        for t in items:
            if (
                q
                and q
                not in (
                    t["title"] + " ".join(e["group"] + e["author"] + e["body"] for e in t["events"])
                ).casefold()
            ):
                continue
            if self.active == t["id"]:
                selected = self.list.count()
            it = QListWidgetItem()
            it.setData(Qt.UserRole, t["id"])
            it.setSizeHint(QSize(0, 90))
            self.list.addItem(it)
            card, b = panel("item", 9)
            b.setSpacing(4)
            title = " ".join(t["title"].split())
            b.addWidget(
                label(("★ " if t["urgent"] else "") + title[:15] + ("…" if len(title) > 15 else ""))
            )
            b.addWidget(label(LABELS[t["state"]] + "   ·   " + due_text(t), "muted"))
            self.list.setItemWidget(it, card)
        self.list.blockSignals(False)
        if self.list.count():
            self.list.setCurrentRow(selected)
        else:
            self.selected(None)

    def selected(self, item, *args):
        self.detail.setVisible(bool(item))
        if not item:
            return
        self.active = item.data(Qt.UserRole)
        t = self.db.get(self.active)
        if not t:
            return
        self.badge.setText(LABELS[t["state"]] + ("   /   优先" if t["urgent"] else ""))
        self.due.setText(due_text(t))
        self.title.setText(t["title"][:78] + ("…" if len(t["title"]) > 78 else ""))
        self.title.setToolTip("<p>" + html.escape(t["title"]) + "</p>")
        self.warn.setText(t["reason"])
        self.warn.setVisible(bool(t["reason"]))
        groups = {e["group"] for e in t["events"] if e["group"]}
        self.sources.setText(f"{len(groups)} 个群  ·  {len(t['events'])} 条记录   /   最新在前")
        lines = []
        for e in reversed(t["events"]):
            src = " · ".join(s for s in (e["group"], e["author"]) if s) or e["origin"]
            lines.append(
                f"{e['at'][5:]}    {OPS[e['op']]}    {src}\n"
                + ("AI 摘要  " + e["note"] + "\n" if e["note"] else "")
                + e["body"]
            )
        self.history.setPlainText("\n\n".join(lines))
        self.undo.setEnabled(len(t["events"]) > 1)
        self.merge.setEnabled(any(v["id"] != self.active for v in self.db.candidates()))
        self.complete.setText({"active": "标记完成", "review": "确认接单"}.get(t["state"], "重新打开"))
        self.handoff.setEnabled(t["state"] == "active")

    def action(self, op):
        uid = self.active
        t = self.db.get(uid)
        if not t:
            return
        try:
            if op == "handoff":
                return Handoff(self, t).exec()
            if op == "edit":
                dlg = Edit(self, t)
                if not dlg.exec():
                    return
                if t != self.db.get(uid):
                    return explain(self, "待办已更新，请重新编辑。")
                self.db.edit(uid, "edit", **dlg.values())
            if op == "toggle":
                self.db.edit(uid, "done" if t["state"] == "active" else "accept")
            if op == "undo":
                self.db.undo(uid)
            if op == "remove":
                if (
                    QMessageBox.question(
                        self, "删除待办", "永久删除这条待办及原始消息？已创建的工作区将保留。"
                    )
                    != QMessageBox.Yes
                ):
                    return
                self.db.remove(uid)
            if op == "merge":
                dlg = Merge(self, t, [v for v in self.db.candidates() if v["id"] != uid])
                if not dlg.exec():
                    return
                self.db.merge(uid, dlg.target.currentData(), dlg.op.currentData())
                self.active = dlg.target.currentData()
                self.section = "all"
            self.refresh()
            self.hint.setText("已更新待办")
        except ValueError as err:
            explain(self, str(err))

    def closeEvent(self, event):
        if self.current or self.jobs:
            if (
                QMessageBox.question(self, "退出", "还有未处理的消息，确定放弃并退出？")
                != QMessageBox.Yes
            ):
                return event.ignore()
        self.tray.hide()
        event.accept()
        QApplication.quit()


def main():
    check = sys.argv[1:] == ["--self-test"]
    if check:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv)
    app.setApplicationName("TaskCatch")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    app.setWindowIcon(icon())
    if check:
        if sys.platform == "win32":
            from winrt.windows.applicationmodel import AppInfo
            from winrt.windows.foundation import AsyncStatus
            from winrt.windows.foundation.collections import IVectorView
            from winrt.windows.ui.notifications.management import UserNotificationListener

            assert all((UserNotificationListener, AppInfo, AsyncStatus, IVectorView))
        if sys.platform == "darwin":
            from AppKit import NSRunningApplication
            from ApplicationServices import AXIsProcessTrusted

            assert AXIsProcessTrusted and NSRunningApplication
        with TemporaryDirectory() as tmp:
            db = Inbox(Path(tmp))
            window = Window(db)
            dlg = Import(window)
            dlg.sample()
            dlg.submit()
            for group, author, body in dlg.items:
                uid, _ = db.receive(body, group, author)
            window.refresh()
            if len(db.all()) != 1 or len(db.get(uid)["events"]) != 3:
                return 2
            Handoff(window, db.get(uid)).close()
            window.close()
            db.db.close()
        return 0
    home = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation))
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = QLockFile(str(home / "taskcatch.lock"))
    if not lock.tryLock(100):
        explain(None, "拾事已在运行，或本地数据目录不可写。")
        return 1
    window = Window(Inbox(home))
    window.show()
    return app.exec()
