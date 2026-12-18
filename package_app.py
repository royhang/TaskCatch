"""Run on the target operating system after installing the local project and PyInstaller."""

import os
import subprocess
import sys
from pathlib import Path


def build():
    opts = ["--noconfirm", "--clean", "--windowed", "--name", "TaskCatch"]
    if sys.platform == "win32":
        from PySide6.QtWidgets import QApplication

        from taskcatch.ui import icon

        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        app = QApplication([])
        file = Path("build/TaskCatch.ico")
        file.parent.mkdir(exist_ok=True)
        if not icon().pixmap(128, 128).save(str(file)):
            raise RuntimeError("icon export failed")
        opts += ["--icon", str(file)]
        app.quit()
        del os.environ["QT_QPA_PLATFORM"]
        binary = Path("dist/TaskCatch/TaskCatch.exe")
    elif sys.platform == "darwin":
        opts += ["--osx-bundle-identifier", "app.taskcatch.desktop"]
        binary = Path("dist/TaskCatch.app/Contents/MacOS/TaskCatch")
    else:
        raise SystemExit("Build on Windows or macOS")
    subprocess.run([sys.executable, "-m", "PyInstaller", *opts, "run.py"], check=True)
    subprocess.run([str(binary.resolve()), "--self-test"], check=True, timeout=60)
    print("Packaged desktop smoke passed:", binary)


if __name__ == "__main__":
    build()
