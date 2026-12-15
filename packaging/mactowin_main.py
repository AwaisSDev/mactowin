"""Entry point for the standalone mactowin.exe built by the release workflow."""
import sys

from mactowin.cli import main

if __name__ == "__main__":
    if len(sys.argv) == 1 and getattr(sys, "frozen", False):
        # Double-clicked in Explorer: open the GUI instead of printing help into a vanishing console.
        from mactowin.gui import main as gui_main

        sys.exit(gui_main())
    sys.exit(main())
