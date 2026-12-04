# ScholarMorning · 学者早报

> **致谢与由来**：本项目的核心理念、AI 相关性分级思路与清爽离线 HTML 日报体验，深受优秀开源项目 **[FemiSphere/ScholarInbox](https://github.com/FemiSphere/ScholarInbox)** 启发，并在此基础上针对「**免配置 Gmail、免手动去各出版社订阅提醒邮件**」的痛点做了轻量化优化与重构——从整理“收件箱（Inbox）”变成每天早上 8 点的“学者早报（Morning）”。感谢原作者的精彩创意！

---

## ✨ 为什么做 ScholarMorning？

很多社会科学与跨学科研究者在追顶刊最新论文时，常常遇到两个门槛：
1. 需要去各家出版社官网逐一注册并勾选邮件目录提醒；
2. 需要配置 Gmail OAuth 凭据和代理环境。

**ScholarMorning（学者早报）** 把数据源直接换成了免费的开放学术索引 **[OpenAlex API](https://openalex.org/)**（并搭配多源摘要补全）：只需在期刊清单里填好你所在领域的目标期刊，程序就能每天定时在本地后台自动拉取新发表论文，调用通义千问 / DeepSeek / OpenAI 兼容模型按你的自然语言研究兴趣逐篇评级，为重点论文生成**完整简体中文摘要译文与 4 段式结构化文献汇报**，输出离线高颜值 HTML 晨报，并自动发送到你的常用邮箱。

---

## 🚀 核心特性

- **免邮箱订阅，直连 OpenAlex**：仓库内置 **8 本通用社会科学综合 Q1 旗舰期刊**（涵盖行为科学、社会学、经济学、政治学、心理学、传播学、教育学与公共健康）作为开箱即用的范例；任何学科只需在本地 `journals.local.toml` 中替换成自己领域的期刊名与 ISSN 即可使用。
- **零第三方依赖**：纯 Python 3.12+ 标准库编写，无需 `pip install`，拷贝即用。
- **二阶段 AI 精读（全量快筛 + 重点结构化汇报与全文摘要翻译）**：
  - 支持阿里云百炼 **通义千问（如 `qwen3.7-flash`、`qwen-plus`）**、**DeepSeek** 及任意 **OpenAI 兼容接口**；
  - 第一阶段按自然语言研究兴趣将论文分为「高相关 / 中相关 / 低相关 / 领域外」，自动折叠无关文章，并内置漏篇自动重试机制；
  - 第二阶段对高/中相关重点论文逐篇输出 **4 段式结构化文献汇报（研究问题 / 样本与方法 / 核心发现 / 启发关联）** 与 **完整简体中文摘要译文**。
- **多源摘要补全**：在 OpenAlex 之外依次尝试 Crossref、Europe PMC、Semantic Scholar、出版商公开 Meta 元数据（以及可选的 Elsevier 官方免费 API 与通义千问联网核验兜底）。
- **跨日期三重去重 + 评级缓存**：SQLite 本地数据库按论文 ID / DOI / 标题三重去重（默认 60 天），已推论文绝不重复推送；AI 评级自动缓存，重跑不重复扣费。
- **离线高颜值 HTML 晨报**：单文件离线打开，内置 **5 套阅读版式**（清新 Fresh / 期刊 Editorial / 极简 Swiss / 宁静 Calm / 夜读 Night），支持实时搜索、按期刊/子方向/未读/收藏筛选、一键复制 APA 引用、一键导出收藏为结构化 Markdown 笔记或 BibTeX，并自动维护固定入口 `outputs/latest.html`。
- **邮件自动推送 + Windows 静默定时**：支持 163 / QQ / 校园邮箱等 SMTP 自动发送图文早报与完整 HTML 附件（当天无新论文自动跳过不打扰），支持 `--auto-daily` 防漏跑防重机制。

---

## 🛠️ 三步快速上手

### 1. 克隆仓库（需要 Python 3.12+，无需安装任何第三方包）

```bash
git clone https://github.com/yinxiaoqiu137-cpu/ScholarMorning.git
cd ScholarMorning
```

### 2. 配置本地私有文件（均已被 `.gitignore` 忽略，保护个人隐私）

1. 复制 `.env.example` 为 `.env`，填入你的大模型 API Key（以及可选的邮箱 SMTP 授权码）：
   ```env
   DASHSCOPE_API_KEY=sk-你的通义千问密钥
   # 如开启自动发信，填入你的邮箱 SMTP 客户端授权密码
   SMTP_PASSWORD=你的邮箱授权密码
   ```
2. 复制 `research_interests.md` 为 `research_interests.local.md`，用自然语言写下你的真实研究领域与课题；
3. 复制 `journals.toml` 为 `journals.local.toml`，替换成你想追踪的期刊清单（新增期刊只需填写 `name` 和 `issn_l`，留空 `openalex_id` 程序会自动按 ISSN 解析）；
4. （可选）复制 `config.toml` 为 `config.local.toml`，在其中修改你的模型预设或收发件邮箱。

> 程序会自动优先读取 `*.local.*` 本地私有文件，完全不会污染公开仓库。

### 3. 运行与体验

```bash
# 离线自检环境与配置
python -B run.py doctor

# 零费用预览模式（跳过大模型与邮件，直接实测拉取范例期刊新论文并生成 HTML）
python -B run.py --days 30 --no-llm --dry-run --open

# 正式运行（拉取最新论文、AI 分级与结构化精读、生成早报并发送邮件）
python -B run.py --open

# 单独测试邮箱发信配置
python -B run.py test-email
```

Windows 用户也可以直接双击 `run_digest.bat` 或 `run_preview.bat`。

---

## ⏰ Windows 每天自动后台运行（可选）

在 PowerShell 中执行以下脚本，即可注册每天早上 8:00 静默运行的 Windows 计划任务（无黑框弹窗，支持开机 30 秒补跑与每小时兜底，`--auto-daily` 确保每天最多成功运行一次；请先将 `$Dir` 替换为你的实际目录）：

```powershell
$Dir = "D:\ScholarMorning"
$PythonW = (Get-Command pythonw.exe).Source
$action = New-ScheduledTaskAction -Execute $PythonW -Argument "-B `"$Dir\run.py`" --auto-daily" -WorkingDirectory $Dir
$tDaily = New-ScheduledTaskTrigger -Daily -At "08:00"
$tDaily.Repetition = (New-ScheduledTaskTrigger -Once -At "08:00" -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Hours 15)).Repetition
$tLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$tLogon.Delay = "PT30S"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName "ScholarMorningDaily" -Action $action -Trigger @($tDaily, $tLogon) -Settings $settings -Force
```

---

## 🔒 隐私与安全说明

- 所有运行数据、去重数据库、日志与 HTML 早报均保留在你自己的本地硬盘。
- `.gitignore` 默认排除了 `.env`、`config.local.toml`、`journals.local.toml`、`research_interests.local.md`、`data/`、`outputs/` 与 `logs/`。请务必不要将任何 API Key、邮箱授权码或个人隐私配置提交到公开仓库。

---

## 🙏 致谢

- 灵感与阅读体验致敬 **[FemiSphere/ScholarInbox](https://github.com/FemiSphere/ScholarInbox)**（MIT License）
- 免费开放学术元数据由 **[OpenAlex](https://openalex.org/)**、**[Crossref](https://www.crossref.org/)**、**[Europe PMC](https://europepmc.org/)** 与 **[Semantic Scholar](https://www.semanticscholar.org/)** 提供

本项目采用 [MIT License](LICENSE) 开源。
