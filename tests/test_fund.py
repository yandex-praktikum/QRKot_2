from datetime import datetime

import pytest
from app.core.db import Base
from sqlalchemy import event, insert, update
from sqlalchemy.orm import Session as SyncSession

PROJECT = {'name': 'Кошкин дом', 'description': 'Помощь бездомным котам', 'full_amount': 100}


def expect(response, code, rule):
    assert response.status_code == code, (
        f'{response.request.method} {response.request.url.path}: {rule}; {response.text}'
    )
    return response.json() if response.content else None


async def project(client, actors, **changes):
    return expect(
        await client.post('/charity_project/', json=PROJECT | changes, headers=actors['superuser']['headers']),
        201,
        'Создание проекта',
    )


async def donate(client, actors, amount, who='ordinary_user', **extra):
    return expect(
        await client.post('/donation/', json={'full_amount': amount} | extra, headers=actors[who]['headers']),
        201,
        'Пожертвование от своего имени',
    )


@pytest.mark.parametrize(
    'role,code', [(None, 401), ('ordinary_user', 403), ('another_user', 403), ('inactive_user', 401), ('superuser', 201)]
)
async def test_create_permissions(client, actors, role, code):
    headers = actors[role]['headers'] if role else {}
    expect(await client.post('/charity_project/', json=PROJECT, headers=headers), code, 'Права создания проекта')
    expect(await client.get('/charity_project/'), 200, 'Каталог читается без авторизации')


@pytest.mark.parametrize('method', ['PATCH', 'DELETE'])
@pytest.mark.parametrize('role,code', [(None, 401), ('ordinary_user', 403), ('inactive_user', 401), ('superuser', 200)])
async def test_modify_permissions(client, actors, method, role, code):
    item = await project(client, actors)
    data = {'json': {}} if method == 'PATCH' else {}
    headers = actors[role]['headers'] if role else {}
    expect(
        await client.request(method, f'/charity_project/{item["id"]}', headers=headers, **data),
        code,
        'Менять каталог может только активный администратор',
    )


@pytest.mark.parametrize('role,code', [(None, 401), ('ordinary_user', 201), ('inactive_user', 401), ('superuser', 201)])
async def test_donate_permissions(client, actors, role, code):
    headers = actors[role]['headers'] if role else {}
    expect(
        await client.post('/donation/', json={'full_amount': 10}, headers=headers), code, 'Права внесения пожертвования'
    )


async def test_own_and_admin_views(client, actors, records):
    own = await donate(client, actors, 20, comment='Моим котам')
    other = await donate(client, actors, 30, who='another_user')
    admin = await donate(client, actors, 40, who='superuser')
    for name, expected in [('ordinary_user', own), ('another_user', other), ('superuser', admin)]:
        response = expect(
            await client.get('/donation/my', headers=actors[name]['headers']), 200, 'Только свои пожертвования'
        )
        assert response == [expected]
        assert set(expected) == {'id', 'comment', 'full_amount', 'create_date'}
    for name in ['ordinary_user', 'another_user']:
        expect(
            await client.get('/donation/', headers=actors[name]['headers']),
            403,
            'Общий список только для администратора',
        )
    expect(await client.get('/donation/'), 401, 'Общий список защищён')
    expect(await client.get('/donation/my'), 401, 'Личный список защищён')
    response = expect(
        await client.get('/donation/', headers=actors['superuser']['headers']), 200, 'Полный список администратора'
    )
    assert len(response) == 3
    assert {r['user_id'] for r in response} == {1, 2, 4}
    assert all({'invested_amount', 'fully_invested', 'close_date'} <= r.keys() for r in response)
    assert [r['user_id'] for r in await records('donation')] == [1, 2, 4]


@pytest.mark.parametrize(
    'field,value',
    [
        ('user_id', 2),
        ('invested_amount', 10),
        ('fully_invested', True),
        ('close_date', '2000-01-01'),
        ('id', 99),
        ('create_date', '2000-01-01'),
        ('charity_project_id', 1),
        ('extra', 1),
    ],
)
async def test_donation_protected_fields(client, actors, field, value):
    expect(
        await client.post(
            '/donation/', json={'full_amount': 20, field: value}, headers=actors['ordinary_user']['headers']
        ),
        422,
        'Служебное или лишнее поле запрещено',
    )


@pytest.mark.parametrize('amount', [0, -1, True, False, 1.0, 1.5, '20', None])
async def test_donation_amount(client, actors, amount):
    expect(
        await client.post('/donation/', json={'full_amount': amount}, headers=actors['ordinary_user']['headers']),
        422,
        'full_amount — строгое положительное целое',
    )


