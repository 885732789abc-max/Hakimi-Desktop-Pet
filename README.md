<p align="center">
  <img src="docs/images/banner.png" alt="哈基米桌宠 Hakimi Desktop Pet" width="100%" />
</p>

<h1 align="center">🐾 哈基米桌宠 · Hakimi Desktop Pet</h1>

<p align="center">
  <b>一只常驻桌面、会看屏吐槽、能零侵入控网易云、还自带 58 款游戏黑话库的赛博星芒猫猫喵！</b>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/UI-PySide6-41CD52?style=flat-square&logo=qt&logoColor=white" />
  <img src="https://img.shields.io/badge/OS-Windows%2010%2F11-0078D6?style=flat-square&logo=windows&logoColor=white" />
  <img src="https://img.shields.io/badge/AI-OpenAI%20API%20%7C%20Ollama%20%7C%20Gemini%20MCP-8B5CF6?style=flat-square" />
  <img src="https://img.shields.io/badge/License-MIT-f472b6?style=flat-square" />
</p>

---

嗨嗨，欢迎来到哈基米的小窝喵！✨

这可不是那种只会干巴巴复读“你好请问有什么可以帮您”的普通桌面挂件——猫猫是一只拥有**双模 AI 大脑、视觉读屏、网易云音乐独立控音、58 款热门游戏黑话弹幕库、8 套极光气泡皮肤、12 枚专属表情包**，甚至还能被一把拎起来满屏幕甩着弹跳的赛博星芒猫娘！

所有配置、API Key 与聊天记录**保存于本机**。哈基米在等主人领养喵！

