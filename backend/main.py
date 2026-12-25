from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy import create_engine, String, Integer, Float, Text, ForeignKey, select, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker, Session
from pydantic import BaseModel
from pathlib import Path
from datetime import datetime, date, timedelta
from html.parser import HTMLParser
import csv, io, json, os, hmac, hashlib, base64, secrets, time
import requests
from dotenv import load_dotenv
GIGA_BASE='https://openapi.gigab2b.com'
ROOT=Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
GIGA_ENV=os.getenv('GIGA_ENV','production').strip().lower()
GIGA_BASE='https://openapi-sandbox.gigab2b.com' if GIGA_ENV=='sandbox' else 'https://openapi.gigab2b.com'
GIGA_ID=(os.getenv('GIGA_TEST_CLIENT_ID','') if GIGA_ENV=='sandbox' else os.getenv('GIGA_CLIENT_ID','')).strip()
GIGA_SECRET=(os.getenv('GIGA_TEST_CLIENT_SECRET','') if GIGA_ENV=='sandbox' else os.getenv('GIGA_CLIENT_SECRET','')).strip()
engine=create_engine(f"sqlite:///{ROOT/'data.db'}", connect_args={"check_same_thread":False})
SessionLocal=sessionmaker(engine, expire_on_commit=False)
class Base(DeclarativeBase): pass
def giga_post(path:str,payload:dict):
 if not GIGA_ID or not GIGA_SECRET: raise HTTPException(503,'GIGA API 凭据未配置')
 ts=str(int(time.time()*1000)); nonce=''.join(secrets.choice('0123456789') for _ in range(10))
 full_path='/b2b-overseas-api/v1'+path
 msg=f'{GIGA_ID}&{full_path}&{ts}&{nonce}'.encode(); key=f'{GIGA_ID}&{GIGA_SECRET}&{nonce}'.encode()
 sign=base64.b64encode(hmac.new(key,msg,hashlib.sha256).hexdigest().encode()).decode()
 try:
  r=requests.post(GIGA_BASE+('/b2b-overseas-api/v1'+path),json=payload,headers={'client-id':GIGA_ID,'timestamp':ts,'nonce':nonce,'sign':sign,'Content-Type':'application/json'},timeout=45); result=r.json()
  if r.status_code >= 400: raise HTTPException(502,detail={'message':'GIGA HTTP 错误','status':r.status_code,'body':result})
 except requests.RequestException as e: raise HTTPException(502,detail={'message':'连接 GIGA 失败','error':str(e)})
 if result.get('success') is False or str(result.get('code')) not in ('200','0','None'): raise HTTPException(502,detail={'message':'GIGA 业务错误','body':result})
 return result.get('data',result)
class FirstImage(HTMLParser):
 def __init__(self): super().__init__(); self.url=''
 def handle_starttag(self,tag,attrs):
  if tag=='img' and not self.url: self.url=dict(attrs).get('src','')
def first_image(html:str)->str:
 parser=FirstImage()
 try: parser.feed(html or '')
 except Exception: pass
 return parser.url
def product_image(detail:dict)->str:
 urls=detail.get('imageUrls') or []
 return str(detail.get('mainImageUrl') or (urls[0] if urls else '') or first_image(detail.get('description','')))
class Product(Base):
 __tablename__='products'
 id:Mapped[int]=mapped_column(primary_key=True); sku:Mapped[str]=mapped_column(String,unique=True,index=True); name:Mapped[str]=mapped_column(String); stock:Mapped[int|None]=mapped_column(Integer,nullable=True); price:Mapped[float|None]=mapped_column(Float,nullable=True); discounted_price:Mapped[float|None]=mapped_column(Float,nullable=True); status:Mapped[str]=mapped_column(String,default='监控中'); updated:Mapped[str]=mapped_column(String,default=''); category:Mapped[str]=mapped_column(String,default='待分类',index=True); category_path:Mapped[str]=mapped_column(Text,default=''); seller:Mapped[str]=mapped_column(String,default=''); inventory_json:Mapped[str]=mapped_column(Text,default='{}'); buyer_available:Mapped[int|None]=mapped_column(Integer,nullable=True); buyer_estimated:Mapped[int|None]=mapped_column(Integer,nullable=True); seller_available:Mapped[int|None]=mapped_column(Integer,nullable=True); image_url:Mapped[str]=mapped_column(Text,default='')
