# YouTube 全文整理工具

粘贴 YouTube 链接，自动抓取字幕；没有字幕就把音频转成文字，最后把全文整理成文件下载到本地。

一个跑在本机的网页小工具：**浏览器界面 + Python 后端**，所有字幕和音频都留在你自己的电脑上。

**新手请先看 [GETTING_STARTED.md](GETTING_STARTED.md)**——从装环境、启动服务、填 Key、装插件到日常使用，一步步照做即可。本文是功能与参数说明。

## 它能做什么

- 批量处理多个视频（单个链接、播放列表里的视频都按链接逐个处理）
- 先探测：标题、时长、有哪些语言的字幕
- 优先抓现成字幕（手动字幕优先于自动字幕）
- 没有目标语言字幕时，下载音频并用本地 Whisper 模型转写成文字
- **可选：抓完自动把英文内容翻译成中文**（DeepSeek API），原文与译文分别保存
- **探测完自动衔接**：第 1 步探测成功后直接开始第 2、3 步，不用再点一次「开始整理」
- **Chrome 插件**：在 YouTube 视频页点一下即可把链接送进本工具，或直接一键开始探测+整理
- **Obsidian 同步**：生成的中文 MD 自动写进你本机 Obsidian 库的 `YouTube全文整理/日期/` 子目录
- **转换记忆库**：自动记录每个已转换视频的主题、链接和转换时间（精确到分钟）；成功后自动清空链接输入框
- 生成结构化产物：每个视频一个文件夹，含全文 Markdown、SRT 字幕、视频信息；另有一份汇总全文，可一键打包 ZIP 下载
- 超长视频友好：进度实时回报、音频按 64k 压缩、转写结果分段缓存，中途断了可续跑

## 工作原理

```
粘贴链接（或 Chrome 插件一键送入）
   → 探测标题 / 时长 / 可用字幕语言
   → 自动开始：抓字幕（手动 > 自动；自动模式下优先英语原文，避免抓到翻译字幕）
   → 没字幕？下载音频 → faster-whisper 本地转写（默认 large-v3-turbo）
   → 可选：英文 → 中文翻译（DeepSeek）
   → 按标题分文件夹输出 → 中文 MD 写入 Obsidian → 打包下载
```

字幕和转写两条路径都会记录真实来源（`manual_caption` / `auto_caption` / `asr`）和语言代码，方便区分"韩语口播+韩语字幕"和"韩语口播+英文字幕"。

## 快速开始

### 环境要求

- **macOS 或 Windows**（核心代码跨平台；Linux 理论可用但未专门适配后台启动）
- Python 3.10+
- **ffmpeg**（系统级依赖，仅无字幕、需要音频转写时必需）

```bash
# macOS
brew install ffmpeg

# Windows：从 https://www.gyan.dev/ffmpeg/builds/ 下载 essentials 版，
# 解压后把 bin 目录加入 PATH；或用 winget install Gyan.FFmpeg
```

Windows 下代理自动检测也能用（读注册表的 Internet Settings）；检测不到时在界面选「直连」或「自定义代理」即可。Obsidian 库会自动读 `%APPDATA%\obsidian\obsidian.json`。

### 方式一：后台服务（推荐，开机自启、不占终端窗口）

```bash
git clone <your-repo-url>
cd youtube-fulltext
./service.sh install
```

服务以 macOS launchd 托管，开机自动启动、常驻后台、崩溃自动重启。日志在 `~/Library/Logs/youtube-fulltext.{out,err}.log`。

```bash
./service.sh status    # 查看状态
./service.sh logs      # 看日志
./service.sh restart   # 重启
./service.sh stop      # 停止并取消自启
./service.sh uninstall # 卸载
```

后台模式不会自动弹浏览器。需要界面时双击桌面 App，或手动打开 <http://127.0.0.1:8765>。

### 方式二：Windows 后台服务（开机自启、不占窗口）

