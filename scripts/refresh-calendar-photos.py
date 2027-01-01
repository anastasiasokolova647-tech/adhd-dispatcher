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
QUERIES = {
1: ['snow covered forest winter','snow mountains winter lake','winter village snow landscape','winter river ice landscape','winter sunrise snow landscape','snowy fir trees mountains'],
2: ['winter mountain snow landscape','frost forest winter landscape','frozen lake winter sunset','snow covered countryside winter','winter stream snow','winter mountain cabin snow'],
3: ['early spring snowmelt mountain landscape','snowdrops woodland spring','spring river valley landscape','march fog forest landscape','early spring meadow landscape','crocus mountain spring'],
4: ['spring cherry blossom landscape','spring woodland bluebells','spring mountain lake landscape','spring green river landscape','apple blossom orchard spring','spring forest waterfall'],
5: ['spring wildflowers meadow landscape','spring mountains green landscape','may woodland stream','spring lake reflection landscape','spring countryside rolling hills','spring flowering garden landscape'],
6: ['summer wildflower meadow mountains','summer alpine lake landscape','green forest waterfall','summer rolling hills countryside','summer river valley sunrise','summer mountain village landscape'],
7: ['summer mountain lake reflection','summer woodland river waterfall','summer meadow wildflowers','summer sunset lake landscape','summer coast cliffs landscape','summer green mountain valley'],
8: ['summer golden wheat fields landscape','summer lake sunset landscape','summer mountain wildflower landscape','summer forest stream','summer countryside hills sunset','summer coast sunset landscape'],
9: ['early autumn mountain lake landscape','september countryside landscape','autumn mist valley forest','autumn river landscape','autumn golden meadow','autumn mountains sunrise'],
10: ['autumn forest foliage landscape','autumn mountain lake reflection','autumn misty river landscape','autumn maple garden landscape','autumn hills golden trees','autumn woodland waterfall'],
11: ['late autumn misty forest landscape','november landscape bare trees','autumn lake fog landscape','late autumn hills landscape','autumn river bare trees','autumn first snow mountain landscape'],
}
BAD = re.compile(r'\b(?:illustration|painting|drawing|engraving|lithograph|watercolor|watercolour|oil on canvas|digital art|ai.generated|artificial intelligence|midjourney|stable diffusion|dall.e|screenshot|map|diagram|logo|poster|selfie|portrait|collage|sculpture|statue|museum|photograph of (?:a |the )?(?:painting|artwork))\b',re.I)
TITLE_BAD = re.compile(r'\b(?:people|person|man|woman|child|tourist|group photo|car|train|bus|airplane|aircraft|street|stadium|church|cemetery|construction|factory|building interior|sign|flag|road traffic|parking|city centre|city center|concert|event)\b',re.I)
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
    return dict(title=title,url=thumb,source=i['descriptionurl'],author=author,license=lic,
                license_url=lic_url,sha1=i.get('sha1',''),score=(8 if quality else 0)+(4 if camera else 0)+min(3,w/2000))

def search(query,offset=0):
    params=dict(action='query',format='json',formatversion=2,generator='search',
        gsrnamespace=6,gsrsearch=query+' filetype:bitmap',gsrlimit=35,gsroffset=offset,
        prop='imageinfo',iiprop='url|size|mime|sha1|metadata|extmetadata',iiurlwidth=1920,
        iiextmetadatafilter='Artist|Credit|LicenseShortName|LicenseUrl|ImageDescription|Categories|Restrictions')
    data=request('https://commons.wikimedia.org/w/api.php',params=params).json()
    if 'error' in data: raise RuntimeError(str(data['error']))
    found=[candidate(p) for p in data.get('query',{}).get('pages',[])]
    return sorted((c for c in found if c),key=lambda c:c['score'],reverse=True)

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
    used={unquote(x).replace('_',' ').lower() for x in re.findall(r'/wiki/(File:[^"<>]+)',existing)}
    hashes=set()
    visual=[dhash_file(ROOT/(d+'.webp')) for d in PHOTO]
    records={}
    pools={}
    offsets={}
    for date in targets:
        month,day=map(int,date.split('-'))
        themes=QUERIES[month]+(['winter landscape snow','winter forest snow','winter lake mountains'] if month<=2 else ['spring landscape','spring woodland','spring countryside'] if month<=5 else ['summer landscape','summer mountain lake','summer forest landscape'] if month<=8 else ['autumn landscape','autumn foliage forest','autumn lake landscape'])
        got=False
        for turn in range(len(themes)*3):
            q=themes[(day-1+turn)%len(themes)]
            pool=pools.setdefault(q,[])
            if not pool:
                offset=offsets.get(q,0)
                if offset>=140: continue
                try: pool.extend(search(q,offset))
                except Exception as e:
                    print(f'Search retry on another theme: {q}: {e}',flush=True)
                offsets[q]=offset+35
            while pool:
                c=pool.pop(0)
                key=c['title'].replace('_',' ').lower()
                if key in used or (c['sha1'] and c['sha1'] in hashes): continue
                try:
                    r=request(c['url'],stream=True)
                    with r:
                        data=bytearray()
                        for chunk in r.iter_content(65536):
                            data.extend(chunk)
                            if len(data)>30_000_000: raise ValueError('Image download too large')
                    imgs,dhash=encode(bytes(data))
                    if any((dhash^v).bit_count()<5 for v in visual): continue
                except Exception as e:
                    print(f'Skipped {c["title"]}: {e}',flush=True)
                    continue
                used.add(key); hashes.add(c['sha1']); visual.append(dhash)
                for suffix,img in zip(('','-small'),imgs):
                    (ROOT/(date+suffix+'.webp')).write_bytes(img)
                records[date]={k:v for k,v in c.items() if k not in ('url','score')}
                print(f'{date}: {c["title"]} ({c["license"]})',flush=True)
                got=True
                break
            if got: break
        if not got:
            raise RuntimeError(f'No verified suitable licensed photograph for {date}; no publication')
    assert set(records)==set(targets)
    for k,v in original.items():
        assert hashlib.sha256((ROOT/(k+'.webp')).read_bytes()).hexdigest()==v, f'Protected image changed: {k}'
    for suffix in ('','-small'):
        assert len({hashlib.sha256((ROOT/(d+suffix+'.webp')).read_bytes()).digest() for d in DATES})==366
        for d in targets:
            with Image.open(ROOT/(d+suffix+'.webp')) as im:
                im.verify()
    (ROOT/'photo-credits.html').write_text(write_credits(existing,records),encoding='utf-8')
    (ROOT/'photo-refresh-2027.json').write_text(json.dumps({'preserved_illustrations':sorted(ART),'preserved_photos':sorted(PHOTO),'replaced':records},ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'Validated {len(records)} replacement photos and {len(KEEP)} unchanged dates',flush=True)

if __name__=='__main__': main()
