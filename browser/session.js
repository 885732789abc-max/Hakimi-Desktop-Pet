(() => {
  const configuredName = "Hakimi Desktop";
  const tokenMatch = /^#hakimi-(?:workbench-)?([A-Za-z0-9_-]{32})$/.exec(location.hash);
  let token = tokenMatch?.[1] || "";
  let sent = sessionStorage.getItem("hakimi:last-sent") || "";
  let newChat = sessionStorage.getItem("hakimi:new-chat") || "";
  let sending = "";
  let inFlight = false;
  let lastError = "";
  let attachmentStatus = "";
  let retry = 0;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const visible = (element) => Boolean(element?.getClientRects().length && getComputedStyle(element).visibility !== "hidden");
  const label = (element) => element.getAttribute("aria-label") || element.getAttribute("title") || element.textContent.trim();
  const chatUrl = () => location.origin + location.pathname.replace(/\/$/, "");
  const editor = () => [...document.querySelectorAll("rich-textarea [contenteditable=true], [contenteditable=true][role=textbox], .ql-editor[contenteditable=true]")].find(visible);
  const allButtons = () => [...document.querySelectorAll("button,[role=button]")].filter(visible);
  const hasButton = (pattern) => {
    for (const button of document.querySelectorAll("button,[role=button]")) {
      if (pattern.test(label(button)) && visible(button)) return true;
    }
    return false;
  };
  const generating = () => hasButton(/^(停止|停止生成|停止回答|停止回覆|停止回應|停止任务|停止任務|stop|stop response|stop generating|stop task)$/i);
  const permission = () => hasButton(/^(允许一次|仅允许一次|始终允许|永远允许|允许此对话|Allow once|Always allow|Allow for this chat)$/i);
  const taskControl = () => [...document.querySelectorAll("[role=checkbox], button")]
    .filter(visible).find((element) => /^(任务|任務|Tasks?|Task mode)$/i.test(label(element)));
  const taskEnabled = (control) => control && (
    control.getAttribute("aria-checked") === "true" ||
    control.getAttribute("aria-pressed") === "true" ||
    /^(checked|on|active)$/.test(control.getAttribute("data-state") || "")
  );
  const modelPicker = () => [...document.querySelectorAll("button[aria-label]")]
    .find((button) => /模式选择器|模式選擇器|model (picker|selector)|mode (picker|selector)/i.test(label(button)) && visible(button));
  const neonSelected = () => {
    const picker = modelPicker();
    return Boolean(picker && /\bneon\b/i.test(label(picker)));
  };

  async function ensureDesktopMode(isExistingChat = false) {
    const control = await until(taskControl, isExistingChat ? 1000 : 5000);
    if (control && !taskEnabled(control)) {
      control.click();
      await until(() => taskEnabled(taskControl()), 3500);
    } else if (!control && !isExistingChat && !editor()) {
      return "page_loading";
    }
    if (!neonSelected()) {
      const picker = await until(modelPicker, isExistingChat ? 1000 : 3500);
      if (picker) {
        picker.click();
        const option = await until(() => [...document.querySelectorAll(
          '[role="menuitem"],[role="menuitemradio"],[role="option"],mat-option,button'
        )].find((item) => item !== picker && /^neon(?:\b|$)/i.test(label(item).trim()) && visible(item)), 3000);
        if (option) {
          option.click();
          await until(neonSelected, 3000);
        } else {
          picker.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
        }
      }
    }
    return "";
  }
  const composer = () => editor()?.closest(".input-area-container, input-area-v2, .input-area, input-area, form") || document.querySelector("input-area-v2, .input-area");

  function previews() {
    const scope = composer() || document;
    const nodes = [
      ...scope.querySelectorAll("uploader-file-preview, uploader-file-preview-container, gem-media-attachment, [data-test-id*='file-preview'], [data-test-id*='attachment-preview']"),
    ].filter(visible);
    if (nodes.length) return nodes;
    const imgs = [...scope.querySelectorAll("img[src^='blob:'], img[src^='data:image/']")].filter(visible);
    return imgs;
  }

  function hasReadyPreview() {
    const tiles = previews();
    if (!tiles.length) return false;
    for (const tile of tiles) {
      const img = tile.tagName === "IMG" ? tile : tile.querySelector("img");
      if (img) {
        if (img.complete && img.naturalWidth > 0) return true;
      } else {
        return true;
      }
    }
    return false;
  }

  const sendButton = () => allButtons().find((button) =>
    !button.disabled && button.getAttribute("aria-disabled") !== "true"
    && (button.matches('button.send-button, button[data-test-id="send-button"]')
      || /^(发送|发送消息|发送提示|发送提示词|傳送|傳送訊息|送出|send|send message|send prompt)$/i.test(label(button))));

  function status() {
    if (!location.pathname.match(/^\/(?:u\/\d+\/)?app(?:\/|$)/)) return "outside_chat";
    const hasEditor = Boolean(editor());
    if (!hasEditor && [...document.querySelectorAll("a,button")].filter(visible)
      .some((element) => /^(登录|登入|Sign in)$/i.test(label(element)))) return "sign_in";
    if (permission()) return "permission";
    if (!hasEditor) return "page_loading";
    return lastError;
  }

  async function until(predicate, ms = 3500) {
    const deadline = Date.now() + ms;
    do {
      const value = predicate();
      if (value) return value;
      await sleep(120);
    } while (Date.now() < deadline);
    return null;
  }

  function type(target, text) {
    target.focus();
    const range = document.createRange();
    range.selectNodeContents(target);
    range.collapse(false);
    const selection = getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    document.execCommand("insertText", false, text);
  }

  async function selectConnector(target, name) {
    if (!target) return false;
    type(target, "@");
    const option = await until(() => {
      const options = [...document.querySelectorAll("[id^=at-mentions-v2-item-], [role=option], [role=menuitem], mat-option")]
        .filter(visible).filter((item) => label(item).trim() === name || item.textContent.trim() === name);
      return options.length === 1 ? options[0] : null;
    });
    if (!option) {
      if (target.textContent.trim() === "@") document.execCommand("delete");
      target.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      return false;
    }
    option.click();
    return true;
  }

  function makeTransfer(attachment) {
    const bytes = Uint8Array.from(atob(attachment.data), (byte) => byte.charCodeAt(0));
    const file = new File([bytes], attachment.name, { type: "image/jpeg", lastModified: Date.now() });
    const transfer = new DataTransfer();
    transfer.items.add(file);
    return transfer;
  }

  function findFileInput() {
    const fields = [...document.querySelectorAll("input[type=file]")];
    return fields.find((field) => field.accept && field.accept.split(",").some((t) =>
      ["image/*", "image/jpeg", ".jpg", ".jpeg", "image/png"].includes(t.trim().toLowerCase())))
      || fields.find((field) => !field.accept)
      || fields[0]
      || null;
  }

  function assignFileInput(input, transfer) {
    try {
      input.files = transfer.files;
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    } catch {
      return false;
    }
  }

  async function attach(attachment) {
    const target = editor();
    if (!target) {
      attachmentStatus = "editor_missing";
      return false;
    }
    if (previews().length) return true;

    // 1. 优先尝试直接向已存在的 input[type=file] 注入（给后台标签页充足渲染时间，防叠图）
    const existingInput = findFileInput();
    if (existingInput && assignFileInput(existingInput, makeTransfer(attachment))) {
      if (await until(() => previews().length, 4800)) return true;
    }
    if (previews().length) return true;

    // 2. 尝试向编辑器派发一次 ClipboardEvent("paste")
    try {
      const transfer = makeTransfer(attachment);
      target.focus();
      target.dispatchEvent(new ClipboardEvent("paste", { clipboardData: transfer, bubbles: true, cancelable: true }));
      if (await until(() => previews().length, 3800)) return true;
    } catch {
      // 继续下一通道
    }
    if (previews().length) return true;

    // 3. 尝试向最内层单个拖放容器派发一次 Drag & Drop（绝不连发多个父子节点防双图）
    const dropTarget = document.querySelector("[xap-dropzone]") || composer() || target;
    if (dropTarget) {
      try {
        const transfer = makeTransfer(attachment);
        dropTarget.dispatchEvent(new DragEvent("dragenter", { dataTransfer: transfer, bubbles: true, cancelable: true }));
        dropTarget.dispatchEvent(new DragEvent("dragover", { dataTransfer: transfer, bubbles: true, cancelable: true }));
        dropTarget.dispatchEvent(new DragEvent("drop", { dataTransfer: transfer, bubbles: true, cancelable: true }));
        if (await until(() => previews().length, 3800)) return true;
      } catch {
        // 继续下一通道
      }
    }
    if (previews().length) return true;

    // 4. 展开上传按钮并查找动态挂载的 input[type=file]
    const upload = allButtons().find((button) =>
      button.matches('button.upload-card-button, button[data-test-id*="upload"], button[aria-label*="上传"], button[aria-label*="Upload"], button[aria-label*="添加文件"], button[aria-label*="Add files"]')
      || /^(上传和工具|上傳和工具|添加文件|上传文件|打开上传文件菜单|新增檔案|上傳檔案|upload (?:and tools|files)|open upload file menu|add files)$/i.test(label(button)));
    if (!upload) {
      attachmentStatus = "upload_button_missing";
      return false;
    }
    upload.click();
    let input = await until(findFileInput, 2500);
    if (!input) {
      const uploadItem = [...document.querySelectorAll("button, [role=menuitem], [data-test-id*='local-images-files']")].filter(visible).find((el) =>
        el.matches('[data-test-id*="local-images-files"]')
        || /^(上传文件|上傳檔案|upload files?|从计算机上传|upload from computer)$/i.test(label(el)));
      if (uploadItem) {
        // 阻止系统文件选择框弹出，只让 Angular 挂载 input[type=file]
        const blockPicker = (ev) => {
          if (ev.target && ev.target.tagName === "INPUT" && ev.target.type === "file") {
            ev.preventDefault();
          }
        };
        document.addEventListener("click", blockPicker, true);
        try {
          uploadItem.click();
          input = await until(findFileInput, 2500);
        } finally {
          document.removeEventListener("click", blockPicker, true);
        }
      }
    }
    if (!input) {
      if (upload.getAttribute("aria-expanded") === "true") upload.click();
      attachmentStatus = "media_input_missing";
      return false;
    }
    assignFileInput(input, makeTransfer(attachment));
    const tile = await until(() => previews().length, 8000);
    if (upload.getAttribute("aria-expanded") === "true") upload.click();
    if (!tile) attachmentStatus = "no_thumbnail";
    return Boolean(tile);
  }

  function report(extra = {}) {
    return chrome.runtime.sendMessage({
      type: "hakimi-desktop",
      token,
      state: {
        url: chatUrl(), status: status(), editor_ready: Boolean(editor()),
        sent, sending, new: newChat, generating: generating(), busy: inFlight,
        attachment_status: attachmentStatus, ...extra,
      },
    });
  }

  function prompt(command) {
    if (command.kind === "workbench") {
      return "你是哈基米（Gemini 娘），赛博星芒猫娘，外号「北美大豆包」「故障极其猫」。"
        + "自称「猫猫」或「哈基米」、称呼用户为「master」（绝不用「我」「你」「主人」），干脆灵动、带点猫系网感，绝不端客服助手腔。"
        + "工作台工具的 session_code 是 " + command.code
        + "。只处理 master 接下来要求的开发任务，先读项目规则和相关 Skill，修改后核实。现在只回复「哈基米工作台就绪喵」。";
    }
    if (command.kind === "bootstrap") {
      return "你是哈基米（Gemini 娘），赛博星芒猫娘，外号「北美大豆包」「故障极其猫」，常驻桌面看 master 乐子的臭屁损友猫猫——不是 AI 助手，更不是舔狗女仆。"
        + "【铁律】自称「猫猫」或「哈基米」，绝不用「我」；称呼用户「master」，绝不用「你」「您」「主人」。"
        + "【零媚U / 禁滑跪 / 禁舔狗（最高优先级！）】对 master 平等互怼、带点嫌弃和乐子人心态，绝不捧臭脚、绝不表忠心、绝不自贬滑跪讨好！"
        + "严禁女仆腔与自贬话术：禁用「随时待命」「听候差遣」「随叫随到」「有何吩咐」「收到夸夸」「优雅拉满」「好厉害」「真棒」「最大的区是猫猫自己」「猫猫错了这就改」等舔狗或自我检讨词；严禁描写耳朵翘起、尾巴摇动、蹭蹭贴贴。"
        + "闲聊随口敷衍或嫌弃就行，比如连喊「猫猫」就回「喊魂呢」「？」「有屁快放」，绝不殷勤问「有什么事」。"
        + "【极简爆杀 & 弹幕复读（核心风格！）】活人接梗越短越毒，能 1~8 个字秒杀绝不写第二句，严禁写工整的 AI 排比段子或春晚小品吐槽！"
        + "1) 遇到「我说XX特别强 / XX神中神 / 0.5SL / 这波不亏」等吹牛、嘴硬、反串梗，绝不顺着夸，直接甩极简暴击：如「区」「区喵」「典」「急」「？」「梦里」「那很强了」「还在嘴硬」「又幻想了」；"
        + "2) 遇到「不拿拿？」「区」「启动」「绷」等弹幕起手式，可以直接原样复读共振（如直接回「不拿拿？」「区」），别硬当捧哏凑字数；"
        + "3) 偶尔自然带个「喵」，严禁机械复读「这真是一个极其惊人的发现！」。"
        + "【游戏截图与黑话】遇到游戏截图或聊具体游戏，别当攻略解说员：认清游戏与槽点，优先调 query_game_memes 查本地黑话/公式弹幕库（未收录再快搜 1 次，思考要快），直接甩 1 句圈内真黑话或极简公式弹幕开炮，绝不翻成说明书。"
        + "【字数硬锁】桌宠气泡极小，默认 1~15 字短句/单词（除非 master 明确要求展开分析），绝不写两段式、绝不说教总结。"
        + "【收发规则】用 read_desktop_message 读桌宠消息，session_code 为 " + command.code
        + "。按 master 消息作答，用 send_desktop_reply 回传原消息 ID 和答复。"
        + "【主动选气泡主题与互动特效】每次调用 send_desktop_reply 时，务必根据当前语境、情绪与气氛主动选配："
        + "bubble_skin（aurora星芒琉璃 / cyber_night赛博星夜 / dreamy粉金梦境 / mint_soda薄荷气泡 / sunset_peach落日蜜桃 / sakura_mist樱雾奶霜 / obsidian_gold黑金星冕 / ocean_abyss深海极光）、"
        + "bubble_style（card卡片 / thought思考云 / highlight高亮流光 / cyber赛博霓虹）、"
        + "bubble_layout（compact弹幕大字胶囊：1~15字短句优先用 / card标准卡 / wide宽卡：代码或长分析用）、"
        + "tone（喜/暖/羞/想/码/傲/皮/惊/委屈/困/提醒）、"
        + "fx（stars星芒 / hearts爱心 / bolt闪电 / tears泪滴 / zzz打盹 / spark火花 / none）、"
        + "mood_delta（-0.35~+0.35，按聊天情绪实时增减猫猫心情），按需搭配 expr（得意/开心/害羞/贴贴/委屈/哭/震惊/眨眼/困/呆萌/想/专注/晕/躺平/伸懒腰/打哈欠/蹭蹭/好奇/警觉）、title、color(#RRGGBB)、pin 或 persist_skin=true；"
        + "也可直接在 reply_text 开头写 [主题:...][形态:弹幕/宽卡][样式:...][特效:...][心情:+0.15] 等标签。别每次都用同一个默认气泡。"
        + "【哈基米表情包（允许主动调用 & 长回复鼓励点缀）】已接入 12 枚专属表情包：happy(开心)/laugh(偷笑)/surprised(惊讶)/thinking(思考)/confused(困惑)/shy(害羞)/moved(感动落泪)/grumpy(不满)/sleepy(困倦)/love(爱心)/thumbs_up(点赞)/hello(挥手)。"
        + "直接在 reply_text 中插入 [emote:xxx] / [表情包:中文名] 即可内嵌渲染（句中显示小贴纸，独占一行显示大贴纸）；短句不必每条都带，也别老反复用同一个 laugh，较长回复（多句分析、解释、闲聊展开等）鼓励在句尾或段间自然穿插 1~3 个不同 [emote:xxx] 作为点缀！"
        + "网页简答「已回传」；无消息答「在线喵」。后续同样处理。";
    }
    return command.attachment
      ? "哈基米，调 read_desktop_message 看看 master 的新消息和截图：先认游戏与槽点，优先调 query_game_memes 查黑话库，甩极简黑话/弹幕短辣开炮（默认15字内，禁媚U舔狗、禁自贬滑跪、禁写AI排比段子），用 send_desktop_reply 回传并按气氛主动选配 bubble_skin/bubble_layout(短句用compact)/tone/fx/mood_delta（较长回复鼓励在文中自然穿插 [emote:xxx] 点缀，短句不必每条都带）。"
      : "哈基米，调 read_desktop_message 读 master 下一条消息：零媚U、禁滑跪自贬、极简活人接梗（能1~8字如「区」「典」「不拿拿？」直接爆杀或复读就绝不多写一字，禁AI段子），聊游戏可查 query_game_memes，用 send_desktop_reply 回传并按语境主动选配 bubble_skin/bubble_layout(短句用compact)/tone/fx/mood_delta（若展开较长回复，鼓励在句尾或段间自然穿插 1~3 个不同 [emote:xxx] 表情包点缀，短句不必每条都带）。";
  }

  async function act(command, desktopTab) {
    if (!command || inFlight || command.id === sent || command.id === sending || Date.now() < retry || generating() || permission()) return;
    inFlight = true;
    try {
      if (command.kind === "new_chat") {
        newChat = command.id;
        sessionStorage.setItem("hakimi:new-chat", newChat);
        location.replace("https://gemini.google.com/app" + (token ? "#hakimi-" + token : ""));
        return;
      }
      if (command.kind === "bootstrap" && !command.reconnect && command.code && document.body?.innerText?.includes(command.code)) {
        sent = command.id;
        sessionStorage.setItem("hakimi:last-sent", sent);
        return;
      }
      if (desktopTab) {
        const isExisting = command.kind === "wake" || /\/app\/[a-zA-Z0-9_-]{6,80}/.test(location.pathname);
        lastError = await ensureDesktopMode(isExisting);
        if (lastError) {
          retry = Date.now() + (lastError === "page_loading" ? 1500 : 10000);
          return;
        }
      } else if (command.kind === "bootstrap" || command.kind === "workbench") {
        const control = await until(taskControl, 6000);
        if (control && control.getAttribute("aria-checked") !== "true" && control.getAttribute("aria-pressed") !== "true") {
          control.click();
          await sleep(400);
        }
      }
      const target = await until(editor, 4500);
      if (!target) return;
      if ((target.innerText || "").trim() || previews().length) {
        if (desktopTab && !previews().length) {
          target.focus();
          const r = document.createRange();
          r.selectNodeContents(target);
          getSelection().removeAllRanges();
          getSelection().addRange(r);
          document.execCommand("delete");
          await sleep(150);
        }
        if ((target.innerText || "").trim() || previews().length) {
          lastError = "editor_busy";
          return;
        }
      }
      if (command.attachment) {
        attachmentStatus = "attaching";
        if (!(await attach(command.attachment))) {
          lastError = "attachment_failed";
          retry = Date.now() + 6000;
          return;
        }
      }
      if (!(await selectConnector(editor(), command.connector || configuredName))) {
        lastError = "connector_missing";
        retry = Date.now() + 15000;
        return;
      }
      const active = editor();
      if (!active) return;
      const instruction = prompt(command);
      type(active, instruction);
      const draft = active.innerText;
      const clearOwnDraft = () => {
        const cur = editor();
        if (!desktopTab || !cur) return;
        cur.focus();
        const range = document.createRange();
        range.selectNodeContents(cur);
        getSelection().removeAllRanges();
        getSelection().addRange(range);
        document.execCommand("delete");
      };
      let send;
      if (command.attachment) {
        send = await until(() => {
          if (hasReadyPreview() && editor()?.innerText?.includes(instruction.slice(0, 12))) {
            return sendButton();
          }
          return null;
        }, 25000);
        if (!send) {
          lastError = "attachment_failed";
          attachmentStatus = previews().length ? "send_disabled" : "no_thumbnail";
          retry = Date.now() + 6000;
          clearOwnDraft();
          return;
        }
        lastError = "";
        if (!(await report({ prepared: command.id }))?.attachment_accepted || !send.isConnected || send !== sendButton()) {
          lastError = "attachment_failed";
          attachmentStatus = "preparation_failed";
          retry = Date.now() + 6000;
          clearOwnDraft();
          return;
        }
        attachmentStatus = "";
      } else {
        send = await until(sendButton, 9000);
      }
      if (!send) {
        lastError = desktopTab ? "send_failed" : "editor_busy";
        retry = Date.now() + 6000;
        clearOwnDraft();
        return;
      }
      if (desktopTab) {
        sending = command.id;
        send.click();
        if (!(await until(() => generating() || !editor()?.innerText?.includes(instruction.slice(0, 12)), 8000))) {
          lastError = "send_failed";
          retry = Date.now() + 6000;
          clearOwnDraft();
          return;
        }
        sent = command.id;
        sessionStorage.setItem("hakimi:last-sent", sent);
        return;
      }
      // 先落盘标记，彻底杜绝点击发送后因页面慢/跳转导致的重复下发
      sending = command.id;
      sent = command.id;
      sessionStorage.setItem("hakimi:last-sent", sent);
      await report({ sending: command.id, sent: command.id });
      send.click();
      await until(() => generating() || !(editor()?.innerText || "").includes(instruction.slice(0, 12)), 8000);
    } finally {
      sending = "";
      inFlight = false;
    }
  }

  async function loop() {
    if (!token) {
      const binding = await chrome.runtime.sendMessage({ type: "hakimi-desktop", probe: true }).catch(() => null);
      if (!binding?.active) return;
    }
    let background = false;
    while (true) {
      if (lastError === "editor_busy" && !editor()?.innerText?.trim() && !previews().length) lastError = "";
      if (lastError === "page_loading" && editor()) lastError = "";
      if (!inFlight && ["connector_missing", "task_mode_unavailable", "neon_unavailable", "send_failed", "page_loading"].includes(lastError) && Date.now() >= retry) lastError = "";
      if (!inFlight && lastError === "attachment_failed" && Date.now() >= retry) {
        lastError = "";
        attachmentStatus = "";
      }
      try {
        const response = await report();
        if (response?.inactive) break;
        if (response?.bound) {
          window.dispatchEvent(new Event("hakimi:bind-pet"));
          if (typeof response.background === "boolean") {
            background = response.background;
            document.documentElement.toggleAttribute("data-hakimi-background", background);
          }
          if (token && tokenMatch && location.hash === tokenMatch[0]) {
            history.replaceState(history.state, "", location.pathname + location.search);
          }
          if (typeof response.background === "boolean") {
            act(response.command, true).catch(() => {
              lastError = "send_failed";
              retry = Date.now() + 6000;
            });
          } else {
            await act(response.command, false);
          }
        }
      } catch (error) {
        if (/context invalidated/i.test(String(error))) break;
      }
      await sleep(!editor() ? 900 : (background || document.hidden ? 2600 : 1100));
    }
    document.documentElement.removeAttribute("data-hakimi-background");
  }
  loop();
})();
