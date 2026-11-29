"""Partner payments with negative, zero, or insufficient balances. LOCAL only."""
import json, os, uuid, urllib.request, urllib.error
from datetime import datetime, timezone
from decimal import Decimal as D

base = os.environ.get('DAIRY_TEST_URL', 'http://127.0.0.1:4104/api/v1')
assert base.startswith(('http://localhost:', 'http://127.0.0.1:')), 'Local server only'
token = None
checks = []
created = []
tag = uuid.uuid4().hex[:8]
date = datetime.now(timezone.utc).isoformat(timespec='seconds')

def call(method, path, body=None):
    headers = {'Content-Type': 'application/json'}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = urllib.request.Request(base + path, method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)

def good(method, path, body=None):
    status, data = call(method, path, body)
    assert status in (200, 201), (path, status, data)
    return data

def check(ok, label):
    assert ok, label
    checks.append(label)

def summary():
    return good('GET', '/finance/summary')['allTime']

def balance_at(target):
    difference = D(target) - D(summary()['available'])
    if not difference:
        return
    kind = 'INCOME' if difference > 0 else 'EXPENSE'
    category = next(c for c in categories if c['name'] ==
        ('Otros ingresos' if kind == 'INCOME' else 'Otros gastos'))
    row = good('POST', '/finance/movements', {
        'id': str(uuid.uuid4()), 'kind': kind, 'date': date,
        'amount': str(abs(difference)), 'categoryId': category['id'],
        'description': 'Prueba reparto ' + tag, 'method': 'TRANSFER',
    })
    created.append(row)
    check(D(summary()['available']) == D(target), 'fixture reaches balance ' + target)

def payment(ariel, maria='0'):
    return {'id': str(uuid.uuid4()), 'date': date, 'ariel': ariel, 'maria': maria,
        'method': 'TRANSFER', 'description': 'Prueba reparto ' + tag}

check(call('POST', '/finance/distributions', payment('5'))[0] == 401,
    'partner payments still require authentication')
token = good('POST', '/auth/login', {
    'email': os.environ['DAIRY_TEST_EMAIL'],
    'password': os.environ['DAIRY_TEST_PASSWORD'],
})['accessToken']
categories = good('GET', '/finance/categories')
before = summary()
try:
    balance_at('-100')
    start = summary()
    check(call('POST', '/finance/distributions', payment('0'))[0] == 400,
        'zero total is rejected')
    check(call('POST', '/finance/distributions', payment('-5'))[0] == 400,
        'negative amounts are rejected')
    body = payment('25')
    rows = good('POST', '/finance/distributions', body)
    created.extend(rows)
    check(len(rows) == 1 and rows[0]['owner'] == 'ARIEL' and rows[0]['amount'] == '25.00',
        'a single partner payment succeeds with a negative balance')
    after = summary()
    check(D(after['available']) == D('-125') and
        D(after['distributed']) - D(start['distributed']) == D('25') and
        after['result'] == start['result'] and
        D(after['cashExpected']) == D(start['cashExpected']) - D('25'),
        'payment changes cash and distributions without changing profit')
    check(good('POST', '/finance/distributions', body) == rows and summary() == after,
        'retrying a payment does not duplicate it')
    rows = good('POST', '/finance/distributions', payment('5.01', '5.00'))
    created.extend(rows)
    check(len(rows) == 2 and {r['owner'] for r in rows} == {'ARIEL', 'MARIA'} and
        sum(D(r['amount']) for r in rows) == D('10.01'),
        'a split payment records both partners exactly with a negative balance')
    history = good('GET', '/finance/distributions')
    check(all(any(h['id'] == r['id'] and h['groupId'] == r['groupId'] and
        h['method'] == 'TRANSFER' and h['description'] == body['description']
        for h in history) for r in created if r.get('groupId')),
        'partner payments keep their method, note, and group in history')
    balance_at('0')
    rows = good('POST', '/finance/distributions', payment('0', '5'))
    created.extend(rows)
    check(rows[0]['owner'] == 'MARIA' and D(summary()['available']) == D('-5'),
        'a partner payment succeeds with a zero balance')
    balance_at('1')
    rows = good('POST', '/finance/distributions', payment('20'))
    created.extend(rows)
    check(D(summary()['available']) == D('-19'),
        'a payment may exceed a positive calculated balance')
finally:
    removed_groups = set()
    for row in reversed(created):
        group = row.get('groupId')
        if group and group in removed_groups:
            continue
        good('DELETE', '/finance/movements/' + row['id'] + '?version=' + str(row['version']))
        if group:
            removed_groups.add(group)
check(summary() == before, 'cleanup restores the original financial balances')
print(json.dumps({'checks': len(checks)}, ensure_ascii=False))
