import ctypes
import sys
import traceback
from pathlib import Path


if __name__ == "__main__":
    try:
        from dettato.gui import main

        sys.exit(main())
    except Exception as error:
        log = Path(__file__).resolve().parent.parent / "startup-error.txt"
        try:
            log.write_text(traceback.format_exc(), encoding="utf-8")
            detail = f"\n\n错误日志\n{log}"
        except OSError:
            detail = ""
        ctypes.windll.user32.MessageBoxW(None, f"{error}{detail}", "dettato 启动失败", 0x10)
        sys.exit(1)
