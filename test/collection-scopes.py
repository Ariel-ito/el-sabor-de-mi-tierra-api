"""Collection groups and payment isolation against a disposable LOCAL API only."""
import json, os, uuid, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D
from concurrent.futures import ThreadPoolExecutor

base = os.environ.get('DAIRY_TEST_URL', 'http://127.0.0.1:4106/api/v1')
assert base.startswith(('http://localhost:', 'http://127.0.0.1:')), 'Local API only'
token = None
checks = []
uid = lambda: str(uuid.uuid4())
now = datetime.now(timezone.utc) - timedelta(minutes=5)
iso = lambda d: d.isoformat(timespec='seconds')
def call(method, path, body=None):
    headers = {'Content-Type': 'application/json'}
    if token: headers['Authorization'] = 'Bearer '+token
    req = urllib.request.Request(base+path, method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as r: return r.status, json.load(r)
    except urllib.error.HTTPError as e: return e.code, json.load(e)
def good(method, path, body=None):
    code, data = call(method, path, body)
    assert code in (200, 201), (path, code, data)
    return data
def check(ok, message):
    assert ok, message
    checks.append(message)
token = good('POST', '/auth/login', {'email': os.environ['DAIRY_TEST_EMAIL'], 'password': os.environ['DAIRY_TEST_PASSWORD']})['accessToken']
tag = uid()[:6]
supplier = good('POST', '/suppliers', {'name': 'Proveedor cobranza por ciclos '+tag, 'region': 'Olancho'})
product = good('POST', '/products', {'name': 'Cuajada cobranza '+tag, 'unit': 'lb', 'salePrice': '250', 'estimatedCost': '50', 'defaultSupplierId': supplier['id']})
customer = good('POST', '/customers', {'name': 'Cliente ciclos '+tag})
partial_customer = good('POST', '/customers', {'name': 'Cliente parcial '+tag})
def cycle(label, days):
    return good('POST', '/rounds', {'name': label+' '+tag, 'opensAt': iso(now+timedelta(days=days)), 'closesAt': iso(now+timedelta(days=days+6))})
oldest, previous, current, future = cycle('Anterior 1', -21), cycle('Anterior 2', -14), cycle('Ciclo actual', -7), cycle('Ciclo futuro', 7)
def order(c, r, amount, quantity='1', **extra):
    return good('POST', '/orders', {'roundId': r['id'], 'customerId': c['id'], **extra,
        'items': [{'productId': product['id'], 'supplierId': supplier['id'], 'quantity': quantity, 'unitPrice': str((D(amount)/D(quantity)).quantize(D('0.01'))), 'totalAmount': amount}]})
o1 = order(customer, oldest, '200')
o2 = order(customer, previous, '300')
o3 = order(customer, current, '500', '2')
o4 = order(customer, future, '100')
partial = order(partial_customer, current, '101.01', '2', delivery='DELIVERY', shippingFee='20')
def receive(r, quantity):
    p = good('POST', '/purchases', {'id': uid(), 'roundId': r['id'], 'supplierId': supplier['id'], 'orderedAt': iso(now),
        'items': [{'productId': product['id'], 'quantity': quantity, 'quotedUnitCost': '50'}]})
    good('POST', '/purchases/'+p['id']+'/receipts', {'id': uid(), 'version': p['version'], 'receivedAt': iso(now), 'invoice': 'COB '+tag, 'globalDiscount': '0',
        'items': [{'purchaseItemId': p['items'][0]['id'], 'quantity': quantity, 'unitCost': '50', 'unitDiscount': '0'}]})
receive(oldest, '1')
receive(current, '4')
def deliver(o, quantity):
    o = good('GET', '/orders/'+o['id'])
    return good('POST', '/orders/'+o['id']+'/deliveries', {'id': uid(), 'version': o['version'], 'deliveredAt': iso(now),
        'items': [{'orderItemId': o['items'][0]['id'], 'quantity': quantity}]})
deliver(o1, '1')
deliver(o3, '1')
deliver(partial, '1')
partial = good('GET', '/orders/'+partial['id'])
good('POST', '/orders/'+partial['id']+'/payments', {'id': uid(), 'version': partial['version'], 'amount': '20', 'method': 'CASH', 'paidAt': iso(now)})
def collections(scope='ALL', c=customer):
    query = '?scope='+scope+('&roundId='+current['id'] if scope != 'ALL' else '')
    return good('GET', '/collections'+query)
def row(scope='ALL', c=customer):
    return next((r for r in collections(scope)['customers'] if r['customer']['id'] == c['id']), {'orders': [], 'owed': '0.00'})
def payment(scope, amount, c=customer):
    return {'id': uid(), 'scope': scope, **({'roundId': current['id']} if scope != 'ALL' else {}), 'amount': amount,
        'method': 'CASH', 'paidAt': iso(now), 'expectedOrders': [{'id': o['id'], 'version': o['version']} for o in row(scope, c)['orders'] if D(o['balance']) > 0]}
path = '/customers/'+customer['id']+'/payments'
check(collections()['collectionScopes'] is True, 'server advertises scoped customer payments')
check({o['id'] for o in row('PREVIOUS')['orders']} == {o1['id'], o2['id']}, 'previous excludes current and future cycles')
check(row('PREVIOUS')['owed'] == '500.00', 'previous group total includes only its debts')
check(row('CURRENT')['owed'] == '500.00' and len(row('CURRENT')['orders']) == 1, 'current shows only current orders')
check(row()['owed'] == '1100.00', 'all retains every cycle including upcoming commitments')
partial_row = row('CURRENT', partial_customer)
check(partial_row['owed'] == '101.01' and partial_row['deliveredOwed'] == '50.51' and partial_row['pendingDeliveryOwed'] == '50.50', 'partial totals use agreed line amount, prior payments and one shipping fee with exact cents')
check(partial_row['orders'][0]['deliveryStatus'] == 'PARTIAL', 'delivery status is included for the UI warning')
check(row('PREVIOUS')['deliveredOwed'] == '200.00' and row('PREVIOUS')['pendingDeliveryOwed'] == '300.00', 'unregistered deliveries remain visible as distinct pending verification')
for query in ['?scope=CURRENT', '?scope=PREVIOUS', '?scope=OTHER', '?scope=CURRENT&roundId=invalid']:
    check(call('GET', '/collections'+query)[0] == 400, 'invalid collection scope rejected: '+query)
check(call('GET', '/collections?scope=CURRENT&roundId='+uid())[0] == 404, 'unknown reference rejected')
first = payment('PREVIOUS', '550')
check(call('POST', path, first)[0] == 400, 'scope excess requires explicit destination rather than paying another cycle')
first['excessDisposition'] = 'CREDIT'
result = good('POST', path, first)
check([(p['orderId'], p['amount']) for p in result['payments']] == [(o1['id'], '200.00'), (o2['id'], '300.00')], 'payment covers oldest previous orders only')
check(result['excess'] == '50.00', 'remaining amount becomes explicit account credit')
check(good('GET', '/orders/'+o3['id'])['paid'] == '0.00' and good('GET', '/orders/'+o4['id'])['paid'] == '0.00', 'current and future are untouched')
check(row('CURRENT')['account'] == '50.00', 'credit stays global across scope tabs')
check(good('GET', '/orders/'+o2['id'])['deliveryStatus'] == 'ORDERED', 'payment remains permitted without a delivery record and never marks delivered')
check(good('POST', path, first)['id'] == result['id'], 'scoped receipt retry is idempotent')
check(call('POST', path, {**first, 'scope': 'CURRENT'})[0] == 409, 'receipt id cannot be reused in another scope')
stale = payment('CURRENT', '1')
order(customer, previous, '10')
check(good('POST', path, stale)['applied'] == '1.00', 'outside-scope changes do not invalidate an unchanged selected preview')
stale = payment('CURRENT', '1')
extra_current = order(customer, current, '10')
check(call('POST', path, stale)[0] == 409, 'new debt inside selected scope requires refreshing')
bad = payment('CURRENT', '1')
bad['expectedOrders'] += payment('PREVIOUS', '1')['expectedOrders']
check(call('POST', path, bad)[0] == 409, 'a mixed preview cannot leak payments across scope boundaries')
concurrent = payment('CURRENT', '2')
with ThreadPoolExecutor(max_workers=2) as pool:
    codes = list(pool.map(lambda _: call('POST', path, concurrent)[0], range(2)))
check(codes == [201, 201], 'simultaneous same-id retries produce one scoped receipt')
check(good('GET', '/orders/'+o3['id'])['paid'] == '3.00', 'retries do not duplicate allocations')
check(call('POST', path, {**payment('CURRENT', '1'), 'roundId': None})[0] == 400, 'payment cannot silently fall back to every cycle without a reference')
good('POST', path+'/'+first['id']+'/void', {'reason': 'Prueba de reversión por ciclos'})
check(row('PREVIOUS')['owed'] == '510.00' and row('CURRENT')['owed'] == '507.00', 'void restores only the receipt debts and leaves other scoped payments intact')
legacy = payment('ALL', '1')
legacy.pop('scope')
check(good('POST', path, legacy)['applied'] == '1.00', 'legacy clients retain global FIFO behavior')
print(json.dumps({'checks': len(checks), 'customer': customer['name'], 'partialCustomer': partial_customer['name'], 'currentRound': current['id'], 'referenceName': current['name'], 'tag': tag}, ensure_ascii=False))
