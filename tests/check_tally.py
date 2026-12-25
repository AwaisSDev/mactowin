"""Check a Tally.app run log (the GUI script's dump): python tests/check_tally.py run.log"""
import sys

log = open(sys.argv[1], encoding="utf-8", errors="replace").read()
rows = {line.split("'")[1]: line for line in log.splitlines() if line.startswith(("  label", "  popup", "  button"))}


def frame(text):
    return tuple(float(n) for n in rows[text].split("(")[1].split(")")[0].split(","))


checks = {
    "storyboard loaded the view controller": "view loaded: heading=No items yet" in log,
    "app delegate from MainMenu.nib": "Tally launched from its storyboard" in log,
    "pop-up button action": "order: Newest first (1)" in log,
    "button + menu actions": "3 items" in rows,
}
if "3 items" in rows:
    heading, button, popup = frame("3 items"), frame("Add item"), frame("Newest first")
    item1, item3 = frame("Item number 1"), frame("Item number 3")
    # (constraints place what one sees: a label's text lies 2 points inside its frame, a button's edge 6, a pop-up button's 3)
    checks["nib constraints"] = (heading[0] + 2, heading[1]) == (24.0, 20.0) and button[0] + 6 == 24.0
    checks["popup after button"] = abs(popup[0] + 3 - (button[0] + button[2] - 6) - 12) <= 1
    checks["stack below heading"] = item3[1] == heading[1] + heading[3] + 56 and item1[1] > item3[1]
# the Win32 backend also reports where the native controls are: they must follow the solved layout
for text, line in rows.items():
    if " native=(" in line and line.startswith("  label"):
        nx, ny = (int(n) for n in line.split("native=(")[1].split(")")[0].split(","))
        fx, fy = frame(text)[:2]
        checks[f"native {text!r} at the solved position"] = abs(nx - fx) <= 1 and abs(ny - fy) <= 1
failed = [k for k, ok in checks.items() if not ok]
for k, ok in checks.items():
    print(("ok   " if ok else "FAIL ") + k)
if failed:
    print(log[-3000:])
    sys.exit(1)