class InventorySnapshot(Base):
 __tablename__='inventory_snapshots'
 id:Mapped[int]=mapped_column(primary_key=True); product_id:Mapped[int]=mapped_column(ForeignKey('products.id'),index=True); captured_at:Mapped[str]=mapped_column(String,index=True); available:Mapped[int|None]=mapped_column(Integer,nullable=True); estimated:Mapped[int|None]=mapped_column(Integer,nullable=True); seller_available:Mapped[int|None]=mapped_column(Integer,nullable=True); price:Mapped[float|None]=mapped_column(Float,nullable=True); discounted_price:Mapped[float|None]=mapped_column(Float,nullable=True)
class Listing(Base):
 __tablename__='listings'
 id:Mapped[int]=mapped_column(primary_key=True); product_id:Mapped[int]=mapped_column(ForeignKey('products.id')); title:Mapped[str]=mapped_column(String,default=''); highlights:Mapped[str]=mapped_column(Text,default='[]'); copy:Mapped[str]=mapped_column(Text,default=''); bullets:Mapped[str]=mapped_column(Text,default='[]'); status:Mapped[str]=mapped_column(String,default='待审核')
class Task(Base):
 __tablename__='tasks'
 id:Mapped[int]=mapped_column(primary_key=True); name:Mapped[str]=mapped_column(String); source:Mapped[str]=mapped_column(String); status:Mapped[str]=mapped_column(String,default='待配置'); schedule:Mapped[str]=mapped_column(String,default='每天 02:00')
Base.metadata.create_all(engine)
from sqlalchemy import inspect, text
with engine.begin() as conn:
 cols={c['name'] for c in inspect(engine).get_columns('products')}
 for name,typ,default in [('category','VARCHAR','"待分类"'),('category_path','TEXT','""'),('seller','VARCHAR','""'),('inventory_json','TEXT','"{}"'),('buyer_available','INTEGER','NULL'),('buyer_estimated','INTEGER','NULL'),('seller_available','INTEGER','NULL'),('image_url','TEXT','""')]:
  if name not in cols: conn.execute(text(f'ALTER TABLE products ADD COLUMN {name} {typ} DEFAULT {default}' if default=='NULL' else f'ALTER TABLE products ADD COLUMN {name} {typ} NOT NULL DEFAULT {default}'))
 if 'discounted_price' not in cols: conn.execute(text('ALTER TABLE products ADD COLUMN discounted_price FLOAT'))
 snap_cols={c['name'] for c in inspect(engine).get_columns('inventory_snapshots')}
 if 'discounted_price' not in snap_cols: conn.execute(text('ALTER TABLE inventory_snapshots ADD COLUMN discounted_price FLOAT'))
def db():
 s=SessionLocal()
 try: yield s
 finally: s.close()
from backend import suppliers as supplier_data
with engine.begin() as conn:
 supplier_data.setup(conn)
from contextlib import asynccontextmanager
from backend import store_cleanup
@asynccontextmanager
async def lifespan(app):
 from backend import competitors
 store_cleanup.start()
 stop=competitors.start_scheduler()
 from backend import agent
 agent.start(stop)
 try:
  yield
 finally:
  stop.set()

