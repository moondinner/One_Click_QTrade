from __future__ import annotations

import json
import os
import sys
from PyQt5 import QtWidgets

from ui import AppUI


def load_config() -> dict:

    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, "config.json")
    if not os.path.exists(config_path):
        config_path = os.path.join(base_dir, "config.example.json")

    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def main():
    config = load_config()

    # Basic safety checks
    if config.get("apiKey") and "PUT_YOUR_API_KEY_HERE" in str(config.get("apiKey")):
        print("Please set config.json with your real API key/secret.")

    app = QtWidgets.QApplication(sys.argv)
    w = AppUI(config)
    w.show()
    sys.exit(app.exec_())



if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)

