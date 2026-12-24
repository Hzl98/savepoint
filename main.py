import sys

from PySide6.QtWidgets import QApplication

from savepoint.ui.main_window import MainWindow
from savepoint.ui.theme import apply_theme


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Savepoint")
    apply_theme(app)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
