"""Shared instructions for manual AI assistance. Never executed by the gateway."""
from contextlib import closing
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field

Market = Literal['hd','lowes']
Kind = Literal['list','detail','review']


class Instruction(BaseModel):
    market: Market
    category: str = Field(min_length=1,max_length=160,pattern=r'\S')
    kind: Kind
    prompt: str = Field(max_length=4000)
    revision: int = Field(ge=0)


def install(app, connect, current, admin, audit):
    with closing(connect()) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS collection_prompts(
            market TEXT, category TEXT, kind TEXT, prompt TEXT, revision INTEGER,
            actor TEXT, updated TEXT, PRIMARY KEY(market,category,kind))""")

    @app.get('/team/instructions')
    def read(req: Request, market: Market, category: str):
        user = current(req)
        if not user or 'collect' not in user['permissions']:
            raise HTTPException(403 if user else 401, '需要采集权限')
        with closing(connect()) as db:
            return {r['kind']:dict(r) for r in db.execute(
                'SELECT * FROM collection_prompts WHERE market=? AND category=?',(market,category))}

    @app.post('/team/instructions')
    def save(req: Request, data: Instruction):
        actor = admin(req)
        key = (data.market,data.category,data.kind)
        with closing(connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT revision FROM collection_prompts WHERE market=? AND category=? AND kind=?',key).fetchone()
            if data.revision != (row[0] if row else 0):
                raise HTTPException(409,'其他管理员已更新，请先复制草稿再重新加载')
            db.execute("""INSERT OR REPLACE INTO collection_prompts VALUES(
                ?,?,?,?,?,?,datetime('now','localtime'))""", (*key,data.prompt.strip(),data.revision+1,actor))
            audit(db,actor,req.client.host,'采集提示词 '+data.market+' '+data.kind,200)
            return dict(db.execute('SELECT * FROM collection_prompts WHERE market=? AND category=? AND kind=?',key).fetchone())
