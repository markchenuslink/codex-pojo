"""Command line for a local agent. Example: python -m backend.agentctl status"""
import argparse
import csv
import json
import os
from pathlib import Path
import sys

import requests

BASE = 'http://127.0.0.1:'+os.getenv('HD_PORT','8000')+'/api/agent'


def call(method,path,**kw):
    with requests.Session() as client:
        client.trust_env = False
        try: r = client.request(method,BASE+path,timeout=300,**kw)
        except requests.RequestException: sys.exit('后端未启动。Mac 运行 ./mac/start.sh，Windows 运行 start-backend.bat 和 start-lowes.bat')
    if r.status_code>=400: sys.exit(f'失败 {r.status_code}：{r.text[:400]}')
    return r.json() if r.content else None


def status():
    v = call('GET','/overview',params=dict(fresh=True))
    print(f"{v['day']}　{'执行中' if v['running'] else '空闲'}　AI {v['ai_used']}/{v['config']['ai_limit']}（{v['provider'] or '未安装'}）　每日计划 {v['config']['at'] if v['config']['enabled'] else '未启用'}")
    print('\n今日计划')
    for s in v['steps']: print(f"  {s['key']:<8}{s['name']}　{s['state']}　{s['message']}")
    print('\n类目')
    for s in v['sources']:
        print(f"  {s['platform']} · {s['category']}　已采 {s['listings']}　监测 {s['members']}　今日有效 {s['measured']}　有货源 {s['workable']}　选品库 {s['picks']}")
    print('\n详情额度　'+'　'.join(f"{k} {b['used']}/{b['quota']}" for k,b in v['budget'].items()))
    print('\n问题')
    for i in v['issues'] or [dict(level='正常',text='没有发现问题',action='')]: print(f"  [{i['level']}] {i['text']}"+(f"　→ {i['action']}" if i['action'] else ''))


def library(stage):
    v = call('GET','/library',params=dict(fresh=True))
    print('　'.join(f"{s['name']} {s['count']}" for s in v['steps']))
    print('　'.join(f'{k} {n}' for k,n in v['counts'].items()))
    for r in [r for r in v['rows'] if not stage or r['stage']==stage][:40]:
        o = r['offer']
        print(f"\n[{r['stage']}] {r['platform']} · {r['category']} #{r['id']} {r['title'][:70]}\n   "+
              (f"货源 {o['sku']}　单件利润 ${o['profit']['profit']}" if o and o['profit'] else (r['why'] or {}).get('text',''))+f"\n   下一步：{r['next']}")
    if v['gaps']:
        print('\n平台在卖、云仓缺的规格')
        for g in v['gaps']: print(f"  {g['category']} · {g['label']}　{g['count']} 款　{g['reviews']} 评")


def categories(args):
    name = args.on or args.off
    if name:
        terms = [t.strip() for t in (args.terms or '').split(',') if t.strip()]
        done = call('PUT','/categories',json=dict(category=name,platforms=['hd','lowes'],enabled=bool(args.on),terms=terms))
        print(('已开启，搜索词：'+'、'.join(done['terms'])) if args.on else '已停止采集，数据保留')
        return
    for r in call('GET','/categories'):
        on = r['active']['hd'] or r['active']['lowes']
        print(f"{'●' if on else '○'} {r['category']}　现货 {r['skus']} 款　库存在减少 {r['moving']} 款　货价约 ${r['cost']}　{'、'.join(t['term'] for t in r['terms'])}")


def main():
    for stream in (sys.stdout,sys.stderr): stream.reconfigure(encoding='utf8')
    p = argparse.ArgumentParser(description='选品督导命令')
    sub = p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('status',help='系统状态、今日计划和问题')
    r = sub.add_parser('run',help='执行今日计划，或只执行一步')
    r.add_argument('step',nargs='?',default='',choices=['','sync','collect','match','image','rescue','advise','report'])
    sub.add_parser('stop',help='停止计划，当前这一步做完即停')
    t = sub.add_parser('tasks',help='取出待 AI 判断的任务')
    t.add_argument('kind',choices=['image','rescue','advise','report'])
    t.add_argument('--limit',type=int,default=5)
    a = sub.add_parser('answer',help='提交判断结果，文件内容为 {"id":..,"answer":{..}}')
    a.add_argument('file')
    sub.add_parser('advice',help='查看投入建议')
    l = sub.add_parser('library',help='选品库：每款卡在哪一步')
    l.add_argument('stage',nargs='?',default='',choices=['','待确认','观察中','待核图','已采纳','缺货源','不合适'])
    c = sub.add_parser('categories',help='类目机会；加 --on 类目 开启，--off 类目 停止')
    c.add_argument('--on')
    c.add_argument('--off')
    c.add_argument('--terms',help='搜索词，用逗号分隔；不填用建议词')
    s = sub.add_parser('sales',help='导入销量 CSV：day,sku,units,revenue,returns')
    s.add_argument('file')
    args = p.parse_args()
    if args.cmd=='status': status()
    elif args.cmd=='run':
        call('POST','/run',params=dict(step=args.step))
        print('已开始，用 status 查看进度')
    elif args.cmd=='stop': call('POST','/stop'); print('已请求停止')
    elif args.cmd=='tasks': print(json.dumps(call('GET','/tasks',params=dict(kind=args.kind,limit=args.limit)),ensure_ascii=False,indent=1))
    elif args.cmd=='answer': print(json.dumps(call('POST','/tasks',json=json.loads(Path(args.file).read_text('utf8'))),ensure_ascii=False))
    elif args.cmd=='advice':
        for x in call('GET','/advice'):
            print(f"[{x['decision']} · {x['status']}] {x['body']['item']['title'][:70]}  ←  {x['sku']}\n   {x['body']['headline']}")
    elif args.cmd=='library': library(args.stage)
    elif args.cmd=='categories': categories(args)
    elif args.cmd=='sales':
        with open(args.file,encoding='utf-8-sig',newline='') as f:
            rows = [{k:v for k,v in x.items() if k in ('day','sku','units','revenue','returns') and v not in ('',None)} for x in csv.DictReader(f)]
        print(call('POST','/sales',json=rows))


if __name__=='__main__': main()
