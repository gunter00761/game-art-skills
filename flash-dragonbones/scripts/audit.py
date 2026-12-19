from pathlib import Path
from zipfile import ZipFile
import argparse, csv, json, struct, re, zlib, xml.etree.ElementTree as E
from io import BytesIO
def name(x):return x.tag.rsplit('}',1)[-1]
def fla(f):
 b=f.read_bytes();data={}
 for m in re.finditer(b'PK\x03\x04',b):
  i=m.start()
  ver,flag,method,_,_,crc,cs,us,fn,ex=struct.unpack_from('<5H3I2H',b,i+4)
  if method not in [0,8] or fn>400:continue
  j=i+30;n=b[j:j+fn].decode('utf8','replace');j+=fn+ex
  if not n.lower().endswith('.xml'):continue
  r=b[j:j+cs]
  if method==8:r=zlib.decompressobj(-15).decompress(r,33554432)
  if (zlib.crc32(r)&0xffffffff)!=crc:raise ValueError(n+' CRC')
  if not r.strip():continue
  a=E.fromstring(r)
  for e in a.iter():e.tag=name(e)
  data[n]=a
 return data
def simple(a):
 return [(e.get('index'),e.get('name'),e.get('labelType'))for e in a.iter('DOMFrame') if e.get('name')]

def png(b):
 if b[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('PNG signature')
 return struct.unpack('>II',b[16:24])
def inspect(f):
 with ZipFile(f) as z:
  if sum(x.file_size for x in z.infolist())>256*1024**2:raise ValueError('oversize')
  if z.testzip():raise ValueError('CRC')
  root=E.fromstring(z.read('skeleton.xml'))
  files={n:png(z.read(n)) for n in z.namelist() if n.endswith('.png')}
 flags=[];arms=[]
 fps=root.get('frameRate')
 if fps!='30':flags.append('XML frameRate='+str(fps)+' (expected 30)')
 data={};flapath=f.parent.parent/(f.stem+'.fla')
 if not flapath.exists():flapath=f.with_suffix('.fla')
 if flapath.exists():
  try:data=fla(flapath)
  except Exception as e:flags.append('FLA parse: '+str(e))
 doc=data.get('DOMDocument.xml')
 flash=doc.get('frameRate') if doc is not None else None
 if flash!='30':flags.append('FLA frameRate='+str(flash)+' (verify)')
 used=set()
 for arm in root.findall('armature'):
  n=arm.get('name');bones={e.get('name'):e.attrib for e in arm.findall('bone')}
  lib=next((v for v in data.values() if v.get('name')==n and simple(v)),None)
  labels=simple(lib) if lib is not None else []
  slots=[];actions=[];start=0
  if data and not labels:flags.append(n+' no matching labelled symbol')
  for s in arm.findall('skin/slot'):
   sn=s.get('name')
   if s.get('parent') not in bones:flags.append(sn+' no parent')
   for d in s.findall('display'):
    dn=d.get('name');fn='texture/'+dn+'.png';used.add(fn)
    size=files.get(fn);t=d.find('transform');info=t.attrib if t is not None else {}
    if not size:flags.append('missing or nested: '+fn)
    delta=None
    if size and all(float(info.get(k,v))==v for k,v in [('skX',0),('skY',0),('scX',1),('scY',1)]):
     delta=[round(float(info.get(k,0))+dim/2-float(info.get(pk,0)),4) for dim,k,pk in zip(size,'xy',('pX','pY'))]
     if any(abs(x)>.1 for x in delta):flags.append(sn+' center? '+str(delta))
    slots.append(dict(slot=sn,parent=s.get('parent'),z=s.get('z'),display=dn,size=size,transform=info,centerDelta=delta))
  for a in arm.findall('animation'):
   length=int(a.get('duration'));an=a.get('name');tls={}
   if a.get('loop')=='0' and a.get('autoTween')!='0':flags.append(an+' loop autoTween')
   for tl in a.findall('timeline'):
    tn=tl.get('name');k=0;keys=[]
    for frame in tl.findall('frame'):
     dur=int(frame.get('duration','1'))
     keys.append(dict(frame=k,**frame.attrib,children={c.tag:c.attrib for c in frame}))
     k+=dur
    if k!=length:flags.append(an+'/'+tn+' duration '+str(k))
    tls[tn]=keys
   actions.append(dict(meta=a.attrib,start=start,tracks=tls));start+=length
  if labels and [(int(i),v) for i,v,_ in labels]!=[(a['start'],a['meta']['name']) for a in actions]:flags.append(n+' label mismatch')
  layers=[]
  if lib is not None:
   for layer in lib.iter('DOMLayer'):
    instances=sorted({(i.get('name',''),i.get('libraryItemName',''))for i in layer.iter('DOMSymbolInstance')})
    layers.append(dict(layer=layer.get('name'),kind=layer.get('layerType','normal'),instances=instances))
  arms.append(dict(name=n,labels=labels,layers=layers,bones=bones,slots=slots,actions=actions))
 return dict(file=f.name,version=root.get('version'),fps=fps,flash=flash,images=files,unused=sorted(set(files)-used),arms=arms,flags=flags)
def spine(f):
 d=json.loads(f.read_bytes());atl=f.with_suffix('.atlas');pages=[];regions=set();flags=[]
 if atl.exists():
  lines=atl.read_text(encoding='utf-8-sig').splitlines()
  for i,l in enumerate(lines):
   if not l.strip() or l[:1].isspace() or ':' in l:continue
   if not i or not lines[i-1].strip():
    page=atl.parent/l.strip()
    if page.resolve().parent!=atl.resolve().parent:raise ValueError('atlas path')
    size=png(page.read_bytes());pages.append([l,size])
    if lines[i+1].startswith('size:') and tuple(map(int,lines[i+1][5:].split(',')))!=size:flags.append(l+' page size')
   else:regions.add(l.strip())
  paths={v.get('path',v.get('name',k)) for skin in d['skins'].values() for grp in skin.values() for k,v in grp.items() if v.get('type','region') in ('mesh','region')}
  if paths-regions:flags.append('unresolved '+str(sorted(paths-regions)))
 def times(a):
  if isinstance(a,list):
   for v in a:yield from times(v)
  if isinstance(a,dict):
   if 'time' in a:yield float(a['time'])
   for v in a.values():yield from times(v)
 return dict(file=f.name,version=d['skeleton'].get('spine'),bones=len(d['bones']),slots=len(d['slots']),pages=pages,regions=len(regions),lastFrame30={n:round(30*max(times(v),default=0),3)for n,v in d['animations'].items()},flags=flags)
def main():
 parser=argparse.ArgumentParser(description='Read local Flash CS6 / DragonBones XML+PNGS and Spine 3.6 JSON exports')
 parser.add_argument('path',type=Path);parser.add_argument('--report',type=Path);parser.add_argument('--strict',action='store_true')
 args=parser.parse_args();p=args.path
 if (p/'输出').is_dir():p=p/'输出'
 entries=[p] if p.is_file() else sorted(f for f in p.iterdir() if f.suffix.lower() in ('.zip','.json'))
 report=[]
 for f in entries:
  try:item=inspect(f) if f.suffix.lower()=='.zip' else spine(f)
  except Exception as e:item=dict(file=f.name,flags=[repr(e)])
  report.append(item);print(f.name,item.get('fps',item.get('lastFrame30','')),item['flags'])
 if args.report:
  with args.report.open('x',encoding='utf8')as h:json.dump(report,h,ensure_ascii=False,indent=2)
 if not entries or (args.strict and any(x['flags'] for x in report)):raise SystemExit(1)
if __name__=='__main__':main()
