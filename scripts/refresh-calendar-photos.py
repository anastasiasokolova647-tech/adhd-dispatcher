"""Replace only reviewed calendar illustration dates with licensed Commons photos."""
import argparse
import calendar
import hashlib
import html
import io
import json
import re
import time
from pathlib import Path
from urllib.parse import unquote, urlparse
import requests
from PIL import Image, ImageOps

ROOT = Path('public/backgrounds/calendar')
# Reviewed existing illustrations worth retaining. 03-04 matches the supplied example.
ART = set("""01-02 01-05 01-13 01-15 01-26
02-05 02-22 02-25 02-29
03-04 03-13 03-17 03-21 03-27
04-10 04-24
05-11 05-21
06-21 06-24
07-14 07-24
08-04 08-21 08-28
09-03 09-16 09-20
10-19 10-24
11-03 11-14 11-23""".split())
PHOTO = {'06-07'} | {f'12-{d:02}' for d in range(1,32)}
KEEP = ART | PHOTO
DATES = [f'{m:02}-{d:02}' for m in range(1,13) for d in range(1,calendar.monthrange(2024,m)[1]+1)]
# Different themes within each season, rather than a single repetitive mountain scene.
CATEGORIES = {
    'Winter': ['Winter landscapes in Austria','Winter riverscapes','Winter landscapes in Finland','Winter landscapes in Poland','Winter landscapes in Switzerland','Winter landscapes in Norway','Winter landscapes in France','Snow-covered trees','Snow-covered mountains','Forests in winter','Winter landscapes in Germany','Winter landscapes in Ukraine','Winter landscapes in Canada','Winter landscapes in Sweden'],
    'Spring': ['Spring riverscapes','Spring landscapes in Germany','Spring landscapes in Poland','Spring landscapes in Austria','Spring landscapes in Switzerland','Spring landscapes in Ukraine','Spring landscapes in France','Spring landscapes in the United Kingdom','Forests in spring','Cherry blossom landscapes','Flowering meadows','Spring landscapes in Japan','Spring landscapes in the Czech Republic'],
    'Summer': ['Summer riverscapes','Summer landscapes in Austria','Summer landscapes in Switzerland','Summer landscapes in Germany','Summer landscapes in Norway','Summer landscapes in Poland','Summer landscapes in Ukraine','Summer landscapes in France','Summer landscapes in the United Kingdom','Forests in summer','Featured pictures of lakes','Featured pictures of landscapes','Featured pictures of mountains','Featured pictures of waterfalls'],
    'Autumn': ['Autumn landscapes in Finland','Indian summer in Poland','Autumn landscapes in Germany','Autumn landscapes in Austria','Autumn landscapes in Switzerland','Autumn landscapes in Ukraine','Autumn landscapes in France','Autumn landscapes in Canada','Autumn landscapes in the United Kingdom','Autumn riverscapes','Autumn foliage','Forests in autumn','Autumn landscapes in Japan','Autumn landscapes in Sweden'],
}
QUALITY_CATS = ['Featured pictures of landscapes','Featured pictures of lakes','Featured pictures of mountains','Quality images of forests','Quality images of mountains','Quality images of valleys',
    *[f'Quality images of landscapes in {c}' for c in ('Austria','Switzerland','Germany','Poland','Czech Republic','France','United Kingdom','Norway','Finland','Sweden','Canada','Iceland','Ukraine','Japan','United States')],
    'Quality images of Lindulovskaja grove','Quality images of lakes','Quality images of waterfalls','Featured pictures of waterfalls']
