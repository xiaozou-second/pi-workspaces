"""Create or refresh the desktop shortcut for the launcher."""

from pathlib import Path

import core

HERE = Path(__file__).resolve().parent
if __name__ == "__main__":
    shortcut = core.create_launcher_shortcut(HERE / "app.py", str(HERE / "assets" / "pi.ico"))
    print(f"created: {shortcut}")
