"""Supply changes against disposable LOCAL fixtures only; never production."""
import json, os, uuid, urllib.request, urllib.error
from urllib.parse import urlparse
from datetime import datetime, timezone, timedelta
from decimal import Decimal as D
base=os.environ.get('DAIRY_TEST_URL','http://127.0.0.1:4106/api/v1')
assert urlparse(base).scheme=='http' and urlparse(base).hostname in ('localhost','127.0.0.1')
token=None
uid=lambda: str(uuid.uuid4())
now=datetime.now(timezone.utc)-timedelta(minutes=2)
iso=lambda t: t.isoformat(timespec='milliseconds')
tag=uid()[:6]
checks=[]
def call(method,path,body=None):
    headers={'Content-Type':'application/json'}
    if token: headers['Authorization']='Bearer '+token
    req=urllib.request.Request(base+path,method=method,headers=headers,data=None if body is None else json.dumps(body).encode())
    try:
        with urllib.request.urlopen(req,timeout=40) as res: return res.status,json.load(res)
    except urllib.error.HTTPError as e: return e.code,json.load(e)
def good(method,path,body=None):
    code,data=call(method,path,body)
    assert code in (200,201),(path,code,data)
    return data
def check(value,label):
    assert value,label
    checks.append(label)
check(call('POST','/orders/'+uid()+'/supply',{})[0]==401,'supply changes require authentication')
token=good('POST','/auth/login',{'email':os.environ['DAIRY_TEST_EMAIL'],'password':os.environ['DAIRY_TEST_PASSWORD']})['accessToken']
s=good('POST','/suppliers',{'name':'Abastecimiento '+tag,'region':'Local'})
c=good('POST','/customers',{'name':'Cliente abastecimiento '+tag})
p=good('POST','/products',{'name':'Cuajada '+tag,'defaultSupplierId':s['id'],'unit':'lb','salePrice':'66.67','estimatedCost':'50'})
r=good('POST','/rounds',{'name':'Abastecimiento '+tag,'opensAt':iso(now-timedelta(days=1)),'closesAt':iso(now+timedelta(days=7))})
def receive(q, expires=None, target=r):
    buy=good('POST','/purchases',{'id':uid(),'roundId':target['id'],'supplierId':s['id'],'orderedAt':iso(now),'items':[{'productId':p['id'],'quantity':str(q),'quotedUnitCost':'50'}]})
    item={'purchaseItemId':buy['items'][0]['id'],'quantity':str(q),'unitCost':'50','unitDiscount':'0'}
    if expires: item['expiresAt']=expires
    return good('POST','/purchases/'+buy['id']+'/receipts',{'id':uid(),'version':buy['version'],'receivedAt':iso(now),'invoice':'QA '+tag,'globalDiscount':'0','items':[item]})
def order(q='2',source=None,total=None):
    item={'productId':p['id'],'supplierId':s['id'],'quantity':str(q),'unitPrice':'66.67'}
    if source: item['source']=source
    if total: item['totalAmount']=total
    return good('POST','/orders',{'roundId':r['id'],'customerId':c['id'],'items':[item]})
def get(o): return good('GET','/orders/'+o['id'])
def switch(o,q,item=None,target=r):
    return good('POST','/orders/'+o['id']+'/supply',{'version':o['version'],'roundId':target['id'],'items':[{'orderItemId':item or o['items'][0]['id'],'quantity':str(q)}]})
def line_data(i,**changes):
    return dict(id=i['id'],source=i['source'],productId=i['productId'],supplierId=i['supplierId'],quantity=i['quantity'],unitPrice=i['unitPrice'],**changes)
