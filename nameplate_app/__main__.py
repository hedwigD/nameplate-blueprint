import argparse
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication

from .window import MainWindow


def main():
    parser = argparse.ArgumentParser(description="명판 도면 작업실")
    options = parser.add_mutually_exclusive_group()
    options.add_argument("library", nargs="?", type=Path, help="프로젝트 보관 폴더")
    options.add_argument("--demo", action="store_true", help="합성 예제 프로젝트 열기")
    args = parser.parse_args()
    app = QApplication([sys.argv[0]])
    app.setOrganizationName("Blueprint")
    app.setApplicationName("Nameplate")
    if not args.demo:
        window = MainWindow(args.library)
        window.show()
        return app.exec()

    from .demo import create_demo

    with TemporaryDirectory(prefix="nameplate-demo-") as folder:
        library, project = create_demo(Path(folder))
        window = MainWindow(library)
        window.open_project(project.root)
        window.show()
        return app.exec()


if __name__ == "__main__":
    sys.exit(main())
