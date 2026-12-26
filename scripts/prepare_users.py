"""Готовая инфраструктура курса: локальные тестовые аккаунты, не задание студента."""
import asyncio

import app.models  # noqa: F401
from app.core.db import AsyncSessionLocal, Base
from fastapi_users.password import PasswordHelper
from sqlalchemy import insert, select

PASSWORD = 'course-password-314'


async def main():
    users = Base.metadata.tables['user']
    async with AsyncSessionLocal() as session:
        for name in ['ordinary_user', 'another_user', 'inactive_user', 'superuser']:
            email = f'{name}@example.org'
            exists = await session.scalar(select(users.c.id).where(users.c.email == email))
            if exists is None:
                await session.execute(insert(users).values(
                    email=email, hashed_password=PasswordHelper().hash(PASSWORD),
                    is_active=name != 'inactive_user', is_superuser=name == 'superuser', is_verified=True,
                ))
            print(email)
        await session.commit()
    print(f'Пароль всех учебных аккаунтов: {PASSWORD}')


if __name__ == '__main__':
    asyncio.run(main())
