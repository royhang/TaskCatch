"""Qt desktop UI components."""

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from .assistant import cli, endpoint, prompt, workspace
from .store import OPS, stamp

STYLE = """
* {font-family:"Microsoft YaHei UI","PingFang SC","Segoe UI";font-size:14px;color:#192b31;}
QMainWindow,QDialog,QWidget#base {background:#f5f7f8;}
QWidget#side {background:#152f35;}
QWidget#card,QListWidget {background:white;border:1px solid #dfe6e7;border-radius:13px;}
QLabel {background:transparent;border:none;}
QLabel#brand {color:white;font-size:23px;font-weight:bold;}
QLabel#light {color:#abcbca;font-size:12px;}
QLabel#head {font-size:25px;font-weight:bold;}
QLabel#title {font-size:19px;font-weight:bold;}
QLabel#muted {color:#62767b;font-size:13px;}
QLabel#accent {color:#087765;font-size:13px;font-weight:bold;}
QLabel#warn {color:#9c590d;background:#fff3da;border-radius:6px;padding:8px;}
QLabel#badge {color:#116656;background:#ddf4eb;border-radius:8px;padding:5px 10px;}
QPushButton {background:white;border:1px solid #d5e0e0;border-radius:8px;padding:8px 14px;font-weight:500;}
QPushButton:hover {background:#ebf5f2;border-color:#94b9b4;}
QPushButton:pressed {background:#d5ece7;}
QPushButton:disabled {color:#9faeae;background:#edf1f1;}
QPushButton#primary {background:#087769;color:white;border-color:#087769;font-weight:bold;}
QPushButton#primary:hover {background:#056255;}
QPushButton#primary:disabled {background:#adbfbd;border-color:#adbfbd;}
QPushButton#nav {text-align:left;padding:12px 15px;color:#d7e8e7;background:transparent;border:none;}
QPushButton#nav:checked,QPushButton#nav:hover {background:#275056;color:white;}
QPushButton#danger {color:#ab4141;}
QLineEdit,QTextEdit,QComboBox,QDateTimeEdit {background:white;border:1px solid #d5dfe0;border-radius:8px;padding:8px;selection-background-color:#097769;}
QLineEdit:focus,QTextEdit:focus {border-color:#098a78;}
QListWidget {padding:5px;outline:none;}
QListWidget::item {border:1px solid transparent;border-radius:9px;padding:3px;}
QListWidget::item:selected {background:#e5f6f1;border:1px solid #b4e3d5;}
QListWidget::item:hover:!selected {background:#f3f7f7;}
QTextEdit#log {background:#f7f9f9;border:none;padding:10px;}
QTabWidget::pane {background:white;border:1px solid #dde6e6;border-radius:8px;}
QTabBar::tab {padding:10px 16px;}
QTabBar::tab:selected {color:#087769;border-bottom:2px solid #087769;}
QToolTip {background:white;color:#152f35;}
"""


