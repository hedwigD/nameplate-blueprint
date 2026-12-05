from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4


SCHEMA = """
CREATE TABLE project (name TEXT NOT NULL, photo TEXT NOT NULL);
CREATE TABLE run (
    id TEXT PRIMARY KEY,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    width_mm TEXT,
    model TEXT,
    effort TEXT NOT NULL,
    brief TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    message TEXT NOT NULL DEFAULT '',
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
PRAGMA user_version = 1;
"""


@dataclass(frozen=True)
class Run:
    id: str
    width: int
    height: int
    width_mm: str | None
    model: str | None
    effort: str
    brief: str
    status: str
    message: str
    created: str


@dataclass(frozen=True)
class Project:
    root: Path
    name: str
    photo: Path

    @property
    def database(self):
        return self.root / "project.sqlite"

    @property
    def reference(self):
        return self.root / "reference.png"

    @classmethod
    def create(cls, library, name, source, *, reference=None):
        name = name.strip()
        if not name:
            raise ValueError("프로젝트 이름을 입력하세요.")
        folder = library.resolve() / uuid4().hex
        folder.mkdir(parents=True)
        original = folder / f"photo{source.suffix.lower()}"
        database = folder / "project.sqlite"
        shutil.copy2(source, original)
        if reference is not None:
            shutil.copyfile(reference, folder / "reference.png")
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT INTO project VALUES (?, ?)", (name, original.name))
        return cls(folder, name, original)

    @classmethod
    def open(cls, folder):
        folder = folder.resolve()
        database = folder / "project.sqlite"
        if not database.is_file():
            raise ValueError("이 폴더에 명판 프로젝트가 없습니다.")
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("지원하는 프로젝트 버전인지 확인하세요.")
            row = db.execute("SELECT name, photo FROM project").fetchone()
        if row is None:
            raise ValueError("프로젝트 정보가 비어 있습니다.")
        name, filename = row
        original = (folder / filename).resolve()
        if original.parent != folder or not original.is_file():
            raise ValueError("프로젝트 폴더에서 원본 사진을 찾을 수 없습니다.")
        return cls(folder, name, original)

    def run_path(self, run_id):
        if len(run_id) != 32 or any(character not in "0123456789abcdef" for character in run_id):
            raise ValueError("작업 ID를 확인하세요.")
        return self.root / "runs" / run_id

    def start_run(self, reference, width, height, width_mm, model, effort, brief):
        run_id = uuid4().hex
        folder = self.run_path(run_id)
        folder.mkdir(parents=True)
        shutil.copyfile(reference, folder / "reference.png")
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "INSERT INTO run (id, width, height, width_mm, model, effort, brief) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, width, height, width_mm, model, effort, brief),
            )
        return run_id

    def end_run(self, run_id, status, message=""):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute(
                "UPDATE run SET status = ?, message = ? WHERE id = ? AND status = 'pending'",
                (status, message, run_id),
            )

    def runs(self):
        with closing(sqlite3.connect(self.database)) as db:
            rows = db.execute(
                "SELECT id, width, height, width_mm, model, effort, brief, status, message, created "
                "FROM run ORDER BY rowid DESC"
            ).fetchall()
        return [Run(*row) for row in rows]