receive(10)
a=order()
check(a['items'][0]['source']=='PREORDER' and a['items'][0]['supplyAfter'] and D(a['items'][0]['reservedQuantity'])==0,'new orders default to preorder without reserving existing same-cycle inventory')
check(D(good('GET','/rounds/'+r['id']+'/purchase-summary')['groups'][0]['items'][0]['pendingToBuy'])==2,'waiting preorder increases outstanding purchase need')
b=order('2','STOCK','100.00')
check(D(b['items'][0]['reservedQuantity'])==2,'explicit stock selection still reserves inventory')
b=good('POST','/orders/'+b['id']+'/payments',{'id':uid(),'version':b['version'],'amount':'30','method':'CASH','paidAt':iso(now)})
b=good('POST','/orders/'+b['id']+'/deliveries',{'id':uid(),'version':b['version'],'deliveredAt':iso(now+timedelta(seconds=30)),'items':[{'orderItemId':b['items'][0]['id'],'quantity':'0.5'}]})
b=good('POST','/orders/'+b['id']+'/packing/quantities',{'id':uid(),'version':b['version'],'mode':'PACK','items':[{'orderItemId':b['items'][0]['id'],'quantity':'0.5'}]})
old=b
b=switch(b,'0.5')
stock=next(i for i in b['items'] if i['source']=='STOCK')
pre=next(i for i in b['items'] if i['source']=='PREORDER')
check(b['total']=='100.00' and b['paid']=='30.00' and b['balance']=='70.00','partial supply split preserves agreed cents, payment and balance')
check(stock['id']==old['items'][0]['id'] and D(stock['deliveredQuantity'])==D('0.5') and D(stock['reservedQuantity'])==1,'delivered history and unconverted reservations stay attached to their original line')
check(D(pre['quantity'])==D('0.5') and D(pre['reservedQuantity'])==0 and all(D(i['packedQuantity'])==0 for i in b['items']),'converted half waits for a fresh receipt and affected packing is reset')
check(D(get(b)['items'][next(i for i,x in enumerate(get(b)['items']) if x['source']=='PREORDER')]['reservedQuantity'])==0,'a refresh cannot reacquire the released lot')
check(call('POST','/orders/'+b['id']+'/supply',{'version':old['version'],'roundId':r['id'],'items':[{'orderItemId':stock['id'],'quantity':'0.5'}]})[0]==409,'stale changes are rejected')
check(call('POST','/orders/'+b['id']+'/supply',{'version':b['version'],'roundId':r['id'],'items':[{'orderItemId':stock['id'],'quantity':'2'}]})[0]==400,'delivered quantities cannot be converted')
check(call('POST','/orders/'+b['id']+'/supply',{'version':b['version'],'roundId':r['id'],'items':[{'orderItemId':stock['id'],'quantity':'0.25'}]})[0]==400,'unit increments are enforced')
check(call('POST','/orders/'+b['id']+'/supply',{'version':b['version'],'roundId':r['id'],'items':[{'orderItemId':stock['id'],'quantity':'0.5'}]*2})[0]==400,'duplicate lines do not apply twice')
items=[line_data(i) for i in b['items']]
items[0]['source']='PREORDER' if items[0]['source']=='STOCK' else 'STOCK'
# Choose the delivered line, regardless of database row order.
items=[{**line_data(i),'source':'PREORDER' if i['id']==stock['id'] else i['source']} for i in b['items']]
check(call('PATCH','/orders/'+b['id'],{'version':b['version'],'items':items})[0]==409,'ordinary editing cannot reinterpret the source of already delivered product')
receive(4)
a=get(a); b=get(b)
check(D(a['items'][0]['reservedQuantity'])==2 and D(next(i for i in b['items'] if i['source']=='PREORDER')['reservedQuantity'])==D('0.5'),'newly recorded reception supplies both waiting preorders')
cutoff=a['items'][0]['supplyAfter']
a=good('PATCH','/orders/'+a['id'],{'version':a['version'],'items':[line_data(a['items'][0])]})
check(a['items'][0]['supplyAfter']==cutoff and D(a['items'][0]['reservedQuantity'])==2,'editing prices or notes does not restart supply eligibility')
d=order('1','STOCK')
d=good('PATCH','/orders/'+d['id'],{'version':d['version'],'items':[{**line_data(d['items'][0]),'source':'PREORDER'}]})
check(D(d['items'][0]['reservedQuantity'])==0 and d['items'][0]['supplyAfter'],'changing source in the full editor also releases old stock')
e=order('1','STOCK')
old_id=e['items'][0]['id']; old_total=e['total']
e=switch(e,1)
check(len(e['items'])==1 and e['items'][0]['id']==old_id and e['total']==old_total and D(e['items'][0]['reservedQuantity'])==0,'whole pending conversion keeps its line and exact total')
receive(2,iso(now-timedelta(days=1)))
check(D(get(e)['items'][0]['reservedQuantity'])==0,'an expired new receipt cannot satisfy the new supply policy')
other=good('POST','/rounds',{'name':'Próximo abastecimiento '+tag,'opensAt':iso(now),'closesAt':iso(now+timedelta(days=8))})
e=switch(get(e),1,target=other)
check(e['items'][0]['fulfillRoundId']==other['id'],'the requested product can be assigned to another open supply cycle')
receive(1,target=other)
check(D(get(e)['items'][0]['reservedQuantity'])==1,'the selected target cycle can supply its new receipt')
check(D(good('GET','/orders/'+b['id'])['paid'])==30,'later receipts do not alter payments')
check(call('POST','/orders/'+b['id']+'/supply',{'version':get(b)['version'],'roundId':r['id'],'items':[{'orderItemId':uid(),'quantity':'1'}]})[0]==400,'a foreign or missing line cannot be changed')
print(json.dumps({'checks':len(checks),'roundId':r['id'],'orderId':b['id'],'productId':p['id']},ensure_ascii=False))