def icon():
    pix = QPixmap(128, 128)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#087769"))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 0, 128, 128, 30, 30)
    p.setPen(QPen(QColor("#bcf4d4"), 12, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(30, 65, 54, 89)
    p.drawLine(54, 89, 98, 40)
    p.end()
    return QIcon(pix)


def label(s, style="", wrap=False):
    w = QLabel(s)
    w.setTextFormat(Qt.PlainText)
    w.setWordWrap(wrap)
    w.setObjectName(style)
    w.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return w


def button(text, cb, style=""):
    w = QPushButton(text)
    w.setObjectName(style)
    w.clicked.connect(lambda: cb())
    w.setCursor(Qt.PointingHandCursor)
    w.setAutoDefault(False)
    return w


def row(*widgets):
    h = QHBoxLayout()
    for w in widgets:
        if w is None:
            h.addStretch()
        else:
            h.addWidget(w)
    return h


def entry(text="", placeholder=""):
    w = QLineEdit(text)
    w.setPlaceholderText(placeholder)
    return w


def area(text="", placeholder="", height=0):
    w = QTextEdit()
    w.setAcceptRichText(False)
    w.setPlainText(text)
    w.setPlaceholderText(placeholder)
    if height:
        w.setFixedHeight(height)
    return w


def explain(parent, msg):
    box = QMessageBox(parent)
    box.setTextFormat(Qt.PlainText)
    box.setWindowTitle("拾事")
    box.setText(msg)
    box.exec()


class Dialog(QDialog):
    def __init__(self, parent, title, description):
        super().__init__(parent)
        self.setWindowTitle(title + " · 拾事")
        self.setMinimumWidth(520)
        self.layout_box = QVBoxLayout(self)
        self.layout_box.setContentsMargins(24, 24, 24, 24)
        self.layout_box.setSpacing(14)
        self.layout_box.addWidget(label(title, "title"))
        self.layout_box.addWidget(label(description, "muted", True))

    def finish(self, text="保存", cb=None):
        self.layout_box.addLayout(
            row(None, button("取消", self.reject), button(text, cb or self.accept, "primary"))
        )


class Import(Dialog):
    def __init__(self, parent):
        super().__init__(
            parent, "收录消息", "粘贴一条完整消息，或批量导入多条群聊。手动收录会跳过群与发言人名单。"
        )
        self.resize(590, 490)
        self.group = entry(placeholder="来源群（可选）")
        self.author = entry(placeholder="发言人（可选）")
        self.layout_box.addLayout(row(self.group, self.author))
        self.batch = QCheckBox("批量模式，每行填写「群名 | 发言人 | 消息」")
        self.layout_box.addWidget(self.batch)
        self.body = area(placeholder="例如，周五下午三点前请整理好【项目周报】")
        self.layout_box.addWidget(self.body)
        self.ai = QCheckBox("使用已配置的 AI 接口整理本次输入与候选待办")
        self.ai.setEnabled(parent.use_ai())
        self.layout_box.addLayout(row(self.ai, None, button("填入跨群示例", self.sample)))
        self.finish("识别并收录", self.submit)

    def sample(self):
        self.batch.setChecked(True)
        self.ai.setChecked(False)
        self.body.setPlainText(
            "项目协作群 | 林老师 | 请在明天下午三点前整理【春季调研报告】，附上问卷统计。\n"
            "资料共享群 | 林老师 | 【春季调研报告】再加一页样本来源说明。\n"
            "项目协作群 | 林老师 | 【春季调研报告】改到后天上午十点交。"
        )

    def submit(self):
        text = self.body.toPlainText().strip()
        if not text:
            return
        self.items = [(self.group.text(), self.author.text(), text)]
        if self.batch.isChecked():
            self.items = [
                [v.strip() for v in line.split("|", 2)] for line in text.splitlines() if line.strip()
            ]
            if len(self.items) > 100 or any(len(x) != 3 or not x[2] for x in self.items):
                return explain(self, "每行需要两根竖线分隔群名、发言人和消息，每次最多 100 条。")
        self.accept()


class Settings(Dialog):
    def __init__(self, parent):
        super().__init__(
            parent,
            "接收与整理",
            "默认只在本机处理。开启通知后，系统可能授予读取所有通知的权限，软件仅筛选微信预览。",
        )
        self.resize(635, 570)
        db = parent.db
        tabs = QTabWidget()
        self.layout_box.addWidget(tabs)

        def pane(name):
            w = QWidget()
            tabs.addTab(w, name)
            v = QVBoxLayout(w)
            v.setContentsMargins(16, 16, 16, 16)
            return v

        v = pane("群消息")
        self.listen = QCheckBox("本次运行期间接收微信系统通知（实验）")
        self.listen.setChecked(parent.listening)
        v.addWidget(self.listen)
        v.addWidget(label("允许的群名 · 每行一个，按通知标题精确匹配", "accent"))
        self.groups = area(db.setting("groups"), "项目协作群\n资料共享群", 92)
        v.addWidget(self.groups)
        v.addWidget(label("允许的发言人 · 每行一个，留空接收群内所有人", "accent"))
        self.authors = area(db.setting("authors"), "林老师", 70)
        v.addWidget(self.authors)
        v.addWidget(
            label(
                "仅识别新出现的通知。静音、自绘弹窗、隐藏预览可能漏收。macOS 需辅助功能权限。显示名可能重名，无法验证真实身份。",
                "muted",
                True,
            )
        )
        v.addStretch()
        v = pane("AI 整理")
        self.ai = QCheckBox("为所有符合名单的新通知调用 AI（仅本次运行）")
        self.ai.setChecked(parent.ai_enabled)
        v.addWidget(self.ai)
        form = QFormLayout()
        self.base = entry(db.setting("base", "https://api.openai.com/v1"))
        self.model = entry(db.setting("model", "gpt-4.1-mini"))
        self.key = entry(parent.key, "仅保留到退出，或设置 TASKCATCH_API_KEY")
        self.key.setEchoMode(QLineEdit.Password)
        form.addRow("Base URL", self.base)
        form.addRow("模型名称", self.model)
        form.addRow("API Key", self.key)
        v.addLayout(form)
        v.addWidget(
            label(
                "兼容 Chat Completions。每条符合名单的消息（包括闲聊）及最多 20 条进行中的待办标题、编号、截止时间会发给此接口。手动导入需另行勾选。",
                "warn",
                True,
            )
        )
        v.addWidget(
            label(
                "使用前请确认有权处理群消息并核对接口域名。不会附带群名、发言人字段或工作区文件。请求失败时使用本地规则。",
                "muted",
                True,
            )
        )
        self.base.textChanged.connect(lambda: self.key.clear())
        v.addStretch()
        v = pane("本地数据")
        v.addWidget(
            label(
                "待办、消息历史和工作区保存在当前用户目录，未额外加密。删除待办不会删除已生成的工作区或外部副本。",
                "muted",
                True,
            )
        )
        v.addWidget(label(str(db.home), "accent", True))
        v.addWidget(
            button("打开数据目录", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(db.home))))
        )
        v.addStretch()
        self.finish("应用设置", self.submit)

    def submit(self):
        if self.listen.isChecked() and not self.groups.toPlainText().strip():
            return explain(self, "请先填写至少一个允许接收的群名。")
        if self.key.text().strip() or self.ai.isChecked():
            try:
                endpoint(self.base.text().strip())
            except ValueError as e:
                return explain(self, str(e))
            if not self.model.text().strip() or not self.key.text().strip():
                return explain(self, "请填写模型名称和 API Key。")
        self.accept()


