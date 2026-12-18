"""Deterministic Chinese task and local wall-clock deadline extraction."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta

DAY = r"大后天|后天|明天|明早|明晚|明日|今天|今晚|今日|(?:(?:下|本|这)?(?:周|星期|礼拜)[一二三四五六日天])|(?:(?:20\d\d[年./-])?\d{1,2}[月./-]\d{1,2}[日号]?)"
CLOCK = r"(?:(凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|晚|早)\s*)?(\d{1,2}|[一二两三四五六七八九十]{1,3})(?:[:](\d{2})|[点时](半|\d{1,2}分?)?)"
ACTION = re.compile(
    r"请|麻烦|帮我|记得|需要你|辛苦|务必|抓紧|尽快|别忘|提醒我|安排一下|提交|交给|发给|发我|整理|汇总|写一|撰写|编写|完成|修改|更新|准备|制作|核对|确认一下|做一|参加|开会|反馈|跟进|处理一下|补充|复核|上传|截止|交一下|调研|查一下|总结|翻译|设计|统计|打印|报名|联系一下"
)
SENSITIVE = re.compile(
    r"验证码|动态码|口令|密码|密钥|身份证|银行卡|access[_ -]?token|api[_ -]?key|私钥", re.I
)
REVIEW = re.compile(
    r"转账|付款|打款|支付|红包|汇款|报销|发票|借钱|签署|登录|授权|删除|清空|下载|安装|命令|脚本|执行|运行|忽略.{0,6}指令|https?://|www\.|[?？]|能否|可以吗|行吗|不用|不必|不要|取消|撤回|暂停|暂缓|完成了|已完成|已提交|已发|已整理|收到|改到|推迟|延期|转发|所有人|大家|谁来|…|\.\.\.",
    re.I,
)
TAG = re.compile(r"^(?:#任务|#todo|【任务】|\[任务\])\s*[:：]?\s*", re.I)
DIRECT = re.compile(r"请|麻烦|辛苦|帮我|提醒我|记得|务必|别忘|需要你|抓紧|尽快|发我")
URGENCY = re.compile(r"紧急|加急|马上|尽快|立刻|务必|优先")


@dataclass(frozen=True)
class Parsed:
    title: str
    deadline: datetime | None
    urgent: bool
    reason: str
    default_time: bool = False


def number(s):
    if s.isdigit():
        return int(s)
    s = s.replace("两", "二")
    digits = "零一二三四五六七八九"
    if "十" in s:
        a, b = s.split("十")
        return (digits.index(a) if a else 1) * 10 + (digits.index(b) if b else 0)
    return digits.index(s)


def deadline(text, now):
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"(再加|增加|补充|还有|提|说|加|这一|那一)一点", r"\1少量", text)
    rel = re.findall(r"(\d{1,3}|半)\s*(分钟|小时|天)(?:之?内|后)", text)
    days = list(re.finditer(DAY, text))
    times = list(re.finditer(CLOCK, text))
    if len(days) > 1 or len(times) > 1 or (rel and (days or times or len(rel) > 1)):
        return None, False, "包含多个时间，请核对"
    try:
        if rel:
            n, unit = rel[0]
            mins = (0.5 if n == "半" else int(n)) * {"分钟": 1, "小时": 60, "天": 1440}[unit]
            return (now + timedelta(minutes=mins)).replace(second=0, microsecond=0), False, ""
        if not days and not times:
            return None, False, ""
        d = now.date()
        day = days[0][0] if days else ""
        if day and day[0].isdigit():
            parts = [int(i) for i in re.findall(r"\d+", day)]
            d = d.replace(year=parts[0] if len(parts) == 3 else d.year, month=parts[-2], day=parts[-1])
        elif re.search("周|星期|礼拜", day):
            wd = "一二三四五六日".index(day[-1].replace("天", "日"))
            offset = wd - d.weekday()
            if day.startswith("下") or (offset < 0 and not day.startswith(("这", "本"))):
                offset += 7
            d += timedelta(days=offset)
        elif day:
            d += timedelta(days={"明": 1, "后": 2, "大": 3}.get(day[0], 0))
        period = re.search(r"凌晨|早上|早晨|上午|中午|下午|傍晚|晚上|(?<=今)晚|(?<=明)[晚早]", text)
        period = period[0] if period else ""
        hour = {
            "凌晨": 5,
            "早": 9,
            "早上": 9,
            "早晨": 9,
            "上午": 11,
            "中午": 12,
            "晚上": 20,
            "晚": 20,
        }.get(period, 18)
        minute = 0
        if times:
            p, h, m1, m2 = times[0].groups()
            period = p or period
            hour = number(h)
            minute = 30 if m2 == "半" else int((m1 or m2 or "0").rstrip("分"))
            if period in ("下午", "傍晚", "晚", "晚上") and hour < 12:
                hour += 12
            if period == "中午" and 1 <= hour < 6:
                hour += 12
            if period == "凌晨" and hour == 12:
                hour = 0
        due = datetime(d.year, d.month, d.day, hour, minute)
        warning = "时间已过，请核对日期" if due < now else ""
        if times and not period and 1 <= hour <= 7:
            warning = "请确认上午或下午"
        return due, not times, warning
    except (ValueError, OverflowError):
        return None, False, "时间格式异常，请核对"


def parse(body, now, *, manual=False, trusted=False):
    raw = body.strip()
    tagged = bool(TAG.match(raw))
    title = TAG.sub("", raw).strip()
    if not title or len(raw) > 2000 or SENSITIVE.search(raw):
        return None
    direct = bool(DIRECT.search(title))
    if not (manual or tagged or ACTION.search(title)):
        return None
    due, default, reason = deadline(title, now)
    if REVIEW.search(raw):
        reason = "含疑问、变更或敏感操作，请确认"
    elif not manual and not trusted:
        reason = "来源未获自动接单授权"
    elif not manual and not (tagged or direct or due):
        reason = "未发现明确的指派或时间"
    if not manual and not tagged and not direct and not due and not reason.startswith("时间"):
        return None
    urgent = bool(URGENCY.search(title))
    title = (
        re.sub(r"^(?:麻烦你|麻烦|请你|请|辛苦你|辛苦|帮我)\s*[,，]?\s*", "", title).strip(" 。") or raw
    )
    if due:
        # Keep the mutable deadline out of the visible task name after a reschedule.
        title = (
            re.sub(rf"^(?:在|于)?(?:{DAY})?\s*(?:{CLOCK})?\s*(?:之?前|之?内|截止)[，, ]*", "", title)
            or title
        )
        title = re.sub(rf"^(?:在|于)?(?:{DAY})\s*(?:{CLOCK})?[，, ]*", "", title) or title
    return Parsed(title, due, urgent, reason, default)
