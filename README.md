# QRKot, часть II

Фонд пожертвований. Python 3.14. Условия — [TASK.md](TASK.md).
В каркасе заполните TODO и перенесите свою часть I; до реализации тесты ожидаемо не проходят.

Создайте окружение: `python -m venv .venv`.
Windows: `.venv\Scripts\Activate.ps1`; macOS/Linux: `source .venv/bin/activate`.
Если нужно, используйте `python3.14` вместо `python`.

```sh
python -m pip install -r requirements-dev.txt
python -m pip check
python -m alembic upgrade head
python -m scripts.prepare_users
python -m uvicorn app.main:app --reload
```

Документация: [Swagger](http://127.0.0.1:8000/docs). Самопроверка в другом терминале: `python -m pytest -q`.
Настройки — `.env.example`. Учебные пользователи создаются выданной командой; реализовывать её не требуется.

Создание и распределение выполняются одной транзакцией: `flush` → FIFO → один `commit`;
при ошибке изменения откатываются. Очередь выбирается по `create_date`, при равенстве — по `id`.

Для переноса своей части I используйте её `app/`, всю историю `alembic/` и `alembic.ini`.
Сохраните файл БД. Зависимости и тесты используйте из каркаса части II.
Для изменений части II создайте новую миграцию. Старые миграции не удаляйте.

В проекте части I выполните `python -m alembic heads`: первое значение в выводе — код последней миграции.
Перед тестами сохраните этот код в переменной окружения `PART1_REVISION`:

- Windows (PowerShell): `$env:PART1_REVISION = 'код_миграции'`.
- macOS/Linux: `export PART1_REVISION=код_миграции`.

Затем запустите `python -m pytest -q` в проекте части II.