SEASON_PATTERNS = {
    'Winter': r'\b(winter|snow|snowy|snowfall|frost|frosty|wintry|frozen|neige|schnee|hiver|winterlandschaft|зима|зимовий|winterlich)\b',
    'Spring': r'\b(spring|blossoms?|flowering|printemps|frühling|fruehling|весна|весняний|sakura)\b',
    'Summer': r'\b(summer|midsummer|summertime|sommer|été|літо|літній)\b',
    'Autumn': r'\b(autumn|fall foliage|autumnal|herbst|automne|осінь|осінній|indian summer)\b',
}
NATURE = re.compile(r'mountain|landscape|forest|woods?|lake|river|waterfall|meadow|valley|hills?|countryside|sunset|sunrise|seaside|coast|snow|frost|alps|berg|wald|see|tal|fluss|landschaft|forêt|lac|montagne|rivière|озер|ліс|гір|гори|річк|луг|долин|пейзаж',re.I)
BAD = re.compile(r'\b(?:illustration|painting|drawing|engraving|lithograph|watercolor|watercolour|oil on canvas|digital art|ai.generated|artificial intelligence|midjourney|stable diffusion|dall.e|screenshot|map|diagram|logo|poster|selfie|portrait|collage|sculpture|statue|museum|photograph of (?:a |the )?(?:painting|artwork))\b',re.I)
TITLE_BAD = re.compile(r'\b(?:people|person|man|woman|child|tourist|group photo|car|train|bus|airplane|aircraft|street|stadium|church|cemetery|construction|factory|building interior|sign|flag|road traffic|parking|city centre|city center|concert|event|duck|ducks|shoveler|merganser|gadwall|mallard|goose|geese|swan|bird|birds|wildlife refuge|seedling|seedlings|satellite|modis|nasa|aerial|drone|helicopter|map|lccn|archive|historic photograph|stamp|taxidermy|insect|butterfly|cat|dog|cow|horse|deer|animal|animals|mushroom|macro|close.up|specimen|ski race|skiing|skiing competition|burning|ruins?|industrial|cityscape|district|boulevard|seabirds|paddler|walker|castle|fire|flooding|city|urban|station|tower|polytech|campus|market|dirt road|ice road)\b',re.I)
LICENSES = re.compile(r'^(?:CC BY(?:-SA)? [1-4]\.0|CC0(?: 1\.0)?|Public domain|PDM(?: 1\.0)?)$',re.I)
SESSION = requests.Session()
SESSION.headers.update({'User-Agent':'ChasDliaSebeCalendar/1.0 (seasonal photo selection; https://github.com/anastasiasokolova647-tech/adhd-dispatcher)'})
LAST_REQUEST = 0.0

def clean(value):
    return html.unescape(re.sub(r'<[^>]+>', ' ', str(value or ''))).strip()

def request(url, **kwargs):
    global LAST_REQUEST
    for attempt in range(4):
        time.sleep(max(0, 0.75-(time.monotonic()-LAST_REQUEST)))
        LAST_REQUEST=time.monotonic()
        try:
            r=SESSION.get(url,timeout=(12,45),**kwargs)
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(60, int(r.headers.get('Retry-After','5')) if r.headers.get('Retry-After','').isdigit() else 5*(attempt+1)))
                continue
            r.raise_for_status()
            return r
        except requests.RequestException:
            if attempt==3: raise
            time.sleep(3*(attempt+1))
    raise RuntimeError(f'Request failed: {url}')

def meta(info,key):
    return clean(info.get('extmetadata',{}).get(key,{}).get('value',''))

