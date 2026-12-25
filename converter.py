import os, re, sys, time, unicodedata, urllib.request
from urllib.parse import quote

# saídas ao lado do script (rodar de qualquer CWD não desliga as travas);
# em teste (exec sem __file__) cai pra lista/ do CWD
BASE = os.path.dirname(os.path.abspath(globals().get('__file__', 'lista/converter.py')))
def out_path(name):
    return os.path.join(BASE, name)
def write_atomic(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)
def fetch_text(url, cap=5_000_000):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read(cap + 1)
    if len(data) > cap:
        raise ValueError('resposta grande demais: ' + url)
    return data.decode('utf-8-sig', 'replace')
def norm_name(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s.lower())).strip()

txt = fetch_text('https://canais-saimo.pages.dev/canais.txt')

channels = []
cur = None
for line in txt.splitlines():
    line = line.strip().lstrip('\ufeff')
    if not line or line.startswith('#'):
        continue
    m = re.match(r'(canal|logo|categoria|fonte)\s*:\s*(.*)', line, re.I)
    if not m:
        continue
    k, v = m.group(1).lower(), m.group(2).strip()
    if k == 'canal':
        cur = {'name': v, 'logo': '', 'cat': '', 'fontes': []}
        channels.append(cur)
    elif cur is not None:
        if k == 'logo':
            cur['logo'] = v
        elif k == 'categoria':
            cur['cat'] = v
        elif k == 'fonte' and re.match(r"https?://[^\s\"']+$", v) \
                and v not in cur['fontes']:
            cur['fontes'].append(v)


def playable(f):
    # .txt na lista do Saimo é placeholder "error.txt" (canal fora do ar),
    # não é stream. .m3u8/.mpd e demais http são fontes de verdade.
    return not f.lower().split('?')[0].endswith('.txt')


# Reservas extras H.264 p/ o celular (auditoria 2026-12-25: 150 de 392
# canais sem fonte tocável no celular — HEVC sem reserva H.264, só http
# ou fonte morta; na TV o HLS nativo toca HEVC/http normalmente).
# Entram DEPOIS das fontes atuais: a fonte principal da TV não muda e
# nenhum canal fica mais lento ou troca pra fonte pior na TV. No celular
# o app pula HEVC/403 rápido e cai nestas. Só entra fonte https H.264
# com CORS aberto, conferida tocando (ffprobe + preview):
# - Discovery Channel: variante UHD do mesmo servidor da lista é
#   H.264 1080p (a principal HD+ é HEVC 720p; a reserva redecanais
#   exige Referer, que o navegador não pode mandar, e retorna 403).
# - RAI Italia: feed oficial europeu H.264 1080p (iptv-org).
# MasterChef/Pluto ficou fora: CORS só p/ pluto.tv. Reauditar com
# lista/auditar_celular.py quando a lista mudar muito.
EXTRA_FALLBACKS = {
    'Discovery Channel': [
        'https://live.lixe.net/hls/g3/DISCOVERY%20UHD%20TV/index.m3u8'],
    'RAI Italia': [
        'https://d3k8wzt41aflvx.cloudfront.net/RAIEU/Live.m3u8'],
}


EXTRA_BY_NORM = {norm_name(k): v for k, v in EXTRA_FALLBACKS.items()}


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
    # reserva extra H.264 (celular) depois das fontes atuais; se a
    # primária virou placeholder, a extra vira primária (TV não fica
    # com fonte morta e a boa escondida no x-fallback)
    extras = EXTRA_BY_NORM.get(norm_name(c['name']), [])
    if extras and not any(playable(f) for f in fontes):
        fontes = [e for e in extras if e not in fontes] + fontes
    else:
        for extra in extras:
            if extra not in fontes:
                fontes.append(extra)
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
prev_canais = prev_count(out_path('saimo-canais.m3u'), r'(?m)^#EXTINF')
prev_names = set()
try:
    with open(out_path('saimo-canais.m3u'), encoding='utf-8') as f:
        for line in f:
            if line.startswith('#EXTINF'):
                prev_names.add(norm_name(line.rsplit(',', 1)[-1]))
except Exception:
    pass
new_names = {norm_name(c['name']) for c in channels if c['fontes']}
overlap = (len(prev_names & new_names) / len(prev_names)) if prev_names else 1
if n_canais < 100 or (prev_canais and n_canais < prev_canais * 0.5) \
        or (prev_names and overlap < 0.5):
    print('ABORTADO: fonte devolveu só %d canais (anterior: %d, '
          'sobreposição %.0f%%); lista publicada mantida.'
          % (n_canais, prev_canais, overlap * 100))
    sys.exit(1)

write_atomic(out_path('saimo-canais.m3u'), '\n'.join(out) + '\n')
print(n_canais, 'canais,', n_fontes, 'fontes')

# Relatório permanente do celular: canais só-http (mixed content na
# página https do preview; na TV tocam) e reservas extras aplicadas.
# Codec HEVC não dá pra sondar aqui sem ffprobe — a auditoria completa
# (codec de todas as fontes) é lista/auditar_celular.py, rodada manual.
so_http, com_extra = [], []
for c in channels:
    fontes = [f for f in c['fontes'] if playable(f)] or c['fontes'][:1]
    if not fontes:
        continue
    extras = EXTRA_BY_NORM.get(norm_name(c['name']), [])
    if extras:
        com_extra.append(c['name'].strip())
    if not any(f.startswith('https://') for f in fontes + extras):
        so_http.append(c['name'].strip())
rel = ['Relatório celular (gerado pelo conversor)',
       '%d canais, %d fontes' % (n_canais, n_fontes),
       'Reservas extras H.264 aplicadas: %s' % (', '.join(com_extra) or '-'),
       'Canais só-http (%d) — no celular bloqueados (mixed content), '
       'na TV tocam:' % len(so_http)]
