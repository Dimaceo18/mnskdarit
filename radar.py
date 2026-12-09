import asyncio, logging, re, json
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin,urlparse
from lxml import html, etree
SITES='minsknews.by times.by blizko.by mlyn.by officelife.media newgrodno.by realt.by kvitki.by ticketpro.by smartpress.by relax.by 24afisha.by koko.by slivki.by www.holiday.by'.split()
CHANNELS='mlynby minsk_gl belaskidki povodminsk tochkaby Minsk_vteme timesbel onlinerby minsk_kuda kuponby skidyby ontnews minsknews_by koko_by minska4ch minsk_vesti'.split()
def date(s):
    try:
        d=datetime.fromisoformat(str(s).replace('Z','+00:00')); return d if d.tzinfo else d.replace(tzinfo=timezone(timedelta(hours=3)))
    except (ValueError,TypeError): return None
def fresh(s,days):
    d=date(s); now=datetime.now(timezone.utc); return bool(d and now-timedelta(days=days)<=d<=now+timedelta(minutes=10))
async def get(s,u):
    async with s.get(u,timeout=20) as r:
        r.raise_for_status(); return await r.text(errors='replace')
async def telegram(s,channel,days=3):
    root=html.fromstring(await get(s,'https://t.me/s/'+channel)); out=[]
    for node in root.xpath('//div[contains(@class,"tgme_widget_message ")]'):
        dates=node.xpath('.//time/@datetime'); urls=node.xpath('.//a[contains(@class,"tgme_widget_message_date")]/@href'); body=node.xpath('.//div[contains(@class,"tgme_widget_message_text")]')
        if dates and urls and body and fresh(dates[0],days):
            out.append(dict(url=urls[0],title=channel,snippet=body[0].text_content()[:4000],published=dates[0]))
    return out
async def website(s,host,days=2):
    base='https://'+host+'/'; root=html.fromstring(await get(s,base)); links=[]
    for a in root.xpath('//a[@href]'):
        u=urljoin(base,a.get('href')).split('#')[0]; p=urlparse(u)
        if p.hostname and p.hostname.removeprefix('www.')==host.removeprefix('www.') and len(p.path.strip('/'))>12 and u not in links: links.append(u)
    out=[]
    for u in links[:20]:
        try:
            r=html.fromstring(await get(s,u)); ds=r.xpath('//meta[@property="article:published_time"]/@content | //meta[@itemprop="datePublished"]/@content | //*[@itemprop="datePublished"]/@datetime')
            if not ds:
                for raw in r.xpath('//script[@type="application/ld+json"]/text()'):
                    ds+=re.findall(r'"datePublished"\s*:\s*"([^"]+)"',raw)
            if not ds or not fresh(ds[0],days): continue
            title=' '.join(r.xpath('//h1//text()') or r.xpath('//title/text()')); body=' '.join(r.xpath('//article//p//text()') or r.xpath('//main//p//text()') or r.xpath('//meta[@name="description"]/@content'))
            out.append(dict(url=u,title=title,snippet=body[:5000],published=ds[0]))
        except Exception as e: logging.info('Article unavailable %s: %s',u,type(e).__name__)
    return out