app=FastAPI(title='选品上架系统 API',version='0.1.0',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=['http://localhost:5173','http://127.0.0.1:5173'],allow_methods=['*'],allow_headers=['*'])
class ListingEdit(BaseModel): title:str; highlights:list[str]; copy:str; bullets:list[str]
@app.get('/api/health')
def health(): return {'ok':True,'time':datetime.now().isoformat(timespec='seconds')}
@app.post('/api/import/giga')
def import_giga(s:Session=Depends(db)):
 path=ROOT/'GIGA_收藏夹产品库存.csv'
 if not path.exists(): raise HTTPException(404,'未找到工作区库存样本')
 count=0
 with path.open(encoding='utf-8-sig',newline='') as f:
  for row in csv.DictReader(f):
   sku=row.get('SKU','').strip()
   if not sku: continue
   try: stock=int(row.get('Buyer可用库存') or 0)
   except ValueError: stock=None
   p=s.scalar(select(Product).where(Product.sku==sku))
   if not p: p=Product(sku=sku,name=row.get('产品名称',''),stock=stock,updated=row.get('产品更新时间','')); s.add(p); count+=1
   else: p.name=row.get('产品名称',''); p.stock=stock; p.updated=row.get('产品更新时间','')
  s.commit()
 return {'imported':count,'total':s.scalar(select(func.count()).select_from(Product))}
@app.get('/api/overview-old')
def overview(s:Session=Depends(db)):
 total=s.scalar(select(func.count()).select_from(Product)) or 0
 low=s.scalar(select(func.count()).select_from(Product).where(Product.stock<20)) or 0
 pend=s.scalar(select(func.count()).select_from(Listing).where(Listing.status=='待审核')) or 0
 return {'products':total,'low_stock':low,'pending_listings':pend,'tasks':s.scalars(select(Task)).all()}
@app.get('/api/products-old')
def products(q:str='',page:int=1,size:int=20,s:Session=Depends(db)):
 stmt=select(Product)
 if q: stmt=stmt.where((Product.sku.contains(q))|(Product.name.contains(q)))
 total=s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
 rows=s.scalars(stmt.order_by(Product.id).offset((page-1)*size).limit(size)).all()
 return {'items':[{'id':p.id,'sku':p.sku,'name':p.name,'stock':p.stock,'buyer_available':p.buyer_available,'buyer_estimated':p.buyer_estimated,'seller_available':p.seller_available,'price':p.price,'status':p.status,'updated':p.updated} for p in rows],'total':total}
@app.get('/api/listings')
def listings(s:Session=Depends(db)):
 return [{'id':l.id,'product_id':l.product_id,'sku':s.get(Product,l.product_id).sku,'name':s.get(Product,l.product_id).name,'title':l.title,'highlights':json.loads(l.highlights),'copy':l.copy,'bullets':json.loads(l.bullets),'status':l.status} for l in s.scalars(select(Listing)).all()]
@app.post('/api/listings/{lid}/generate')
def generate(lid:int,s:Session=Depends(db)):
 l=s.get(Listing,lid)
 if not l: raise HTTPException(404,'Listing不存在')
 p=s.get(Product,l.product_id); l.title=(p.name[:115]+' | Cuschoice')[:120]; l.highlights=json.dumps(['Designed for everyday bathroom use','Thoughtful storage for a cleaner space','Durable construction with a refined finish']); l.copy=f"Refresh your bathroom with the {p.name}. Designed to combine practical storage with a clean, versatile look. Review product specifications before publishing."; l.bullets=json.dumps(['Practical design for bathroom spaces','Storage focused layout','Versatile style for bathroom updates','Review dimensions before purchase','Refer to included product specifications','Designed for daily use','Coordinate with your bathroom décor','Cuschoice product']); l.status='待审核'; s.commit(); return {'ok':True}
@app.put('/api/listings/{lid}')
def edit(lid:int,data:ListingEdit,s:Session=Depends(db)):
 l=s.get(Listing,lid)
 if not l: raise HTTPException(404,'Listing不存在')
 l.title=data.title; l.highlights=json.dumps(data.highlights,ensure_ascii=False); l.copy=data.copy; l.bullets=json.dumps(data.bullets,ensure_ascii=False); s.commit(); return {'ok':True}
@app.post('/api/listings/{lid}/review')
def review(lid:int,approved:bool,s:Session=Depends(db)):
 l=s.get(Listing,lid)
 if not l: raise HTTPException(404,'Listing不存在')
 l.status='已通过' if approved else '退回修改'; s.commit(); return {'status':l.status}
