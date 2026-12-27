"""Build a standalone Windows executable with PyInstaller.

Usage (from the project root, inside the venv):

    .venv\\Scripts\\python.exe build_exe.py

Output: ``dist/TuyaBLEController.exe`` (single file, no console window).

The packaged app reads ``.env`` and stores ``config/`` next to the .exe, so a
release bundle should also ship ``.env.example`` (copied to ``.env`` by the
user) - see ``README.md``.
"""

from __future__ import annotations

import os
import shutil
import sys


def main() -> int:
    try:
        import PyInstaller.__main__ as pyi
    except ImportError:
        print("PyInstaller is not installed: pip install pyinstaller", file=sys.stderr)
        return 1

    root = os.path.dirname(os.path.abspath(__file__))
    sep = os.pathsep  # ';' on Windows

    args = [
        os.path.join(root, "main.py"),
        "--name", "TuyaBLEController",
        "--onefile",
        "--windowed",           # no console window
        "--noconfirm",
        "--clean",
        "--paths", root,
        # The Tuya fork is imported dynamically (tuya_ble / vendor.tuya_ble),
        # so PyInstaller would otherwise miss it.
        "--collect-submodules", "vendor",
        "--hidden-import", "vendor.tuya_ble",
        # BLE stack + crypto used by the vendored fork.
        "--hidden-import", "bleak",
        "--hidden-import", "bleak_retry_connector",
        "--collect-submodules", "bleak_retry_connector",
        "--hidden-import", "Crypto",
        "--hidden-import", "Crypto.Cipher.AES",
        # Screen capture backend (imported lazily).
        "--hidden-import", "mss",
        "--hidden-import", "mss.windows",
        "--hidden-import", "numpy",
        # Ship the env template next to the exe.
        "--add-data", f"{os.path.join(root, '.env.example')}{sep}.",
        # Exclude heavy modules we never use.
        "--exclude-module", "tkinter",
        "--exclude-module", "PySide6.QtWebEngineCore",
        "--exclude-module", "PySide6.Qt3DCore",
        "--exclude-module", "PySide6.QtMultimedia",
    ]
    pyi.run(args)

    exe = os.path.join(root, "dist", "TuyaBLEController.exe")
    if os.path.exists(exe):
        print(f"\nBuilt: {exe}  ({os.path.getsize(exe) / 1e6:.1f} MB)")
        # Keep a copy of the env template beside the exe for distribution.
        shutil.copyfile(
            os.path.join(root, ".env.example"),
            os.path.join(root, "dist", ".env.example"),
        )
        return 0
    print("Build did not produce dist/TuyaBLEController.exe", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    raise SystemExit(main())