rel += ['- ' + n for n in so_http]
write_atomic(out_path('relatorio-celular.txt'), '\n'.join(rel) + '\n')
print('relatorio-celular.txt:', len(so_http), 'só-http,',
      len(com_extra), 'com reserva extra')

# ---- EPG compacto (epg.json) ----
# Os feeds XMLTV do guia.txt têm 47-58 MB: inviáveis de baixar/parsear
# na TV. O conversor (rodando no GitHub Actions) extrai só os canais da
# nossa lista, janela -6h..+30h, e grava um JSON pequeno ao lado do .m3u.
import json, xml.etree.ElementTree as ET
from datetime import datetime, timezone

def norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    s = re.sub(r'\b(hd|fhd|uhd|4k|sd)\b', ' ', s.lower())
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s)).strip()

try:
    if os.environ.get('JTV_SKIP_EPG'):
        raise RuntimeError('pulado (JTV_SKIP_EPG)')
    guia = fetch_text('https://canais-saimo.pages.dev/guia.txt')
    alias, feeds = {}, []
    for line in guia.splitlines():
        parts = line.split('\t')
        if len(parts) == 3 and parts[0] == 'alias':
            alias[norm(parts[1])] = norm(parts[2])
        elif len(parts) == 3 and parts[0] in ('feed', 'pluto') \
                and re.match(r"https?://[^\s\"']+$", parts[2].strip()):
            feeds.append(parts[2].strip())
    wanted = {}
    for c in channels:
        n = norm(c['name'])
        wanted.setdefault(alias.get(n, n), []).append(n)
    now = time.time()
    lo, hi = now - 1800, now + 48 * 3600  # passado não ocupa vaga do teto
    epg = {}

    def xmltv_time(v):
        # formatos reais: YYYYMMDDHHMMSS +0000 | ... -03:00 | sem segundos
        m = re.match(r'^(\d{12})(\d{2})?\s*([+-]\d{2}:?\d{2})?$', (v or '').strip())
        if not m:
            return None
        base = m.group(1) + (m.group(2) or '00')
        try:
            ts = datetime.strptime(base, '%Y%m%d%H%M%S').replace(
                tzinfo=timezone.utc).timestamp()
        except Exception:
            return None
        off = (m.group(3) or '').replace(':', '')
        if off:
            sign = 1 if off[0] == '+' else -1
            oh, om = int(off[1:3]), int(off[3:5])
            if oh > 14 or om > 59:
                return None
            ts -= sign * (oh * 3600 + om * 60)
        return ts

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
        deadline = time.time() + 180
        try:
            context = ET.iterparse(resp, events=('start', 'end'))
            root = None
            for event, elem in context:
                if event == 'start':
                    if root is None:
                        root = elem
                    continue
                if time.time() > deadline:
                    print('epg: feed lento demais, pulando resto', feed)
                    break
                if elem.tag == 'channel':
                    names = [norm(d.text) for d in elem.findall('display-name')]
                    hit = [n for n in names if n in wanted]
                    if hit:
                        id2names[elem.get('id')] = hit
                elif elem.tag == 'programme':
                    hit = id2names.get(elem.get('channel'))
                    if hit:
                        start = xmltv_time(elem.get('start'))
                        stop = xmltv_time(elem.get('stop'))
                        title_el = elem.find('title')
                        title = title_el.text if title_el is not None else ''
                        # janela por sobreposicao: programa no ar que
                        # comecou antes entra; encerrado nao ocupa vaga
                        if title and start is not None and stop is not None \
                                and stop > start and stop - start <= 24 * 3600 \
                                and stop > lo and start <= hi:
                            for n in hit:
                                for orig in wanted[n]:
                                    epg.setdefault(orig, []).append(
                                        [int(start), int(stop), title])
                if elem.tag in ('channel', 'programme'):
                    elem.clear()
                    if root is not None:
                        root.clear()
        except Exception as e:
            # feed ruim nao derruba os outros nem o ja coletado
            print('epg: parse falhou num feed (seguindo):', feed, e)
        print('epg: feed', feed, '-> canais casados', len(epg))
    for k in list(epg):
        seen, uniq = set(), []
        for prog in sorted(epg[k]):
            key = (prog[0], prog[2])
            if key not in seen and prog[1] > now:
                seen.add(key); uniq.append(prog)
        epg[k] = uniq[:36]
        if not epg[k]:
            del epg[k]
    # mesma trava pro guia: nao sobrescreve guia bom com vazio/magro
    prev_epg, prev_generated = 0, 0
    try:
        with open(out_path('epg.json'), encoding='utf-8') as f:
            prev_data = json.load(f)
            prev_epg = len(prev_data.get('channels', {}))
            prev_generated = prev_data.get('generated', 0)
    except Exception:
        pass
    if len(epg) < 60 or (prev_epg and len(epg) < prev_epg * 0.5):
        print('::warning::epg: guia novo com so %d canais (anterior: %d); '
              'guia publicado mantido.' % (len(epg), prev_epg))
    else:
        write_atomic(out_path('epg.json'), json.dumps(
            {'generated': int(now), 'channels': epg},
            ensure_ascii=False, separators=(',', ':')))
        print('epg.json:', len(epg), 'canais com guia de', len(channels))
except Exception as e:
    print('::warning::epg: falhou (lista segue sem guia novo):', e)
    try:
        with open(out_path('epg.json'), encoding='utf-8') as f:
            age_h = (time.time() - json.load(f).get('generated', 0)) / 3600
        if age_h > 24:
            print('::warning::epg publicado tem %.0fh de idade' % age_h)
    except Exception:
        pass
