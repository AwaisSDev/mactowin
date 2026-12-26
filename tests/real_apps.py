"""Real Mac apps, as their makers publish them, opened on this computer: which of them run, with pictures of their windows.

    python tests/real_apps.py out [app...]

The apps are downloaded from where Homebrew's catalogue says their makers publish them (cask:<name>). Nothing of them is kept in this
repository. (On Linux: MACLAYER_GUI=image, off-screen.) For each app: does it start, does it open a window (or an item in the menu bar), does it quit without an error?"""

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# name: what to do before the picture; the slower ones get more time
APPS = {
    "hex-fiend": "", "itsycal": "status:;wait:1500;", "vienna": "wait:4000;", "skim": "", "textmate": "", "hammerspoon": "",
    "transmission": "", "quicksilver": "", "selfcontrol": "", "keepingyouawake": "", "mounty": "", "rectangle": "wait:3000;",
    "sequel-ace": "wait:4000;", "iterm2": "wait:20000;", "macdown": "wait:3000;", "gas-mask": "", "cmux": "wait:40000;",
}


def run(name: str, out: Path) -> dict:
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONIOENCODING="utf-8", MACLAYER_NO_OPEN="1", MACLAYER_STUCK="130",
               MACLAYER_GUI_SCRIPT=f"wait:4000;{APPS.get(name, '')}dump;shot:{out / (name + '.png')};quit;key:return")
    if env.get("MACLAYER_GUI") == "image":                  # its seconds are not real ones, but full of frames to draw
        env["MACLAYER_GUI_SCRIPT"] = re.sub(r"wait:(\d+)", lambda m: f"wait:{min(int(m[1]), 3000)}", env["MACLAYER_GUI_SCRIPT"])
    start = time.monotonic()
    log = out / f"{name}.log"
    with open(log, "wb") as f:
        try:
            code = subprocess.run([sys.executable, "-m", "maclayer", "run", f"cask:{name}"], stdout=f, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL, env=env, cwd=out, timeout=float(os.environ.get("APP_TIMEOUT", "420"))).returncode
        except subprocess.TimeoutExpired:
            code = "too slow"
    text = log.read_text("utf-8", "replace")
    windows = len(re.findall(r"^window .*visible=True", text, re.M))
    items = len(re.findall(r"^status item ", text, re.M))
    errors = re.findall(r"^(?:maclayer: .*|[A-Za-z.]*Error: .*|\[macrun\] .*(?:trap|fault).*)$", text, re.M)
    return {"name": name, "code": code, "windows": windows, "items": items, "seconds": round(time.monotonic() - start),
            "error": errors[-1][:200] if errors else "", "ok": code == 0 and bool(windows or items)}


def main() -> int:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)
    names = sys.argv[2:] or list(APPS)
    with ThreadPoolExecutor(int(os.environ.get("APPS_AT_ONCE", "3"))) as pool:
        results = []
        for r in pool.map(lambda n: run(n, out), names):
            results.append(r)
            print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['name']:<16} exit {r['code']}, {r['windows']} windows, {r['items']} menu bar items, "
                  f"{r['seconds']} s  {r['error']}", flush=True)
    good = sum(r["ok"] for r in results)
    print(f"{good} of {len(results)} apps")
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