@app.get('/api/export/listings.csv')
def export_listings(s:Session=Depends(db)):
 out=io.StringIO(); w=csv.writer(out); w.writerow(['Shop SKU','Product Name','Product Title','Highlights','Description','Bullet Points','Review Status'])
 for l in s.scalars(select(Listing).where(Listing.status=='已通过')).all():
  p=s.get(Product,l.product_id); w.writerow([p.sku,p.name,l.title,' | '.join(json.loads(l.highlights)),l.copy,' | '.join(json.loads(l.bullets)),l.status])
 return StreamingResponse(iter([out.getvalue().encode('utf-8-sig')]),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=listings-approved.csv'})
@app.post('/api/tasks')
def create_task(data:dict,s:Session=Depends(db)):
 t=Task(name=data.get('name','新任务'),source=data.get('source','手动'),status='待配置',schedule=data.get('schedule','每天 02:00')); s.add(t); s.commit(); return {'id':t.id}
@app.get('/api/recommendations')
def recommendations(): return []
@app.post('/api/selection/run')
def run_selection(): return {'items':[],'message':'需要动销快照和 GIGA 产品主数据后才能计算匹配。'}
@app.post('/api/listings')
def create_listing(data:dict,s:Session=Depends(db)):
 p=s.get(Product,data.get('product_id'))
 if not p: raise HTTPException(404,'产品不存在')
 l=s.scalar(select(Listing).where(Listing.product_id==p.id))
 if not l: l=Listing(product_id=p.id); s.add(l); s.commit()
 return {'id':l.id}

import os, hmac, hashlib, base64, secrets, time, requests
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent/'.env')
GIGA_ID=(os.getenv('GIGA_TEST_CLIENT_ID','') if GIGA_ENV=='sandbox' else os.getenv('GIGA_CLIENT_ID','')).strip()
GIGA_SECRET=(os.getenv('GIGA_TEST_CLIENT_SECRET','') if GIGA_ENV=='sandbox' else os.getenv('GIGA_CLIENT_SECRET','')).strip()
GIGA_BASE='https://openapi-sandbox.gigab2b.com' if GIGA_ENV=='sandbox' else 'https://openapi.gigab2b.com'
def giga_status(): return {'configured':bool(GIGA_ID and GIGA_SECRET),'environment':'production'}
def giga_status(): return {'configured':bool(GIGA_ID and GIGA_SECRET),'environment':GIGA_ENV}
def giga_test():
 data=giga_post('/buyer/product/skus/v1',{'page':1,'pageSize':1000})
 return {'ok':True,'keys':list(data.keys()) if isinstance(data,dict) else [],'sample_count':len(data.get('list',data.get('records',[]))) if isinstance(data,dict) else len(data) if isinstance(data,list) else 0}
@app.post('/api/giga/sync')
def giga_sync(s:Session=Depends(db)):
 data=giga_post('/buyer/product/skus/v1',{'page':1,'pageSize':5000})
 rows=data.get('list',data.get('records',data.get('data',[]))) if isinstance(data,dict) else data
 added=0
 for row in rows or []:
  sku=str(row.get('sku') or '').strip()
  if not sku: continue
  p=s.scalar(select(Product).where(Product.sku==sku))
  if not p: p=Product(sku=sku,name=str(row.get('productName') or row.get('name') or ''),updated=str(row.get('updateTime') or '')); s.add(p); added+=1
  else: p.name=str(row.get('productName') or row.get('name') or p.name); p.updated=str(row.get('updateTime') or p.updated)
 s.commit()
 return {'received':len(rows or []),'added':added,'note':'下一步须按 SKU 分批同步库存与价格。'}








@app.get('/api/giga/status')
def giga_status():
 return {'configured':bool(GIGA_ID and GIGA_SECRET),'environment':GIGA_ENV,'base_url':GIGA_BASE}
@app.post('/api/giga/test')
def giga_test():
 try:
  data=giga_post('/buyer/product/skus/v1',{'page':1,'pageSize':1000})
  return {'ok':True,'environment':GIGA_ENV,'data':data}
 except HTTPException as e:
  raise e
@app.get('/api/categories')
def get_categories(s:Session=Depends(db)):
 rows=s.execute(select(Product.category,func.count(Product.id)).group_by(Product.category).order_by(func.count(Product.id).desc())).all()
 return [{'name':name or '待分类','count':count} for name,count in rows]
