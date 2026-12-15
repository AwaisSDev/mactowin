"""Minimal Tkinter front-end: pick a Mac app, analyse it, convert it."""

from __future__ import annotations

import queue
import sys
import threading
import traceback
from pathlib import Path

from . import __version__
from .util import Log, MacToWinError


def main() -> int:
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox, ttk
    except ImportError:
        print("Tkinter is not available; use the `mactowin` command line instead.", file=sys.stderr)
        return 1

    root = tk.Tk()
    root.title(f"mactowin {__version__} - Mac app to Windows app")
    root.geometry("760x520")
    root.minsize(640, 420)

    src = tk.StringVar()
    out = tk.StringVar(value=str(Path.home() / "mactowin-out"))
    arch = tk.StringVar(value="x64")
    make_zip = tk.BooleanVar(value=True)
    installer = tk.BooleanVar(value=False)
    status = tk.StringVar(value="Choose a .app folder, .dmg, .zip or .pkg")
    messages: "queue.Queue[str]" = queue.Queue()

    frm = ttk.Frame(root, padding=12)
    frm.pack(fill="both", expand=True)
    frm.columnconfigure(1, weight=1)

    def pick_file():
        p = filedialog.askopenfilename(title="Mac app archive",
                                       filetypes=[("Mac apps", "*.dmg *.zip *.pkg *.tar.gz *.tgz"), ("All", "*.*")])
        if p:
            src.set(p)

    def pick_dir():
        p = filedialog.askdirectory(title="Select the .app folder")
        if p:
            src.set(p)

    def pick_out():
        p = filedialog.askdirectory(title="Output folder")
        if p:
            out.set(p)

    ttk.Label(frm, text="Mac app:").grid(row=0, column=0, sticky="w")
    ttk.Entry(frm, textvariable=src).grid(row=0, column=1, sticky="ew", padx=6)
    bf = ttk.Frame(frm)
    bf.grid(row=0, column=2)
    ttk.Button(bf, text="File...", command=pick_file).pack(side="left")
    ttk.Button(bf, text=".app folder...", command=pick_dir).pack(side="left", padx=(4, 0))

    ttk.Label(frm, text="Output:").grid(row=1, column=0, sticky="w", pady=6)
    ttk.Entry(frm, textvariable=out).grid(row=1, column=1, sticky="ew", padx=6)
    ttk.Button(frm, text="Browse...", command=pick_out).grid(row=1, column=2, sticky="w")

    opts = ttk.Frame(frm)
    opts.grid(row=2, column=0, columnspan=3, sticky="w", pady=4)
    ttk.Label(opts, text="Architecture:").pack(side="left")
    ttk.Combobox(opts, textvariable=arch, values=["x64", "arm64", "ia32"], width=7, state="readonly").pack(
        side="left", padx=(4, 16))
    ttk.Checkbutton(opts, text="Portable .zip", variable=make_zip).pack(side="left")
    ttk.Checkbutton(opts, text="Installer (needs Inno Setup)", variable=installer).pack(side="left", padx=12)

    log = tk.Text(frm, height=18, wrap="word", state="disabled", font=("Consolas", 9))
    log.grid(row=4, column=0, columnspan=3, sticky="nsew", pady=(8, 4))
    frm.rowconfigure(4, weight=1)
    ttk.Label(frm, textvariable=status).grid(row=5, column=0, columnspan=3, sticky="w")

    class _Stream:
        def write(self, s):
            if s:
                messages.put(s)

        def flush(self):
            pass

    def pump():
        try:
            while True:
                s = messages.get_nowait()
                log.configure(state="normal")
                log.insert("end", s)
                log.see("end")
                log.configure(state="disabled")
        except queue.Empty:
            pass
        root.after(100, pump)

    buttons = []

    def run(task):
        if not src.get():
            messagebox.showwarning("mactowin", "Choose a Mac app first.")
            return
        for b in buttons:
            b.configure(state="disabled")
        status.set("Working... (runtimes are downloaded once and cached)")

        def worker():
            old_out, old_err = sys.stdout, sys.stderr
            sys.stdout = sys.stderr = _Stream()
            Log.verbosity = 1
            ok = True
            try:
                task()
            except MacToWinError as e:
                ok = False
                print(f"\nERROR: {e}\n")
            except Exception:  # noqa: BLE001
                ok = False
                print(traceback.format_exc())
            finally:
                sys.stdout, sys.stderr = old_out, old_err
            root.after(0, lambda: finish(ok))

        threading.Thread(target=worker, daemon=True).start()

    def finish(ok):
        for b in buttons:
            b.configure(state="normal")
        status.set("Done." if ok else "Failed - see the log above.")

    def do_analyze():
        from .cli import _print_analysis
        from .core import analyze_path

        for an in analyze_path(Path(src.get())):
            _print_analysis(an)

    def do_convert():
        from .core import convert_path

        results = convert_path(Path(src.get()), Path(out.get()), arch=arch.get(), make_zip=make_zip.get(),
                               installer=installer.get(), force=True)
        for r in results:
            print(f"\nConverted {r.app_name}: {r.main_exe}")
            for w in r.warnings:
                print(f"  WARNING: {w}")

    actions = ttk.Frame(frm)
    actions.grid(row=3, column=0, columnspan=3, sticky="w", pady=4)
    b1 = ttk.Button(actions, text="Analyze", command=lambda: run(do_analyze))
    b2 = ttk.Button(actions, text="Convert to Windows", command=lambda: run(do_convert))
    b1.pack(side="left")
    b2.pack(side="left", padx=8)
    buttons.extend([b1, b2])

    pump()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
