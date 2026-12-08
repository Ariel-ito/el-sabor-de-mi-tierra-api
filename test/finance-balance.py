"""Cash, temporary owner funding, realized earnings and cycle cuts. LOCAL only."""
import json, os, uuid, urllib.request, urllib.error
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D

base = os.environ.get('DAIRY_TEST_URL', 'http://127.0.0.1:4104/api/v1')
assert urlparse(base).scheme=='http' and urlparse(base).hostname in ('localhost','127.0.0.1'), 'Local server only'
token = None
uid = lambda: str(uuid.uuid4())
now = datetime.now(timezone.utc) - timedelta(minutes=5)
iso = lambda d: d.isoformat(timespec='seconds')
tag = uid()[:6]
checks = []

def call(method, path, body=None):
    headers = {'Content-Type': 'application/json'}
    if token: headers['Authorization'] = 'Bearer ' + token
    req = urllib.request.Request(base+path, method=method, headers=headers,
        data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)

def good(method,path,body=None):
    status,data = call(method,path,body)
    assert status in (200,201), (path,status,data)
    return data

def check(ok,label):
    assert ok,label
    checks.append(label)

def summary(): return good('GET','/finance/summary')
def position(): return summary()['position']
def movement(key,amount,kind='EXPENSE',date=None,owner=None):
    category = next(c for c in categories if c.get('systemKey')==key) if key else next(c for c in categories if c['name']=='Otros gastos')
    body={'id':uid(),'kind':kind,'date':iso(date or now),'amount':amount,
        'categoryId':category['id'],'description':category['name']+' '+tag,'method':'TRANSFER'}
    if owner: body['owner']=owner
    return body

check(call('GET','/finance/summary')[0]==401,'financial report requires authentication')
token=good('POST','/auth/login',{'email':os.environ['DAIRY_TEST_EMAIL'],'password':os.environ['DAIRY_TEST_PASSWORD']})['accessToken']
categories=good('GET','/finance/categories')
before=summary()
start_cash=D(before['position']['ownBalance'])
start_profit=D(before['earnings']['net'])
check(all(any(c.get('systemKey')==key and not c['inResult'] for c in categories)
    for key in ('OWNER_ADVANCE','OWNER_REPAYMENT','OWNER_CONTRIBUTION','PROFIT_DISTRIBUTION')),
    'temporary funding, permanent capital and distributions have separate categories')
first=now-timedelta(days=20)
second=now-timedelta(days=12)
r1=good('POST','/rounds',{'name':'Corte de compras '+tag,'opensAt':iso(first-timedelta(days=1)),'closesAt':iso(first+timedelta(days=3))})
r2=good('POST','/rounds',{'name':'Corte de cobros '+tag,'opensAt':iso(second-timedelta(days=1)),'closesAt':iso(second+timedelta(days=3))})
good('POST','/finance/movements',movement('OWNER_CONTRIBUTION','4000','INCOME',first,'ARIEL'))
body=movement('OWNER_ADVANCE','2000','INCOME',first,'ARIEL')
advance=good('POST','/finance/movements',body)
p=position()
check(good('POST','/finance/movements',body)==advance and all(position()[k]==p[k] for k in ('cash','ownBalance','owedToOwners')),'advance retry is idempotent')
check(call('POST','/finance/movements',movement('OWNER_ADVANCE','1','INCOME',first))[0]==400,'an advance needs its owner')
supplier=good('POST','/suppliers',{'name':'Proveedor de prueba '+tag,'region':'Local'})
purchase=good('POST','/purchases/direct',{'id':uid(),'roundId':r1['id'],'supplierId':supplier['id'],
    'purchasedAt':iso(first),'invoice':'COMPRA '+tag,'globalDiscount':'0','items':[{
        'newProduct':{'name':'Producto de prueba '+tag,'unit':'frasco','salePrice':'1000'},
        'quantity':'8','unitCost':'750','unitDiscount':'0'}]})
product=purchase['createdProducts'][0]
p=position()
check(D(p['cash'])-D(before['position']['cash'])==0 and D(p['ownBalance'])-start_cash==D('-2000'),
    '4,000 plus a 2,000 advance pays a 6,000 purchase with zero real cash and -2,000 own balance')
