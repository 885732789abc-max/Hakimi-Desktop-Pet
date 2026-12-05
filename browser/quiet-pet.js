(() => {
  const PET_FLAG = "hakimi:pet-tab";
  const HASH_RE = /^#hakimi-(?:workbench-)?[A-Za-z0-9_-]{32}$/;
  let silenced = false;

  function silenceNotifications() {
    if (silenced) return;
    silenced = true;
    try { sessionStorage.setItem(PET_FLAG, "1"); } catch {}
    try {
      class SilentNotification extends EventTarget {
        constructor(title, options = {}) {
          super();
          this.title = String(title ?? "");
          this.body = options.body || "";
          this.tag = options.tag || "";
        }
        close() {}
        static get permission() { return "denied"; }
        static requestPermission(cb) {
          if (typeof cb === "function") try { cb("denied"); } catch {}
          return Promise.resolve("denied");
        }
      }
      Object.defineProperty(window, "Notification", {
        value: SilentNotification,
        configurable: true,
        writable: true,
      });
    } catch {}
  }

  let isPet = false;
  try {
    isPet = HASH_RE.test(location.hash) || sessionStorage.getItem(PET_FLAG) === "1";
  } catch {}
  if (isPet) silenceNotifications();
  window.addEventListener("hakimi:bind-pet", silenceNotifications);
})();
