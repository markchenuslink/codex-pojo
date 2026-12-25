"""Runs the AI CLI already signed in on this computer (Claude Code, or Codex). No API key is stored here.

The model only judges supplied text and pictures. It gets no shell and no network tools.
"""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from urllib.parse import urlsplit

import requests

CACHE = Path(__file__).resolve().parent.parent/'.agent'/'images'
HOSTS = ('images.thdstatic.com','mobileimages.lowes.com','gigab2b.cn','gigab2b.com')
FLAGS = getattr(subprocess,'CREATE_NO_WINDOW',0)


class Unavailable(RuntimeError): pass


def provider(choice='auto'):
    for name in ('claude','codex') if choice=='auto' else (choice,):
        path = shutil.which(name)
        if path: return name,path
    return None,None


def picture(url):
    """Local, downsized copy of a product picture. None when it cannot be read."""
    parts = urlsplit(url or '')
    host = parts.hostname or ''
    if parts.scheme!='https' or not any(host==h or host.endswith('.'+h) for h in HOSTS): return None
    path = CACHE/(hashlib.sha256((host+parts.path).encode()).hexdigest()[:24]+'.jpg')
    if path.exists(): return path
    try:
        from PIL import Image
        with requests.get(url,timeout=(8,25),stream=True,allow_redirects=False) as r:
            if r.status_code!=200: return None
            body = r.raw.read(12_000_001,decode_content=True)
        if len(body)>12_000_000: return None
        image = Image.open(BytesIO(body)).convert('RGB')
        image.thumbnail((720,720))
        CACHE.mkdir(parents=True,exist_ok=True)
        image.save(path,'JPEG',quality=85)
        return path
    except Exception:
        return None


def parse(text):
    """The first complete JSON object in the reply."""
    start = text.find('{')
    while start>=0:
        try:
            value,_ = json.JSONDecoder().raw_decode(text[start:])
            if isinstance(value,dict): return value
        except ValueError: pass
        start = text.find('{',start+1)
    raise ValueError('AI 未返回 JSON')


def ask(prompt,images=(),choice='auto',model='',timeout=300):
    name,path = provider(choice)
    if not path: raise Unavailable('本机没有找到 claude 或 codex 命令，请先安装并登录')
    with tempfile.TemporaryDirectory() as folder:
        names = []
        for label,file in images:
            target = Path(folder)/(label+'.jpg')
            shutil.copy(file,target)
            names.append(target.name)
        if name=='claude':
            command = [path,'-p','--output-format','json','--tools','Read' if names else '','--strict-mcp-config',
                       '--no-session-persistence','--permission-mode','dontAsk']
            if names: prompt = '先用 Read 工具逐张查看当前目录中的图片：'+'、'.join(names)+'\n\n'+prompt
        else:
            command = [path,'exec','--sandbox','read-only','--skip-git-repo-check','--ephemeral']
            for n in names: command += ['--image',n]
        if model: command += ['--model',model]
        if name=='codex': command.append('-')
        try:
            done = subprocess.run(command,input=prompt.encode(),capture_output=True,timeout=timeout,cwd=folder,
                                  env=dict(os.environ),creationflags=FLAGS)
        except (OSError,subprocess.TimeoutExpired) as exc:
            raise Unavailable(f'{name} 运行失败或超时') from exc
        text = done.stdout.decode('utf8','replace')
        if name=='claude':
            try: reply = json.loads(text)
            except ValueError: reply = {}
            if done.returncode or reply.get('is_error') or not reply.get('result'):
                raise Unavailable('claude 未完成 · '+str(reply.get('result') or done.stderr.decode('utf8','replace') or text)[:160])
            text = reply['result']
        elif done.returncode:
            raise Unavailable('codex 未完成 · '+done.stderr.decode('utf8','replace')[-160:])
        return parse(text)