def candidate(page):
    i=(page.get('imageinfo') or [{}])[0]
    title=page.get('title','')
    w,h=i.get('width',0),i.get('height',0)
    if i.get('mime') != 'image/jpeg' or w<1400 or h<800 or not 1.28<=w/h<=3.0:
        return None
    description=meta(i,'ImageDescription')
    cats=meta(i,'Categories')
    if BAD.search(title+' '+description+' '+cats) or TITLE_BAD.search(title):
        return None
    lic=meta(i,'LicenseShortName')
    author=meta(i,'Artist') or meta(i,'Credit')
    if not LICENSES.fullmatch(lic) or not author or not i.get('descriptionurl'):
        return None
    lic_url=meta(i,'LicenseUrl').replace('http://creativecommons.org/','https://creativecommons.org/',1)
    if lic.upper().startswith(('CC BY','CC0')) and not lic_url.startswith('https://creativecommons.org/'):
        return None
    if lic_url and not lic_url.startswith('https://creativecommons.org/'):
        lic_url=''
    restrictions=meta(i,'Restrictions')
    if restrictions and restrictions.lower() not in ('none','no restrictions'):
        return None
    # Prefer cameras/photographic categories, not JPEG reproductions of artworks.
    keys={x.get('name','').lower() for x in i.get('metadata',[]) if isinstance(x,dict)}
    camera=bool(keys & {'model','datetimeoriginal','exposuretime','fnumber','isospeedratings'})
    photo_category=bool(re.search(r'photograph|quality images|featured pictures|taken with|nature photography',cats,re.I))
    if not (camera or photo_category):
        return None
    thumb=i.get('thumburl') or i.get('url')
    if urlparse(thumb or '').hostname!='upload.wikimedia.org' or not thumb.startswith('https://'):
        return None
    if not i['descriptionurl'].startswith('https://commons.wikimedia.org/'):
        return None
    quality=bool(re.search(r'quality images|featured pictures',cats,re.I))
    season_text=title+' '+description+' '+cats
    capture=next((str(x.get('value','')) for x in i.get('metadata',[]) if isinstance(x,dict) and x.get('name','').lower()=='datetimeoriginal'),'')
    match=re.search(r'(?:19|20)\d{2}[:-](\d{2})[:-]\d{2}',capture)
    captured_month=int(match.group(1)) if match and 1<=int(match.group(1))<=12 else None
    return dict(title=title,url=thumb,source=i['descriptionurl'],author=author,license=lic,
                license_url=lic_url,sha1=i.get('sha1',''),season_text=season_text,captured_month=captured_month,quality=quality,score=(8 if quality else 0)+(4 if camera else 0)+min(3,w/2000))

API='https://commons.wikimedia.org/w/api.php'
CONTINUATION={}
EXHAUSTED=set()
EXCLUDE_CATEGORY=re.compile(r'painting|print|artwork|drawing|stamp|map|people|portrait|animals|birds|sports|transport|railway|street|architecture|cityscape|urban|leafless trees|unidentified locations|vineyards|by artist|by year|by month',re.I)

def category_tree(season):
    parent=f'{season} landscapes by country'
    try:
        data=request(API,params=dict(action='query',format='json',formatversion=2,list='categorymembers',
            cmtitle='Category:'+parent,cmtype='subcat',cmlimit=100)).json()
        extra=[p['title'].removeprefix('Category:') for p in data.get('query',{}).get('categorymembers',[])]
    except Exception:
        extra=[]
    return list(dict.fromkeys(QUALITY_CATS+CATEGORIES[season]+extra+[f'{season} landscapes']))

def category_page(category):
    if category in EXHAUSTED: return [], []
    params=dict(action='query',format='json',formatversion=2,generator='categorymembers',
        gcmtitle='Category:'+category,gcmtype='file|subcat',gcmlimit=45,
        prop='imageinfo',iiprop='url|size|mime|sha1|metadata|extmetadata',iiurlwidth=1920,
        iiextmetadatafilter='Artist|Credit|LicenseShortName|LicenseUrl|ImageDescription|Categories|Restrictions')
    params.update(CONTINUATION.get(category,{}))
    data=request(API,params=params).json()
    if 'error' in data: raise RuntimeError(str(data['error']))
    if 'continue' in data: CONTINUATION[category]=data['continue']
    else: EXHAUSTED.add(category)
    pages=data.get('query',{}).get('pages',[])
    found=[candidate(p) for p in pages if p.get('ns')==6]
    sub=[p['title'].removeprefix('Category:') for p in pages if p.get('ns')==14 and not EXCLUDE_CATEGORY.search(p['title'])]
    return sorted((c for c in found if c),key=lambda c:c['score'],reverse=True),sub

def season_for(month):
    return 'Winter' if month<=2 or month==12 else 'Spring' if month<=5 else 'Summer' if month<=8 else 'Autumn'

