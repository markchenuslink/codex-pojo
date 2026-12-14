"""Interactive, read-only Ziniao WebDriver pilot; credentials stay in process memory."""
import getpass
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid

import requests


def main():
    try:
        from selenium import webdriver
        from selenium.webdriver.chrome.service import Service
    except ImportError:
        raise SystemExit('请先在项目目录运行 .venv\\Scripts\\python.exe -m pip install selenium')
    if os.name != 'nt':
        raise SystemExit('本试采脚本目前仅支持 Windows。')
    processes = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq ziniao.exe', '/NH'], capture_output=True, text=True, encoding='mbcs', errors='replace', timeout=10)
    if 'ziniao.exe' in processes.stdout.lower():
        raise SystemExit('请先在系统托盘正常退出紫鸟客户端，再启动试采；脚本不会强制关闭正在使用的窗口。')
    executable = Path(r'D:\ziniao\ziniao.exe')
    if not executable.is_file():
        raise SystemExit('未找到紫鸟客户端，请核对脚本中的客户端路径。')
    company = input('紫鸟企业名称: ').strip()
    username = input('紫鸟用户名: ').strip()
    password = getpass.getpass('紫鸟企业登录密码（不显示、不保存）: ') if sys.stdin.isatty() else sys.stdin.readline().rstrip('\r\n')
    if not company or not username or not password:
        raise SystemExit('企业名称、用户名和密码均不能为空。')
    credentials = {'company': company, 'username': username, 'password': password}
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    subprocess.Popen([str(executable), '--run_type=web_driver', '--ipc_type=http', f'--port={port}'],
                     creationflags=subprocess.CREATE_NO_WINDOW)
    endpoint = f'http://127.0.0.1:{port}'
    def call(action, **kwargs):
        response = requests.post(endpoint, json={'action': action, 'requestId': str(uuid.uuid4()), **credentials, **kwargs}, timeout=120)
        response.raise_for_status()
        result = response.json()
        if result.get('statusCode') != 0:
            raise RuntimeError(f"紫鸟返回状态 {result.get('statusCode')}：{result.get('err') or '未提供原因'}")
        return result
    print('正在启动紫鸟 WebDriver 客户端……')
    for _ in range(20):
        try:
            result = call('getBrowserList')
            break
        except requests.ConnectionError:
            time.sleep(1)
    else:
        raise SystemExit('紫鸟 WebDriver 服务未就绪。')
    candidates = [x for x in result.get('browserList', []) if x.get('browserName') == 'Homedepot-D28(+D59)-IDM']
    if len(candidates) != 1:
        raise SystemExit('未找到唯一的指定店铺，请检查账号权限。')
    store = call('startBrowser', browserOauth=candidates[0]['browserOauth'], privacyMode=False, isHeadless=False)
    browser_path = Path(store.get('browserPath') or '')
    driver_dir = browser_path.parent if browser_path.is_file() else browser_path
    driver_path = driver_dir / 'webdriver.exe'
    if not driver_path.is_file():
        raise SystemExit(f"未找到与紫鸟内核匹配的 WebDriver；内核版本：{store.get('core_version', '未知')}。")
    options = webdriver.ChromeOptions()
    options.add_experimental_option('debuggerAddress', f"127.0.0.1:{store['debuggingPort']}")
    driver = webdriver.Chrome(service=Service(str(driver_path)), options=options)
    try:
        driver.switch_to.new_window('tab')
        driver.get('https://www.homedepot.com/b/Bath-Bathroom-Vanities-Bathroom-Vanities-with-Tops/N-5yc1vZcfw5')
        time.sleep(5)
        for _ in range(12):
            driver.execute_script('window.scrollBy(0, 800)')
            time.sleep(0.5)
        cards = driver.find_elements('css selector', '[data-testid="product-pod"][clickid*="ProductListing"]')
        products = []
        for card in cards:
            links = card.find_elements('css selector', 'a[href*="/p/"]')
            if links:
                products.append({'url': links[0].get_attribute('href'), 'text': card.text[:3000]})
        out = Path(__file__).resolve().parent.parent / 'webdriver-pilot.json'
        out.write_text(json.dumps({'source': driver.current_url, 'items': products}, ensure_ascii=False, indent=2), encoding='utf-8')
        print(f'试采读取 {len(products)} 个卡片，结果保存在 {out}；仅为单页验证。')
    finally:
        driver.quit()


if __name__ == '__main__':
    main()