check(D(summary()['earnings']['net'])==start_profit,'unsold purchases do not become a loss in realized earnings')
customer=good('POST','/customers',{'name':'Cliente del ejemplo '+tag})
order=good('POST','/orders',{'roundId':r1['id'],'customerId':customer['id'],'items':[{
    'productId':product['id'],'supplierId':supplier['id'],'quantity':'8','unitPrice':'1000'}]})
order=good('POST','/orders/'+order['id']+'/payments',{'id':uid(),'version':order['version'],'paidAt':iso(second), 'amount':'8000','method':'TRANSFER'})
s=summary()
check(D(s['position']['ownBalance'])-start_cash==D('6000') and D(s['earnings']['net'])==start_profit,
    'a paid but undelivered encargo increases cash without inventing realized margin')
check(D(s['position']['projectedBalance'])-D(before['position']['projectedBalance'])==D('6000'),
    'prepaid reserved stock is not counted twice in the forecast')
order=good('POST','/orders/'+order['id']+'/deliveries',{'id':uid(),'version':order['version'],'deliveredAt':iso(second),
    'items':[{'orderItemId':order['items'][0]['id'],'quantity':'8'}]})
s=summary()
check(D(s['earnings']['net'])-start_profit==D('2000') and D(s['position']['ownBalance'])-start_cash==D('6000'),
    'after delivery the new profit is 2,000 while Marel owns 6,000')
repay=movement('OWNER_REPAYMENT','2000',date=second,owner='ARIEL')
good('POST','/finance/movements',repay)
s=summary()
check(D(s['position']['cash'])-D(before['position']['cash'])==D('6000') and
    D(s['position']['ownBalance'])-start_cash==D('6000') and s['position']['owedToOwners']==before['position']['owedToOwners'],
    'returning the 2,000 advance leaves 6,000 in cash without a second balance deduction')
check(call('POST','/finance/movements',movement('OWNER_REPAYMENT','1',date=second,owner='ARIEL'))[0]==400,
    'over-repayment is rejected')
check(call('DELETE','/finance/movements/'+advance['id']+'?version='+str(advance['version']))[0]==400,
    'an advance backing a repayment cannot silently disappear')
expense=good('POST','/finance/movements',movement(None,'700',date=second))
distribution={'id':uid(),'date':iso(second),'ariel':'0','maria':'1000','method':'TRANSFER','description':'Reparto '+tag}
good('POST','/finance/distributions',distribution)
s=summary()
check(D(s['earnings']['net'])-start_profit==D('1300') and D(s['earnings']['retained'])-D(before['earnings']['retained'])==D('300'),
    '700 expenses and a 1,000 distribution leave 1,300 profit and 300 retained profit')
check(D(s['position']['ownBalance'])-start_cash==D('4300'),'distribution lowers own balance instead of increasing it')
cuts=s['cycleCuts']
c1=next(c for c in cuts if c['id']==r1['id']); c2=next(c for c in cuts if c['id']==r2['id'])
check(D(c1['closingBalance'])-start_cash==D('-2000') and D(c2['openingBalance'])-start_cash==D('-2000') and
    D(c2['closingBalance'])-start_cash==D('4300') and c2['flow']['collections']=='8000.00',
    'a collection from an older encargo enters its actual cash cut with the prior balance carried forward')
check(cuts[-1]['closingBalance']==s['position']['ownBalance'],'the last cut reconciles with the current own balance')
check(D(s['monthlyFlow']['openingBalance'])+D(s['monthlyFlow']['change'])==D(s['monthlyFlow']['closingBalance']) and
    s['monthlyFlow']['closingBalance']==s['position']['ownBalance'], 'the current month carries its own opening balance and reconciles with the same cash definition')
extras=good('POST','/purchases/direct',{'id':uid(),'roundId':r2['id'],'supplierId':supplier['id'],
    'purchasedAt':iso(second),'invoice':'EXTRAS '+tag,'globalDiscount':'0','items':[{
        'newProduct':{'name':'Inventario libre de prueba '+tag,'unit':'lb','salePrice':'500'},
        'quantity':'4','unitCost':'375','unitDiscount':'0'}]})['createdProducts'][0]