class Edit(Dialog):
    def __init__(self, parent, t):
        super().__init__(parent, "编辑待办", "修改后的字段用于生成提示词，原消息保留在历史中。")
        self.title = area(t["title"], height=105)
        self.layout_box.addWidget(self.title)
        self.urgent = QCheckBox("优先处理")
        self.urgent.setChecked(t["urgent"])
        self.due = QCheckBox("截止时间")
        self.due.setChecked(bool(t["due"]))
        self.time = QDateTimeEdit(
            datetime.fromisoformat(t["due"]) if t["due"] else datetime.now() + timedelta(days=1)
        )
        self.time.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.time.setCalendarPopup(True)
        self.time.setEnabled(self.due.isChecked())
        self.due.toggled.connect(self.time.setEnabled)
        self.layout_box.addLayout(row(self.due, self.time, None, self.urgent))
        self.finish()

    def values(self):
        return dict(
            title=self.title.toPlainText().strip(),
            urgent=self.urgent.isChecked(),
            due=stamp(self.time.dateTime().toPython()) if self.due.isChecked() else "",
        )


class Merge(Dialog):
    def __init__(self, parent, t, options):
        super().__init__(
            parent, "关联到已有待办", "当前记录会并入目标待办。可在目标待办中撤销此次合并。"
        )
        self.target = QComboBox()
        self.op = QComboBox()
        for item in options:
            self.target.addItem(item["title"][:36], item["id"])
            if item["id"] == t["suggestion"]:
                self.target.setCurrentIndex(self.target.count() - 1)
        for key in ("add", "reschedule", "done", "canceled"):
            self.op.addItem(
                OPS[key] + (" · " + (t["due"] or "请先设置截止时间") if key == "reschedule" else ""),
                key,
            )
        self.layout_box.addWidget(self.target)
        self.layout_box.addWidget(self.op)
        self.finish("确认关联")


