import re, urllib.request
from urllib.parse import quote

url = 'https://canais-saimo.pages.dev/canais.txt'
req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
txt = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')

channels = []
cur = None
for line in txt.splitlines():
    line = line.strip()
    if not line or line.startswith('#'):
        continue
    m = re.match(r'(canal|logo|categoria|fonte):\s*(.*)', line)
    if not m:
        continue
    k, v = m.groups()
    if k == 'canal':
        cur = {'name': v, 'logo': '', 'cat': '', 'fontes': []}
        channels.append(cur)
    elif cur is not None:
        if k == 'logo':
            cur['logo'] = v
        elif k == 'categoria':
            cur['cat'] = v
        elif k == 'fonte' and v.startswith('http') and v not in cur['fontes']:
            cur['fontes'].append(v)


def playable(f):
    # .txt na lista do Saimo é placeholder "error.txt" (canal fora do ar),
    # não é stream. .m3u8/.mpd e demais http são fontes de verdade.
    return not f.lower().split('?')[0].endswith('.txt')


out = ['#EXTM3U']
n_canais = 0
n_fontes = 0
for c in channels:
    fontes = [f for f in c['fontes'] if playable(f)]
    if not fontes:
        # canal só com placeholder: mantém listado como antes (1 fonte)
        fontes = c['fontes'][:1]
    if not fontes:
        continue
    logo = ' tvg-logo="%s"' % c['logo'] if c['logo'] else ''
    grp = ' group-title="%s"' % c['cat'] if c['cat'] else ''
    # Fontes reserva no atributo x-fallback (URLs percent-encoded,
    # separadas por |): players que não conhecem o atributo (LG-IPTV,
    # VLC etc.) ignoram e leem só a primeira fonte, sem duplicar canal.
    # O Juarez TV agrupa e tenta as reservas automaticamente.
    fb = ''
    if len(fontes) > 1:
        fb = ' x-fallback="%s"' % '|'.join(quote(f, safe='') for f in fontes[1:])
    out.append('#EXTINF:-1%s%s%s,%s' % (logo, grp, fb, c['name']))
    out.append(fontes[0])
    n_canais += 1
    n_fontes += len(fontes)

open('lista/saimo-canais.m3u', 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print(n_canais, 'canais,', n_fontes, 'fontes')
