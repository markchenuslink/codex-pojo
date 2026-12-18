"""Windows user-bound API key storage. No plaintext keys on disk."""
import ctypes as c
from ctypes import wintypes as wt
import os
from pathlib import Path
from fastapi import HTTPException
from pydantic import BaseModel,SecretStr


class Credential(BaseModel):
    token:SecretStr


class Blob(c.Structure):
    _fields_=[('size',wt.DWORD),('data',c.c_void_p)]


def transform(data,encrypt):
    buf=c.create_string_buffer(data)
    source=Blob(len(data),c.cast(buf,c.c_void_p))
    target=Blob()
    api=c.windll.crypt32.CryptProtectData if encrypt else c.windll.crypt32.CryptUnprotectData
    if not api(c.byref(source),None,None,None,None,1,c.byref(target)):
        raise OSError('Windows DPAPI failed')
    try:
        return c.string_at(target.data,target.size)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(target.data))


def path():
    return Path(os.environ['LOCALAPPDATA'])/'GigaListings'/'openai.dpapi'


def read():
    if os.name!='nt' or not path().exists():
        return None
    try:
        return transform(path().read_bytes(),False).decode()
    except (OSError,UnicodeError):
        return None


def save(data:Credential):
    token=data.token.get_secret_value().strip()
    if not token.startswith('sk-') or not token.isascii() or len(token)<20 or len(token)>512 or any(ch.isspace() for ch in token):
        raise HTTPException(422,'请输入有效的 OpenAI 项目密钥')
    try:
        encrypted=transform(token.encode(),True)
        dest=path()
        dest.parent.mkdir(exist_ok=True)
        temp=dest.with_suffix('.tmp')
        temp.write_bytes(encrypted)
        temp.replace(dest)
    except (OSError,AttributeError):
        raise HTTPException(500,'Windows 加密保存失败，请使用后端环境变量')
    return {'configured':True}