@app.get('/api/overview')
def overview(s:Session=Depends(db)):
 total=s.scalar(select(func.count()).select_from(Product)) or 0
 low=s.scalar(select(func.count()).select_from(Product).where(Product.stock<20)) or 0
 pending=s.scalar(select(func.count()).select_from(Listing).where(Listing.status=='待审核')) or 0
 cats=[{'name':n or '待分类','count':c} for n,c in s.execute(select(Product.category,func.count(Product.id)).group_by(Product.category).order_by(func.count(Product.id).desc())).all()]
 return {'products':total,'low_stock':low,'pending_listings':pending,'categories':cats,'environment':GIGA_ENV,'snapshot_time':s.scalar(select(func.max(InventorySnapshot.captured_at)))}
@app.get('/api/products')
def products(q:str='',category:str='',stock_status:str='',min_stock:int|None=None,max_stock:int|None=None,page:int=1,size:int=50,s:Session=Depends(db),sort_by:str="",sort_order:str="asc"):
 stmt=select(Product)
 if q: stmt=stmt.where((Product.sku.contains(q))|(Product.name.contains(q)))
 if category: stmt=stmt.where(Product.category==category)
 if stock_status=='in_stock': stmt=stmt.where(Product.stock>=20)
 elif stock_status=='low_stock': stmt=stmt.where(Product.stock.between(1,19))
 elif stock_status=='out_of_stock': stmt=stmt.where(Product.stock==0)
 if min_stock is not None: stmt=stmt.where(Product.stock>=min_stock)
 if max_stock is not None: stmt=stmt.where(Product.stock<=max_stock)
 total=s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
 now=datetime.now()
 def baseline(value,hours):
  cutoff=(now-timedelta(hours=hours)).isoformat(timespec='seconds')
  return (select(value).where(InventorySnapshot.product_id==Product.id,InventorySnapshot.captured_at<=cutoff)
          .order_by(InventorySnapshot.captured_at.desc(),InventorySnapshot.id.desc()).limit(1)
          .correlate(Product).scalar_subquery())

 current_stock=func.coalesce(Product.seller_available,Product.buyer_available)
 past_stock=func.coalesce(InventorySnapshot.seller_available,InventorySnapshot.available)
 periods={'24h':24,'3d':72,'7d':168,'30d':720}
 changes={key:(current_stock-baseline(past_stock,hours)).label('stock_change_'+key) for key,hours in periods.items()}
 current_price=func.coalesce(Product.discounted_price,Product.price)
 past_price=baseline(func.coalesce(InventorySnapshot.discounted_price,InventorySnapshot.price),168)
 price_delta=(((current_price-past_price)*100.0)/func.nullif(past_price,0)).label('price_change_7d')
 sortable={col.key:col for col in (Product.stock,Product.buyer_available,Product.buyer_estimated,
           Product.seller_available,Product.price,Product.discounted_price,Product.updated,*changes.values(),price_delta)}
 if sort_order not in ('asc','desc') or (sort_by and sort_by not in sortable):
  raise HTTPException(400,'无效的商品排序参数')
 stmt=stmt.add_columns(*changes.values(),price_delta)
 if sort_by:
  col=sortable[sort_by]
  stmt=stmt.order_by((col.desc() if sort_order=='desc' else col.asc()).nulls_last())
 rows=s.execute(stmt.order_by(Product.name,Product.id).offset((page-1)*size).limit(min(size,500)))
 items=[]
 for p,*deltas,price_change_7d in rows:
  stock_changes=dict(zip(periods,deltas))
  items.append({'id':p.id,'sku':p.sku,'name':p.name,'stock':p.stock,'buyer_available':p.buyer_available,'buyer_estimated':p.buyer_estimated,'seller_available':p.seller_available,'price':p.price,'discounted_price':p.discounted_price,'price_change_7d':price_change_7d,'stock_changes':stock_changes,'status':p.status,'updated':p.updated,'category':p.category,'category_path':p.category_path,'seller':p.seller,'image_url':p.image_url})
 return {'items':items,'total':total,'page':page}
