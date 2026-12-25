import os, re, sys, urllib.request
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


def attr(v):
    # atributo EXTINF entre aspas: aspas/quebra de linha quebram a linha
    return re.sub(r'["\r\n]+', '', v or '').strip()


def prev_count(path, pattern):
    try:
        with open(path, encoding='utf-8') as f:
            return len(re.findall(pattern, f.read()))
    except Exception:
        return 0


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
    logo = ' tvg-logo="%s"' % attr(c['logo']) if c['logo'] else ''
    grp = ' group-title="%s"' % attr(c['cat']) if c['cat'] else ''
    # Fontes reserva no atributo x-fallback (URLs percent-encoded,
    # separadas por |): players que não conhecem o atributo (LG-IPTV,
    # VLC etc.) ignoram e leem só a primeira fonte, sem duplicar canal.
    # O Juarez TV agrupa e tenta as reservas automaticamente.
    fb = ''
    if len(fontes) > 1:
        fb = ' x-fallback="%s"' % '|'.join(quote(f, safe='') for f in fontes[1:])
    nome = re.sub(r'["\r\n]+', ' ', c['name']).strip()
    out.append('#EXTINF:-1%s%s%s,%s' % (logo, grp, fb, nome))
    out.append(fontes[0])
    n_canais += 1
    n_fontes += len(fontes)

# Trava de sanidade: fonte devolvendo HTML/vazio com status 200 NÃO
# pode apagar a lista boa publicada. Aborta sem escrever nada.
prev_canais = prev_count('lista/saimo-canais.m3u', r'(?m)^#EXTINF')
if n_canais < 100 or (prev_canais and n_canais < prev_canais * 0.5):
    print('ABORTADO: fonte devolveu só %d canais (anterior: %d); '
          'lista publicada mantida.' % (n_canais, prev_canais))
    sys.exit(1)

open('lista/saimo-canais.m3u', 'w', encoding='utf-8').write('\n'.join(out) + '\n')
print(n_canais, 'canais,', n_fontes, 'fontes')

# ---- EPG compacto (epg.json) ----
# Os feeds XMLTV do guia.txt têm 47-58 MB: inviáveis de baixar/parsear
# na TV. O conversor (rodando no GitHub Actions) extrai só os canais da
# nossa lista, janela -6h..+30h, e grava um JSON pequeno ao lado do .m3u.
import json, time, unicodedata, xml.etree.ElementTree as ET
from datetime import datetime, timezone

def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    s = re.sub(r'\b(hd|fhd|uhd|4k|sd)\b', ' ', s.lower())
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s)).strip()

try:
    req = urllib.request.Request('https://canais-saimo.pages.dev/guia.txt',
                                 headers={'User-Agent': 'Mozilla/5.0'})
    guia = urllib.request.urlopen(req, timeout=30).read().decode('utf-8', 'replace')
    alias, feeds = {}, []
    for line in guia.splitlines():
        parts = line.split('\t')
        if len(parts) == 3 and parts[0] == 'alias':
            alias[norm(parts[1])] = norm(parts[2])
        elif len(parts) == 3 and parts[0] in ('feed', 'pluto'):
            feeds.append(parts[2].strip())
    wanted = {}
    for c in channels:
        n = norm(c['name'])
        wanted.setdefault(alias.get(n, n), []).append(n)
    now = time.time()
    lo, hi = now - 6 * 3600, now + 30 * 3600
    epg = {}
    for feed in feeds:
        if len(epg) >= len(wanted):
            break
        try:
            req = urllib.request.Request(feed, headers={'User-Agent': 'Mozilla/5.0'})
            resp = urllib.request.urlopen(req, timeout=120)
        except Exception as e:
            print('epg: feed falhou', feed, e)
            continue
        id2names = {}
        for event, elem in ET.iterparse(resp, events=('end',)):
            if elem.tag == 'channel':
                names = [norm(d.text) for d in elem.findall('display-name')]
                hit = [n for n in names if n in wanted]
                if hit:
                    id2names[elem.get('id')] = hit
                elem.clear()
            elif elem.tag == 'programme':
                hit = id2names.get(elem.get('channel'))
                if hit:
                    try:
                        start = datetime.strptime(elem.get('start')[:14],
                            '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc).timestamp()
                        # XMLTV traz offset; aproxima pelo campo completo
                        off = elem.get('start')[15:].strip()
                        if off and len(off) == 5:
                            sign = 1 if off[0] == '+' else -1
                            start -= sign * (int(off[1:3]) * 3600 + int(off[3:5]) * 60)
                        stop = datetime.strptime(elem.get('stop')[:14],
                            '%Y%m%d%H%M%S').replace(tzinfo=timezone.utc).timestamp()
                        off = elem.get('stop')[15:].strip()
                        if off and len(off) == 5:
                            sign = 1 if off[0] == '+' else -1
                            stop -= sign * (int(off[1:3]) * 3600 + int(off[3:5]) * 60)
                    except Exception:
                        elem.clear(); continue
                    title_el = elem.find('title')
                    title = title_el.text if title_el is not None else ''
                    if title and lo <= start <= hi:
                        for n in hit:
                            for orig in wanted[n]:
                                epg.setdefault(orig, []).append(
                                    [int(start), int(stop), title])
                elem.clear()
        print('epg: feed', feed, '-> canais casados', len(epg))
    for k in epg:
        seen, uniq = set(), []
        for p in sorted(epg[k]):
            key = (p[0], p[2])
            if key not in seen:
                seen.add(key); uniq.append(p)
        epg[k] = uniq[:16]
    # mesma trava pro guia: não sobrescreve guia bom com vazio/magro
    prev_epg = 0
    try:
        with open('lista/epg.json', encoding='utf-8') as f:
            prev_epg = len(json.load(f).get('channels', {}))
    except Exception:
        pass
    if len(epg) < 20 or (prev_epg and len(epg) < prev_epg * 0.5):
        print('epg: guia novo com só %d canais (anterior: %d); '
              'guia publicado mantido.' % (len(epg), prev_epg))
    else:
        with open('lista/epg.json', 'w', encoding='utf-8') as f:
            json.dump({'generated': int(now), 'channels': epg}, f,
                      ensure_ascii=False, separators=(',', ':'))
        print('epg.json:', len(epg), 'canais com guia de', len(channels))
except Exception as e:
    print('epg: falhou (lista segue sem guia):', e)
