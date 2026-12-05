# 素材与授权说明（NOTICE）

本项目是**非官方、非商业**的个人美化皮肤，与 Google 无关。

## 1. 角色原案

- **Gemini 娘（四角星猫耳）** — 作者：**ZipZipPipe（B 站 UP 主，亦称「胖次狐」）**
- 特征：紫蓝渐变长卷发、四角星发饰、猫耳与猫尾、异色瞳（一金一红）、深蓝短上衣与白色分离袖、荷叶边裙摆、星星挂链
- 立绘素材来自用户提供的同人图，版权归原作者所有；原作者未公开授权条款，本项目仅作个人非商业使用，原作者要求下架即下架

## 2. 三视图与表情

- **[lmy414/ai-chan-sheets](https://github.com/lmy414/ai-chan-sheets)** — 基于 ZipZipPipe 立绘的横版设定图补全（三视图 / 8 表情 / 服装 / 道具）
- 授权：**CC BY-NC-SA 4.0**（署名 · 非商业 · 相同方式共享）
- 本项目使用了其中的三视图「左侧」与 8 张表情（裁切、去白底、缩放）

## 3. 猫头、台词、音效（本机复用）

来自本机 **Antigravity-Star-Suite / Antigravity-Cat-Widget**（作者 Monokumakuki，软件 MIT）：

| 内容 | 来源文件 | 说明 |
| --- | --- | --- |
| 猫头四帧 | `assets/character-packs/gemini-star-v1/frames/{idle,blink,proud-v3,sad-v3}.png` | AI 辅助生成的半身图及其衍生表情 |
| 台词 50 条 | `inline-widget/dialogue-goat.json` | 反重力实际加载的内嵌猫猫台词 |
| 音效 7 套 | `assets/audio/codex-maid-widget/files/` | 每套 press/release 一对 |

音效授权（按上游 `catalog.js` 与 `upstream/` 内的许可文件）：

| 预设 | 授权 |
| --- | --- |
| bubble-pop、soft-spring、wood-tap | Kenney 衍生，**CC0-1.0** |
| original | 上游原创，**MIT** |
| dsh-duck、dsh-fx1、dsh-pipe | 标注为 Local-DSH，**无独立再分发授权**，仅本机自用，不对外分发 |

上游 `ASSETS.md` 明确：仓库的 MIT 许可不适用于图片、音效；角色图不授予独立再许可。**本皮肤只作个人本机使用，不再分发上述素材。**

## 4. 代码

`manifest.json` / `content.css` / `content.js` / `dialogue.js` 为本项目原创，仅做视觉装饰。
选择器参考了公开的 Gemini 用户样式实践（变量名与容器类名），未复制其代码。

背景猫群布局参考本机 `dafy-whale-theme` 的 `FishSchool`。

MIT License

Copyright (c) 2026 dafy-whale-theme contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
