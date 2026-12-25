from pathlib import Path
import os, hmac, hashlib, base64, secrets, time
import requests
from fastapi import HTTPException
from dotenv import load_dotenv
GIGA_BASE='https://openapi.gigab2b.com'
ROOT=Path(__file__).resolve().parent.parent
load_dotenv(ROOT / '.env')
GIGA_ENV=os.getenv('GIGA_ENV','production').strip().lower()
GIGA_BASE='https://openapi-sandbox.gigab2b.com' if GIGA_ENV=='sandbox' else 'https://openapi.gigab2b.com'
GIGA_ID=(os.getenv('GIGA_TEST_CLIENT_ID','') if GIGA_ENV=='sandbox' else os.getenv('GIGA_CLIENT_ID','')).strip()
GIGA_SECRET=(os.getenv('GIGA_TEST_CLIENT_SECRET','') if GIGA_ENV=='sandbox' else os.getenv('GIGA_CLIENT_SECRET','')).strip()
def giga_post(path:str,payload:dict):
 if not GIGA_ID or not GIGA_SECRET: raise HTTPException(503,'GIGA API 凭据未配置')
 ts=str(int(time.time()*1000)); nonce=''.join(secrets.choice('0123456789') for _ in range(10))
 full_path='/b2b-overseas-api/v1'+path
 msg=f'{GIGA_ID}&{full_path}&{ts}&{nonce}'.encode(); key=f'{GIGA_ID}&{GIGA_SECRET}&{nonce}'.encode()
 sign=base64.b64encode(hmac.new(key,msg,hashlib.sha256).hexdigest().encode()).decode()
 try:
  with requests.Session() as session:
   session.trust_env=False  # GIGA 直连，避免系统代理中断 TLS 连接
   r=session.post(GIGA_BASE+full_path,json=payload,headers={'client-id':GIGA_ID,'timestamp':ts,'nonce':nonce,'sign':sign,'Content-Type':'application/json'},timeout=45)
   result=r.json()
  if r.status_code >= 400: raise HTTPException(502,detail={'message':'GIGA HTTP 错误','status':r.status_code,'body':result})
 except requests.RequestException as e: raise HTTPException(502,detail={'message':'连接 GIGA 失败','error':str(e)})
 if result.get('success') is False or str(result.get('code')) not in ('200','0','None'): raise HTTPException(502,detail={'message':'GIGA 业务错误','body':result})
 return result.get('data',result)
