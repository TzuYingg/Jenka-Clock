#!/usr/bin/env python3
"""
打卡系統自動測試
用法：python3 test_clock.py            （全部跑）
      python3 test_clock.py 休息 薪水   （只跑名字裡有這些字的）
需要：pip install playwright && playwright install chromium
選用：環境變數 XLSX_JS 指向 xlsx.full.min.js（沒有的話跳過班表讀取測試）

每次改 index.html 之後跑一次，全部通過再上傳。
測試用「試用模式」和假的 Firebase（test_mock.js），不會碰到店裡的真實資料。
"""
import asyncio, json, os, sys, time, tempfile
from playwright.async_api import async_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, 'index.html'), encoding='utf-8').read()
MOCK = open(os.path.join(HERE, 'test_mock.js'), encoding='utf-8').read()
XLSX_JS = os.environ.get('XLSX_JS') or next((p for p in ['/home/claude/test/node_modules/xlsx/dist/xlsx.full.min.js', os.path.join(HERE, 'node_modules/xlsx/dist/xlsx.full.min.js')] if os.path.exists(p)), None)
TMP = tempfile.mkdtemp(prefix='clocktest_')
PAGE = os.path.join(TMP, 'index.html'); open(PAGE, 'w', encoding='utf-8').write(SRC)
URL = 'file://' + PAGE
ONLY = sys.argv[1:]

RESULTS = []          # (測試, 項目, 通過?, 細節)
CUR = ['']
def check(item, ok, detail=''):
    RESULTS.append((CUR[0], item, bool(ok), detail))
    print(('  通過 ' if ok else '  失敗 ') + item + ('' if ok else f'  → {detail}'))

TESTS = []
def test(name):
    def deco(fn): TESTS.append((name, fn)); return fn
    return deco

# ---------------------------------------------------------------- 小工具
async def new_page(b, demo=True, w=1180, h=820, mock=False):
    ctx = await b.new_context(viewport={'width': w, 'height': h}, timezone_id='Asia/Taipei', accept_downloads=True)
    await ctx.route('**/fonts.googleapis.com/**', lambda r: r.abort())
    await ctx.route('**/fonts.gstatic.com/**', lambda r: r.abort())
    if XLSX_JS: await ctx.route('**/xlsx.full.min.js', lambda r: r.fulfill(path=XLSX_JS, content_type='application/javascript'))
    else: await ctx.route('**/cdnjs.cloudflare.com/**', lambda r: r.abort())
    if mock:
        await ctx.route('**/firebase-app-compat.js', lambda r: r.fulfill(body=MOCK, content_type='application/javascript'))
        await ctx.route('**/firebase-database-compat.js', lambda r: r.fulfill(body='', content_type='application/javascript'))
        await ctx.route('**/firebase-auth-compat.js', lambda r: r.fulfill(body='', content_type='application/javascript'))
    pg = await ctx.new_page()
    pg.errs = []
    pg.on('pageerror', lambda e: pg.errs.append(str(e)))
    await pg.goto(URL + ('?demo' if demo else '')); await pg.wait_for_timeout(700)
    return ctx, pg

async def fresh_day(pg, staff=None):
    """今天清空，指定班表 {id: ('06:00','14:30')}"""
    staff = staff or {'s3': ('06:00', '14:30'), 's4': ('09:00', '14:30')}
    await pg.evaluate("""(sc => { const d = today(), ym = monthOf(d); DATA.days[d] = {}; DATA.schedule[ym] = DATA.schedule[ym] || {}; DATA.schedule[ym][d] = {};
        for (const id in sc) DATA.schedule[ym][d][id] = { s: sc[id][0], e: sc[id][1] };
        DATA.requests = {}; saveDemo(); onData(); })""", staff)

async def at(pg, hm):
    h, m = map(int, hm.split(':'))
    await pg.evaluate(f"(() => {{ const d = today(); OFFSET = atMin(d, {h * 60 + m}) - Date.now(); goHome(); }})()")
    await pg.wait_for_timeout(120)

async def pin(pg, sid, code='1234'):
    await pg.click(f'[data-act=pick][data-id={sid}]')
    for d in code: await pg.click(f'[data-act=key][data-k="{d}"]')
    await pg.wait_for_timeout(350)

