# 🌐 Google Gemini 原生 MCP 进阶接入指南（零 API 费同款玩法）

<p align="center">
  <img src="images/architecture-dual-mode.png" alt="哈基米双模架构" width="96%" />
</p>

> 💡 **先说结论**：如果你只想最快让哈基米开口说话，直接用默认的 **「自接 API 模式」**（填入任意 OpenAI 兼容 Key 或本地 Ollama）10 秒就能用！  
> 如果你想体验和原作者同款的 **Google Gemini 网页 + 原生 MCP 直连**（复用个人 Gemini 网页端能力、免额外 API 费用，并让网页里的 Gemini 直接操纵你的桌宠气泡、查 58 款游戏黑话、控本机网易云音乐），跟着下面 4 步就能轻松搭好喵！

---

## 🧭 工作原理（一图秒懂）

1. 哈基米桌宠在你的本机启动一个轻量级 **Streamable HTTP MCP 服务端**，默认监听 `http://127.0.0.1:17645/hakimi-mcp`（只监听本机回环，不对外裸奔）。
2. 由于 Google Gemini 网页版要求自定义 MCP 关联应用必须是 **可公网访问的 HTTPS 地址**，你需要通过一条**属于你自己的 HTTPS 隧道**（推荐免费的 Cloudflare Tunnel，或 ngrok / 自建 VPS）将 `127.0.0.1:17645` 映射到你的 HTTPS 域名。
3. 在 `https://gemini.google.com/customize/connectors` 中把你的 HTTPS MCP 地址添加为名为 **`Hakimi Desktop`** 的自定义关联应用。
4. 在哈基米设置中切换到 **「Google Gemini 网页 + MCP 接入」** 模式，桌宠会自动拉起带有 `browser/` 伴生扩展的独立 Chrome/Edge 窗口，以后你在桌面敲字或按 F8 截屏，消息会自动同步到 Gemini 并把带皮肤、表情包、特效的回复弹回桌面气泡！

---

## 🛠️ 第一步：在桌宠中开启 MCP 模式

1. 启动哈基米桌宠，右键打开 **「设置 → 聊天连接」**。
2. 将 **AI 接入模式** 切换为 **`Google Gemini 网页 + MCP 接入（进阶，免 API 费）`**。
3. 确认 **本地 MCP 端口**（默认 `17645`，无冲突不用改），点击 **保存**。
4. 此时桌宠已在后台监听：
   ```text
   http://127.0.0.1:17645/hakimi-mcp
   ```

---

## 🚇 第二步：将本地 MCP 端口暴露为个人专属 HTTPS 地址（三选一）

> ⚠️ **安全提醒**：请**绝不要**把你的公网隧道地址分享给陌生人！你的本地 MCP 服务端包含控制本机网易云与读写桌宠队列的权限，只应绑定在你自己的 Google Gemini 账号中。

### 方案 A：Cloudflare Tunnel（免费、最稳、推荐 ⭐）

1. 下载安装 [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/)（Windows 可直接 `winget install Cloudflare.cloudflared`）。
2. **零域名快速体验（临时隧道）**：
   ```powershell
   cloudflared tunnel --url http://127.0.0.1:17645
   ```
   终端会输出一个类似 `https://xxxx-xxxx.trycloudflare.com` 的 HTTPS 域名，你的 MCP 地址就是：
   ```text
   https://xxxx-xxxx.trycloudflare.com/hakimi-mcp
   ```
3. **固定域名长期使用（推荐）**：如果你有托管在 Cloudflare 的个人域名，可在 Cloudflare Zero Trust 面板创建一个 Named Tunnel，把例如 `https://hakimi-mcp.你的域名.com` 指向 `http://127.0.0.1:17645`，这样重启电脑域名也不会变！

### 方案 B：ngrok（新手秒开）