async def test_fifo_projects_and_leftover(client, actors, records, database):
    first = await project(client, actors, name='Первый проект', full_amount=30)
    second = await project(client, actors, name='Второй проект', full_amount=70)
    # Одинаковая дата: выбор должен определяться id.
    _, sessions = database
    async with sessions() as session:
        await session.execute(update(Base.metadata.tables['charityproject']).values(create_date=datetime(2026, 1, 1)))
        await session.commit()
    await donate(client, actors, 80)
    projects = await records('charityproject')
    assert [p['id'] for p in projects] == [first['id'], second['id']]
    assert [p['invested_amount'] for p in projects] == [30, 50], 'FIFO: 80 распределяется как 30 + 50.'
    assert [p['fully_invested'] for p in projects] == [True, False]
    assert projects[0]['close_date'] is not None and projects[1]['close_date'] is None
    await donate(client, actors, 50)
    donations = await records('donation')
    assert [d['invested_amount'] for d in donations] == [80, 20], 'Остаток пожертвования должен ждать новый проект.'
    third = await project(client, actors, name='Третий проект', full_amount=30)
    assert third['invested_amount'] == 30 and third['fully_invested'] and third['close_date']
    assert all(r['fully_invested'] for r in await records('donation'))


async def test_fifo_donations_and_equal_amount(client, actors, records, database):
    await donate(client, actors, 30)
    await donate(client, actors, 70)
    _, sessions = database
    async with sessions() as session:
        await session.execute(update(Base.metadata.tables['donation']).values(create_date=datetime(2026, 1, 1)))
        await session.commit()
    item = await project(client, actors, full_amount=80)
    assert item['invested_amount'] == 80 and item['fully_invested']
    assert [r['invested_amount'] for r in await records('donation')] == [30, 50]
    item = await project(client, actors, name='Второй проект', full_amount=20)
    assert item['invested_amount'] == 20 and item['close_date']
    assert [r['invested_amount'] for r in await records('donation')] == [30, 70]
    assert all(r['close_date'] for r in await records('donation'))


async def test_patch_financial_boundaries(client, actors, records):
    item = await project(client, actors)
    await donate(client, actors, 40)
    url = f'/charity_project/{item["id"]}'
    headers = actors['superuser']['headers']
    expect(
        await client.patch(url, json={'full_amount': 39}, headers=headers), 400, 'Нельзя уменьшить цель ниже вложенного'
    )
    expect(await client.delete(url, headers=headers), 400, 'Нельзя удалять частично профинансированный проект')
    before = (await records('charityproject'))[0]
    updated = expect(
        await client.patch(url, json={}, headers=headers), 200, 'Пустой PATCH допустим для открытого проекта'
    )
    assert updated['description'] == before['description']
    for field in ['name', 'description', 'full_amount']:
        expect(await client.patch(url, json={field: None}, headers=headers), 422, 'Явный null запрещён')
    updated = expect(
        await client.patch(url, json={'full_amount': 40}, headers=headers), 200, 'Равенство закрывает проект'
    )
    assert updated['fully_invested'] and updated['close_date']
    for data in [{}, {'name': 'Другое имя'}, {'full_amount': 200}]:
        expect(await client.patch(url, json=data, headers=headers), 400, 'Закрытый проект не редактируется')
    expect(await client.delete(url, headers=headers), 400, 'Закрытый проект не удаляется')


async def test_patch_does_not_trigger_distribution(client, actors, records, database):
    item = await project(client, actors, full_amount=100)
    await donate(client, actors, 10)
    # Выданные учебные данные могут содержать свободное пожертвование и открытый проект.
    # PATCH не должен становиться третьим триггером распределения.
    _, sessions = database
    async with sessions() as session:
        await session.execute(
            insert(Base.metadata.tables['donation']).values(
                full_amount=20,
                invested_amount=0,
                fully_invested=False,
                create_date=datetime(2026, 1, 1),
                close_date=None,
                user_id=actors['ordinary_user']['id'],
                comment=None,
            )
        )
        await session.commit()
    result = expect(
        await client.patch(
            f'/charity_project/{item["id"]}', json={'full_amount': 120}, headers=actors['superuser']['headers']
        ),
        200,
        'Открытую цель можно увеличить',
    )
    assert result['invested_amount'] == 10
    assert (await records('donation'))[0]['invested_amount'] == 10
    assert (await records('donation'))[1]['invested_amount'] == 0


@pytest.mark.parametrize('kind', ['project', 'donation'])
async def test_date_before_id(client, actors, records, database, kind):
    if kind == 'project':
        await project(client, actors, name='Первый проект', full_amount=20)
        await project(client, actors, name='Второй проект', full_amount=20)
        table_name = 'charityproject'
    else:
        await donate(client, actors, 20)
        await donate(client, actors, 20)
        table_name = 'donation'
    table = Base.metadata.tables[table_name]
    _, sessions = database
    async with sessions() as session:
        await session.execute(update(table).where(table.c.id == 1).values(create_date=datetime(2026, 2, 1)))
        await session.execute(update(table).where(table.c.id == 2).values(create_date=datetime(2026, 1, 1)))
        await session.commit()
    if kind == 'project':
        await donate(client, actors, 10)
    else:
        await project(client, actors, full_amount=10)
    assert [r['invested_amount'] for r in await records(table_name)] == [0, 10], 'Дата важнее id в очереди FIFO.'