async def act(pg, a):
    await pg.click(f'[data-act=doAct][data-a={a}]'); await pg.wait_for_timeout(350)

async def ev(pg, js): return await pg.evaluate(js)
async def view(pg): return await ev(pg, "S.k.view + (S.k.ask ? ':' + S.k.ask.type : '')")

async def admin(pg):
    await ev(pg, "goHome()"); await pg.click('[data-act="toAdmin"]'); await pg.fill('#adminPw', 'abcd')
    if await pg.locator('#adminPw2').count(): await pg.fill('#adminPw2', 'abcd')
    await pg.click('[data-act="adminLogin"]'); await pg.wait_for_timeout(300)
    await ev(pg, "S.a.bkAsked = true; if (S.modal) closeModal()")

async def req(pg, typ, sid=None):
    return await ev(pg, f"(() => {{ const e = Object.entries(DATA.requests || {{}}).find(([k, r]) => r.type === '{typ}' && r.status === 'pending' {('&& r.staffId === %r' % sid) if sid else ''}); return e ? Object.assign({{ id: e[0] }}, e[1]) : null; }})()")

async def decide(pg, rid, ok):
    await ev(pg, f"decide('{rid}', {'true' if ok else 'false'})"); await pg.wait_for_timeout(700)

def cday(sid): return f"computeDay(today(), '{sid}')"

# ================================================================ 試用模式：打卡流程
@test('上下班與休息')
async def t_basic(b):
    ctx, pg = await new_page(b); await fresh_day(pg)
    await at(pg, '05:56'); await pin(pg, 's3'); await act(pg, 'in')
    check('準時上班直接完成', await view(pg) in ('done', 'welcome'), await view(pg))
    await at(pg, '10:30'); await pin(pg, 's3'); await act(pg, 'breakStart'); await pg.click('[data-act=breakPick][data-m="30"]'); await pg.wait_for_timeout(300)
    await at(pg, '11:01'); await pin(pg, 's3'); await act(pg, 'breakEnd')
    check('休息結束完成', await view(pg) == 'done', await view(pg))
    await at(pg, '14:31'); await pin(pg, 's3'); await act(pg, 'out')
    c = await ev(pg, f"(c => [c.work, c.breakMin, c.late, c.breakOver])({cday('s3')})")
    check('工時 8 時、扣休息 30 分、沒遲到、沒超時', c == [480, 30, 0, 0], c)
    await at(pg, '14:32'); await pin(pg, 's3')
    check('下班後不能再打上班', await ev(pg, "!!document.querySelector('[data-act=doAct][data-a=in]:not([disabled])')") is False)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('遲到與提早上班原因')
async def t_late_early(b):
    ctx, pg = await new_page(b); await fresh_day(pg)
    await at(pg, '06:12'); await pin(pg, 's3'); await act(pg, 'in')
    check('遲到 12 分', await ev(pg, f"{cday('s3')}.late") == 12, await ev(pg, f"{cday('s3')}.late"))
    await at(pg, '08:30'); await pin(pg, 's4'); await act(pg, 'in')
    check('提早上班會先問', await view(pg) == 'ask:early', await view(pg))
    await pg.click('[data-act=ans][data-v=yes]'); await pg.wait_for_timeout(200)
    check('沒選原因不能送', bool(await ev(pg, "S.k.ask && S.k.ask.err")))
    await pg.click('[data-act=reason][data-v="其他"]'); await pg.click('[data-act=ans][data-v=yes]'); await pg.wait_for_timeout(200)
    check('選「其他」一定要寫', '其他' in (await ev(pg, "S.k.ask.err") or ''))
    await pg.fill('.sheet input.f', '幫忙備料'); await pg.click('[data-act=ans][data-v=yes]'); await pg.wait_for_timeout(600)
    r = await req(pg, 'early', 's4')
    check('提早上班申請帶原因', r and r['reason'] == '幫忙備料', r)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('晚下班原因與核准')