@app.post('/api/giga/sync/images')
def giga_sync_images(s:Session=Depends(db)):
 rows=s.scalars(select(Product).where(Product.image_url=='').order_by(Product.id)).all(); updated=0; errors=[]
 for start in range(0,len(rows),200):
  batch=rows[start:start+200]
  try:
   details=giga_post('/buyer/product/detailInfo/v1',{'skus':[p.sku for p in batch]})
   bysku={str(x.get('sku')):x for x in (details if isinstance(details,list) else details.get('records',[]))}
   for p in batch:
    url=product_image(bysku.get(p.sku,{}))
    if url: p.image_url=url; updated+=1
   s.commit()
  except Exception as e:
   s.rollback(); errors.append({'offset':start,'error':str(e)[:300]})
 return {'products':len(rows),'images_updated':updated,'errors':errors}
@app.get('/api/suppliers')
def supplier_report(s:Session=Depends(db)):
 return supplier_data.report(s)

@app.post('/api/suppliers/ratings')
def supplier_ratings(s:Session=Depends(db)):
 return supplier_data.refresh(s,giga_post)

@app.post('/api/giga/sync/full')
def giga_sync_full(s:Session=Depends(db)):
 return sync_inventory(s)

def sync_inventory(s, daily=False):
 import sqlite3
 from contextlib import closing
 with closing(sqlite3.connect(ROOT/'supplier-lock.db',timeout=0)) as lock:
  try: lock.execute('BEGIN IMMEDIATE')
  except sqlite3.OperationalError: raise HTTPException(409,'库存同步正在运行')
  if daily and lock.execute('SELECT 1 FROM sqlite_master WHERE name="runs"').fetchone():
   if lock.execute("SELECT 1 FROM runs WHERE day=?", (date.today().isoformat(),)).fetchone():
    return {'already_done':True}
  result=collect_inventory(s,daily)
  if daily:
   lock.execute('CREATE TABLE IF NOT EXISTS runs(day TEXT PRIMARY KEY, captured TEXT)')
   lock.execute('INSERT OR REPLACE INTO runs VALUES (?,?)',(date.today().isoformat(),result['snapshot_time']))
   lock.commit()
  return result

