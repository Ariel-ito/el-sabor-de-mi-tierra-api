"""Inventory assets, agreed prices, and delivered receivables. LOCAL only."""
import os, json, uuid, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D

base = os.environ.get('DAIRY_TEST_URL', 'http://127.0.0.1:4104/api/v1')
assert base.startswith(('http://localhost:', 'http://127.0.0.1:')), 'Local server only'
token = None
checks = []
uid = lambda: str(uuid.uuid4())
tag = uid()[:8]
now = datetime.now(timezone.utc) - timedelta(minutes=5)
iso = lambda d: d.isoformat(timespec='seconds')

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

def overview():
    result = good('GET', '/inventory/overview')
    v = result['valuation']
    for field in ('cost', 'saleValue', 'margin'):
        assert D(v['free'][field]) + D(v['reserved'][field]) == D(v['total'][field]), field
    return result

def position():
    return good('GET', '/finance/summary')['position']

check(call('GET', '/inventory/overview')[0] == 401, 'valuation is private')
token = good('POST', '/auth/login', {
    'email': os.environ['DAIRY_TEST_EMAIL'], 'password': os.environ['DAIRY_TEST_PASSWORD'],
})['accessToken']
before = position()
start = overview()['valuation']
s = good('POST', '/suppliers', {'name': 'Amazon prueba ' + tag, 'region': 'Local'})
r = good('POST', '/rounds', {'name': 'Capital e inventario ' + tag,
    'opensAt': iso(now-timedelta(days=1)), 'closesAt': iso(now+timedelta(days=7))})
customer = good('POST', '/customers', {'name': 'Cliente inventario ' + tag})
purchase = good('POST', '/purchases/direct', {
    'id': uid(), 'roundId': r['id'], 'supplierId': s['id'], 'purchasedAt': iso(now),
    'invoice': 'VALOR ' + tag, 'globalDiscount': '0', 'items': [{
        'newProduct': {'name': 'Frascos ' + tag, 'unit': 'frasco', 'salePrice': '1500'},
        'quantity': '20', 'unitCost': '1000', 'unitDiscount': '0',
    }],
})
p = purchase['createdProducts'][0]
v = overview()['valuation']
check(D(v['total']['cost'])-D(start['total']['cost']) == D('20000') and
    D(v['total']['saleValue'])-D(start['total']['saleValue']) == D('30000'),
    '20,000 in received stock has 30,000 potential sales')
check(D(position()['netResources']) == D(before['netResources']),
    'paying for unsold inventory converts cash into an asset without creating a loss')
o = good('POST', '/orders', {'roundId': r['id'], 'customerId': customer['id'], 'items': [{
    'productId': p['id'], 'supplierId': s['id'], 'quantity': '5', 'unitPrice': '1500',
}]})
v = overview()['valuation']
check(D(v['free']['cost'])-D(start['free']['cost']) == D('15000') and
    D(v['reserved']['cost'])-D(start['reserved']['cost']) == D('5000'),
    'stock splits into 15,000 free and 5,000 reserved at actual cost')
check(D(v['reserved']['saleValue'])-D(start['reserved']['saleValue']) == D('7500'),
    'reserved sales use the agreed order price')
check(D(position()['netResources']) == D(before['netResources']),
    'an undelivered encargo does not count both stock and receivables')
o = good('POST', '/orders/'+o['id']+'/deliveries', {'id': uid(), 'version': o['version'],
    'deliveredAt': iso(now+timedelta(minutes=1)), 'items': [{'orderItemId': o['items'][0]['id'], 'quantity': '5'}]})
after_delivery = position()
check(D(after_delivery['deliveredReceivables'])-D(before['deliveredReceivables']) == D('7500'),
    'an unpaid delivery becomes a receivable')
o = good('POST', '/orders/'+o['id']+'/payments', {'id': uid(), 'version': o['version'],
    'paidAt': iso(now+timedelta(minutes=2)), 'amount': '7500', 'method': 'CASH'})
after = position()
check(D(after['cash'])-D(before['cash']) == D('-12500') and
    D(after['inventoryValue'])-D(before['inventoryValue']) == D('15000') and
    D(after['netResources'])-D(before['netResources']) == D('2500'),
    'the remaining asset prevents -12,500 cash flow from being shown as a business loss')
check(after['deliveredReceivables'] == before['deliveredReceivables'] and
    D(after['netResources']) == D(after_delivery['netResources']),
    'collecting the delivery converts receivables into cash without another profit')
v = overview()['valuation']
check(D(v['total']['cost'])-D(start['total']['cost']) == D('15000') and
    D(v['total']['saleValue'])-D(start['total']['saleValue']) == D('22500'),
    'delivered stock leaves both cost and potential sales')
check(after['inventoryValue'] == v['total']['cost'] and after['inventory']['total'] == v['total'],
    'Accounting and Inventory share the same valuation')
legacy = good('GET', '/inventory')
check(isinstance(legacy, list) and any(l['productId'] == p['id'] for l in legacy),
    'existing inventory consumers keep receiving their lot array')
premium = good('POST', '/purchases/direct', {
    'id': uid(), 'roundId': r['id'], 'supplierId': s['id'], 'purchasedAt': iso(now),
    'invoice': 'MITAD ' + tag, 'globalDiscount': '0', 'items': [{
        'newProduct': {'name': 'Media premium ' + tag, 'unit': 'lb', 'salePrice': '45'},
        'quantity': '2', 'unitCost': '30', 'unitDiscount': '0',
    }],
})['createdProducts'][0]
good('POST', '/orders', {'roundId': r['id'], 'customerId': customer['id'], 'items': [{
    'productId': premium['id'], 'supplierId': s['id'], 'quantity': '0.5', 'unitPrice': '45', 'totalAmount': '25',
}]})
premium_lot = next(l for l in overview()['lots'] if l['productId'] == premium['id'])
check(D(premium_lot['reservedSaleValue']) == D('25'),
    'a half-pound premium keeps its agreed 25 rather than 22.50 catalog equivalent')
print(json.dumps({'checks': len(checks), 'roundId': r['id']}, ensure_ascii=False))
