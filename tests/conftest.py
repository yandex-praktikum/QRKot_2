from types import SimpleNamespace

import pytest_asyncio
from app.core.config import settings
from app.core.db import Base, get_async_session
from app.main import app
from fastapi_users.authentication import JWTStrategy
from fastapi_users.password import PasswordHelper
from httpx import ASGITransport, AsyncClient
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

PASSWORD = 'course-password-314'
HASH = PasswordHelper().hash(PASSWORD)


@pytest_asyncio.fixture
async def database():
    engine = create_async_engine('sqlite+aiosqlite://', poolclass=StaticPool)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def override():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_async_session] = override
    try:
        yield engine, sessions
    finally:
        app.dependency_overrides.clear()
        await engine.dispose()


@pytest_asyncio.fixture
async def client(database):
    async with AsyncClient(
        transport=ASGITransport(app=app, raise_app_exceptions=False), base_url='http://test'
    ) as client:
        yield client


@pytest_asyncio.fixture
async def actors(database):
    _, sessions = database
    users = Base.metadata.tables['user']
    result = {}
    async with sessions() as session:
        for index, name in enumerate(['ordinary_user', 'another_user', 'inactive_user', 'superuser'], start=1):
            await session.execute(
                insert(users).values(
                    id=index,
                    email=f'{name}@example.org',
                    hashed_password=HASH,
                    is_active=name != 'inactive_user',
                    is_superuser=name == 'superuser',
                    is_verified=True,
                )
            )
            token = await JWTStrategy(secret=settings.secret, lifetime_seconds=3600).write_token(
                SimpleNamespace(id=index)
            )
            result[name] = {'id': index, 'email': f'{name}@example.org', 'headers': {'Authorization': f'Bearer {token}'}}
        await session.commit()
    return result


@pytest_asyncio.fixture
async def records(database):
    _, sessions = database

    async def read(table):
        table = Base.metadata.tables[table]
        async with sessions() as session:
            return [dict(row) for row in (await session.execute(select(table).order_by(table.c.id))).mappings()]

    return read