def collect_inventory(s,daily):
 first=giga_post('/buyer/product/skus/v1',{'page':1,'pageSize':5000}); pageinfo=first.get('pageInfo',{}); allrows=list(first.get('records',[]))
 for page in range(2,int(pageinfo.get('totalPage',1))+1): allrows.extend(giga_post('/buyer/product/skus/v1',{'page':page,'pageSize':5000}).get('records',[]))
 skus=list(dict.fromkeys(str(r.get('sku') or '').strip() for r in allrows))
 skus=[sku for sku in skus if sku]
 if not skus or len(allrows)<int(pageinfo.get('totalNum') or 0):
  raise HTTPException(502,'GIGA 商品分页不完整，保留上次快照')
 known=set(s.scalars(select(Product.sku).where(Product.seller!='', Product.category!='待分类'))) if daily else set()
 batches=supplier_data.fetch_batches(giga_post,skus,known)
 now=datetime.now().isoformat(timespec='seconds'); bysku={}
 for row in allrows:
  sku=str(row.get('sku') or '').strip()
  if sku:
   p=s.scalar(select(Product).where(Product.sku==sku))
   if not p: p=Product(sku=sku,name=row.get('productName') or '',updated=row.get('updateTime') or ''); s.add(p)
   else: p.name=row.get('productName') or p.name; p.updated=row.get('updateTime') or p.updated
   bysku[sku]=p
 s.flush(); skus=list(bysku)
 for batch,details,inventories,prices in batches:
  dm={str(x.get('sku')):x for x in details}; im={str(x.get('sku')):x for x in inventories}; pm={str(x.get('sku')):x for x in prices}
  for sku in batch:
   p=bysku[sku]; d=dm.get(sku,{}); inv=im.get(sku,{}); buyer=inv.get('buyerInventoryInfo') or {}; sellerinv=inv.get('sellerInventoryInfo') or {}; price=pm.get(sku,{})
   cp=d.get('categoryPath') or d.get('categoryName') or d.get('category') or ''
   if isinstance(cp,list): cp=' / '.join(str(x.get('name') if isinstance(x,dict) else x) for x in cp)
   if cp:
    p.category_path=str(cp); p.category=str(cp).split('>>')[-1].split('/')[-1].strip()
   p.seller=(price.get('sellerInfo') or d.get('sellerInfo') or {}).get('sellerStore') or p.seller or ''
   p.image_url=product_image(d) or p.image_url
   available=buyer.get('totalBuyerAvailableInventory'); estimated=buyer.get('buyerEstimatedInventory'); seller_available=sellerinv.get('sellerAvailableInventory')
   p.buyer_available=available; p.buyer_estimated=estimated; p.seller_available=seller_available; p.stock=seller_available if seller_available is not None else available
   p.price=price.get('exclusivePrice') or price.get('price') or price.get('promotionPrice') or price.get('discountedPrice')
   p.discounted_price=price.get('discountedPrice') or price.get('discountPrice') or price.get('promotionPrice')
   p.inventory_json=json.dumps(inv,ensure_ascii=False)
   supplier_data.save_rating(s,price.get('sellerInfo') or d.get('sellerInfo') or {},now)
   s.execute(text('INSERT OR REPLACE INTO giga_snapshot_info VALUES (:t,:id,:name,:currency)'),
             dict(t=now,id=p.id,name=p.seller,currency=price.get('currency') or ''))
   s.add(InventorySnapshot(product_id=p.id,captured_at=now,available=available,estimated=estimated,seller_available=seller_available,price=p.price,discounted_price=p.discounted_price))
 s.commit()
 return {'environment':GIGA_ENV,'total_favorites':len(skus),'synced':len(skus),'categories':len({p.category for p in bysku.values()}),'stock_updated':sum(p.stock is not None for p in bysku.values()),'prices_updated':sum(p.price is not None for p in bysku.values()),'snapshot_time':now,'errors':[]}


from backend.competitors import router as competitors_router
app.include_router(competitors_router)
from backend.hd_selection import router as hd_router
app.include_router(hd_router)
from backend import lowes, market_scope
from backend.agent import router as agent_router
app.include_router(agent_router)
from backend.library import router as library_router
app.include_router(library_router)
from backend.category_plan import router as category_router
app.include_router(category_router)
app.include_router(lowes.routes,prefix='/api/hd/categories',dependencies=[Depends(market_scope.dependency('hd'))])

@app.get('/api/bathroom-vanities/attributes')
def bathroom_vanity_attributes(source: str, capture_id: int | None = None, s: Session = Depends(db)):
 from backend.vanities import FIELDS, enrich
 from backend.competitors import Capture
 if source == 'giga':
  records = [{'sku': p.sku, 'name': p.name, 'seller': p.seller, 'image_url': p.image_url}
             for p in s.scalars(select(Product).where(Product.category == 'Bathroom Vanities')).all()]
 elif source == 'homedepot':
  if capture_id is None: raise HTTPException(400, '请选择采集任务')
  capture = s.get(Capture, capture_id)
  if not capture: raise HTTPException(404, '采集任务不存在')
  if capture.giga_category != 'Bathroom Vanities': raise HTTPException(400, '采集任务未关联 Bathroom Vanities')
  records = json.loads(capture.data)
 else: raise HTTPException(400, 'source 必须为 giga 或 homedepot')
 return {'source': source, 'capture_id': capture_id if source == 'homedepot' else None,
         'fields': FIELDS, 'total': len(records), 'items': enrich(records)}

@app.get('/api/selection/candidates')
def selection_candidates(category: str = 'Bathroom Vanities', s: Session = Depends(db)):
 from backend.competitors import Capture
 from backend.selection_rules import build_candidates
 if category != 'Bathroom Vanities': raise HTTPException(400, '目前只支持 Bathroom Vanities')
 return build_candidates(s, category, Capture, Product)

from backend.product_sheets import register as register_product_sheets
register_product_sheets(app, db, Product, giga_post)
