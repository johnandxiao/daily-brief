# 每日早报推送系统

每天早上 7:00 自动采集四大板块资讯，推送到你的微信。

## 板块与数据源

| 板块 | 数据源 | 说明 |
|---|---|---|
| 🚀 GitHub 近期高星 | GitHub Search API | 最近 7 天新建、star 最高的仓库 |
| 🌍 世界大事 | 中新网 RSS（国际/滚动/财经/社会） | 四源均衡轮询取条，自动去重 |
| 🤖 AI 发展动态 | HF 镜像 + OpenAI/Google/机器之心/量子位/36氪 + arXiv | 模型榜按基础模型去重 |
| 📈 市场行情 | 新浪财经（主）+ 东方财富（备） | 8 大指数 + A股板块涨跌榜 |

数据源均为公开接口，已实测国内直连可用。行情配色遵循 A 股惯例：**涨=红，跌=绿**。

## 快速开始

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 配置密钥
copy .env.example .env      # Windows
cp .env.example .env        # Linux/macOS
# 然后编辑 .env，至少填一个推送通道

# 3. 本地测试（不推送，只看效果）
python main.py --dry-run

# 4. 正式运行（采集 + 推送）
python main.py
```

其他用法：

```bash
python main.py --only github market    # 只跑指定模块
python main.py --split                 # 每个板块单独发一条消息
```

## 消息类型说明

每条推送都会在**标题**和**正文首行**标明这是什么消息，微信通知栏一眼可辨：

| 运行方式 | 推送标题 |
|---|---|
| `python main.py` | 每日早报推送 · 12月12日 星期六 |
| `python main.py --only github` | GitHub今日消息推送 · 12月12日 星期六 |
| `python main.py --only github market` | GitHub、市场行情今日消息推送 · 12月12日 星期六 |
| `python main.py --split` | 四条独立消息，标题各自标明类型 |

正文首行固定有一行 `📌 消息类型：xxx`，防止某些通道把标题截断后看不出内容。

## 微信推送配置（三选一，推荐第一个）

### 方案 A：企业微信群机器人（推荐，免费、稳定、无条数限制）

1. 用手机号注册一个企业（个人也能免费注册）：https://work.weixin.qq.com/
2. 创建一个只有你自己的群（可以先拉一个朋友再踢掉，或用「外部联系人」建群）
3. 群聊右上角 → **添加群机器人** → 复制 Webhook 地址
4. 填进 `.env`：

   ```
   WECOM_WEBHOOK=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=你的KEY
   ```

推送会出现在「企业微信」App 的群聊里。要在微信本体收到，可在企业微信里开启
「消息互通」，或直接把企业微信 App 装在手机上。

### 方案 B：Server酱 Turbo（推到微信服务号，几行搞定）

1. 微信扫码登录 https://sct.ftqq.com/
2. 复制 SendKey
3. 填进 `.env`：`SERVERCHAN_KEY=你的SendKey`

免费版每天 5 条，够用。

### 方案 C：PushPlus（推到微信）

1. 微信扫码登录 https://www.pushplus.plus/
2. 复制 token
3. 填进 `.env`：`PUSHPLUS_TOKEN=你的token`

### 同时用多个

三个可以一起填，系统会全部推送。

## 定时调度

### 方案一：GitHub Actions（推荐，零成本）

1. 把项目推到 GitHub 仓库（`.env` 已被 `.gitignore` 排除，不会误传）
2. 仓库 → Settings → Secrets and variables → Actions → New repository secret
3. 添加 `WECOM_WEBHOOK`（或其他通道密钥）
4. Actions 页面点 "Run workflow" 手动验证一次
5. 之后每天北京时间 7:00 自动运行

注意：免费版 cron 可能延迟几分钟到十几分钟；仓库 60 天无活动会暂停定时任务。

### 方案二：本机 Windows 任务计划（已配置好）

**当前已注册任务 `DailyBrief`**，每天 7:00 自动运行，无需再做操作。

```powershell
# 查看任务状态与下次运行时间
Get-ScheduledTaskInfo -TaskName "DailyBrief"

