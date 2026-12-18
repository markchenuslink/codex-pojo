"""Stateless local Ziniao transport shared by independent marketplace services."""
import json, os, re, shutil, subprocess, time
from pathlib import Path

def cli_command():
    cli = shutil.which('ziniao-cli.cmd') if os.name == 'nt' else shutil.which('ziniao-cli')
    if not cli: raise ValueError('未找到 ziniao-cli，请安装并加入 PATH')
    if os.name != 'nt': return [cli]
    entry = Path(cli).parent / 'node_modules' / '@ziniao-open' / 'cli' / 'scripts' / 'run.js'
    node = shutil.which('node')
    if not node or not entry.is_file(): raise ValueError('无法找到紫鸟 CLI 的 Node 入口')
    return [node, str(entry)]

def access_blocked(message):
    return bool(re.search(
        r'(?<![a-z0-9])(?:401|403|429)(?![a-z0-9])|captcha|access.?denied|permission|unauth|forbidden|'
        r'auth.?failed|invalid.?key|api.?key|login|logged.?out|verify.?you|challenge|rate.?limit|'
        r'验证|拒绝|权限|登录|认证|限流|绑定|不匹配|策略禁止', message, re.I))


def cli_payload(output):
    start = output.find('{')
    if start >= 0:
        try:
            value, _ = json.JSONDecoder().raw_decode(output[start:])
            if isinstance(value,dict): return value
        except ValueError:
            pass
    return {}


class ZiniaoFailure(ValueError):
    def __init__(self, command, payload, fallback):
        error = payload.get('error') or {}
        if not isinstance(error,dict): error = {'message':str(error)}
        meta = payload.get('meta') or {}
        self.request_id = str(meta.get('request_id',''))[:64] if isinstance(meta,dict) else ''
        code = error.get('type') or error.get('code') or payload.get('code') or ''
        detail = error.get('detail')
        detail = detail if isinstance(detail,dict) else {}
        message = (error.get('message') or detail.get('message') or payload.get('message')
                   or (fallback if not payload else '') or '命令未成功，未返回错误说明')
        # Never interpret random digits in a session/request ID as an HTTP status.
        diagnostic = f'{code} {message} {json.dumps(error,ensure_ascii=False)}'
        self.retryable = command[0] in ('page','store') and not access_blocked(diagnostic) and not re.search(
            r'invalid.argument|unknown.flag|unsupported|not.supported|not.allowed|store_selection_required|'
            r'不可用的参数|不支持|未授权|找不到店铺|店铺名称',diagnostic,re.I)
        clean = re.sub(r'https?://\S+|\b(?:zas_|sk-)[\w-]+','[省略]',str(message))
        clean = re.sub(r'(?i)(?:bearer\s+|(?:api[_-]?key|token|password|cookie|authorization)\s*[:=]\s*)\S+','[已隐藏]',clean)
        if clean.lstrip().startswith(('{','[')): clean = '紫鸟返回格式异常'
        super().__init__(f"紫鸟 {' '.join(command)} {code} · {' '.join(clean.split())[:240]}")


def cli(*args, json_result=True, timeout=100, command_factory=cli_command):
    command = args[:2]
    # All collection workers and reconnects go through this transport.
    if command == ('store','open') and '--headless' not in args:
        args = (*args,'--headless')
    safe = command in (('session','start'),('page','list'),('page','exec'),('page','wait-element'),('page','scroll')) or (command == ('page','visit') and '--new-page' not in args)
    for attempt in range(4):
        try:
            proc = subprocess.run(command_factory()+list(args),capture_output=True,text=True,
                                  encoding='utf-8',errors='replace',timeout=timeout,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"紫鸟 {' '.join(command)} 等待 {timeout} 秒超时") from None
        out, err = proc.stdout or '', proc.stderr or ''
        payload = cli_payload(out)
        failure = next((p for p in (payload,cli_payload(err)) if p.get('ok') is False or p.get('error')),None)
        dependency = 'session_dependency_unavailable' in (out+err)
        if dependency and safe and attempt < 3:
            time.sleep((2,5,10)[attempt])
            continue
        if proc.returncode or dependency or failure is not None:
            raise ZiniaoFailure(command,failure or payload,err or out or '紫鸟命令失败')
        if not json_result: return None
        if not payload:
            raise ZiniaoFailure(command,{},'紫鸟未返回有效数据')
        return payload


def nested(payload, key):
    value = payload
    for _ in range(8):
        if not isinstance(value, dict): break
        if key in value: return value[key]
        value = value.get('data', value.get('result', value.get('value')))
    raise ValueError('紫鸟返回缺少 ' + key)