1. 注册并安装 [ngrok](https://ngrok.com/)，按官网提示执行 `ngrok config add-authtoken <你的Token>`。
2. 启动转发：
   ```powershell
   ngrok http 17645
   ```
3. 复制终端里的 `https://xxxx.ngrok-free.app`，拼上路径：
   ```text
   https://xxxx.ngrok-free.app/hakimi-mcp
   ```

### 方案 C：自建 VPS + Nginx + SSH 反向隧道（极客专属）

如果你自己有一台带域名和 HTTPS 证书的云服务器：

1. 在 VPS 的 Nginx 配置中反代本地 `17645` 端口：
   ```nginx
   location = /hakimi-mcp {
       proxy_pass http://127.0.0.1:17645/hakimi-mcp;
       proxy_http_version 1.1;
       proxy_set_header Host $host;
       proxy_buffering off;
   }
   ```
2. 在你的 Windows 本机运行 SSH 反向隧道（请替换为你自己的密钥和服务器）：
   ```powershell
   ssh -NT -o ServerAliveInterval=15 -i "$HOME\.ssh\id_ed25519" -R 127.0.0.1:17645:127.0.0.1:17645 user@你的服务器域名
   ```
3. 你的 MCP 地址即为：`https://你的服务器域名/hakimi-mcp`。

---

## 🔗 第三步：在 Google Gemini 中绑定自定义 MCP 关联应用

1. 回到哈基米设置 → **「聊天连接」**，把第二步拿到的 HTTPS 地址填入 **「自定义公网 HTTPS 地址」**（方便日后随时复制查看），点 **保存**。
2. 点击设置里的 **「打开 Gemini 关联应用」**（或浏览器访问 `https://gemini.google.com/customize/connectors`）。
3. 点击 **添加自定义 MCP / Connector**：
   - **名称（Name）**：必须填写 **`Hakimi Desktop`**（与 `browser/session.js` 中的 `@Hakimi Desktop` 匹配）
   - **MCP Server URL**：粘贴你的 `https://<你的隧道域名>/hakimi-mcp`
   - **鉴权方式**：无额外 OAuth（直接连接）
4. 保存并启用该关联应用！你应该能看到它自动发现以下 4 个工具：
   - `read_desktop_message` — 读取桌宠待回复消息
   - `send_desktop_reply` — 回传带皮肤/表情包/特效的桌面气泡回复
   - `query_game_memes` — 按需检索本地 58 款游戏黑话库
   - `control_music` — 零侵入控制本机网易云音乐

---

## 🧩 第四步：登录并开始畅聊！

1. 当你切换到 MCP 模式时，哈基米会自动寻找本机已安装的 **Chrome 或 Edge**，并使用独立配置文件（`data/browser-profile/`）自动加载 `browser/` 伴生扩展打开 Gemini。
   - 如果你的浏览器装在非默认位置，在「设置 → 聊天连接 → Chrome/Edge 路径」填入 `chrome.exe` 或 `msedge.exe` 的完整路径即可。
2. 首次打开时，请在弹出的窗口里登录你的 Google 账号；遇到 Gemini 首次调用 `Hakimi Desktop` 工具弹出权限确认时，点击 **「始终允许 / Always allow」**。
3. 登录完成并看到桌面小输入框左侧星芒变成 **绿色** 后，你就可以把浏览器最小化/隐藏，在桌面随时和猫猫聊天、按 **F8** 截屏锐评、语音文字控网易云啦喵！

---

## ❓ 常见问题排查

- **Gemini 提示无法连接 MCP Server？**
  - 先在本机终端运行 `curl -i http://127.0.0.1:17645/hakimi-mcp`（返回 `405 Method Not Allowed` 说明桌宠 MCP 服务正常启动中）。
  - 再确认你的 `cloudflared` / `ngrok` / SSH 隧道进程正在运行，且地址末尾完整包含 `/hakimi-mcp`。
- **提示「找不到 Hakimi Desktop 关联应用」？**
  - 检查 Gemini 关联应用中的名称是否精确为 `Hakimi Desktop`，且开关已打开。
- **不想折腾隧道怎么办？**
  - 随时在「设置 → 聊天连接」切回 **「自接 API 模式」**，填入 Google AI Studio 免费申请的 Gemini API Key（选 `Google Gemini (OpenAI 兼容)` 预设）或本地 Ollama，完全不需要任何隧道也能享受全套桌宠、读屏、黑话与网易云功能喵！
