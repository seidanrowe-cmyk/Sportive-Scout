"""Opens the computer's normal "choose a file" window to pick a game video.

Streamlit runs in a web page, and a web page is never told where a file is on
the computer. But when the app runs on the coach's own computer, Python can
open the computer's own file window (Finder on a Mac, File Explorer on
Windows). It is opened in a separate small Python process, because a Mac only
lets the main part of a program open windows, and Streamlit isn't that part.

Run alone for a quick check:  python -m src.file_picker
"""
import subprocess
import sys
from pathlib import Path

from src.games_store import VIDEO_TYPES


class PickerUnavailable(Exception):
    """The file window can't open here (no screen, or tkinter isn't installed)."""


def pick_video(start_folder=None, timeout=3 * 60):
    """Show the file window and return the chosen video's full path.

    Returns None if the coach closes the window without picking a file.
    Raises PickerUnavailable with a plain-words reason if no window can open.
    """
    args = [sys.executable, "-m", "src.file_picker"]
    if start_folder:
        args.append(str(start_folder))
    root = Path(__file__).resolve().parent.parent
    try:
        result = subprocess.run(args, cwd=root, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None
    if result.returncode != 0:
        raise PickerUnavailable(_reason(result.stderr))
    chosen = result.stdout.strip()
    return Path(chosen) if chosen else None


def _reason(error_text):
    """Turn the small process's error into advice."""
    if "No module named" in error_text and "tkinter" in error_text:
        if sys.platform == "darwin":
            return ("Your Python is missing its file-window part (tkinter). In Terminal run "
                    "`brew install python-tk`, then restart the app.")
        return "Your Python is missing its file-window part (tkinter)."
    return ("The file window can't open here. This happens when the app runs in the "
            "cloud (like a GitHub Codespace) instead of on your own computer.")


def _show_window(start_folder):
    """Runs inside the small process: show the window, print the chosen path."""
    import tkinter
    from tkinter import filedialog

    window = tkinter.Tk()
    window.withdraw()                              # only the file window, no empty box
    window.attributes("-topmost", True)           # open in front of the browser
    window.lift()
    window.focus_force()
    window.update()
    patterns = " ".join(f"*.{t} *.{t.upper()}" for t in VIDEO_TYPES)
    chosen = filedialog.askopenfilename(
        parent=window, title="Pick the game video",
        initialdir=start_folder or str(Path.home()),
        filetypes=[("Videos", patterns), ("All files", "*")])
    window.destroy()
    print(chosen or "")


if __name__ == "__main__":
    _show_window(sys.argv[1] if len(sys.argv) > 1 else None)