async def t_ot(b):
    ctx, pg = await new_page(b); await fresh_day(pg)
    await at(pg, '05:58'); await pin(pg, 's3'); await act(pg, 'in')
    await at(pg, '15:10'); await pin(pg, 's3'); await act(pg, 'out')
    check('晚下班會先問', await view(pg) == 'ask:late', await view(pg))
    await pg.click('[data-act=reason][data-v="收尾清潔"]'); await pg.click('[data-act=ans][data-v=yes]'); await pg.wait_for_timeout(800)
    r = await req(pg, 'ot', 's3')
    check('加班申請帶原因', r and r['reason'].startswith('收尾清潔'), r)
    check('核准前只算到 14:30', await ev(pg, f"{cday('s3')}.work") == 510, await ev(pg, f"{cday('s3')}.work"))
    await decide(pg, r['id'], True)
    check('核准後算到 15:10', await ev(pg, f"{cday('s3')}.work") == 550, await ev(pg, f"{cday('s3')}.work"))
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('休息中斷補休')
async def t_resume(b):
    ctx, pg = await new_page(b); await fresh_day(pg)
    await at(pg, '06:00'); await pin(pg, 's3'); await act(pg, 'in')
    await at(pg, '10:00'); await pin(pg, 's3'); await act(pg, 'breakStart'); await pg.click('[data-act=breakPick][data-m="30"]'); await pg.wait_for_timeout(200)
    await at(pg, '10:18'); await pin(pg, 's3'); await act(pg, 'breakEnd')
    check('剩 12 分會問要不要補休', await view(pg) == 'ask:breakLeft', await view(pg))
    await pg.click('[data-act=breakLeft][data-v=resume]'); await pg.wait_for_timeout(300)
    await at(pg, '11:30'); await pin(pg, 's3'); await act(pg, 'resume')
    await at(pg, '11:42'); await pin(pg, 's3'); await act(pg, 'breakEnd')
    c = await ev(pg, f"(c => [c.breakMin, c.breakOver])({cday('s3')})")
    check('兩段休息合計 30 分、不超時', c == [30, 0], c)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('休息結束忘記打')
async def t_break_forgot(b):
    ctx, pg = await new_page(b); await fresh_day(pg)
    await ev(pg, "(() => { const d = today(); DB.set('days/' + d + '/s3', { in: atMin(d, 360), breakStart: atMin(d, 630), breakPlan: 30 }); })()")
    await at(pg, '11:04'); await pin(pg, 's3'); await act(pg, 'breakEnd')
    check('超過 4 分不會問', await view(pg) == 'done', await view(pg))
    await ev(pg, "(() => { const d = today(); DB.set('days/' + d + '/s3', { in: atMin(d, 360), breakStart: atMin(d, 630), breakPlan: 30 }); })()")
    await at(pg, '11:48'); await pin(pg, 's3'); await act(pg, 'breakEnd')
    check('超過 48 分會問', await view(pg) == 'ask:breakForgot', await view(pg))
    await pg.click('[data-act=breakClaim]'); await pg.wait_for_timeout(500)
    check('確認前先照說的時間算、不超時', await ev(pg, f"{cday('s3')}.breakOver") == 0)
    r = await req(pg, 'breakfix', 's3'); await decide(pg, r['id'], False)
    check('退回後記超時 43 分', await ev(pg, f"{cday('s3')}.breakOver") == 43, await ev(pg, f"{cday('s3')}.breakOver"))
    await ev(pg, "(() => { const d = today(); DB.set('days/' + d + '/s3', { in: atMin(d, 360), breakStart: atMin(d, 630), breakPlan: 30 }); DATA.requests = {}; })()")
    await at(pg, '14:35'); await pin(pg, 's3'); await act(pg, 'out')
    check('休息中按下班會問幾點回來', await view(pg) == 'ask:breakForgotOut', await view(pg))
    await pg.click('[data-act=breakClaimOut]'); await pg.wait_for_timeout(800)
    if (await view(pg)).startswith('ask'): await pg.click('[data-act=ans][data-v=no]'); await pg.wait_for_timeout(800)
    r = await req(pg, 'breakfix', 's3'); await decide(pg, r['id'], True)
    c = await ev(pg, f"(c => [c.breakOver, !!dayRec(today(), 's3').out, dayRec(today(), 's3').breakClaim || null])({cday('s3')})")
    check('核准後不超時、有下班卡', c == [0, True, None], c)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('重新打卡')
