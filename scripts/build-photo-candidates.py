"""Collect licensed contact-sheet candidates, not deployable calendar assets."""
import io
import json
import re
import hashlib
from pathlib import Path
from collections import Counter
import runpy
from PIL import Image, ImageOps

mod=runpy.run_path('scripts/refresh-calendar-photos.py')
candidate=mod['candidate']; request=mod['request']; API=mod['API']; series_key=mod['series_key']
ROOT=Path('photo-candidates'); ROOT.mkdir(exist_ok=True)
manifest=ROOT/'manifest.json'
records=json.loads(manifest.read_text()) if manifest.exists() else {}
used={x['title'] for x in records.values()}
series={series_key(x['title']) for x in records.values()}
base=json.loads(Path('public/backgrounds/calendar/photo-refresh-2027.json').read_text())
used.update(x['title'] for x in base['replaced'].values())
used.update(x['title'] for x in base.get('preserved_photo_records',{}).values())
authors=Counter(x['author'] for x in records.values())
sources=Counter(x['category'] for x in records.values())
CATEGORY_GROUPS={
 'winter':['Quality images of Lindulovskaja grove','Winter landscapes in Austria','Winter landscapes in Finland','Winter landscapes in Switzerland','Winter landscapes in Norway','Winter landscapes in Sweden','Winter riverscapes','Forests in winter','Snow-covered mountains','Snowy landscapes in Finland','Forests in Norway in winter','Snowy landscapes in Sweden','Forests in Finland in winter','Winter landscapes in Slovakia'],
 'spring':['Spring riverscapes','Spring landscapes in Switzerland','Spring landscapes in Austria','Spring landscapes in Ukraine','Forests in spring','Forests in the United Kingdom in spring','Forests in Ukraine in spring','Spring landscapes in Poland','Flowering meadows','Cherry blossoms in Japan','Spring landscapes in Germany','Forests in Slovakia in spring','Spring landscapes in France'],
 'summer':['Featured pictures of lakes','Featured pictures of waterfalls','Featured pictures of mountains','Quality images of forests','Quality images of valleys','Summer riverscapes','Summer landscapes in Austria','Summer landscapes in Switzerland','Summer landscapes in Norway','Summer landscapes in Ukraine','Quality images of lakes'],
 'autumn':['Autumn landscapes in Finland','Autumn landscapes in Austria','Autumn landscapes in Switzerland','Autumn landscapes in Germany','Autumn landscapes in Poland','Indian summer in Poland','Autumn landscapes in Ukraine','Autumn landscapes in Canada','Autumn riverscapes','Forests in autumn','Autumn foliage','Autumn landscapes in Japan'],
 'general':['Featured pictures of landscapes','Featured pictures of the Alps','Featured pictures of the Alps in Switzerland','Featured pictures of the Alps in Trentino-South Tyrol','Quality images of landscapes in Austria','Quality images of landscapes in Switzerland','Quality images of landscapes in Germany','Quality images of landscapes in Poland','Quality images of landscapes in the United Kingdom','Quality images of landscapes in the Czech Republic','Quality images of mountains','Quality images of landscapes in Canada','Quality images of national parks','Featured pictures of twilights']
}
TARGET={'winter':85,'spring':100,'summer':100,'autumn':100,'general':180}
def save():
 manifest.write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
def dhash(img):
 a=list(img.resize((9,8)).convert('L').getdata())
 return sum((a[y*9+x]>a[y*9+x+1])<<(y*8+x) for y in range(8) for x in range(8))
visual=[dhash(Image.open(ROOT/f'{i}.webp')) for i in records]
for group,cats in CATEGORY_GROUPS.items():
 n=sum(x['group']==group for x in records.values())
 for cat in cats:
  if n>=TARGET[group]: break
  cont={}
  for page in range(5):
   if n>=TARGET[group] or sources[cat]>=22: break
   params=dict(action='query',format='json',formatversion=2,generator='categorymembers',
    gcmtitle='Category:'+cat,gcmtype='file',gcmlimit=45,prop='imageinfo',
    iiprop='url|size|mime|sha1|metadata|extmetadata',iiurlwidth=640,
    iiextmetadatafilter='Artist|Credit|LicenseShortName|LicenseUrl|ImageDescription|Categories|Restrictions')
   params.update(cont)
   try:
    data=request(API,params=params).json()
    if 'error' in data: raise RuntimeError(data['error'])
   except Exception as e:
    print('Category skipped:',cat,e,flush=True);break
   cont=data.get('continue',{})
   cs=[candidate(p) for p in data.get('query',{}).get('pages',[])]
   for c in sorted((x for x in cs if x),key=lambda x:x['score'],reverse=True):
    if n>=TARGET[group] or sources[cat]>=22: break
    if c['title'] in used or series_key(c['title']) in series or authors[c['author']]>=12: continue
    try:
     with request(c['url'],stream=True) as resp:
      buf=bytearray()
      for chunk in resp.iter_content(65536):
       buf.extend(chunk)
       if len(buf)>8_000_000: raise ValueError('Candidate too large')
     with Image.open(io.BytesIO(buf)) as pic:
      pic=ImageOps.exif_transpose(pic).convert('RGB')
      if pic.width<480: continue
      pic=ImageOps.fit(pic,(560,320),method=Image.Resampling.LANCZOS)
      v=dhash(pic)
      if any((v^x).bit_count()<6 for x in visual): continue
      k=hashlib.sha256(c['title'].encode()).hexdigest()[:16]
      pic.save(ROOT/f'{k}.webp','WEBP',quality=78)
    except Exception as e:
     print('Skipped',c['title'],e,flush=True);continue
    records[k]={key:c[key] for key in ('title','source','author','license','license_url','sha1')}
    records[k].update(group=group,category=cat)
    used.add(c['title']);series.add(series_key(c['title']));visual.append(v);authors[c['author']]+=1;sources[cat]+=1;n+=1
    print(group,n,k,c['title'],flush=True)
   save()
   if not cont: break
save()
print('Candidates:',len(records),'group counts:',dict(Counter(x['group'] for x in records.values())),flush=True)