在 PowerShell 里（或直接双击 `service.bat` 后输入命令）：

```powershell
.\service.ps1 install
```

等价于双击 `service.bat` 并输入 `install`。它会自动建虚拟环境、装依赖、在当前用户「启动」文件夹放一个快捷方式实现开机自启，然后后台运行服务，不弹窗口。日志在 `logs/service.{out,err}.log`。

```powershell
.\service.ps1 status    # 查看状态
.\service.ps1 restart   # 重启
.\service.ps1 stop      # 停止
.\service.ps1 logs      # 看日志
.\service.ps1 uninstall # 卸载并取消自启
```

不需要管理员权限；如果想在其他机器用，把整个项目目录复制过去再跑一次 `install` 即可（路径已全部按脚本自身位置推断）。

### 方式三：桌面 App（仅 macOS）

```bash
./build_app.sh
```

桌面生成 `YouTube全文整理.app`。双击它会自动确保后台服务在跑（首次会请求系统授权），然后打开浏览器。**全程不弹终端窗口、不占用任何终端**。

### 方式四：命令行前台启动（临时用）

```bash
# macOS / Linux
./start.command

# Windows（双击或 cmd 里运行）
start.bat
```

会占用当前终端/命令行窗口（关掉窗口或 Ctrl+C 即停止），并自动打开浏览器。适合临时调试。

### 方式五：手动启动

```bash
# macOS / Linux
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python app.py

# Windows
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python app.py
```

然后打开 <http://127.0.0.1:8765>。

## 使用说明

1. 在文本框粘贴 YouTube 链接（支持 `youtu.be`、`youtube.com/watch`、`shorts`、`embed`、`live` 以及纯 11 位视频 ID），一行一个
2. 选择代理模式：
   - **跟随系统代理**：自动读取 macOS 系统代理（推荐，能绕开被污染的环境变量）
   - **直连**：忽略代理
   - **自定义代理**：填 `http://127.0.0.1:7890` 这类地址
3. 点「探测链接」，表格会列出每个视频的标题、时长、可用字幕语言
4. **探测成功后会自动开始整理**，无需再点第 2 步的按钮；转写模型已默认 `large-v3-turbo`
   - 需要逐条改语言/处理方式时，先取消勾选「探测完自动开始整理」，再点探测，改好后点「手动开始整理」
   - 语言：`auto` / `en` / `ko` / `ja` / `zh-Hans` 等；处理方式：`优先字幕，无则转写` / `仅抓字幕` / `强制音频转写`
5. 第 3 步实时显示进度；完成后按视频分组下载文件，中文稿自动进 Obsidian

### Chrome 插件

目录：`chrome-extension/`（Manifest V3，无需构建）。

1. Chrome 打开 `chrome://extensions`
2. 打开右上角「开发者模式」
3. 点「加载已解压的扩展程序」，选择本仓库的 `chrome-extension/` 目录

用法（先收集、后统一处理，**全程不用离开 YouTube**）：

- 在 YouTube 视频页，右下角会出现悬浮面板，面板上显示当前队列数量：
  - **同步链接到网页**：把当前视频链接加入本机队列（按视频去重），**不跳转页面**，你可以继续看下一个视频并继续同步
  - **一键转文字**：把队列里所有链接一起探测+建任务+开跑，**不打开结果页**；进度直接回显在悬浮面板（工具栏图标里也能看）
- 也可以点浏览器工具栏的插件图标，功能相同
- 队列存在项目根目录 `queue.json`（已加入 `.gitignore`）；一键开跑后自动清空，避免下次重复
- 想看完整结果文件时，手动打开 `<http://127.0.0.1:8765>`，队列里的链接会自动填进输入框
- 插件默认连接 `http://127.0.0.1:8765`，需先启动本地服务（后台服务或桌面 App）

### Obsidian 同步

第 2 步勾选「完成后自动把中文 MD 同步到 Obsidian」（默认开启），在下拉框选目标库即可。