def season_fit(c, season, category):
    text=c['season_text']
    explicit={name for name,pattern in SEASON_PATTERNS.items() if re.search(pattern,text,re.I)}
    if explicit and season not in explicit: return False
    if season in explicit: return True
    if re.search(SEASON_PATTERNS[season],category,re.I): return bool(NATURE.search(text))
    if c['captured_month'] and season_for(c['captured_month'])==season and season!='Winter': return True
    return False

def series_key(title):
    t=re.sub(r'\.(?:jpg|jpeg)$','',title,flags=re.I)
    t=re.sub(r'\([^)]*\d[^)]*\)','',t)
    t=re.sub(r'\b\d+\b','',t)
    return re.sub(r'[^\w]+',' ',t.lower()).strip()

def encode(data):
    with Image.open(io.BytesIO(data)) as original:
        original.load()
        im=ImageOps.exif_transpose(original).convert('RGB')
        if im.width<1200 or im.height<675: raise ValueError('Insufficient download resolution')
        out=ImageOps.fit(im,(1920,1080),method=Image.Resampling.LANCZOS)
        small=ImageOps.fit(im,(560,320),method=Image.Resampling.LANCZOS)
        images=[]
        for img,quality in [(out,86),(small,80)]:
            b=io.BytesIO()
            img.save(b,'WEBP',quality=quality,method=5)
            if len(b.getvalue())>800000: raise ValueError('Unexpected image size')
            images.append(b.getvalue())
        # Exact duplicate or near duplicate same image despite different source names.
        v=im.resize((9,8)).convert('L')
        a=list(v.getdata())
        dhash=sum((a[y*9+x]>a[y*9+x+1])<<(y*8+x) for y in range(8) for x in range(8))
        return images,dhash

def dhash_file(path):
    with Image.open(path) as im:
        a=list(im.resize((9,8)).convert('L').getdata())
    return sum((a[y*9+x]>a[y*9+x+1])<<(y*8+x) for y in range(8) for x in range(8))

