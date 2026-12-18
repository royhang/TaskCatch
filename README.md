# 拾事 · TaskCatch

把分散在多个群里的工作要求整理成一份可追溯的待办，再由你决定把哪些资料交给自己的 Agent。

最初的场景是导师在不同课题群里布置工作、补充要求和调整时间。同样的流程也适用于团队协作、客户反馈和个人项目。

![跨群任务和变更时间线](docs/overview.png)

## 三条消息，一份待办

打开「试用跨群示例」，检查内容后点「识别并收录」。示例只在本地运行，会写入普通待办，体验后可以删除。

```text
项目协作群 | 林老师 | 请在明天下午三点前整理【春季调研报告】，附上问卷统计。
资料共享群 | 林老师 | 【春季调研报告】再加一页样本来源说明。
项目协作群 | 林老师 | 【春季调研报告】改到后天上午十点交。
```

当前截止时间更新为后天 10:00，三条原文在时间线中保留。点「撤销上次」可恢复上一个版本。点「交给 Agent」检查最新要求和资料清单。

## 使用桌面应用

Windows 构建物解压后运行 `TaskCatch/TaskCatch.exe`，保持旁边的 `_internal` 文件夹完整。macOS 构建目标为 `TaskCatch.app`。当前为未签名的早期版本，尚未完成 macOS 真机验证。基础待办功能不依赖浏览器、API Key、Python 安装或 Agent 客户端。

- **收件**　可粘贴单条消息，或用上面的格式逐行导入。每批最多 100 行，单条最多 2000 字符。手动收录跳过群和发言人名单，普通文本也可直接记作待办。
- **自动接收（实验）**　在「接收与 AI 设置」中逐行填写群名，建议同时限制发言人。打开本次运行的接收开关，允许系统权限。启动时跳过已有通知，只处理之后出现的预览。群名必须和通知标题完全一致，正文预期为「昵称：消息」。只保留有用的任务和候选反馈。显示名称可以重复或被伪造。
- **待办**　同群同发言人相同正文 12 小时内去重。跨群相同正文、明确的【主题】或《标题》、较长的明确主语可关联到进行中的任务。带时间的改期更新截止，补充内容进入时间线。自动完成与取消要求明确指向且来自名单中的发言人，手动收录视为已授权。模糊反馈可在「待确认 → 关联」选择目标以及补充、改期、完成或取消。编辑日期可以纠正时间推断。规则会误判，重要安排请核对原文。
- **提醒**　使用本机时区，只有日期时默认 18:00 并标注推定。软件运行时提前 30 分钟及到期各提醒一次，系统通知可能受到勿扰设置影响。最小化可继续接收，退出停止工作。
- **AI 整理（可选）**　填写兼容 Chat Completions 的 Base URL、模型和 Key。地址填写到 `/v1` 等服务根路径，软件追加 `/chat/completions`。仅允许 HTTPS 或回环地址 HTTP。Key 仅在内存中保存，默认 OpenAI 地址也可从 `TASKCATCH_API_KEY` 读取。手动导入时单独勾选 AI。打开自动 AI 后，符合名单的通知正文（含闲聊）和最多 20 条进行中待办的标题、编号和截止时间会发送给指定服务。模型返回标题、摘要、时间及候选关联，失败时回退到本地规则。可能产生费用。
- **交接**　选中进行中的任务，点「交给 Agent」。可添加自己选择的文件，软件会新建工作区，写入 `PROMPT.md`，将所选文件复制到 `inputs/` 并新建 `outputs/`。不会自动抓取群附件或扫描个人文件夹。确认前可以编辑提示词。选择已安装、登录且在 PATH 中的 Codex CLI 或 Claude Code，点击发送后用标准输入传递提示词。Codex 使用 workspace-write 并忽略用户配置，适合已登录的近期官方 CLI。Claude Code 限规划和读取。第三方工具有各自的权限、网络行为和费用，请核对要交给模型的数据。输出及日志见 `AGENT.txt` 和 `AGENT.log`。其他工具用复制提示词和打开工作区交接。完成工作后由用户标记待办状态。

![提示词预览与 Agent 交接](docs/handoff.png)

## 通知边界与隐私

| 来源 | 方式与限制 |
| --- | --- |
| Windows | [UserNotificationListener](https://learn.microsoft.com/en-us/windows/apps/develop/notifications/app-notifications/notification-listener) 读取系统 Toast。某些安装方式或策略会拒绝权限。微信自绘弹窗不一定进入通知中心。 |
| macOS | 实验性使用辅助功能查看系统通知中心的简短横幅，要求用户明确授权。不同系统语言、版本和预览结构均可能无法解析。 |
| 手动收录 | 两端通用，适用于静音、隐藏预览、截断消息和漏收补录。 |

系统授权范围可能覆盖其他应用的通知。Windows 先过滤应用显示名再取预览，macOS 需检查可见通知元素才能筛选。非目标内容不写入数据库。软件不会登录、控制或向微信发消息，不注入进程，不读聊天数据库。**不保证消息全量送达、账号零风险或获得平台认可。** 请遵守[微信软件许可及服务协议](https://weixin.qq.com/cgi-bin/readtemplate?lang=zh_CN&t=weixin_agreement&s=default)以及群内隐私约定。只处理有权使用的内容。风险敏感时关闭通知接收，仅手动录入已脱敏的内容。

待办与原文在用户目录中的 SQLite 明文保存，无跨设备同步。工作区、CLI 日志和已导出的文件可能包含敏感数据。删除待办不会清理工作区、剪贴板、其他客户端或服务商副本。在「设置 → 本地数据」可打开存储目录。凭证关键词过滤只是一项辅助，务必自行核对。请勿将数据库、工作区、截图中的真实聊天或 Key 上传至仓库。

## 从源码运行与打包

推荐 Python 3.12，在目标操作系统上执行。

```powershell
# Windows PowerShell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . pyinstaller==6.22.3
.\.venv\Scripts\python.exe run.py
```

```sh
# macOS
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e . pyinstaller==6.22.3
python run.py
```

激活环境后，运行 `python -m unittest discover -v`、`python -m tests.preview`、`python package_app.py`。最后一条命令将重建 dist 下的同名应用，并以临时数据库执行打包后的自检。GitHub Actions 工作流配置了两端独立构建并归档，未配置自动发布。公开发行前请确认开源许可、Qt 等依赖的再分发义务，完成系统签名、公证及真机验收。

## 代码与演进

发布前请参照[验收清单](docs/verification.md)分别检查真实通知、权限和 Agent 交接。

- `sources.py` 负责系统预览与去重，`rules.py` 解析中文任务和时间，`store.py` 维护本地待办、事件历史和撤销。
- `assistant.py` 负责 AI 结构化结果、提示词和工作区，`app.py` 与 `ui.py` 提供 Qt 桌面界面。
- 近期优先验证不同微信通知格式，增加项目级隔离、单条多任务拆分和可选的本地加密。后续再考虑多设备同步与额外 Agent 适配器。

调研过 [wxauto](https://github.com/cluic/wxauto) 的 Windows UI 自动化方案和 [WeChatFerry](https://github.com/wechatferry/wechatferry) 的 Hook 方案。本项目未引入这两项依赖。
