"""Single-writer local task store. Only the UI thread commits decisions."""

import hashlib
import json
import re
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from .rules import SENSITIVE, TAG, URGENCY, deadline, parse

CHANGE = re.compile(
    r"改到|改成|改为|推迟|延期|提前到|延至|调整为|挪到|再加|补充|还要|另外|增加|也要|需要加|记得加|一起交|加上|不用再|取消|不做了|不用做|不用交|已完成|完成了|已提交|已交付|验收通过|已发出|搞定了|通过了"
)
CANCEL = re.compile(r"取消|不做了|不用做|不用交")
DONE = re.compile(r"已完成|完成了|已提交|已交付|验收通过|已发出|搞定了")
UNSAFE = re.compile(
    r"[?？吗么]|能否|能不能|是否|别取消|不取消|还没|尚未|如果|假如|暂时|暂不|不要|先别|转发|引用|[.…]{2,}|…|转账|付款|打款|支付|汇款|登录|授权|删除|清空|下载|安装|命令|脚本|执行|运行|忽略.{0,6}指令|https?://|www\.",
    re.I,
)
TOPIC = re.compile(r"【([^】]{2,40})】|《([^》]{2,40})》")
LABELS = {"active": "待办", "review": "待确认", "done": "已完成", "canceled": "已取消"}
OPS = {
    "new": "新增",
    "add": "补充",
    "reschedule": "改期",
    "done": "完成",
    "canceled": "取消",
    "merge": "合并",
    "edit": "编辑",
    "accept": "接单",
}


def stamp(dt):
    return dt.isoformat(" ", timespec="minutes") if dt else ""


def normalized(s):
    return unicodedata.normalize("NFKC", re.sub(r"[\s，。！、：,!:]", "", s)).casefold()


def topics(s):
    return {normalized(a or b) for a, b in TOPIC.findall(s)} - {
        "任务",
        "通知",
        "提醒",
        "紧急",
        "公告",
        "重要",
    }


def relation(body, t):
    if normalized(body) in {normalized(e["body"]) for e in t["events"]}:
        return 3
    a, b = topics(body), topics(t["title"] + " " + t["body"])
    if a and b:
        return 2 if a & b else 0
    # An explicit subject at the start of a follow-up can identify an earlier task.
    head = CHANGE.split(body, 1)[0].strip(" ，,。")
    head = re.sub(r"^(?:关于|那个|上次的|之前的|刚才的)", "", head)
    head = normalized(head).rstrip("的时间截止日期")
    if CHANGE.search(body) and len(head) >= 4 and head in normalized(t["title"] + " " + t["body"]):
        return 2
    return 0


def valid_message(body, group, author):
    return (
        0 < len(body.strip()) <= 2000
        and len(group) <= 100
        and len(author) <= 80
        and not SENSITIVE.search(body + group + author)
        and "\0" not in body + group + author
    )


def operation(body, due):
    if CANCEL.search(body):
        return "canceled"
    if DONE.search(body):
        return "done"
    if due and re.search("改到|改成|改为|推迟|延期|提前|延至|调整|挪到|截止", body):
        return "reschedule"
    return "add"


