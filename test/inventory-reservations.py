"""Trace actual lot reserves to their orders. Disposable LOCAL data only."""
import json, os, uuid, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D

base = os.environ.get('DAIRY_TEST_URL', 'http://127.0.0.1:4104/api/v1')
assert base.startswith(('http://localhost:', 'http://127.0.0.1:')), 'Local server only'
token = None
uid = lambda: str(uuid.uuid4())
tag = uid()[:8]
now = datetime.now(timezone.utc) - timedelta(minutes=5)
iso = lambda d: d.isoformat(timespec='seconds')
checks = []

def call(method, path, body=None):
    headers = {'Content-Type': 'application/json'}
    if token: headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(base+path, method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=40) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)

def good(method, path, body=None):
    status, data = call(method, path, body)
    assert status in (200, 201), (path, status, data)
    return data

def check(value, label):
    assert value, label
    checks.append(label)

check(call('GET','/inventory/overview')[0] == 401, 'reservation customer details stay private')
token = good('POST','/auth/login',{
    'email': os.environ['DAIRY_TEST_EMAIL'], 'password': os.environ['DAIRY_TEST_PASSWORD'],
})['accessToken']
s = good('POST','/suppliers',{'name':'Reservas '+tag,'region':'Local'})
p = good('POST','/products',{'name':'Producto reservado '+tag,'unit':'lb','salePrice':'50','estimatedCost':'30','defaultSupplierId':s['id']})
def cycle(name):
    return good('POST','/rounds',{'name':name+' '+tag,'opensAt':iso(now-timedelta(days=1)),'closesAt':iso(now+timedelta(days=7))})
original = cycle('Encargo anterior')
current = cycle('Lote recibido')
customers = [good('POST','/customers',{'name':name+' '+tag}) for name in ('Ana','Beatriz','Carlos','Diana')]
def order(customer, r, quantity, source="PREORDER"):
    return good('POST','/orders',{'roundId':r['id'],'customerId':customer['id'],'items':[{
        'productId':p['id'],'supplierId':s['id'],'quantity':quantity,'unitPrice':'50','source':source,
    }]})
def receive(quantity, received_at=now):
    purchase = good('POST','/purchases',{'id':uid(),'roundId':current['id'],'supplierId':s['id'],'orderedAt':iso(now),'items':[{
        'productId':p['id'],'quantity':quantity,'quotedUnitCost':'30',
    }]})
    return good('POST','/purchases/'+purchase['id']+'/receipts',{
        'id':uid(),'version':purchase['version'],'receivedAt':iso(received_at),'invoice':'RES '+tag,
        'globalDiscount':'0','items':[{'purchaseItemId':purchase['items'][0]['id'],'quantity':quantity,'unitCost':'30','unitDiscount':'0'}],
    })
def lots():
    result = [l for l in good('GET','/inventory/overview')['lots'] if l['productId']==p['id']]
    for l in result:
        check(sum((D(r['reservedQuantity']) for r in l['reservations']),D(0)) == D(l['reserved']),
            'visible reserve rows reconcile exactly to the lot total')
        assert all(D(r['reservedQuantity'])>0 for r in l['reservations'])
    return result
def get(o): return good('GET','/orders/'+o['id'])
def deliver(o, quantity):
    o = get(o)
    return good('POST','/orders/'+o['id']+'/deliveries',{'id':uid(),'version':o['version'],'deliveredAt':iso(now+timedelta(minutes=1)),
        'items':[{'orderItemId':o['items'][0]['id'],'quantity':quantity}]})
a = order(customers[0],original,'2')
a = good('POST','/orders/'+a['id']+'/items/'+a['items'][0]['id']+'/carry',{'version':a['version'],'roundId':current['id']})
receive('6')
b = order(customers[1],current,'2',source='STOCK')
c = good('POST','/sales',{'id':uid(),'roundId':current['id'],'customerId':customers[2]['id'],'soldAt':iso(now+timedelta(minutes=1)),
    'deliverNow':False,'items':[{'productId':p['id'],'quantity':'0.5','unitPrice':'50'}]})
lot = lots()[0]
check(D(lot['reserved'])==D('4.5') and D(lot['available'])==D('1.5'), 'three customers reserve only their own quantity')
row = next(r for r in lot['reservations'] if r['orderId']==a['id'])
check(row['customer']=={'id':customers[0]['id'],'name':customers[0]['name']} and row['kind']=='ENCARGO' and row['orderItemId']==a['items'][0]['id'],
    'reservation identifies the customer and actual encargo line')
check(row['round']['id']==original['id'] and lot['roundId']==current['id'], 'an older encargo retains its own cycle while using a newer lot')
check(next(r for r in lot['reservations'] if r['orderId']==c['id'])['kind']=='DIRECT', 'an undelivered stock sale is identified as a sale')
a = deliver(a,'0.5')
row = next(r for r in lots()[0]['reservations'] if r['orderId']==a['id'])
check(D(row['allocatedQuantity'])==2 and D(row['deliveredQuantity'])==D('0.5') and D(row['reservedQuantity'])==D('1.5'),
    'partial delivery shows the delivered and still-reserved parts separately')
a = deliver(a,'1.5')
check(a['deliveryStatus']=='DELIVERED' and not any(r['orderId']==a['id'] for r in lots()[0]['reservations']), 'fully delivered encargo disappears from active reservations')
check(not any(r['orderId']==a['id'] for r in lots()[0]['reservations']), 'refresh cannot reserve the completed encargo again')
b = get(b)
b = good('POST','/orders/'+b['id']+'/payments',{'id':uid(),'version':b['version'],'amount':b['total'],'paidAt':iso(now+timedelta(minutes=2)),'method':'CASH'})
check(b['paymentStatus']=='PAID' and any(r['orderId']==b['id'] for r in lots()[0]['reservations']), 'payment alone does not pretend the product was delivered')
c = deliver(c,'0.5')
check(c['deliveryStatus']=='DELIVERED' and not any(r['orderId']==c['id'] for r in lots()[0]['reservations']), 'delivered stock sale also disappears from reservations')
b = deliver(b,'2')
lot = lots()[0]
check(not lot['reservations'] and D(lot['reserved'])==0 and D(lot['onHand'])==D('1.5'), 'completed deliveries leave only the actual extras on hand')
receive('2', now+timedelta(seconds=30))
d = order(customers[3],current,'2',source='STOCK')
split = [r for l in lots() for r in l['reservations'] if r['orderId']==d['id']]
check(len(split)==2 and sum(D(r['reservedQuantity']) for r in split)==2 and all(D(r['orderedQuantity'])==2 for r in split),
    'an order drawing from two lots shows each lot contribution without duplicating the full order')
d = deliver(d,'2')
check(not any(r['orderId']==d['id'] for l in lots() for r in l['reservations']), 'one completed delivery clears both lot reservation rows')
legacy = good('GET','/inventory')
check(isinstance(legacy,list) and all('reservations' in l for l in legacy), 'legacy inventory consumers retain the array and receive the same details')
print(json.dumps({'checks':len(checks),'roundId':current['id'],'productId':p['id']},ensure_ascii=False))
