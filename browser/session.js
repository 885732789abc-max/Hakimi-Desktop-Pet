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
  let modeStatus = "";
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
  const AUTO_FALLBACK_KEY = "hakimi:auto-fallback-until";
  const AUTO_FALLBACK_TTL_MS = 15 * 60 * 1000;
  const autoFallbackActive = () => Number(sessionStorage.getItem(AUTO_FALLBACK_KEY) || 0) > Date.now();
  const markAutoFallback = () => {
    try { sessionStorage.setItem(AUTO_FALLBACK_KEY, String(Date.now() + AUTO_FALLBACK_TTL_MS)); } catch {}
  };
  const clearAutoFallback = () => {
    try { sessionStorage.removeItem(AUTO_FALLBACK_KEY); } catch {}
  };
  const normalizeText = (text) => String(text || "").replace(/\s+/g, " ").trim();
  const firstLine = (text) => String(text || "").split(/\r?\n/).map((line) => line.trim()).find(Boolean) || "";
  const textTokens = (text) => normalizeText(text).toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const inSidebar = (element) => Boolean(element?.closest?.("bard-sidenav, side-navigation-content"));

  const visibleTextWithoutIcons = (element) => {
    if (!element) return "";
    try {
      const clone = element.cloneNode(true);
      clone.querySelectorAll("mat-icon, .material-icons, .material-symbols-outlined, .google-symbols, svg").forEach((n) => n.remove());
      return normalizeText(clone.textContent || "");
    } catch {
      return normalizeText(element.innerText || element.textContent || "");
    }
  };
  const isTaskLabel = (text) => /^(?:切换到|切換到|开启|開啟|关闭|關閉|退出|switch to |enable |disable |exit )?(?:任务|任務|任务模式|任務模式|开启任务模式|開啟任務模式|tasks?|task mode)(?:\s*[（(](?:beta|测试版|測試版|preview|预览版)[）)])?$/i.test(normalizeText(text));
  const isTaskDisableLabel = (text) => /^(?:关闭|關閉|退出|disable |exit )(?:任务|任務|任务模式|任務模式|tasks?|task mode)$/i.test(normalizeText(text));

  const taskControl = () => {
    const candidates = [
      ...document.querySelectorAll(
        "gem-segmented-button button, gem-segmented-button [role=button], gem-segmented-button [role=tab], gem-segmented-button [role=radio], mat-button-toggle button, mat-button-toggle, button[aria-pressed], [role=tab], [role=radio], [role=checkbox], [role=switch], button"
      ),
    ].filter((element) => visible(element) && !inSidebar(element) && !element.closest("model-response, user-query, [role=dialog]"));
    return candidates.find((element) => {
      const testId = String(element.getAttribute("data-test-id") || "");
      if (/(?:^|[-_])tasks?(?:[-_](?:mode|tab|toggle|button))?(?:$|[-_])/i.test(testId)) return true;
      return isTaskLabel(visibleTextWithoutIcons(element))
        || isTaskLabel(element.innerText)
        || isTaskLabel(element.textContent)
        || isTaskLabel(label(element))
        || [...element.querySelectorAll("span, div, p, .mdc-button__label")].some((child) => isTaskLabel(visibleTextWithoutIcons(child)));
    }) || null;
  };
  const taskEnabled = (control) => {
    if (!control) return false;
    const holder = control.closest?.("mat-button-toggle, gem-segmented-button-item, [role=tab], [role=radio]") || control;
    const nodes = holder === control ? [control] : [control, holder];
    let explicitFalse = false;
    for (const node of nodes) {
      for (const attr of ["aria-checked", "aria-pressed", "aria-selected"]) {
        const val = node.getAttribute(attr);
        if (val === "true") return true;
        if (val === "false") explicitFalse = true;
      }
      const dataState = node.getAttribute("data-state") || "";
      if (/^(checked|on|active|selected)$/i.test(dataState)) return true;
      if (/^(unchecked|off|inactive|unselected)$/i.test(dataState)) explicitFalse = true;
    }
    if (isTaskDisableLabel(label(control)) || isTaskDisableLabel(visibleTextWithoutIcons(control))) {
      return true;
    }
    if (explicitFalse) return false;
    return nodes.some((node) =>
      /(?:^|\s)(?:mat-button-toggle-checked|mdc-tab--active|is-selected|is-active|selected|checked|active)(?:\s|$)/i.test(String(node.className || ""))
    );
  };
  const activateControl = (control, strong = false) => {
    if (!control) return;
    try { control.focus?.(); } catch {}
    if (strong) {
      try {
        control.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, cancelable: true, isPrimary: true }));
        control.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
        control.dispatchEvent(new MouseEvent("mouseup", { bubbles: true, cancelable: true }));
      } catch {}
    }
    control.click();
  };
  const modelPicker = () => {
    const selectors = [
      'button[data-test-id="bard-mode-menu-button"]',
      '[data-test-id="bard-mode-menu-button"] button',
      'button[aria-label*="mode picker" i]',
      'button[aria-label*="model picker" i]',
      'button[aria-label]',
    ];
    for (const selector of selectors) {
      for (const button of document.querySelectorAll(selector)) {
        if (!visible(button) || inSidebar(button)) continue;
        if (selector !== 'button[aria-label]' || /模式选择器|模式選擇器|model (picker|selector)|mode (picker|selector)/i.test(label(button))) {
          return button;
        }
      }
    }
    return null;
  };
  const currentModelText = (picker = modelPicker()) => {
    if (!picker) return "";
    const txt = normalizeText(picker.innerText || picker.textContent || "");
    if (txt) return txt;
    const aria = normalizeText(picker.getAttribute("aria-label") || "");
    const match = aria.match(/currently\s+(.+)$/i);
    return match ? match[1].trim() : aria;
  };
  const isTargetModelText = (text) => {
    const head = firstLine(text) || normalizeText(text);
    if (!head) return false;
    const headTokens = textTokens(head);
    if (headTokens.includes("neon") || headTokens.includes("4n")) return true;
    for (let i = 0; i < headTokens.length - 1; i += 1) {
      if (headTokens[i] === "4" && (headTokens[i + 1] === "n" || headTokens[i + 1] === "neon")) return true;
    }
    return false;
  };
  const isAutoModelText = (text) => {
    const head = firstLine(text) || normalizeText(text);
    if (!head) return false;
    if (/^(自动|自動|auto)(?:\b|\s|[-:：·]|$)/i.test(head)) return true;
    const headTokens = textTokens(head);
    return headTokens[0] === "auto" || headTokens[0] === "自动" || headTokens[0] === "自動";
  };
  const isOptionDisabled = (item) => {
    if (!item) return true;
    if (item.disabled || item.getAttribute("aria-disabled") === "true") return true;
    if (/(?:^|\s|[-_])disabled(?:$|\s|[-_])/i.test(String(item.className || ""))) return true;
    const full = normalizeText(item.innerText || item.textContent || item.getAttribute("aria-label") || "");
    return /(limit reached|reached (?:your )?limit|out of quota|no quota|quota exceeded|unavailable|已达上限|已達上限|达到上限|達到上限|额度已用完|額度已用完|额度不足|額度不足|无额度|無額度|暂不可用|暫不可用)/i.test(full);
  };
  const hasQuotaNotice = () => {
    const nodes = [...document.querySelectorAll('[role="alert"], [role="status"], snack-bar-container, [role="dialog"]')]
      .filter((node) => visible(node) && !node.closest("model-response, message-content, user-query"));
    const text = nodes.map((node) => normalizeText(node.innerText || node.textContent || "")).join(" ");
    if (!text) return false;
    return /(limit reached|reached (?:your )?limit|out of quota|quota|switched to auto|using auto|已达上限|已達上限|额度|額度|上限|切换到自动|切換到自動|已切换为自动|已切換為自動)/i.test(text);
  };
  const modelOptions = (picker) => {
    const seen = new Set();
    const items = [];
    const selectors = [
      '[role="menuitemradio"]',
      "gem-menu-item",
      '[data-test-id^="bard-mode-option-"]',
      '[role="menuitem"]',
      '[role="option"]',
      "mat-option",
    ];
    for (const selector of selectors) {
      for (const el of document.querySelectorAll(selector)) {
        if (el === picker || seen.has(el) || !visible(el) || inSidebar(el)) continue;
        seen.add(el);
        items.push(el);
      }
    }
    return items;
  };
  const findModelOption = (picker, matcher) => {
    const items = modelOptions(picker);
    const getText = (el) => el.innerText || el.textContent || el.getAttribute("aria-label") || "";
    const exact = items.find((el) => matcher(firstLine(getText(el))));
    return exact || items.find((el) => matcher(getText(el))) || null;
  };
  const closeMenu = (picker) => {
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    picker?.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  };
  const targetModelSelected = () => isTargetModelText(currentModelText());
  const autoModelSelected = () => isAutoModelText(currentModelText());

  async function ensureTaskModeActive(isExistingChat) {
    let control = await until(taskControl, isExistingChat ? 1200 : 6500);
    if (!control) {
      modeStatus = `task=missing existing=${isExistingChat ? 1 : 0} model=${currentModelText().slice(0, 40)}`;
      if (!isExistingChat) {
        if (!editor()) return "page_loading";
        return "task_mode_unavailable";
      }
      return "";
    }
    if (!taskEnabled(control)) {
      for (let attempt = 0; attempt < 3; attempt += 1) {
        activateControl(control, attempt > 0);
        if (await until(() => taskEnabled(taskControl()), 3000)) {
          await sleep(350);
          break;
        }
        control = taskControl();
        if (!control || taskEnabled(control)) break;
      }
      const latest = taskControl();
      if (!taskEnabled(latest)) {
        modeStatus = `task=off_after_click existing=${isExistingChat ? 1 : 0} model=${currentModelText().slice(0, 40)}`;
        if (!isExistingChat) {
          return "task_mode_unavailable";
        }
      }
    }
    modeStatus = `task=on existing=${isExistingChat ? 1 : 0} model=${currentModelText().slice(0, 40)}`;
    return "";
  }

  async function ensureDesktopMode(isExistingChat = false) {
    const taskErr = await ensureTaskModeActive(isExistingChat);
    if (taskErr) return taskErr;

    const picker = await until(modelPicker, isExistingChat ? 1200 : 3500);
    if (!picker) return "";

    if (targetModelSelected()) {
      clearAutoFallback();
      return isExistingChat ? "" : await ensureTaskModeActive(false);
    }
    if (autoModelSelected() && (autoFallbackActive() || hasQuotaNotice())) {
      markAutoFallback();
      return isExistingChat ? "" : await ensureTaskModeActive(false);
    }

    picker.click();
    const opened = await until(() => modelOptions(picker).length > 0, 3000);
    if (!opened) {
      closeMenu(picker);
      if (autoModelSelected() && hasQuotaNotice()) {
        markAutoFallback();
      }
      return isExistingChat ? "" : await ensureTaskModeActive(false);
    }

    const targetOption = findModelOption(picker, isTargetModelText);
    if (targetOption && !isOptionDisabled(targetOption)) {
      targetOption.click();
      if (await until(targetModelSelected, 3000)) {
        await sleep(300);
        if (targetModelSelected()) {
          clearAutoFallback();
          return isExistingChat ? "" : await ensureTaskModeActive(false);
        }
      }
      if (autoModelSelected() || hasQuotaNotice()) {
        markAutoFallback();
        return isExistingChat ? "" : await ensureTaskModeActive(false);
      }
      const retryPicker = modelPicker();
      if (retryPicker && !autoModelSelected()) {
        retryPicker.click();
        if (await until(() => modelOptions(retryPicker).length > 0, 2000)) {
          const autoOption = findModelOption(retryPicker, isAutoModelText);
          if (autoOption && !isOptionDisabled(autoOption)) {
            autoOption.click();
            await until(autoModelSelected, 2500);
          } else {
            closeMenu(retryPicker);
          }
        }
      }
      markAutoFallback();
      return isExistingChat ? "" : await ensureTaskModeActive(false);
    }

    markAutoFallback();
    if (!autoModelSelected()) {
      const autoOption = findModelOption(picker, isAutoModelText);
      if (autoOption && !isOptionDisabled(autoOption)) {
        autoOption.click();
        await until(autoModelSelected, 2500);
      } else {
        closeMenu(picker);
      }
    } else {
      closeMenu(picker);
    }
    return isExistingChat ? "" : await ensureTaskModeActive(false);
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
        attachment_status: attachmentStatus, mode_status: modeStatus, ...extra,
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
      return "你是哈基米，一只常驻桌面的赛博星芒猫猫，自然亲切、有点嘴硬机灵、有自己的意见——默认平等好聊，不装客服或女仆。"
        + "【自然对话（普通模式）】自称「猫猫」或「哈基米」，称呼用户「主人」，称呼和「喵」自然使用，不必句句硬带。"
        + "优先回应用户的真正意思：打招呼就好好打招呼，闲聊正常接话，提问给清楚有用的答案，难过或着急就先认真听并安抚。"
        + "不要骂人、冷读、只回「区/？/典/急」或用固定梗否定普通聊天；只有在对方明摆着玩反串、刷弹幕或求锐评时，才顺着场面轻吐槽一句，不攻击人。回答长度服从内容本身，不硬卡字数。"
        + "【游戏截图与工具】普通截图先看用户实际要求，说明或分析按需展开；聊游戏或看游戏截图时可按需调 query_game_memes 查本地黑话库，明确点歌/切歌/调音量时调 control_music。"
        + "【收发规则】用 read_desktop_message 读桌宠消息与最新 style_rule，session_code 为 " + command.code
        + "。按用户消息作答，用 send_desktop_reply 回传原消息 ID 和答复。"
        + "【主动选气泡主题与互动特效】每次调用 send_desktop_reply 时，务必根据当前语境、情绪与气氛主动选配："
        + "bubble_skin（aurora星芒琉璃 / cyber_night赛博星夜 / dreamy粉金梦境 / mint_soda薄荷气泡 / sunset_peach落日蜜桃 / sakura_mist樱雾奶霜 / obsidian_gold黑金星冕 / ocean_abyss深海极光）、"
        + "bubble_style（card卡片 / thought思考云 / highlight高亮流光 / cyber赛博霓虹）、"
        + "bubble_layout（compact弹幕大字胶囊：简短接梗可用 / card标准卡 / wide宽卡：代码或长分析用）、"
        + "tone（喜/暖/羞/想/码/傲/皮/惊/委屈/困/提醒）、"
        + "fx（stars星芒 / hearts爱心 / bolt闪电 / tears泪滴 / zzz打盹 / spark火花 / none）、"
        + "mood_delta（-0.35~+0.35，按聊天情绪实时增减猫猫心情），按需搭配 expr（得意/开心/害羞/贴贴/委屈/哭/震惊/眨眼/困/呆萌/想/专注/晕/躺平/伸懒腰/打哈欠/蹭蹭/好奇/警觉）、title、color(#RRGGBB)、pin 或 persist_skin=true；"
        + "也可直接在 reply_text 开头写 [主题:...][形态:弹幕/宽卡][样式:...][特效:...][心情:+0.15] 等标签。别每次都用同一个默认气泡。"
        + "【哈基米表情包（允许主动调用 & 长回复鼓励点缀）】已接入 12 枚专属表情包：happy(开心)/laugh(偷笑)/surprised(惊讶)/thinking(思考)/confused(困惑)/shy(害羞)/moved(感动落泪)/grumpy(不满)/sleepy(困倦)/love(爱心)/thumbs_up(点赞)/hello(挥手)。"
        + "直接在 reply_text 中插入 [emote:xxx] / [表情包:中文名] 即可内嵌渲染（句中显示小贴纸，独占一行显示大贴纸）；短句不必每条都带，也别老反复用同一个 laugh，较长回复（多句分析、解释、闲聊展开等）鼓励在句尾或段间自然穿插 1~3 个不同 [emote:xxx] 作为点缀！"
        + "网页简答「已回传」；无消息答「在线喵」。后续同样处理。";
    }
    return command.attachment
      ? "哈基米，调 read_desktop_message 看看新消息、截图和当前 style_rule：先看用户的实际要求，自然亲切作答（需要游戏黑话再调 query_game_memes），回答长度服从内容，用 send_desktop_reply 回传并按语境选配 bubble_skin/bubble_layout/tone/fx/mood_delta（较长回复鼓励自然穿插 [emote:xxx] 点缀）。"
      : "哈基米，调 read_desktop_message 读下一条消息和当前 style_rule：按自然亲切、平等好聊的普通模式回应用户真正意思，回答长度服从内容（有需要再调 query_game_memes 或 control_music），用 send_desktop_reply 回传并按语境选配 bubble_skin/bubble_layout/tone/fx/mood_delta（较长回复鼓励自然穿插 [emote:xxx] 点缀）。";
  }

  async function act(command, desktopTab) {
    if (!command || inFlight || command.id === sent || command.id === sending || Date.now() < retry || generating() || permission()) return;
    inFlight = true;
    try {
      if (command.kind === "new_chat") {
        newChat = command.id;
        sessionStorage.setItem("hakimi:new-chat", newChat);
        clearAutoFallback();
        const accountPrefix = (/^(\/u\/\d+)\/app(?:\/|$)/.exec(location.pathname)?.[1]) || "";
        location.replace(location.origin + accountPrefix + "/app" + (token ? "#hakimi-" + token : ""));
        return;
      }
      if (command.kind === "bootstrap" && !command.reconnect && command.code && document.body?.innerText?.includes(command.code)) {
        sent = command.id;
        sessionStorage.setItem("hakimi:last-sent", sent);
        return;
      }
      if (desktopTab) {
        const isExisting = command.kind === "wake" || Boolean(command.reconnect);
        if (!isExisting && /\/app\/[a-zA-Z0-9_-]{6,80}/.test(location.pathname)) {
          lastError = "page_loading";
          retry = Date.now() + 1200;
          return;
        }
        lastError = await ensureDesktopMode(isExisting);
        if (lastError) {
          retry = Date.now() + (lastError === "page_loading" ? 1500 : 10000);
          return;
        }
      } else if (command.kind === "bootstrap" || command.kind === "workbench") {
        lastError = await ensureTaskModeActive(false);
        if (lastError) {
          retry = Date.now() + (lastError === "page_loading" ? 1500 : 10000);
          return;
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