# 手动触发一次（测试用）
Start-ScheduledTask -TaskName "DailyBrief"

# 删除任务
Unregister-ScheduledTask -TaskName "DailyBrief" -Confirm:$false
```

**运行条件（已配置）**：

| 项目 | 值 | 说明 |
|---|---|---|
| 触发时间 | 每天 07:00 | 下次运行 2026-12-13 07:00 |
| 错过补跑 | 开启 | 7 点时电脑没开，开机后会自动补发 |
| 唤醒运行 | 开启 | 睡眠状态下会唤醒电脑 |
| 超时限制 | 30 分钟 | 防止卡死进程长期占用 |
| 登录类型 | Interactive | 需你处于登录状态，能正常继承代理和网络 |

**重要**：`Interactive` 意味着任务只在你已登录 Windows 时运行。这是好事——
你的网络依赖本地代理（127.0.0.1），登录状态下才能正常继承代理环境变量。
如果改成"不管是否登录都运行"，进程会拿不到代理设置导致采集失败。

如需重新注册（改了路径或想改时间），用 PowerShell：

```powershell
$action = New-ScheduledTaskAction -Execute "F:\每日消息推送\.venv\Scripts\python.exe" `
    -Argument "main.py" -WorkingDirectory "F:\每日消息推送"
$trigger = New-ScheduledTaskTrigger -Daily -At "07:00"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName "DailyBrief" -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force
```

## 可选：LLM 智能摘要

默认关闭。开启后会把当天抓到的**公开新闻标题**发送给你配置的 LLM 接口（DeepSeek 等）
做润色，产出更像"早报体"的文本。

```
LLM_ENABLE=true
LLM_BASE_URL=https://api.deepseek.com/v1
LLM_API_KEY=你的key
LLM_MODEL=deepseek-chat
```

如果不希望任何内容外发，保持 `LLM_ENABLE=false` 即可，早报直接用原始标题渲染。

## 目录结构

```
每日消息推送/
├── main.py                  # 主流程：采集 → 渲染 → 推送
├── config.py                # 配置与密钥（从环境变量/.env 读取）
├── common.py                # HTTP 会话、异常兜底、工具函数
├── llm.py                   # 可选 LLM 摘要
├── pusher.py                # 推送通道（企业微信/Server酱/PushPlus/TG/Bark/邮件）
├── modules/
│   ├── github_hot.py        # GitHub 高星
│   ├── world_news.py        # 世界大事
│   ├── ai_digest.py         # AI 动态
│   └── market.py            # 市场行情
├── output/                  # 每日生成的早报（md + html）
├── requirements.txt
├── .env.example             # 配置模板
└── .github/workflows/daily.yml
```

## 容错设计

任何一个数据源挂掉都不会让整份早报发不出去：失败模块显示"⚠️ 该模块今日获取失败"，
其余板块照常推送。行情有主备双源自动切换。

## 配置文件说明

`.env` 必须是 **UTF-8 编码**。用 Windows 记事本另存时如果选了「Unicode」会变成 UTF-16，
本程序已做编码容错（依次尝试 UTF-8 / UTF-8-SIG / UTF-16 / GBK），不会崩溃，
但建议改用 VS Code 等编辑器保存为 UTF-8。

若发现配置没生效，运行 `python -c "import config; print(config.WECOM_WEBHOOK)"` 检查。

## 常见问题

**Q：GitHub 模块偶尔失败？**
匿名额度只有 60 次/小时。建议申请 Personal Access Token 填进 `GITHUB_TOKEN`
（https://github.com/settings/tokens，只需 public_repo 权限），额度提到 5000 次/小时。

**Q：行情周末/节假日显示的是旧数据？**
非交易时段接口返回上一交易日收盘价，属正常现象。

**Q：企业微信推送提示格式错误？**
检查 Webhook 是否完整复制（包含 `?key=` 部分）。
