# Settings

`maclayer run` and `maclayer wrap` read these environment variables. None is needed for normal use.

## For everybody

| Variable | What it does |
|---|---|
| `MACLAYER_CACHE` | The folder for downloads, unpacked apps and Homebrew libraries (Windows: `%LOCALAPPDATA%\maclayer\cache`) |
| `MACLAYER_OFFLINE=1` | Downloads nothing: what is missing is an error |
| `MACLAYER_ARCH=x86_64` | Runs the Intel code of programs that have both (as `--mac-arch x86_64` does) |
| `MACLAYER_METAL=0` | Tells programs that there is no Metal; most then draw in another way |
| `MACLAYER_METAL_LIB` | Another build of the Metal library |
| `MACLAYER_KEYCHAIN` | A file for the keychain. On Windows it is kept, under Windows' protection, without this; elsewhere it is forgotten when the program ends |
| `MACLAYER_KEEP=1` | Programs that an app started in the background stay when it ends, as on a Mac |
| `MACLAYER_NO_OPEN=1` | Links and files are not given to the browser and other Windows programs |
| `MACLAYER_SCREEN` | The size of the screen that programs see off-screen, such as `1440x900` |

## When something does not work

| Variable | What it does |
|---|---|
| `MACLAYER_LENIENT` | When a program asks for something MacLayer does not have, an app with windows goes on without it, and a command-line tool stops. What it was is said either way (`[maclayer] missing: ...`), and is a good part of a report. `=1`: every program goes on. `=0`: every program stops |
| `MACLAYER_LOG=1` | Shows what programs write to the system log. A full path instead of `1`: programs started by others write there, too, and why they failed |
| `MACLAYER_STUCK=30` | Every 30 seconds, says what the program is doing: for one that hangs |
| `MACLAYER_TRACE=1` | Shows every call of a system function (a great many) |
| `MACLAYER_TRACE_MSG=NSWindow,setTitle:` | Shows messages to these classes, or of these names |
| `MACLAYER_GC=0` | Gives no memory back. If a fault is gone with it, please say so in the report. `=log` tells of each collection; `=often` makes ten times as many; `=check` looks through all memory before anything goes, and tells who wrote beyond the end of a block (slow); `=writes` also watches what MacLayer itself writes (very slow); `=test` collects all the time and fills the memory with nonsense. Several with commas between |
| `MACLAYER_NO_FAST_SEND=1`, `MACLAYER_NO_GEOMETRY=1` | Do in Python what compiled code does otherwise (slow; to compare the two) |

## For tests

| Variable | What it does |
|---|---|
| `MACLAYER_GUI=image` | Draws windows into pictures instead of showing them. Time then runs as fast as there is something to do |
| `MACLAYER_GUI_REALTIME=1`, `MACLAYER_GUI_TIMEOUT` | Real time for that; and after how many seconds it ends |
| `MACLAYER_GUI_SNAPSHOT=file.png` | A picture of the first window, then the end |
| `MACLAYER_GUI_SCRIPT` | Uses the app: steps with `;` between them |

The steps: `wait:<ms>`, `click:<button>`, `clicktext:<text>`, `clickat:x,y`, `dblclickat:x,y`, `rightclickat:x,y`, `drag:x,y,x2,y2`,
`wheel:x,y,dx,dy`, `hover:x,y` (says what the pointer looks like there, and the tool tip), `type:<text>` (into the first text field), `keys:<text>` (to whatever has the keyboard), `key:cmd+shift+s`,
`hotkey:<key>`, `select:<item>`, `menu:<item>`, `menus`, `status:<n>`, `answer:<path>` (for the next file dialog; at the beginning of a script: also for one that comes while the app starts), `texts`, `dump`,
`shot:<file.png>`, `close`, `quit`. For example:

```bash
MACLAYER_GUI=image MACLAYER_GUI_SCRIPT="wait:500;click:Add;texts;shot:window.png;quit" maclayer run Counter.app
```