def write_credits(existing, records):
    esc=lambda s:html.escape(str(s),quote=True)
    append=['<section id="photo-refresh-2027"><h2>Фотографії календаря · оновлення 2027</h2><p>Фотографії з Wikimedia Commons; кадровано та зменшено для фонів. Ліцензії оригіналів збережені.</p>']
    for month in range(1,12):
        items=[(date,c) for date,c in records.items() if int(date[:2])==month]
        if not items: continue
        append.append(f'<h3>{month:02}</h3><ul>')
        for date,c in items:
            license_text=f'<a href="{esc(c["license_url"])}">{esc(c["license"])}</a>' if c["license_url"] else esc(c["license"])
            append.append(f'<li><strong>{date}</strong> · {esc(c["author"])} · <a href="{esc(c["source"])}">{esc(c["title"])}</a> · {license_text}.</li>')
        append.append('</ul>')
    append.append('</section>')
    replacement='\n'.join(append)
    if '</body>' in existing: return existing.replace('</body>',replacement+'\n</body>',1)
    if '</html>' in existing: return existing.replace('</html>',replacement+'\n</html>',1)
    return existing+'\n'+replacement+'\n'

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--self-test',action='store_true')
    args=parser.parse_args()
    targets=[d for d in DATES if d not in KEEP]
    assert len(DATES)==366 and {'01-13','01-15','01-26','02-29','03-04'}<=KEEP
    if args.self_test:
        print(f'{len(KEEP)} preserved, {len(targets)} replacement dates')
        return
    original={d+s:hashlib.sha256((ROOT/(d+s+'.webp')).read_bytes()).hexdigest() for d in KEEP for s in ('','-small')}
    existing=(ROOT/'photo-credits.html').read_text(encoding='utf-8')
    existing=re.sub(r'<section id="photo-refresh-2027">.*?</section>','',existing,flags=re.S)
    checkpoint=ROOT/'photo-refresh-2027.json'
    records=json.loads(checkpoint.read_text(encoding='utf-8')).get('replaced',{}) if checkpoint.exists() else {}
    assert set(records)<=set(targets)
    used={unquote(x).replace('_',' ').lower() for x in re.findall(r'/wiki/(File:[^"<>]+)',existing)}
    used.update(c['title'].replace('_',' ').lower() for c in records.values())
    hashes={c['sha1'] for c in records.values() if c.get('sha1')}
    visual=[dhash_file(ROOT/(d+'.webp')) for d in PHOTO|set(records)]
    used_series={series_key(c['title']) for c in records.values()}
    pools={}
    roots={}
    page_counts={}
    # Broad, curated categories bypass overloaded full-text search. Round-robin for variety.
    deadline=time.monotonic()+35*60
    for date in targets:
        if time.monotonic()>deadline: break
        if date in records: continue
        month,day=map(int,date.split('-'))
        season=season_for(month)
        if season not in roots:
            roots[season]=category_tree(season)
        themes=roots[season]
        got=False
        for turn in range(150):
            if time.monotonic()>deadline: break
            q=themes[(day-1+turn)%len(themes)]
            pool=pools.setdefault(q,[])
            if not any(season_fit(c,season,q) for c in pool) and q not in EXHAUSTED and page_counts.get(q,0)<12:
                try:
                    found,sub=category_page(q)
                    pool.extend(found)
                    for subcat in sub:
                        if subcat not in themes and len(themes)<120: themes.append(subcat)
                except Exception as e:
                    print(f'Category unavailable: {q}: {e}',flush=True)
                page_counts[q]=page_counts.get(q,0)+1
            eligible=[c for c in pool if season_fit(c,season,q) and (c['quality'] or q.startswith(('Quality images','Featured pictures')) or NATURE.search(c['title']))]
            while eligible:
                c=eligible.pop(0)
                pool.remove(c)
                key=c['title'].replace('_',' ').lower()
                series=series_key(c['title'])
                if key in used or series in used_series or (c['sha1'] and c['sha1'] in hashes): continue
                try:
                    r=request(c['url'],stream=True)
                    with r:
                        data=bytearray()
                        for chunk in r.iter_content(65536):
                            data.extend(chunk)
                            if len(data)>30_000_000: raise ValueError('Image download too large')
                    imgs,dhash=encode(bytes(data))
                    if any((dhash^v).bit_count()<6 for v in visual): continue
                except Exception as e:
                    print(f'Skipped {c["title"]}: {e}',flush=True)
                    continue
                used.add(key); used_series.add(series); hashes.add(c['sha1']); visual.append(dhash)
                for suffix,img in zip(('','-small'),imgs):
                    (ROOT/(date+suffix+'.webp')).write_bytes(img)
                records[date]={k:v for k,v in c.items() if k not in ('url','score','season_text','captured_month','quality')}
                print(f'{date}: {c["title"]} ({c["license"]}) via {q}',flush=True)
                got=True
                break
            if got: break
        if not got:
            print(f'Unfilled {date}: original retained for next pass',flush=True)
        # Save explicit progress after each day so a partial run is recoverable.
        checkpoint.write_text(json.dumps({'preserved_illustrations':sorted(ART),'preserved_photos':sorted(PHOTO),'replaced':records,'unfilled':[d for d in targets if d not in records]},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    assert set(records)<=set(targets)
    for k,v in original.items():
        assert hashlib.sha256((ROOT/(k+'.webp')).read_bytes()).hexdigest()==v, f'Protected image changed: {k}'
    for suffix in ('','-small'):
        assert len({hashlib.sha256((ROOT/(d+suffix+'.webp')).read_bytes()).digest() for d in DATES})==366
        for d in records:
            with Image.open(ROOT/(d+suffix+'.webp')) as im:
                im.verify()
    (ROOT/'photo-credits.html').write_text(write_credits(existing,records),encoding='utf-8')
    (ROOT/'photo-refresh-2027.json').write_text(json.dumps({'preserved_illustrations':sorted(ART),'preserved_photos':sorted(PHOTO),'replaced':records,'unfilled':[d for d in targets if d not in records]},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'Validated {len(records)} replacement photos; {len(targets)-len(records)} unfilled; {len(KEEP)} protected dates. Review branch only.',flush=True)

if __name__=='__main__': main()