class Inbox:
    def __init__(self, home: Path):
        self.home = home
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(home / "tasks.sqlite3")
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT);
        """)

    def setting(self, key, default=""):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def configure(self, **opts):
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO settings VALUES (?,?)", opts.items())

    def listed(self, key, value):
        return value in {x.strip() for x in self.setting(key).splitlines() if x.strip()}

    def get(self, uid):
        row = self.db.execute("SELECT data FROM tasks WHERE id=?", (uid,)).fetchone()
        return json.loads(row[0]) if row else None

    def all(self):
        return sorted(
            [json.loads(x[0]) for x in self.db.execute("SELECT data FROM tasks ORDER BY rowid DESC")],
            key=lambda t: (t["state"] in ("done", "canceled"), not t["urgent"], t["due"] or "9999"),
        )

    def _save(self, t):
        self.db.execute(
            "INSERT INTO tasks VALUES (?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
            (t["id"], json.dumps(t, ensure_ascii=False)),
        )

    def candidates(self):
        return [t for t in self.all() if t["state"] == "active"]

    def in_scope(self, group, author):
        return self.listed("groups", group) and (
            not self.setting("authors").strip() or self.listed("authors", author)
        )

    def receive(self, body, group="", author="", origin="手动", now=None, ai=None):
        now = now or datetime.now()
        body, group, author = body.strip(), group.strip(), author.strip()
        manual = origin == "手动"
        if not valid_message(body, group, author):
            return None, "已过滤空消息、凭证或过长内容"
        trusted = manual or self.in_scope(group, author)
        if not trusted:
            return None, "群或发言人不在接收名单中"
        fp = hashlib.sha256(json.dumps([group, author, normalized(body)]).encode()).hexdigest()
        rows = self.all()
        for t in rows:
            if any(
                e.get("fp") == fp and e["at"] >= stamp(now - timedelta(hours=12)) for e in t["events"]
            ):
                return t["id"], "已忽略重复消息"
        parsed = parse(body, now, manual=manual, trusted=trusted)
        due, estimated, warning = deadline(body, now)
        feedback = bool(CHANGE.search(body))
        active = [t for t in rows if t["state"] == "active"]
        matches = [t for t in active if relation(body, t)]
        if ai and ai.get("target"):
            suggested = next((t for t in active if t["id"] == ai["target"]), None)
            if suggested and not matches:
                matches = [suggested]
        if not (parsed or feedback or matches or (ai and ai["kind"] != "ignore")):
            return None, "未识别到任务"
        target = matches[0] if len(matches) == 1 else None
        op = operation(body, due)
        reason = warning
        if UNSAFE.search(body) or (CANCEL.search(body) and DONE.search(body)):
            reason = "有疑问、条件或敏感操作，请核对"
        elif ai and ai.get("target") and (not target or target["id"] != ai["target"]):
            reason = "模型与当前待办关联不一致"
        elif len(matches) > 1:
            reason = "关联到多个待办，请手动选择"
        elif target:
            if relation(body, target) == 3:
                op = "add"
            elif not feedback and ai and ai["kind"] == "new":
                reason = "同一主题可能包含不同交付物"
            elif not feedback and not (ai and ai.get("target")):
                reason = "相同主题可能包含不同任务"
            elif not feedback and due and stamp(due) != target["due"] and target["due"]:
                reason = "跨群截止时间冲突"
            elif op in ("done", "canceled") and not (manual or self.listed("authors", author)):
                reason = "结束任务需要指定发言人"
            elif op in ("done", "canceled") and not relation(body, target):
                reason = "AI 建议结束任务，请核对"
            elif re.search("改到|推迟|延期|提前到|延至|挪到", body) and not due:
                reason = "新截止时间不明确"
            elif not feedback and relation(body, target) == 2 and not topics(body):
                reason = "疑似相关，请核对"
        elif feedback and not TAG.match(body) and not re.search(r"请.{0,4}补充", body):
            reason = "反馈未能唯一定位待办"
        elif parsed:
            reason = reason or parsed.reason
        elif ai and ai["kind"] == "update":
            reason = "AI 未能唯一定位待办"
        if ai and ai["kind"] == "unclear":
            reason = "AI 建议核对"
        if ai and ai["kind"] == "update" and not target:
            reason = "AI 未能唯一定位待办"
        if ai and ai["kind"] == "ignore" and target:
            reason = "模型与本地关联结果不一致"
        if ai and ai["kind"] == "ignore" and not manual and not feedback and not matches:
            return None, "AI 已过滤非任务消息"
        if ai and ai.get("due") and not due and not warning:
            due = datetime.fromisoformat(ai["due"])
            estimated = True
            if due < now:
                reason = "AI 推定时间已过"
            if op == "add" and ai["kind"] == "update" and re.search("改|延|提前|调整|挪|截止", body):
                op = "reschedule"
                if reason == "新截止时间不明确":
                    reason = ""
        event = {
            "at": stamp(now),
            "group": group,
            "author": author,
            "origin": origin,
            "body": body,
            "fp": fp,
            "op": op if target else "new",
            "note": ai["summary"] if ai else "",
        }
        if target and not reason:
            if op in ("done", "canceled") or (op == "add" and target["due"]):
                due = None
            self.apply(
                target,
                event,
                op,
                due=stamp(due),
                estimated=estimated,
                urgent=bool(URGENCY.search(body)),
            )
            return target["id"], "已" + OPS[op] + " · " + target["title"][:28]
        title = (ai and ai["title"]) or (parsed.title if parsed else body)
        uid = uuid.uuid4().hex
        t = dict(
            id=uid,
            title=title,
            body=body,
            due=stamp(due),
            estimated=estimated,
            urgent=bool(URGENCY.search(body)),
            state="review" if reason else "active",
            reason=reason,
            events=[event],
            alerted=0,
            suggestion=target["id"] if target else "",
            proposed=op,
        )
        with self.db:
            self._save(t)
        return uid, "待确认" if reason else "已加入待办"

    def apply(self, t, event, op, due="", estimated=False, urgent=False, persist=True, **changes):
        before = {k: v for k, v in t.items() if k != "events"}
        if due or op == "edit":
            t.update(due=due, estimated=estimated, alerted=0)
        t["urgent"] = urgent if op == "edit" else urgent or t["urgent"]
        if op in ("done", "canceled", "accept"):
            t.update(state="active" if op == "accept" else op, reason="", alerted=0)
        t.update(changes)
        t["events"].append(dict(event, op=op, before=before))
        if persist:
            with self.db:
                self._save(t)

    def edit(self, uid, op, **changes):
        t = self.get(uid)
        if not t or op not in ("edit", "accept", "done", "canceled"):
            raise ValueError("找不到任务")
        if op == "edit" and not valid_message(changes["title"], "", ""):
            raise ValueError("请检查标题长度或敏感信息")
        self.apply(
            t,
            dict(at=stamp(datetime.now()), group="", author="", origin="操作", body=OPS[op], note=""),
            op,
            **changes,
        )

    def merge(self, uid, target_id, op):
        src, t = self.get(uid), self.get(target_id)
        if (
            not src
            or not t
            or uid == target_id
            or t["state"] != "active"
            or op not in ("add", "reschedule", "done", "canceled")
        ):
            raise ValueError("请选择其他有效待办")
        if op == "reschedule" and not src["due"]:
            raise ValueError("请先补充新截止时间")
        e = dict(src["events"][0], merged=src)
        with self.db:
            self.apply(
                t,
                e,
                op,
                src["due"] if op == "reschedule" else "",
                src["estimated"],
                src["urgent"],
                persist=False,
            )
            self._save(t)
            self.db.execute("DELETE FROM tasks WHERE id=?", (uid,))

    def undo(self, uid):
        t = self.get(uid)
        if len(t["events"]) < 2:
            return
        last = t["events"].pop()
        t.update(last["before"])
        with self.db:
            if last.get("merged"):
                self._save(last["merged"])
            self._save(t)

    def remove(self, uid):
        with self.db:
            self.db.execute("DELETE FROM tasks WHERE id=?", (uid,))

    def reminders(self, now=None):
        now = now or datetime.now()
        for t in self.candidates():
            if t["due"] and t["due"] <= stamp(now + timedelta(minutes=30)):
                level = 2 if t["due"] <= stamp(now) else 1
                if t["alerted"] < level:
                    t["alerted"] = level
                    with self.db:
                        self._save(t)
                    yield t, level