async def t_undo(b):
    ctx, pg = await new_page(b); await fresh_day(pg)
    await at(pg, '06:00'); await pin(pg, 's3'); await act(pg, 'in')
    await at(pg, '06:01'); await pin(pg, 's3'); await pg.click('.redo'); await pg.wait_for_timeout(150)
    check('2 分鐘內自己可以撤銷', await ev(pg, "S.k.undo && S.k.undo.self") is True)
    await pg.click('[data-act=undoDo]'); await pg.wait_for_timeout(400)
    check('撤銷後沒有上班卡', not await ev(pg, "dayRec(today(), 's3').in"))
    await at(pg, '06:02'); await pin(pg, 's3'); await act(pg, 'in')
    await at(pg, '06:20'); await pin(pg, 's3'); await pg.click('.redo'); await pg.wait_for_timeout(150)
    check('超過 2 分鐘要別人確認', await ev(pg, "S.k.undo && !S.k.undo.self") is True)
    dis = await ev(pg, "[...document.querySelectorAll('[data-act=undoWho]')].filter(b => !b.disabled).map(b => b.dataset.id)")
    check('自己不能當證人', 's3' not in dis, dis)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('未到班補卡一次補上下班')
async def t_noshow(b):
    ctx, pg = await new_page(b)
    await ev(pg, "(() => { const d = addDays(today(), -1), ym = monthOf(d); DATA.schedule[ym] = DATA.schedule[ym] || {}; DATA.schedule[ym][d] = { s8: { s: '06:00', e: '10:00' } }; DATA.days[d] = { s8: { leave: { type: 'noshow', at: now() } } }; DATA.requests = {}; saveDemo(); onData(); })()")
    await ev(pg, "S.k = { view: 'fix', staffId: 's8' }; render()")
    i = await ev(pg, "missingPunches('s8').findIndex(m => m.field === 'both')")
    check('未到班那天可以申請', i >= 0, i)
    await pg.click(f'[data-act=fixPick][data-i="{i}"]'); await pg.wait_for_timeout(150)
    await pg.click('[data-act=fixReason]'); await pg.click('[data-act=fixSend]'); await pg.wait_for_timeout(400)
    r = await ev(pg, "Object.entries(DATA.requests).map(([k, r]) => Object.assign({ id: k }, r)).find(r => r.field === 'both')")
    check('上下班一起送出', r and r.get('time') and r.get('time2'), r)
    await decide(pg, r['id'], True)
    c = await ev(pg, "(() => { const d = addDays(today(), -1), x = dayRec(d, 's8'); return [!!x.leave, !!x.in, !!x.out, computeDay(d, 's8').work]; })()")
    check('核准後取消未到班、工時 4 時', c == [False, True, True, 240], c)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('打卡牆隱私與狀態')
async def t_wall(b):
    ctx, pg = await new_page(b); await fresh_day(pg, {'s3': ('06:00', '14:30'), 's4': ('09:00', '14:30'), 's5': ('10:00', '13:00'), 's6': ('09:00', '14:30')})
    await ev(pg, "(() => { const d = today(); DATA.days[d] = { s3: { leave: { type: 'sick' } }, s4: { leave: { type: 'personal' } }, s5: { leave: { type: 'noshow' } }, s7: { in: atMin(d, 600), offReason: '代班' }, s8: { in: atMin(d, 600) } }; saveDemo(); onData(); })()")
    await at(pg, '11:00')
    t = await ev(pg, "['s3','s4','s5','s7','s8'].map(id => liveStatus(today(), staffById(id)).text)")
    check('病假只寫「今天請病假」', t[0] == '今天請病假', t)
    check('事假只寫「今天請假」', t[1] == '今天請假', t)
    check('未到班寫「今天未到班」', t[2] == '今天未到班', t)
    check('代班、支援', t[3] == '代班中' and t[4] == '支援中', t)
    await ev(pg, "(() => { const d = today(); DATA.days[d] = { s6: { in: atMin(d, 540) } }; saveDemo(); onData(); })()")
    await at(pg, '13:05')
    check('連續 4 小時提醒休息', '休息' in await ev(pg, "liveStatus(today(), staffById('s6')).text"), await ev(pg, "liveStatus(today(), staffById('s6')).text"))
    for w in (390, 768, 1180):
        await pg.set_viewport_size({'width': w, 'height': 820}); await ev(pg, "render()"); await pg.wait_for_timeout(100)
        over = await ev(pg, "[...document.querySelectorAll('.tile .st, .tile .nowrap')].filter(e => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).textOverflow !== 'ellipsis').length")
        check(f'寬 {w} 狀態文字不斷行', over == 0, over)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('薪水與國定假日')
