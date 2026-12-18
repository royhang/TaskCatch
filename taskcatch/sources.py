"""Read OS notification previews only. Never open a messaging client."""

import asyncio
import re
import sys
from dataclasses import dataclass

APPS = {"微信", "wechat", "weixin", "微信电脑版"}


@dataclass(frozen=True)
class Preview:
    key: str
    group: str
    author: str
    body: str


def decode(key, lines):
    lines = [s.strip() for s in lines if s and s.strip()]
    if len(lines) < 2:
        return None
    group = re.sub(r"^\[\d+条\]\s*", "", lines[0])
    text = re.sub(r"^\[\d+条\]\s*", "", "\n".join(lines[1:]))
    m = re.match(r"^([^:：\n]{1,40})[：:]\s*(.+)$", text, re.S)
    author, body = m.groups() if m else ("", text)
    if not body or body in ("[图片]", "[文件]", "你收到了一条消息", "你收到一条新消息"):
        return None
    return Preview(str(key), group, author.strip(), body.strip())


def access():
    if sys.platform == "win32":
        from winrt.windows.ui.notifications.management import UserNotificationListener
        from winrt.windows.ui.notifications.management import (
            UserNotificationListenerAccessStatus as Status,
        )

        listener = UserNotificationListener.current
        if listener.get_access_status() == Status.UNSPECIFIED:
            return listener.request_access_async()
        if listener.get_access_status() != Status.ALLOWED:
            raise PermissionError("请在系统隐私设置中允许访问通知")
    elif sys.platform == "darwin":
        from ApplicationServices import AXIsProcessTrusted

        if not AXIsProcessTrusted():
            raise PermissionError("请在系统设置 → 隐私与安全性 → 辅助功能中授权后重启")
    else:
        raise PermissionError("当前系统仅支持手动导入")


async def windows():
    from winrt.windows.ui.notifications import NotificationKinds
    from winrt.windows.ui.notifications.management import UserNotificationListener
    from winrt.windows.ui.notifications.management import UserNotificationListenerAccessStatus as Status

    listener = UserNotificationListener.current
    if listener.get_access_status() != Status.ALLOWED:
        raise PermissionError("未获得系统通知权限")
    notifications = await listener.get_notifications_async(NotificationKinds.TOAST)
    result = []
    for n in sorted(notifications, key=lambda item: item.creation_time):
        try:
            if n.app_info.display_info.display_name.casefold() not in APPS:
                continue
            binding = n.notification.visual.get_binding("ToastGeneric")
            if binding:
                p = decode(f"{n.id}:{n.creation_time}", [e.text for e in binding.get_text_elements()])
                if p:
                    result.append(p)
        except (OSError, AttributeError):
            continue
    return result


def mac():
    from AppKit import NSRunningApplication
    from ApplicationServices import (
        AXIsProcessTrusted,
        AXUIElementCopyAttributeValue,
        AXUIElementCreateApplication,
    )

    if not AXIsProcessTrusted():
        raise PermissionError("需要辅助功能权限")

    def attr(node, key):
        err, v = AXUIElementCopyAttributeValue(node, key, None)
        return None if err else v

    def walk(node, depth=0):
        if depth > 10:
            return []
        fields = []
        for k in ("AXTitle", "AXDescription", "AXValue"):
            v = attr(node, k)
            if isinstance(v, str) and v and v not in fields:
                fields.append(v)
        for child in (attr(node, "AXChildren") or [])[:40]:
            fields.extend(walk(child, depth + 1))
        return fields

    result = []
    for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        "com.apple.notificationcenterui"
    ):
        root = AXUIElementCreateApplication(app.processIdentifier())
        for win in attr(root, "AXWindows") or []:
            fields = list(dict.fromkeys(walk(win)))
            apps = [i for i, v in enumerate(fields) if v.casefold() in APPS]
            # Skip the full notification centre with mixed app sections.
            if len(apps) != 1 or len(fields) > 12:
                continue
            parts = fields[apps[0] + 1 :]
            if len(parts) != 2:
                continue
            item = decode(str(hash(tuple(parts))), parts)
            if item:
                result.append(item)
    return result


def read():
    if sys.platform == "darwin":
        return mac()
    from winrt.runtime import MTA, init_apartment, uninit_apartment

    init_apartment(MTA)
    try:
        return asyncio.run(windows())
    finally:
        uninit_apartment()


class Monitor:
    def __init__(self):
        self.seen = None

    def fresh(self, rows):
        keys = set()
        out = []
        for item in rows:
            key = (item.key, item.group, item.author, item.body)
            if self.seen is not None and key not in self.seen and key not in keys:
                out.append(item)
            keys.add(key)
        self.seen = keys
        return out
