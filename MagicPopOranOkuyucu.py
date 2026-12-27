"""Magic Pop Oran Okuyucu • Python 3.10+ / Tkinter / PyCryptodome.

Yerel, salt okunur Silkroad Online PK2 Magic Pop oran okuyucusu.
Başlatmak için: python MagicPopOranOkuyucu.py
CLI yardımı için: python MagicPopOranOkuyucu.py --help
"""
from __future__ import annotations

import sys
import tkinter as tk
from tkinter import messagebox

from magic_pop_reader import *  # noqa: F401,F403
from magic_pop_reader import TITLE, App, run_cli, self_test


def main() -> None:
    exit_code = run_cli()
    if exit_code is not None:
        if exit_code != 0:
            sys.exit(exit_code)
        return

    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    root = tk.Tk()
    root.withdraw()
    try:
        self_test()
    except ValueError as exc:
        messagebox.showerror(TITLE, str(exc), parent=root)
        root.destroy()
        return

    app = App(root)
    root.deiconify()
    if len(sys.argv) == 2 and sys.argv[1].lower().endswith(".pk2"):
        root.after(120, app.start, sys.argv[1])
    root.mainloop()


if __name__ == "__main__":
    main()