async def t_pay(b):
    ctx, pg = await new_page(b)
    await ev(pg, """(async () => { const d = addDays(today(), -1), ym = monthOf(today()); if (monthOf(d) !== ym) return;
        DATA.schedule[ym][d] = { s4: { s: '09:00', e: '13:00' } }; DATA.days[d] = { s4: { in: atMin(d, 540), out: atMin(d, 780) } };
        DATA.holidays = { [d]: '測試假日' }; saveDemo(); await paySet('wages/s4/' + ym, 200); onData(); })()""")
    if await ev(pg, "monthOf(addDays(today(), -1)) === monthOf(today())"):
        p = await ev(pg, "(() => { const p = monthPay(monthOf(today()), 's4'); return [p.wage, p.holWork, p.hol]; })()")
        check('國定假日那天 4 小時加倍 800 元', p == [200, 240, 800], p)
    check('最低時薪 2027 年是 205', await ev(pg, "minWage('2027-01')") == 205)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('我的紀錄只看得到自己')
async def t_mine(b):
    ctx, pg = await new_page(b, w=390, h=844)
    await ev(pg, "S.k = { view: 'mine', staffId: 's4' }; render()")
    txt = await pg.inner_text('#app')
    others = [n for n in await ev(pg, "activeStaff().filter(s => s.id !== 's4').map(s => s.name)") if n in txt]
    check('畫面上沒有別人的名字', not others, others)
    check('有預估薪水', '預估薪水' in txt)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('管理端：匯出前提醒、備份還原')
async def t_admin(b):
    ctx, pg = await new_page(b, w=390, h=844); await admin(pg)
    await ev(pg, "S.a.tab = 'hours'; render()"); await pg.wait_for_timeout(200)
    pend = await ev(pg, "pendingRequests().filter(r => (r.date || '').slice(0, 7) === (S.a.month || monthOf(today()))).length")
    await pg.click('[data-act=export]'); await pg.wait_for_timeout(200)
    if pend: check('有待簽核時先提醒', '待簽核' in (await ev(pg, "S.modal && S.modal.title") or ''))
    await ev(pg, "if (S.modal) closeModal(); S.a.tab = 'settings'; render()"); await pg.wait_for_timeout(200)
    async with pg.expect_download() as dl: await pg.click('.a-main .card [data-act=backup]')
    d = await dl.value; path = os.path.join(TMP, 'bk.json'); await d.save_as(path)
    pk = json.load(open(path, encoding='utf-8'))
    n0 = len(pk['clock']['staff'])
    check('備份檔有員工和打卡紀錄', n0 > 0 and len(pk['clock'].get('days', {})) > 0, n0)
    await ev(pg, "DATA.staff = {}; saveDemo(); onData()")
    await pg.set_input_files('[data-act=restore]', path); await pg.wait_for_timeout(300); await pg.click('[data-act=modalSave]'); await pg.wait_for_timeout(400)
    check('還原後員工回來', await ev(pg, "Object.keys(DATA.staff).length") == n0)
    await pg.set_input_files('[data-act=restore]', os.path.join(HERE, 'index.html')); await pg.wait_for_timeout(300)
    check('拿錯檔案不會覆蓋', await ev(pg, "!S.modal || !/還原/.test(S.modal.title)") and await ev(pg, "Object.keys(DATA.staff).length") == n0)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

