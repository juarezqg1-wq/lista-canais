import re, urllib.request
url='https://canais-saimo.pages.dev/canais.txt'
txt=urllib.request.urlopen(url,timeout=30).read().decode('utf-8','replace')
channels=[];cur=None
for line in txt.splitlines():
    line=line.strip()
    if not line or line.startswith('#'): continue
    m=re.match(r'(canal|logo|categoria|fonte):\s*(.*)',line)
    if not m: continue
    k,v=m.groups()
    if k=='canal':
        cur={'name':v,'logo':'','cat':'','fontes':[]};channels.append(cur)
    elif cur is not None:
        if k=='logo': cur['logo']=v
        elif k=='categoria': cur['cat']=v
        elif k=='fonte': cur['fontes'].append(v)
out=['#EXTM3U']
for c in channels:
    if not c['fontes'] or not c['fontes'][0].startswith('http'): continue
    logo=f' tvg-logo="{c["logo"]}"' if c['logo'] else ''
    grp=f' group-title="{c["cat"]}"' if c['cat'] else ''
    out.append(f'#EXTINF:-1{logo}{grp},{c["name"]}');out.append(c['fontes'][0])
open('lista/saimo-canais.m3u','w',encoding='utf-8').write('\n'.join(out)+'\n')
print(len(out)//2,'canais')