@pytest.mark.parametrize('kind', ['project', 'donation'])
async def test_single_commit(client, actors, kind):
    if kind == 'project':
        await donate(client, actors, 80)
    else:
        await project(client, actors)
    commits = []

    def record_commit(session):
        commits.append(True)

    event.listen(SyncSession, 'after_commit', record_commit)
    try:
        if kind == 'project':
            await project(client, actors)
        else:
            await donate(client, actors, 60)
    finally:
        event.remove(SyncSession, 'after_commit', record_commit)
    assert len(commits) == 1, 'Создание и распределение должны завершаться одним commit.'


@pytest.mark.parametrize('kind', ['project', 'donation'])
async def test_atomic_rollback(client, actors, records, database, kind):
    if kind == 'donation':
        await project(client, actors)
    else:
        await donate(client, actors, 100)
    before_projects = await records('charityproject')
    before_donations = await records('donation')
    engine, _ = database

    def fail_after_update(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith('UPDATE'):
            raise RuntimeError('Учебная ошибка между изменениями БД')

    event.listen(engine.sync_engine, 'after_cursor_execute', fail_after_update)
    try:
        if kind == 'donation':
            response = await client.post(
                '/donation/', json={'full_amount': 60}, headers=actors['ordinary_user']['headers']
            )
        else:
            response = await client.post('/charity_project/', json=PROJECT, headers=actors['superuser']['headers'])
        assert response.status_code == 500, 'Тестовая ошибка БД должна прервать операцию.'
    finally:
        event.remove(engine.sync_engine, 'after_cursor_execute', fail_after_update)
    assert await records('charityproject') == before_projects, 'Проекты должны откатиться целиком.'
    assert await records('donation') == before_donations, 'Пожертвования должны откатиться целиком.'


async def test_catalog_contract_survives(client, actors):
    first = await project(client, actors)
    expect(
        await client.post('/charity_project/', json=PROJECT, headers=actors['superuser']['headers']),
        400,
        'Уникальное имя',
    )
    expect(
        await client.patch('/charity_project/99999', json={}, headers=actors['superuser']['headers']),
        404,
        'Неизвестный id',
    )
    expect(await client.delete('/charity_project/99999', headers=actors['superuser']['headers']), 404, 'Неизвестный id')
    for field in ['invested_amount', 'fully_invested', 'close_date', 'id', 'create_date']:
        expect(
            await client.patch(
                f'/charity_project/{first["id"]}', json={field: 1}, headers=actors['superuser']['headers']
            ),
            422,
            'Защита серверных полей проекта',
        )
    expect(
        await client.delete(f'/charity_project/{first["id"]}', headers=actors['superuser']['headers']),
        200,
        'Удаление пустого проекта',
    )


async def test_auth_and_no_privilege_escalation(client, actors):
    new = expect(
        await client.post(
            '/auth/register', json={'email': 'new@example.org', 'password': 'strong-course-pass', 'is_superuser': True}
        ),
        201,
        'Безопасная регистрация',
    )
    assert not new['is_superuser']
    assert not {'password', 'hashed_password'} & new.keys()
    token = expect(
        await client.post('/auth/jwt/login', data={'username': 'new@example.org', 'password': 'strong-course-pass'}),
        200,
        'Вход должен выдавать Bearer-токен',
    )
    headers = {'Authorization': 'Bearer ' + token['access_token']}
    current = expect(
        await client.patch('/users/me', json={'is_superuser': True}, headers=headers),
        200,
        'Безопасный PATCH пользователя',
    )
    assert not current['is_superuser']
    expect(await client.post('/charity_project/', json=PROJECT, headers=headers), 403, 'Повышения роли не произошло')
    expect(await client.get('/users/me', headers={'Authorization': 'Bearer invalid'}), 401, 'Неверный токен')
    expect(
        await client.post(
            '/auth/jwt/login', data={'username': actors['inactive_user']['email'], 'password': 'course-password-314'}
        ),
        400,
        'Неактивный пользователь не входит',
    )
    for user_id in [new['id'], actors['ordinary_user']['id']]:
        expect(
            await client.delete(f'/users/{user_id}', headers=actors['superuser']['headers']),
            405,
            'Удаление пользователей отключено',
        )


@pytest.mark.parametrize('method', ['PATCH', 'DELETE'])
async def test_donation_cannot_be_changed(client, actors, method):
    donation = await donate(client, actors, 30)
    response = await client.request(
        method, f'/donation/{donation["id"]}', json={}, headers=actors['superuser']['headers']
    )
    assert response.status_code in {404, 405}, 'Эндпоинта изменения пожертвований быть не должно.'