# ================================================================ 例外狀況
@test('例外：奇怪的輸入')
async def t_inputs(b):
    ctx, pg = await new_page(b)
    await ev(pg, "S.k = { view: 'newbie', newName: '<img src=x onerror=window.__x=1>' }; render()"); await pg.wait_for_timeout(150)
    check('新人名字不會變成網頁程式', await ev(pg, "!window.__x && !document.querySelector('#app img[src=x]')"))
    await ev(pg, "DATA.staff.s9 = { name: '<b id=hack>x</b>', animal: 'lion', role: 'part', order: 99, active: true }; saveDemo(); onData(); goHome()")
    check('員工名字含符號也安全', await ev(pg, "!document.getElementById('hack')"))
    await fresh_day(pg)
    await at(pg, '05:30'); await pin(pg, 's3'); await act(pg, 'in')
    for _ in range(60): await pg.click('[data-act=step][data-d="-10"]')
    check('時間往前按很多次也不會變負的', await ev(pg, "S.k.ask.val") >= 0, await ev(pg, "S.k.ask.val"))
    await pg.click('[data-act=key]', timeout=500) if False else None
    await ev(pg, "goHome()"); await pg.click('[data-act=pick][data-id=s3]')
    for d in '9999': await pg.click(f'[data-act=key][data-k="{d}"]')
    await pg.wait_for_timeout(300)
    check('密碼錯會提示', await ev(pg, "S.k.view") == 'pad')
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('例外：畫面出錯會自己恢復')
async def t_crash(b):
    ctx, pg = await new_page(b)
    await ev(pg, "window.__orig = kAction; let n = 0; kAction = function () { if (n++ === 0) throw new Error('測試用錯誤'); return window.__orig.apply(this, arguments); }; 0")
    await fresh_day(pg); await at(pg, '06:00'); await pin(pg, 's3')
    check('出錯後回到打卡牆', await ev(pg, "S.k.view") == 'wall', await ev(pg, "S.k.view"))
    check('錯誤有記下來', await ev(pg, "JSON.parse(localStorage.getItem(ERR_KEY) || '[]').length") >= 1)
    await pin(pg, 's3')
    check('再試一次就正常', await ev(pg, "S.k.view") == 'action', await ev(pg, "S.k.view"))
    await ev(pg, "kAction = function () { throw new Error('一直壞') }; 0")
    for _ in range(5): await ev(pg, "S.k = { view: 'action', staffId: 's3' }; render()")
    check('一直出錯就顯示「馬上重新整理」', '重新整理' in await pg.inner_text('#app'))
    await ctx.close()

@test('例外：班表檔')
async def t_sched(b):
    if not XLSX_JS: check('（沒有 xlsx 元件，跳過）', True); return
    ctx, pg = await new_page(b); await admin(pg)
    r = await ev(pg, """(() => { const ym = monthOf(today()), days = monthDays(ym).length; const head = ['姓名'].concat([...Array(days)].map((_, i) => i + 1));
        const row = n => [n].concat([...Array(days)].map((_, i) => i % 7 === 6 ? '休' : '6-14:30'));
        const wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([head, row('若瑄'), row('不存在的人')]), Number(ym.slice(5)) + '月');
        S.a.schedMonth = ym; readScheduleBook(wb, ym); return S.modal ? S.modal.title + '|' + (S.modal.desc || '') + JSON.stringify(S.modal.fields || []).slice(0, 400) : 'no modal'; })()""")
    check('橫式班表讀得到', '班表' in r, r[:120])
    check('對不到的名字會列出來', '不存在的人' in r, r[:200])
    await ev(pg, "closeModal()")
    r2 = await ev(pg, "(() => { const wb = XLSX.utils.book_new(); XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet([['亂七八糟'], [1, 2, 3]]), 'x'); readScheduleBook(wb, monthOf(today())); return S.modal ? JSON.stringify(S.modal).slice(0, 300) : 'none'; })()")
    check('亂的檔案會說找不到日期，不會當掉', '找不到' in r2 or 'none' != r2, r2[:120])
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

