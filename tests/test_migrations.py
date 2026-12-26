import os
import sqlite3
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def migrate(cwd, env):
    result = subprocess.run(
        [sys.executable, '-m', 'alembic', 'upgrade', 'head'],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=40,
    )
    assert result.returncode == 0, f'Миграции должны применяться без удаления БД: {result.stdout}\n{result.stderr}'


def test_empty_database(tmp_path):
    db = tmp_path / 'empty.db'
    env = os.environ | {'DATABASE_URL': 'sqlite+aiosqlite:///' + db.as_posix(), 'PYTHONUTF8': '1'}
    migrate(PROJECT, env)
    migrate(PROJECT, env)
    with sqlite3.connect(db) as connection:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {'charityproject', 'donation', 'user'} <= tables
        assert not any(row[1] == 'charity_project_id' for row in connection.execute('PRAGMA table_info(donation)'))


def test_part1_data_preserved(tmp_path):
    db = tmp_path / 'upgrade.db'
    env = os.environ | {'DATABASE_URL': 'sqlite+aiosqlite:///' + db.as_posix(), 'PYTHONUTF8': '1'}
    # В выдаваемом архиве переход проверяется до последней миграции части I.
    revision = os.environ.get('PART1_REVISION', '0001_catalog')
    result = subprocess.run(
        [sys.executable, '-m', 'alembic', 'upgrade', revision],
        cwd=PROJECT,
        env=env,
        capture_output=True,
        text=True,
        encoding='utf-8',
        timeout=40,
    )
    assert result.returncode == 0, result.stderr
    originals = [
        (4, 'Первый проект', 'Первое описание проекта', 100, '2026-01-01 01:02:03'),
        (9, 'Второй проект', 'Второе описание проекта', 200, '2026-01-02 04:05:06'),
    ]
    with sqlite3.connect(db) as connection:
        connection.executemany(
            'INSERT INTO charityproject (id,name,description,full_amount,create_date) VALUES (?,?,?,?,?)', originals
        )
    migrate(PROJECT, env)
    with sqlite3.connect(db) as connection:
        rows = connection.execute(
            'SELECT id,name,description,full_amount,create_date,invested_amount,fully_invested,close_date '
            'FROM charityproject ORDER BY id'
        ).fetchall()
    assert rows == [row + (0, 0, None) for row in originals], (
        'Миграция должна сохранить поля, id и даты двух старых проектов.'
    )