- 库列表自动从 `~/Library/Application Support/obsidian/obsidian.json` 读取，当前打开的库排在第一个
- 可选「自定义路径…」手动指定任意目录
- 笔记写入 `<库>/YouTube全文整理/<YYYY-MM-DD>/<视频标题>_<视频ID>.md`，带 YAML 头（标题、URL、日期、语言、来源、`youtube`/`全文整理` 标签）
- **只有生成了中文译文的视频才会写入**，不会动你已有的笔记；没有译文时不会创建空目录
- 改了库路径或上次同步失败，可点第 3 步的「重新同步到 Obsidian」，不必重跑转写
- 需要中文稿时记得在第 2 步勾选翻译并填一次 DeepSeek Key；设置会保存在本机 `settings.json`，下次自动沿用

界面设置（代理、模型、翻译开关、API Key、Obsidian 库）保存在项目根目录的 `settings.json`，已加入 `.gitignore`，不会上传。

### 转换记忆库

页面底部的「转换记忆库」记录每次成功转换：

- 字段：视频主题（标题）、链接、转换时间（精确到分钟，如 `2026-12-04 14:59`）、累计次数
- 同一视频重复转换只保留一条，时间更新为最近一次，次数累加
- 持久化在项目根目录 `history.json`（已加入 `.gitignore`，不上传）
- 第 1 步的链接输入框默认留空；转换成功后会自动清空输入框并清掉 URL 里的 `?url=` 参数，刷新页面不会再出现旧链接

### 语言代码

| 场景 | 字幕接口 | Whisper |
|---|---|---|
| 英语 | `en` | `en` |
| 简体中文 | `zh-Hans`、`zh-CN` | `zh` |
| 繁体中文 | `zh-Hant` | `zh` |
| 日语 | `ja` | `ja` |
| 韩语 | `ko` | `ko` |

注意两套代码不完全通用：YouTube 用 `zh-Hans`，Whisper 只认 `zh`。工具内部已做映射。

### 转写模型

只有走音频转写时才起作用，有字幕时直接抓字幕、不加载模型：

| 模型 | 适用 |
|---|---|
| `small` | 最快，占资源少，错字较多 |
| `medium` | 折中 |
| `large-v3-turbo`（默认） | 长视频推荐，速度与准确度平衡 |
| `large-v3` | 最准但最慢 |

## 输出结构

```
outputs/<任务ID>/
├── 01_<视频标题>_<视频ID>/
│   ├── 全文.md                # 原文
│   ├── 全文_中文.md            # 中文翻译（开启翻译时生成）
│   ├── 字幕.srt
│   └── 视频信息.txt
├── 02_<视频标题>_<视频ID>/
│   └── ...
└── all_transcripts.txt      # 汇总全文，开头带文件夹对照表

<Obsidian库>/YouTube全文整理/<日期>/<视频标题>_<视频ID>.md   # 中文译文笔记
```

界面里有点「打包下载全部（ZIP）」，一次拿走全部结果。

### 中文翻译（可选）

翻译默认已勾选，填入 DeepSeek API Key 即可，不用每次再点。要点：