s=summary();p=s['position']
check(D(p['inventory']['free']['cost'])-D(before['position']['inventory']['free']['cost'])==D('1500') and
    D(p['projectedBalance'])-D(before['position']['projectedBalance'])==D('4800'),
    '1,500 extra inventory with 2,000 potential sales adds future cash without inventing profit')
reserved=good('POST','/orders',{'roundId':r2['id'],'customerId':customer['id'],'items':[{
    'productId':extras['id'],'supplierId':supplier['id'],'quantity':'1','unitPrice':'500'}]})
p=position()
check(D(p['inventory']['reserved']['cost'])-D(before['position']['inventory']['reserved']['cost'])==D('375') and
    D(p['inventory']['free']['cost'])-D(before['position']['inventory']['free']['cost'])==D('1125'),
    'reserved, free and total inventory show actual cost without duplication')
reserved=good('POST','/orders/'+reserved['id']+'/payments',{'id':uid(),'version':reserved['version'],
    'paidAt':iso(second),'amount':'500','method':'CASH'})
check(D(position()['projectedBalance'])-D(before['position']['projectedBalance'])==D('4800'),
    'a prepaid portion of existing inventory does not inflate future balance')
good('POST','/orders/'+reserved['id']+'/deliveries',{'id':uid(),'version':reserved['version'],'deliveredAt':iso(second),
    'items':[{'orderItemId':reserved['items'][0]['id'],'quantity':'1'}]})
lot=next(l for l in good('GET','/inventory') if l['productId']==extras['id'])
cash_before=position()['ownBalance']
for reason in ('LOSS','SAMPLE','PERSONAL'):
    good('POST','/inventory/withdrawals',{'id':uid(),'receiptItemId':lot['id'],'quantity':'0.5','reason':reason})
s=summary()
check(s['position']['ownBalance']==cash_before,'loss, sample and personal withdrawals never deduct a paid purchase from cash twice')
check(D(s['earnings']['net'])-start_profit==D('862.50') and all(s['earnings'][k]=='187.50' for k in ('loss','sample','personal')),
    'each withdrawal reduces realized profit at its original lot cost')
for owner in s['owners']:
    expected=D(s['earnings']['net'])*D('0.5')-D(owner['distributed'])
    check(D(owner['suggested'])==expected.quantize(D('.01')), 'partner share uses realized earnings for '+owner['key'])
temporary=good('POST','/finance/movements',movement('OWNER_ADVANCE','100','INCOME',now,'ARIEL'))
repayments=[movement('OWNER_REPAYMENT','80',date=now,owner='ARIEL') for _ in range(2)]
with ThreadPoolExecutor(max_workers=2) as pool:
    outcomes=list(pool.map(lambda b:call('POST','/finance/movements',b),repayments))
check(sorted(status for status,_ in outcomes)==[201,400],'simultaneous repayments cannot repay the same advance twice')
accepted=next(row for status,row in outcomes if status==201)
wrong_owner={**repayments[0],'id':accepted['id'],'version':accepted['version'],'owner':'MARIA'}
check(call('PATCH','/finance/movements/'+accepted['id'],wrong_owner)[0]==400,'editing a repayment cannot move it to a partner without funding')
good('DELETE','/finance/movements/'+accepted['id']+'?version='+str(accepted['version']))
good('DELETE','/finance/movements/'+temporary['id']+'?version='+str(temporary['version']))
large_payout=good('POST','/finance/distributions',{'id':uid(),'date':iso(now),'ariel':'10000','maria':'0','method':'TRANSFER'})
check(D(position()['ownBalance'])<0,'recording a real distribution remains possible with insufficient cash')
check(summary()['cycleCuts'][-1]['closingBalance']==position()['ownBalance'],'current movements after the last cut still reconcile')
good('DELETE','/finance/movements/'+large_payout[0]['id']+'?version='+str(large_payout[0]['version']))
print(json.dumps({'checks':len(checks),'cycles':[r1['id'],r2['id']]},ensure_ascii=False))