class Handoff(Dialog):
    def __init__(self, parent, t):
        super().__init__(
            parent,
            "交给 Agent",
            "预览并修改提示词，按需加入资料副本。消息不会自动触发 Agent，也不会自动向微信发消息。",
        )
        self.resize(800, 735)
        self.t = t
        self.paths = []
        self.root = None
        self.process = None
        self.platform = QComboBox()
        self.platform.addItems(["Codex CLI", "Claude Code", "Cursor / 其他（复制）"])
        self.add_btn = button("添加资料", self.add)
        self.clear_btn = button("清空资料", lambda: self.set_files([]))
        self.layout_box.addLayout(
            row(label("目标平台", "accent"), self.platform, None, self.add_btn, self.clear_btn)
        )
        self.files = label("未添加资料", "muted", True)
        self.layout_box.addWidget(self.files)
        self.text = area(prompt(t))
        self.layout_box.addWidget(self.text, 1)
        self.info = label("", "warn", True)
        self.layout_box.addWidget(self.info)
        self.status = label("", "muted", True)
        self.layout_box.addWidget(self.status)
        self.send = button("", self.run, "primary")
        self.layout_box.addLayout(
            row(
                button("复制提示词", self.copy),
                button("准备并打开工作区", self.open_folder),
                None,
                self.send,
            )
        )
        self.platform.currentIndexChanged.connect(self.update_info)
        self.text.textChanged.connect(self.invalidate)
        self.update_info()

    def invalidate(self):
        self.root = None

    def update_info(self):
        i = self.platform.currentIndex()
        self.send.setText(["发送给 Codex", "发送给 Claude", "复制并打开工作区"][i])
        self.info.setText(
            [
                "点击发送将调用本地 Codex CLI（工作区可写）。模型可能读取并上传资料，消耗你的额度。请先检查提示词和文件。",
                "点击发送将调用本地 Claude Code（仅规划和读取）。模型可能读取并上传资料，消耗你的额度。",
                "此平台使用剪贴板交接。请在自己的 Agent 中打开生成的工作区并粘贴提示词。",
            ][i]
        )

    def add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要复制的资料")
        if paths:
            self.set_files(list(dict.fromkeys(self.paths + paths)))

    def set_files(self, paths):
        if (
            self.text.toPlainText() != prompt(self.t, self.paths)
            and QMessageBox.question(
                self, "刷新提示词", "更改附件将重新生成提示词，覆盖手动编辑。继续吗？"
            )
            != QMessageBox.Yes
        ):
            return
        self.paths = paths
        self.text.setPlainText(prompt(self.t, paths))
        self.files.setText("  ·  ".join(Path(p).name for p in paths) or "未添加资料")
        self.files.setToolTip("\n".join(paths))
        self.invalidate()

    def copy(self):
        QApplication.clipboard().setText(self.text.toPlainText())
        self.status.setText("提示词已复制")

    def prepare(self):
        if not self.root:
            self.root = workspace(
                self.parent().db.home, self.t["id"], self.text.toPlainText(), self.paths
            )
        return self.root

    def open_folder(self):
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.prepare())))
        except (ValueError, OSError) as e:
            explain(self, str(e))

    def run(self):
        latest = self.parent().db.get(self.t["id"])
        if not latest or latest["events"] != self.t["events"]:
            return explain(self, "这项待办已有新变动，请重新打开并核对后再发送。")
        if self.platform.currentIndex() == 2:
            self.copy()
            return self.open_folder()
        try:
            cmd = cli(self.platform.currentText())
            if self.process:
                self.invalidate()
            root = self.prepare()
        except (ValueError, OSError) as e:
            return explain(self, str(e))
        self.process = p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.remove("TASKCATCH_API_KEY")
        p.setProcessEnvironment(env)
        p.setWorkingDirectory(str(root))
        p.setStandardOutputFile(str(root / "AGENT.txt"))
        p.setStandardErrorFile(str(root / "AGENT.log"))
        p.finished.connect(lambda code, status: self.finished_run(code))
        p.errorOccurred.connect(
            lambda error: self.finished_run(-1) if error == QProcess.FailedToStart else None
        )
        for w in (self.send, self.text, self.platform, self.add_btn, self.clear_btn):
            w.setEnabled(False)
        self.status.setText("Agent 正在处理，请保留此窗口。输出保存在工作区。")
        p.start(cmd[0], cmd[1:])
        p.write(self.text.toPlainText().encode())
        p.closeWriteChannel()

    def finished_run(self, code):
        self.status.setText(
            "已完成，打开工作区查看 AGENT.txt 和 outputs。"
            if code == 0
            else "未完成，请检查 CLI 登录状态和工作区 AGENT.log。"
        )
        for w in (self.send, self.text, self.platform, self.add_btn, self.clear_btn):
            w.setEnabled(True)

    def reject(self):
        if self.process and self.process.state() != QProcess.NotRunning:
            if (
                QMessageBox.question(
                    self,
                    "停止运行",
                    "Agent 正在运行。终止本地 CLI 并退出交接窗口？已完成的操作不会撤销。",
                )
                != QMessageBox.Yes
            ):
                return
            self.process.kill()
            self.process.waitForFinished(2000)
        super().reject()