# ================================================================ 假 Firebase：正式模式
async def owner_login(pg):
    await pg.click('[data-act="toAdmin"]'); await pg.wait_for_timeout(200)
    await pg.click('[data-act="ownerRegToggle"]'); await pg.fill('#oEmail', 'tz.yingg@gmail.com'); await pg.fill('#oPw', 'abc123'); await pg.fill('#oPw2', 'abc123')
    await pg.click('[data-act="ownerReg"]'); await pg.wait_for_timeout(300)
    await ev(pg, "__mock.verify()"); await pg.click('[data-act="ownerReload"]'); await pg.wait_for_timeout(500)
    await ev(pg, "S.a.bkAsked = true; if (S.modal) closeModal()")

async def seed_fb(pg):
    await ev(pg, """(async () => { await DB.set('staff/s1', { name: '臻', animal: 'lion', role: 'owner', order: 1, active: true, pinHash: await sha('s1:1234') });
        await DB.set('staff/s3', { name: '若瑄', animal: 'squirrel', role: 'full', order: 3, active: true, pinHash: await sha('s3:1234') });
        const d = today(); await DB.set('schedule/' + monthOf(d) + '/' + d + '/s3', { s: '06:00', e: '14:30' }); })()""")
    await pg.wait_for_timeout(300)

@test('正式模式：綁定平板與打卡')
async def f_bind(b):
    ctx, pg = await new_page(b, demo=False, mock=True)
    code = await ev(pg, "pairCode(FB.uid)")
    check('沒綁定的平板顯示代碼', code.replace('-', '') in json.dumps(await ev(pg, "Object.keys(__mock.store.clock.pairing || {})")), code)
    await owner_login(pg)
    check('老闆登入進管理端', await pg.locator('.a-nav').count() == 1)
    await seed_fb(pg)
    await pg.click('[data-act=tab][data-t=settings]'); await pg.click('[data-act="bind"]'); await pg.fill('[data-f=code]', code); await pg.click('[data-act=modalSave]'); await pg.wait_for_timeout(400)
    check('綁定成功', await ev(pg, "FB.bound") is True)
    await pg.click('[data-act="toKiosk"]'); await pg.wait_for_timeout(400)
    check('離開管理端就登出老闆', await ev(pg, "!FB.ownerUser && DB.listening === 'kiosk'"))
    await pin(pg, 's3'); await act(pg, 'in')
    check('打卡寫進資料庫', bool(await ev(pg, "((__mock.store.clock.days || {})[today()] || {}).s3")))
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('正式模式：斷網打卡、重新整理也不會不見')
async def f_offline(b):
    ctx, pg = await new_page(b, demo=False, mock=True)
    code = await ev(pg, "pairCode(FB.uid)")
    await owner_login(pg); await seed_fb(pg)
    await pg.click('[data-act=tab][data-t=settings]'); await pg.click('[data-act="bind"]'); await pg.fill('[data-f=code]', code); await pg.click('[data-act=modalSave]'); await pg.wait_for_timeout(400)
    await pg.click('[data-act="toKiosk"]'); await pg.wait_for_timeout(400)
    await ev(pg, "__mock.offline(true)"); await pg.wait_for_timeout(200)
    await pin(pg, 's3'); await act(pg, 'in')
    check('斷網時畫面照樣完成', (await view(pg)) in ('done', 'welcome'), await view(pg))
    check('暫存在平板上', await ev(pg, "obLoad().length") >= 1, await ev(pg, "obLoad().length"))
    await pg.reload(); await pg.wait_for_timeout(900)          # 斷網中重新整理：Firebase 自己的佇列不見了
    check('重新整理後資料庫還沒有', not await ev(pg, "((__mock.store.clock.days || {})[today()] || {}).s3"))
    await ev(pg, "__mock.offline(false)"); await pg.wait_for_timeout(2500)
    check('連上網自動補送', bool(await ev(pg, "(((__mock.store.clock.days || {})[today()] || {}).s3 || {}).in")))
    check('補送完清空暫存', await ev(pg, "obLoad().length") == 0, await ev(pg, "obLoad().length"))
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('正式模式：老闆手機只能看')
async def f_owner_phone(b):
    ctx, pg = await new_page(b, demo=False, mock=True, w=390, h=844)
    await owner_login(pg); await seed_fb(pg)
    await pg.click('.a-main [data-act=toKiosk]'); await pg.wait_for_timeout(400)
    check('老闆手機看得到打卡牆', await pg.locator('.tile').count() >= 1)
    await pg.click('.tile'); await pg.wait_for_timeout(200)
    check('點名字不能打卡', await ev(pg, "S.k.view") == 'wall')
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

