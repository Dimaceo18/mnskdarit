import os, asyncio, logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

# Conservative local caps, not provider tariff guarantees.
PROVIDERS = [('serper','SERPER_API_KEY',2000,True),('tavily','TAVILY_API_KEY',800,False),('exa','EXA_API_KEY',500,False),('ddgs',None,300,False)]

def period(name, lifetime):
    return 'lifetime' if lifetime else datetime.now(ZoneInfo('Europe/Minsk')).strftime('%Y-%m')

def enabled(key):
    return bool(os.getenv(key)) if key else os.getenv('ENABLE_DDGS','1')=='1'

async def init(pool):
    await pool.execute('CREATE TABLE IF NOT EXISTS search_usage(provider TEXT, period TEXT, used INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(provider,period))')

async def reserve(pool,name,p,cap):
    return await pool.fetchval('''INSERT INTO search_usage(provider,period,used) VALUES($1,$2,1) ON CONFLICT(provider,period) DO UPDATE SET used=search_usage.used+1 WHERE search_usage.used<$3 RETURNING used''',name,p,cap) if cap>0 else None

async def fetch(s,name,key,q,days=3):
    if name=='ddgs':
        from ddgs import DDGS
        rows=await asyncio.to_thread(lambda: list(DDGS(timeout=15).text(q,max_results=10,timelimit='d' if days<=1 else 'w')))
        return [dict(title=x.get('title',''),url=x.get('href',''),snippet=x.get('body',''),published=x.get('date')) for x in rows]
    if name=='serper':
        url='https://google.serper.dev/search'; headers={'X-API-KEY':key}; payload={'q':q,'gl':'by','hl':'ru','num':10,'tbs':('qdr:h4' if days<1 else 'qdr:d'+str(int(days)))}
    elif name=='tavily':
        url='https://api.tavily.com/search'; headers={'Authorization':'Bearer '+key}; payload={'query':q,'search_depth':'basic','max_results':10,'time_range':'day' if days<=1 else 'week','include_answer':False,'include_raw_content':False}
    else:
        url='https://api.exa.ai/search'; headers={'x-api-key':key}; payload={'query':q,'type':'keyword','numResults':10,'startPublishedDate':(datetime.now(timezone.utc)-timedelta(days=days)).isoformat()}
    async with s.post(url,headers=headers,json=payload) as r:
        r.raise_for_status(); data=await r.json()
    rows=data.get('organic' if name=='serper' else 'results',[])
    return [dict(title=x.get('title') or '',url=x.get('link' if name=='serper' else 'url') or '',snippet=x.get('snippet' if name=='serper' else 'content') or x.get('text') or '',published=x.get('publishedDate') or x.get('published_date') or x.get('date')) for x in rows]

def clean(rows):
    out=[]; seen=set()
    for x in rows:
        u=x['url']; host=(urlparse(u).hostname or '').lower()
        if not host or urlparse(u).scheme not in ('http','https') or 'citydog' in host or host=='afisha.tut.by' or host.endswith('.afisha.tut.by') or u in seen: continue
        seen.add(u); out.append(x)
    return out

async def search(s,pool,q,days=3):
    # Rotate first provider by query; fall back on empty results or errors.
    available=[p for p in PROVIDERS if enabled(p[1])]
    if not available: raise RuntimeError('No search providers configured')
    offset=sum(q.encode())%len(available)
    successful=False
    for name,key,default,lifetime in available[offset:]+available[:offset]:
        cap=int(os.getenv(name.upper()+'_LIMIT',str(default)))
        if not await reserve(pool,name,period(name,lifetime),cap): continue
        try:
            rows=clean(await fetch(s,name,os.getenv(key) if key else None,q,days)); successful=True
            if rows: return rows
        except Exception as e:
            logging.warning('Provider %s failed: %s',name,type(e).__name__)
    if successful: return []
    raise RuntimeError('All providers unavailable or local caps exhausted')

async def stats(pool):
    lines=['📊 Поисковые API (локальный счётчик попыток)']
    for name,key,default,lifetime in PROVIDERS:
        cap=int(os.getenv(name.upper()+'_LIMIT',str(default)))
        used=await pool.fetchval('SELECT used FROM search_usage WHERE provider=$1 AND period=$2',name,period(name,lifetime)) or 0
        lines.append(f'{name}: {used}/{cap} · '+('включён' if enabled(key) else 'выключен')+(' · общий лимит' if lifetime else ' · месяц'))
    return '\n'.join(lines)