- 使用 [DeepSeek API](https://platform.deepseek.com/api_keys)（`deepseek-chat`），需在官网申请 key。key 只在本机使用，不上传第三方。
- **任何设置一改就自动保存到本机**（Key、翻译开关、模型、Obsidian 库等），输入即存，不用点保存、不用重复输入。
- 仅翻译非中文内容；中文视频自动跳过。原文 `全文.md` 始终保留，译文另存 `全文_中文.md`。
- 长文本按段落分段翻译，每段结果缓存到 `clips/`，任务中断后重跑不会重复扣费。
- 走直连（不走系统代理），避免国内 API 被代理绕出去导致失败。
- 未填 key 却勾选翻译时，界面会提示，不会静默失败。
- 翻译不影响抓字幕/转写主流程；即使翻译失败，原文结果照常生成。

可在 settings 中覆盖：`translate_base_url`（默认 `https://api.deepseek.com`）、`translate_model`（默认 `deepseek-chat`）。

## 已知限制

- **网络与平台策略**：YouTube 的平台策略会变。工具使用 `android` + `web` 客户端兼容回退，字幕抓取失败会重试 3 次；仍失败时需自行配置可用代理或 cookies。
- **自动字幕不等于原文**：尤其中文口播，自动字幕可能书面化改写或有错字。追求原文时建议强制走 ASR。
- **翻译字幕陷阱**：`auto` 模式优先挑英语字幕，但某些视频只有翻译字幕，此时抓到的是译本而非口播原文，输出里会标注语言代码供你判断。
- **CPU 转写慢**：2 小时视频在 CPU 上用 `large-v3-turbo` 可能要几十分钟甚至更久；有 NVIDIA 显卡可在界面把设备切到 `cuda`（需对应版本的 PyTorch）。
- **代理检测**：macOS 用 `scutil`，Windows 读注册表 Internet Settings；如果都取不到，界面选"直连"或"自定义代理"即可。Linux 未做系统代理自动检测，需手动指定。

## 合规提醒（使用前必读）

**本工具仅供处理你本人拥有版权、或已获得权利人明确授权的视频。**

- ✅ 可以处理：你自己上传的视频、权利人明确授权你使用的视频、采用允许此类使用的许可（如 CC BY）发布的视频。
- ❌ 禁止处理：未经授权的他人视频；付费、私密、不公开或会员专属内容。
- ❌ 禁止用途：不得将抓取或转写得到的他人视频全文（包括字幕、逐字稿及其译文）转载、公开发布、出售、商用，或以任何形式再分发。视频的全文文字是原作品的一部分，受版权法保护，「能抓取」不等于「有权使用」。
- 个人学习、研究目的的少量引用，请自行确认符合所在地法律的合理使用规定，并注明出处。
- 使用者应自行遵守 YouTube 服务条款及所在地版权法律法规。因违规使用本工具产生的一切责任由使用者自行承担，工具提供方不承担连带责任。
- 本工具不提供突破付费墙、DRM 或其他技术保护措施的能力，也不提供账号登录、Cookie 读取功能。

## FFmpeg 说明

- 本项目的安装包（仓库代码及 `build_app.sh` 生成的桌面 App）**不包含、不分发 FFmpeg 二进制文件**。音频转写时，工具调用的是使用者自行通过 Homebrew 等渠道单独安装在系统中的 FFmpeg（`brew install ffmpeg`）。
- Homebrew 官方 `ffmpeg` 配方为 **GPL-2.0-or-later** 构建（含 `--enable-gpl`、`--enable-libx264`、`--enable-libx265` 等选项，配方许可证标注为 GPL-2.0-or-later）。该二进制由使用者自行获取，其许可证义务由该分发渠道承担，与本项目无关。
- ⚠️ 若未来将 FFmpeg 二进制打包进本项目的安装包一同分发，必须按其实际编译类型履行相应许可证义务：GPL 构建需提供完整对应源码及 GPL 许可证文本；LGPL 构建需附 LGPL 许可证文本并允许重新链接。打包前务必先用 `ffmpeg -version` 查看 `configuration:` 一行确认编译选项。

## 技术栈

- 后端：Flask
- 视频/音频：`yt-dlp`
- 字幕：`youtube-transcript-api`
- 语音识别：`faster-whisper`（CTranslate2）
- 前端：原生 HTML / CSS / JavaScript，无构建步骤
- 浏览器插件：Chrome Manifest V3 原生扩展，无构建步骤

## 许可证

MIT — 详见 [LICENSE](LICENSE)。

本项目所用第三方库的完整许可证原文见 [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES)，分发或商用时请一并遵守并保留该文件。直接依赖版本已在 `requirements.txt` 中锁定（`==` 精确版本），升级依赖前请先回归测试。