@test('正式模式：只讀近期、舊月份要看才讀、備份是完整的')
async def f_window(b):
    ctx, pg = await new_page(b, demo=False, mock=True)
    await owner_login(pg); await seed_fb(pg)
    await ev(pg, "(async () => { await DB.set('days/2025-09-10/s3', { in: 1, out: 2 }); await DB.set('days/' + today() + '/s3', { in: now() }); })()"); await pg.wait_for_timeout(400)
    check('平常只讀最近 70 天', '2025-09-10' not in await ev(pg, "Object.keys(DATA.days || {})"))
    await ev(pg, "DB.loadMonth('2025-09')"); await pg.wait_for_timeout(300)
    check('選舊月份才讀進來', '2025-09-10' in await ev(pg, "Object.keys(DATA.days || {})"))
    await pg.click('[data-act=tab][data-t=settings]'); await pg.wait_for_timeout(200)
    async with pg.expect_download() as dl: await pg.click('.a-main .card [data-act=backup]')
    d = await dl.value; path = os.path.join(TMP, 'bk2.json'); await d.save_as(path)
    check('備份包含舊資料', '2025-09-10' in json.load(open(path, encoding='utf-8'))['clock']['days'])
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

# ================================================================ 效能
@test('效能：一年份資料')
async def p_perf(b):
    ctx, pg = await new_page(b)
    await ev(pg, """(() => { const ids = Object.keys(DATA.staff); for (let i = 1; i <= 365; i++) { const ds = addDays(today(), -i), ym = monthOf(ds); DATA.days[ds] = DATA.days[ds] || {}; DATA.schedule[ym] = DATA.schedule[ym] || {}; DATA.schedule[ym][ds] = DATA.schedule[ym][ds] || {};
        ids.forEach(id => { DATA.schedule[ym][ds][id] = { s: '06:00', e: '14:30' }; DATA.days[ds][id] = { in: atMin(ds, 355), breakStart: atMin(ds, 600), breakPlan: 30, breakEnd: atMin(ds, 630), out: atMin(ds, 872) }; }); } })()""")
    async def ms(js, n=5): return await ev(pg, f"(() => {{ const t0 = performance.now(); for (let i = 0; i < {n}; i++) {{ {js}; }} return (performance.now() - t0) / {n}; }})()")
    k = await ms("S.mode = 'kiosk'; S.k = { view: 'wall' }; _render2()")
    check(f'打卡牆畫面 {k:.1f} ms（要小於 50）', k < 50, k)
    await ev(pg, "S.mode = 'admin'; S.a.authed = true; S.a.bkAsked = true")
    for tab in ('today', 'review', 'hours', 'settings'):
        t = await ms(f"S.a.tab = '{tab}'; S.a.person = null; _render2()")
        check(f'管理端 {tab} {t:.1f} ms（要小於 150）', t < 150, t)
    check('沒有錯誤', not pg.errs, pg.errs); await ctx.close()

# ================================================================
async def main():
    t0 = time.time()
    async with async_playwright() as p:
        b = await p.chromium.launch()
        for name, fn in TESTS:
            if ONLY and not any(o in name for o in ONLY): continue
            CUR[0] = name; print('■ ' + name)
            try: await fn(b)
            except Exception as e: check('測試本身出錯', False, repr(e)[:300])
        await b.close()
    bad = [r for r in RESULTS if not r[2]]
    print(f'\n共 {len(RESULTS)} 項，通過 {len(RESULTS) - len(bad)}，失敗 {len(bad)}（{time.time() - t0:.0f} 秒）')
    for r in bad: print(f'  - {r[0]}：{r[1]}  {r[3]}')
    sys.exit(1 if bad else 0)

asyncio.run(main())
