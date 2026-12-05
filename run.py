from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from hakimi.app import main

def check_package():
    """Offline packaging check; never opens the live single-instance socket or user data."""
    import os
    from tempfile import TemporaryDirectory
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtWidgets import QApplication
    from hakimi.animation import AssetPack
    from hakimi.mailbox import Mailbox
    app = QApplication([])
    pack = AssetPack()
    if not pack.actions or pack.load("cat-idle.png").isNull():
        return 2
    with TemporaryDirectory(prefix="hakimi-check-") as tmp:
        box = Mailbox(Path(tmp) / "synthetic.db")
        code = box.rotate()
        rid = box.enqueue("packaging check")
        if box.receive(code).get("message_id") != rid:
            return 3
        if box.reply(code, rid, "ok").get("status") != "delivered":
            return 4
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-package"]:
        try:
            raise SystemExit(check_package())
        except Exception:
            raise SystemExit(1)
    raise SystemExit(main())