**🐾 Windows 10/11 x64 绿色版**：[下载 ZIP](https://github.com/885732789abc-max/Hakimi-Desktop-Pet/releases/download/v1.3.0/Hakimi-Desktop-Pet-v1.3.0-win64.zip) · [v1.3.0 发布页](https://github.com/885732789abc-max/Hakimi-Desktop-Pet/releases/tag/v1.3.0)

解压完整目录，双击 `HakimiCompanion.exe` 即可启动，无需安装 Python。

---

## ✨ 核心玩法一览

<p align="center">
  <img src="docs/images/features-overview.png" alt="哈基米桌宠核心玩法一览" width="100%" />
</p>

- **🏰 独立「特殊模式」技能体系 & 全屏鼠标穿透剧场（v1.2.0 重磅新增！）**：与人格模式完全解耦，内置 **🏰 国运尖塔（万倍降维直播间）**、**🎙️ 顶流直播间（全游戏通用弹幕+盘口+成就）**、**⚔️ 受苦史诗（魂系/高难 Boss 编年史）** 三大剧场技能！搭配 **60 FPS B站多轨滚动/置顶/置底弹幕**、**宣纸/深墨宣纸质感剧情气泡（朱砂印章）**、**红金国运快讯横幅**、**高光/诅咒成就勋章**、**跨轮累加实时仪表**、**直播间盘口投票**、**解说席 NPC 短评** 及 **历史动画一键回放**，全部 100% 鼠标穿透绝不挡打牌和操作！还支持在 `data/special_modes/<模式名>/SKILL.md` 热扩展你自己的专属技能模式，**自接 API 与 Gemini MCP 双模式均原生支持**！
- **🎭 5 套一键切换人格模式**：默认自然亲切的 **普通模式**，还内置 **哈气模式（臭屁损友爆杀）**、**温柔妈妈模式（宠溺包容哄哄）**、**极其模式（戏剧八股满载）**、**夸夸模式（超级情感彩虹屁）**；右键猫猫或聊天输入框即可一键切换并触发专属特效预览，也可通过 `data/style-rule-extra.txt` 叠加自定义规矩！
- **🐾 灵动桌面陪伴、5 款头顶小配饰 & 抛球弹跳物理**：自然眨眼、呼吸微动、摸头交互，内置 **星月小睡帽、星芒小皇冠、星夜画家贝雷帽、粉紫星芒蝴蝶结、星芒小芽芽** 5 款可切换头顶配饰（深夜/睡觉可自动戴睡帽）；开启抛球物理后，直接拎起猫猫往屏幕角落一甩，就能在边框真实弹跳翻滚！全屏打游戏时自动贴底不挡视野，还支持鼠标穿透与老板键。
- **🎵 网易云音乐零侵入控制（开箱即用！）**：不改客户端、不注内存，纯 Windows 原生 SMTC + Core Audio 独立音频会话 + `orpheus://` 协议实现。支持：
  - 右键托盘 / 桌面伴听胶囊一键播放、暂停、切歌、搜歌点播、**只调网易云独立音量（不影响游戏和系统声音！）**；
  - 聊天时直接跟猫猫说“放首《雨爱》”“把网易云音量调到 30%”“切下一首”，AI 会自动调用 `control_music` 工具帮你切歌；
  - 自动通过 Windows 注册表、运行中进程与常见安装目录定位 `cloudmusic.exe`（也可在设置里手动指定路径）。
- **🎮 内置 58 款游戏黑话 & 公式弹幕库**：覆盖《杀戮尖塔》《艾尔登法环》《黑神话：悟空》《英雄联盟》《CS2》《无畏契约》《原神》《崩铁》《绝区零》《鸣潮》《怪物猎人》《以撒的结合》《空洞骑士》《环世界》《泰拉瑞亚》《只狼》《博德之门 3》等 58 款热门游戏。按 **F8** 截屏提问或开启**定时自动读屏**，猫猫会按需检索本地 `assets/game-memes/*.json`（不撑爆上下文），秒甩地道圈内黑话！
- **🎨 右键毛玻璃环形轮盘 & 自定义皮肤**：右键唤出高颜值极光毛玻璃环形轮盘，支持导入自定义 `.zip` 动作皮肤包，也支持用 `data/style-rule.txt` 热更新定制你最喜欢的猫猫性格！

---

## 🌈 8 套星芒琉璃气泡皮肤

猫猫会根据聊天情绪、吐槽火力、写代码或深夜摸鱼的氛围，自动切换最搭的气泡皮肤、形态（`compact` 弹幕大字胶囊 / `card` 标准卡 / `wide` 代码宽卡）和 7 种头顶粒子特效！

<p align="center">
  <img src="docs/images/bubble-skins-showcase.png" alt="8 套星芒琉璃气泡皮肤展示" width="100%" />
</p>

---

## 😆 12 枚内置哈基米透明表情包

对话中只要触发 `[emote:xxx]` 或 `[表情包:中文名]`，就能在气泡里丝滑渲染超可爱的透明猫猫贴纸（句中自动小贴纸，独占一行自动大贴纸）！

<p align="center">
  <img src="docs/images/emotes-gallery.png" alt="12 枚哈基米专属表情包" width="96%" />
</p>

---

## 🧠 双模架构：自接 API × Google Gemini MCP

<p align="center">
  <img src="docs/images/architecture-dual-mode.png" alt="双模架构总览" width="100%" />
</p>

猫猫支持两种完全独立的 AI 接入方式，随时可以在「右键 → 设置 → 聊天连接」里无缝切换：

| 对比维度 | ⚡ 模式 A：自接 API（默认推荐） | 🌐 模式 B：Google Gemini MCP（进阶玩法） |
| :--- | :--- | :--- |
| **上手难度** | ⭐ 极简，填入 API Key 10 秒开聊 | ⭐⭐⭐ 需自备 HTTPS 隧道（Cloudflare Tunnel / ngrok / VPS） |
| **支持模型** | OpenAI / Gemini API / DeepSeek / 硅基流动 / OpenRouter / **本地 Ollama（免费）** | Google Gemini 网页版原生模型 + 联网搜索 + 原生 MCP 工具链 |
| **视觉读屏 (F8)** | ✅ 选多模态模型（如 `gpt-4o-mini`、`gemini-2.5-flash`、`Qwen-VL`）即可 | ✅ 自动向 Gemini 网页发送截图 |
| **网易云 & 游戏黑话工具** | ✅ 原生 Function Calling 自动调用 | ✅ 原生 MCP Tools (`control_music` / `query_game_memes`) |
| **费用** | 按所选 API 计费（Ollama 本地运行完全免费） | 使用支持自定义 MCP 的 Gemini 网页账号及其可用额度，**无需另购 API** |

---

## 🚀 3 分钟快速上手

### 方式 1：一键脚本启动（Windows 推荐）

1. 确保电脑已安装 **Python 3.10+**（安装时勾选 `Add Python to PATH`）。
2. 克隆或下载本仓库：
   ```bash
   git clone https://github.com/885732789abc-max/Hakimi-Desktop-Pet.git
   cd Hakimi-Desktop-Pet
   ```
3. 直接双击 **`start.bat`**！
   - 首次运行会自动创建 `.venv` 虚拟环境并安装核心依赖 `PySide6` 与 `Pillow`；
   - 几秒后，哈基米就会蹦到你的桌面上啦喵！

### 方式 2：命令行启动

```bash
pip install -r requirements.txt
python run.py
```

### 方式 3：打包成独立绿色版 EXE

双击 **`build.bat`**，即可使用 PyInstaller 打包出无需 Python 环境的独立绿色版 `dist/HakimiCompanion/HakimiCompanion.exe`！

---

## ⚙️ 配置你的专属 AI 大脑

启动桌宠后，**右键哈基米（或系统托盘图标） → 设置 → 聊天连接**：

### ⚡ 路线 A：自接 API（推荐，开箱即用）

1. 将 **AI 接入模式** 保持为 `自接 API`。
2. 在 **服务商预设** 中一键选择你常用的平台（会自动填好 Base URL 与推荐模型）：
   - **OpenAI 官方**：`https://api.openai.com/v1` · `gpt-4o-mini`
   - **Google Gemini (OpenAI 兼容)**：`https://generativelanguage.googleapis.com/v1beta/openai` · `gemini-2.5-flash`
   - **DeepSeek 深度求索**：`https://api.deepseek.com/v1` · `deepseek-chat`
   - **硅基流动 SiliconFlow**：`https://api.siliconflow.cn/v1` · `Qwen/Qwen2.5-VL-72B-Instruct`
   - **OpenRouter**：`https://openrouter.ai/api/v1` · `google/gemini-2.5-flash`
   - **本地 Ollama（免费免 Key）**：`http://127.0.0.1:11434/v1` · `qwen2.5:7b`
3. 填入你的 **API Key**（所有密钥仅保存在本机 `data/settings.json`，绝不上传第三方！）。
4. 点击 **「测试 API 连通性」**，看到 `✅ 连接成功` 后点 **保存**，马上就能跟猫猫开聊啦！

### 🌐 路线 B：Google Gemini 原生 MCP 接入（进阶免 API 费）

如果你想体验和原作者同款的 **Google Gemini 网页 + 原生 MCP 直连**（直接用 Gemini 网页端驱动桌宠、读屏、查 58 款游戏黑话与控制网易云），猫猫为你写好了超详细的保姆级图文教程：

👉 **[点击查看《Google Gemini MCP 进阶接入指南》](docs/GEMINI_MCP_GUIDE.md)**

---

## ⌨️ 默认快捷键

| 快捷键 | 功能 |
| :--- | :--- |
| `Ctrl + Alt + Shift + H` | 唤出哈基米 / 解除鼠标穿透 |
| `Ctrl + Alt + Shift + J` | 快速弹出桌面输入栏聊天 |
| `F8` | 截取当前屏幕，请哈基米用黑话锐评或解答 |

> 所有快捷键都可以在「设置 → 快捷键」中自由修改，也可以通过系统托盘双击随时唤回猫猫。

---

## 🎭 自定义猫猫性格 & 扩展游戏黑话

- **热更新性格人设**：在程序目录的 `data/` 下新建 `style-rule.txt`，写下你想让哈基米扮演的语气或规矩，保存即生效，不用重启！
- **添加新游戏黑话**：参考 `assets/game-memes/*.json` 的格式，把新游戏 JSON 放进 `data/game-memes/` 即可热加载覆盖或新增！
- **替换点击音效**：内置零依赖纯 Python 合成的清脆气泡音效；想换自定义音效的话，把 `press.wav` / `release.wav` 丢进 `assets/audio/` 即可自动生效。

---

## 📂 项目目录结构

```text
Hakimi-Desktop-Pet/
├── run.py                  # 启动入口
├── start.bat               # Windows 一键启动脚本（自动建 venv + 装依赖）
├── build.bat               # PyInstaller 一键打包绿色版 EXE
├── requirements.txt        # 核心依赖 PySide6>=6.6.0 + Pillow>=10.0.0（网络与音效全 stdlib 零外部依赖）
├── src/hakimi/
│   ├── app.py              # 主应用生命周期、系统托盘、全局快捷键、自动读屏
│   ├── pet.py              # 透明置顶桌宠、抛球弹跳物理、情绪联动、右键轮盘
│   ├── ui.py               # 星芒聊天输入框、多皮肤气泡、双模设置面板
│   ├── theme.py            # 8 套气泡皮肤、情绪配色与粒子特效解析器
│   ├── llm_client.py       # 零依赖 OpenAI 兼容 API 客户端（支持视觉 + Tool Calling）
│   ├── bridge.py           # 双模对话桥（自接 API / Google Gemini MCP 无缝切换）
│   ├── mcp.py              # 本地 Streamable HTTP MCP 服务端 (127.0.0.1:17645)
│   ├── host.py             # Gemini MCP 模式 Chrome/Edge 自动拉起与扩展通信桥
│   ├── music.py            # 网易云音乐零侵入控制（SMTC + Core Audio + orpheus://）
│   ├── memes.py            # 58 款游戏黑话/公式弹幕按需检索器
│   ├── emotes.py           # 12 枚专属透明表情包内嵌渲染器
│   └── sound.py            # 纯 stdlib 合成气泡点击音效
├── assets/
│   ├── cat-*.png           # 哈基米立绘与动画帧
│   ├── emotes/             # 12 枚哈基米专属透明表情包
│   ├── game-memes/         # 58 款游戏独立黑话 JSON 库
│   └── NOTICE.md           # 立绘与素材版权署名说明
├── browser/                # Google Gemini MCP 模式可选伴生 Chrome/Edge 扩展
└── docs/
    ├── GEMINI_MCP_GUIDE.md # Google Gemini 原生 MCP 进阶接入保姆级教程
    └── images/             # README 与文档展示图集
```

---

## 🔒 隐私与版权说明（严禁商用）

- **严格零泄露**：本仓库不含任何个人 IP、私钥、令牌或本地路径；`.gitignore` 已强制拦截 `data/`、`settings.json`、`*.sqlite3`、`*.key`、`id_ed25519*` 等所有敏感文件。
- **代码开源协议**：本项目源代码采用 [MIT License](LICENSE)（仅限代码部分）。
- **美术素材版权归属（⚠️ 严禁任何形式的商用）**：
  - **紫色猫猫（桌宠立绘原案）**：版权归原作者 **压压管（ZipZipPipe）** 所有（部分设定参考 `lmy414/ai-chan-sheets` CC BY-NC-SA 4.0）。
  - **黄发哈基米 / Gemini 酱（12 枚表情包原案）**：版权归原作者 **るな @イラスト/ルース収集（[@Luna11054](https://x.com/Luna11054)）** 所有。
  - 以上所有角色形象与美术素材**仅供个人学习交流与桌面陪伴，严禁任何形式的商业用途**；如原作者认为不妥，联系即刻删除下架，详见 [`assets/NOTICE.md`](assets/NOTICE.md)。

---

<p align="center">
  如果这只赛博星芒猫猫陪你度过了开心的摸鱼和打游戏时光，欢迎点一颗 <b>Star ⭐</b> 喵！
</p>
