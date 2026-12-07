# -*- coding: utf-8 -*-
"""主程序入口。"""
import sys
from core.log import install
from ui import helpers

install(level=20)          # 调试期给 10，正常跑给 20

import warnings
warnings.filterwarnings("ignore", category=UserWarning, module="torch")

from PySide6.QtWidgets import QApplication
from ui.main_window import MainWindow

def main():
    app = QApplication(sys.argv)
    with helpers.single_instance(app):
        win = MainWindow()
        win.show()
        return app.exec()

if __name__ == "__main__":
    sys.exit(main())
