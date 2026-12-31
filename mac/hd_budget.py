"""这台 Mac 上所有 Home Depot 采集共用一把锁和一本页数账：主机任务、SKU 定向、尺寸轮换不会同时跑。"""
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

FOLDER = Path(os.environ.get('HD_BUDGET_DIR', Path.home()/'.config'/'pojo-node'))
HOURLY = 0             # 每小时最多打开几页；0 表示不限
UNLIMITED = 99         # 不限时对外显示的剩余页数
WINDOW = 3600


def _pages():
    try:
        rows = json.loads((FOLDER/'hd-pages.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        rows = []
    return [r for r in rows if r[0] > time.time()-WINDOW]


def record(source, count=1):
    rows = _pages()+[[time.time(), source]]*count
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = FOLDER/'hd-pages.tmp'
    tmp.write_text(json.dumps(rows), encoding='utf8')
    tmp.replace(FOLDER/'hd-pages.json')


def left():
    return max(0, HOURLY-len(_pages())) if HOURLY else UNLIMITED


@contextmanager
def turn():
    """拿到采集权时给出 True；别的采集正在进行时给出 False，不等待。"""
    import fcntl    # 只在 Mac 上有，延迟导入让 Windows 也能加载本模块
    FOLDER.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(FOLDER/'hd.lock', 'w') as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True
