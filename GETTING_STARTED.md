# 从零开始：喂饭式上手教程

这份教程面向**完全没接触过命令行的人**。按顺序照做，每一步都写清楚了点哪里、输什么。全程只需要做一次「安装 + 设置」，以后日常使用只要点插件的两个按钮。

> 本教程不配截图，避免把作者的 API Key、观看记录等隐私信息带进公开仓库。界面按钮名称与文字一致，可对照找。

---

## 准备工作：确认三个东西

### 1. 操作系统：macOS 或 Windows 都可以

- macOS：后台服务用 `launchd`（下面的「第 1 步 · macOS」）
- Windows：后台服务用启动文件夹快捷方式（下面的「第 1 步 · Windows」）

### 2. 电脑上有 Python 3.10 以上

- **macOS**：打开「终端」（按 `Command + 空格`，输入「终端」，回车），输入 `python3 --version`
- **Windows**：按 `Win + R`，输入 `cmd` 回车，输入 `python --version`

看到 `Python 3.xx.x` 且数字 ≥ 10 就可以。

- macOS 没装：去 [python.org](https://www.python.org/downloads/macos/) 下载安装
- Windows 没装：去 [python.org](https://www.python.org/downloads/windows/) 下载，**安装时务必勾选「Add Python to PATH」**

### 3. 电脑上有 ffmpeg（仅无字幕视频需要）

- **macOS**：终端输入 `brew install ffmpeg`。若提示 `brew: command not found`，先去 [brew.sh](https://brew.sh) 把首页那条命令整段复制进终端回车，装完再执行
- **Windows**：去 [gyan.dev/ffmpeg/builds](https://www.gyan.dev/ffmpeg/builds/) 下载 essentials 版 ZIP，解压到 `C:\ffmpeg`，然后把 `C:\ffmpeg\bin` 加入 PATH（设置 → 系统 → 关于 → 高级系统设置 → 环境变量 → Path → 新建）；或在 PowerShell 里执行 `winget install Gyan.FFmpeg`

---

## 第 1 步：把项目弄到电脑上，并让它在后台跑

先下载项目：

- **macOS**：终端输入 `git clone https://github.com/Hanlin-cheng6/youtube-fulltext.git`，然后 `cd youtube-fulltext`（没装 git 就先跑 `xcode-select --install`）
- **Windows**：打开 <https://github.com/Hanlin-cheng6/youtube-fulltext>，点绿色「Code ▾」→「Download ZIP」，解压到一个固定位置（例如 `C:\youtube-fulltext`）。装了 git 的话也可以直接在 PowerShell 里 `git clone` 并 `cd` 进去

### macOS：

```bash
# 安装并启动后台服务：自动建虚拟环境、装依赖、注册开机自启
./service.sh install

# 检查状态
./service.sh status
```

### Windows：

打开 PowerShell（在 `Win + R` 里输入 `powershell` 回车），`cd` 到项目目录后：

```powershell
# 安装并启动后台服务：自动建虚拟环境、装依赖、注册开机自启
.\service.ps1 install

# 检查状态
.\service.ps1 status
```

如果 PowerShell 提示"禁止运行脚本"，用这条命令代替：`powershell -ExecutionPolicy Bypass -File service.ps1 install`。也可以直接双击 `service.bat` 查看状态、按提示输入命令。

最后一条 install 命令会跑几分钟（下载依赖），中途有文字滚动是正常的。看到服务是 running / 已注册开机自启就成了。再验证一次：打开浏览器访问 <http://127.0.0.1:8765>，能看到「YouTube 全文整理工具」页面就成功了。

**这个文件以后不用再动**——服务开机自启、不占终端窗口。macOS 的 launchd 崩溃会自动重启；Windows 若发现服务停了，运行 `.\service.ps1 restart`。

> 如果 install 报错，把完整报错内容复制下来再排查。常见原因是 Python 版本不对、没勾选 Add Python to PATH、或网络装不了依赖。

---

## 第 2 步：在网页里做一次性设置（只做一次）

浏览器打开 <http://127.0.0.1:8765>，页面上分三块，从上到下：

### 2.1 第 1 步区块：链接输入框

现在是空的，不用管。日常使用时也不用在这里粘贴链接（插件会自动送进来）。

### 2.2 第 2 步区块：翻译与 Obsidian

- **「抓完后自动翻译成中文」**：默认已经勾上，不用动。
- **DeepSeek API Key 输入框**：
  1. 打开 <https://platform.deepseek.com/api_keys>，登录（没有账号就注册一个）
  2. 点「创建 API Key」，复制生成的那串字符（类似 `sk-xxxxxxxx`）
  3. 粘贴到网页的 Key 输入框里
  4. **输入后自动保存**，不用点任何保存按钮。按 `Cmd + R` 刷新页面，框里还留着内容（显示成圆点）就说明存好了
- **「完成后自动把中文 MD 同步到 Obsidian」**：默认已勾，不用动。
- **Obsidian 库下拉框**：选你要写入的库。列表会自动读取你电脑上 Obsidian 已打开的库（macOS 从 `~/Library/Application Support/obsidian/obsidian.json`，Windows 从 `%APPDATA%\obsidian\obsidian.json`）；如果你的库没出现在列表里，选「自定义路径…」，把库的文件夹路径粘贴进去（例如 `/Users/你的名字/Documents/Obsidian/我的库` 或 `C:\Users\你的名字\Documents\Obsidian\我的库`）。

### 2.3 代理、模型

- 「跟随系统代理」默认选中，不用动；如果你不用代理，选「直连」
- 转写模型默认 `large-v3-turbo`，设备默认 `cpu`，不用动

**设置到此结束，以后不用再来这个页面改。**

> 关于隐私：这些设置（含 API Key）保存在项目目录的 `settings.json`，该文件已在 `.gitignore` 里，**不会上传到 GitHub**。所以换电脑时需要重新填一次 Key。

---

## 第 3 步：安装 Chrome 插件（只做一次）

1. 打开 Chrome，地址栏输入 `chrome://extensions` 回车
2. 打开页面**右上角的「开发者模式」**开关
3. 点左上角「加载已解压的扩展程序」
4. 在弹出的文件夹选择窗口里，直接粘贴项目路径并在末尾加上 `chrome-extension`，选中这个文件夹：

   - **macOS**：按 `Shift + Command + G` 调出路径框，粘贴例如 `/Users/你的名字/youtube-fulltext/chrome-extension`，回车，再点「选择」
   - **Windows**：在窗口顶部地址栏直接粘贴例如 `C:\youtube-fulltext\chrome-extension`，回车，再点「选择文件夹」

5. 扩展列表里出现「YouTube 全文整理」卡片就装好了。建议点一下拼图图标，把这个插件固定到工具栏方便点

> Chrome 不允许程序自动装插件，所以这一步必须你手动操作一次。以后代码更新了，到这个页面点插件卡片上的刷新按钮 ⟳ 即可。

---

## 第 4 步：日常使用（以后每天就这两下）

1. 在 Chrome 里打开一个 YouTube 视频，页面**右下角**会出现插件的悬浮面板，上面写着「队列：0 个」
2. 点 **「同步链接到网页」**：当前视频链接进入本机队列，**页面不会跳走**，面板上的队列数字 +1。你可以继续看下一个视频，再点一次同步，把好几个视频都收集进队列
3. 收集够了，点 **「一键转文字」**：队列里所有视频一起开始处理，进度直接显示在面板上，例如 `任务 done · 1/1 · 已同步 1 篇到 Obsidian`
4. 处理完去 Obsidian 看：库里的 `YouTube全文整理/<日期>/<视频标题>_<视频ID>.md` 就是中文稿

**全程不用打开 `127.0.0.1:8765` 那个页面，也不用复制粘贴视频链接。**

什么情况下才打开那个网页？只有两种：
- 想下载完整结果文件（每个视频的 `全文.md`、SRT 字幕、ZIP 打包）时
- 想改设置（换 Key、换模型、换 Obsidian 库）时

---

## 常见问题

**插件面板显示「连不上本地服务」**
说明后台服务停了。在项目目录执行：

```bash
# macOS
./service.sh restart

# Windows（PowerShell）
.\service.ps1 restart
```

**点了「一键转文字」但没有中文稿进 Obsidian**
按顺序检查：
1. 第 2 步的翻译开关是否勾着、Key 是否保存成功（刷新页面看）
2. Obsidian 同步开关是否勾着、库路径是否选对
3. 视频本身是中文的话会自动跳过翻译（也就没有中文稿），这是设计如此
4. 英文视频但翻译失败时，原文稿照常生成，只是不写 Obsidian；打开网页看任务日志找原因

**为什么别人拿到仓库不能直接用？**
插件只是按钮壳，真正干活的是跑在你自己电脑上的 `127.0.0.1:8765` 服务。别人需要按本教程从第 1 步走到第 3 步，并填自己的 DeepSeek Key（Key 不入库，这是为了保护隐私）。

**转换过的视频在哪看记录？**
打开网页，页面底部「转换记忆库」表格记录了每个视频的标题、链接、转换时间（精确到分钟）和累计次数。

---

## 想卸载

```bash
# macOS
./service.sh uninstall

# Windows（PowerShell）
.\service.ps1 uninstall
```

然后在 `chrome://extensions` 里移除插件，最后删掉项目文件夹即可（`settings.json` 里的 Key 也会一起删除）。
