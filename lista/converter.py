import os, re, sys, time, unicodedata, urllib.request
from urllib.parse import quote

# saídas ao lado do script (rodar de qualquer CWD não desliga as travas);
# em teste (exec sem __file__) cai pra lista/ do CWD
BASE = os.path.dirname(os.path.abspath(globals().get('__file__', 'lista/converter.py')))
def out_path(name):
    return os.path.join(BASE, name)
def write_atomic(path, text):
    # tmp único por processo + fsync antes do replace (não publica
    # arquivo pela metade se cair no meio)
    tmp = '%s.tmp%d' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        dfd = os.open(os.path.dirname(os.path.abspath(path)), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except Exception:
        pass
def fetch_text(url, cap=5_000_000, total_timeout=60):
    # prazo TOTAL, não só por leitura: slow-drip não trava o ciclo
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    deadline = time.time() + total_timeout
    chunks, total = [], 0
    with urllib.request.urlopen(req, timeout=30) as resp:
        while True:
            if time.time() > deadline:
                raise ValueError('tempo total esgotado: ' + url)
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > cap:
                raise ValueError('resposta grande demais: ' + url)
            chunks.append(chunk)
    return b''.join(chunks).decode('utf-8-sig', 'replace')
def norm_name(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode()
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s.lower())).strip()

# 1.9.27: espelho PRIMEIRO e independente — workflow de
# 27/12 morreu no DNS dos canais antes do espelho (no fim
# do script) e ele nunca nasceu (404 no ar, filmes HTTP 0
# na LG). Falha aqui nao derruba o resto e vice-versa.
# 1.9.25 (foto TV LG real 27/12 15:46): o Chromium do webOS 4.5
# nao le o indice no pages.dev (HTTP 0; canais do github.io
# perfeitos). Espelho do indice no repo (github.io manda
# Access-Control-Allow-Origin: *), atualizado neste ciclo;
# falha aqui nao derruba lista/EPG e mantem o espelho anterior.
try:
    _idx = fetch_text('https://filmes-saimo.pages.dev/indice.txt',
                      cap=524288, total_timeout=30)
    # formato real: "base: N http://host/movie/u/p/" (nao
    # comeca com http; filtro antigo descartava 22/22)
    _lines = [l.strip() for l in _idx.splitlines()
              if 'http' in l.lower()]
    if len(_lines) < 2 or not any('/movie/' in l or '/series/' in l
                                  for l in _lines):
        raise ValueError('indice sem bases reconheciveis')
    write_atomic(out_path('indice-filmes.txt'),
                 '\n'.join(_lines) + '\n')
    print('indice-filmes.txt:', len(_lines), 'linhas espelhadas')
except Exception as e:
    print('::warning::indice-filmes: falhou (espelho anterior '
          'mantido):', e)

# 02/01/2027: fonte de canais fora do ar (HTTP 522 desde 27/12)
# matava o conversor sem tratamento e congelava TUDO (lista, EPG,
# novelinhas e espelho). Agora: aviso, lista publicada mantida e
# os blocos independentes seguem; quando a fonte voltar, o ciclo
# normal retoma sozinho.
try:
    txt = fetch_text('https://canais-saimo.pages.dev/canais.txt')
except Exception as e:
    txt = None
    print('::warning::canais: fonte falhou (%s); lista publicada '
          'mantida, EPG/novelinhas seguem' % e)

channels = []
by_norm = {}
cur = None
for line in (txt.splitlines() if txt else []):
    line = line.strip().lstrip('\ufeff')
    if not line or line.startswith('#'):
        continue
    m = re.match(r'(canal|logo|categoria|fonte)\s*:\s*(.*)', line, re.I)
    if not m:
        # cabeçalho malformado (ex.: "canal - Nome", "canais: X"):
        # desanexa do canal anterior pra fonte seguinte não fundir nele
        if re.match(r'(canal|logo|categoria|fonte)\b', line, re.I):
            cur = None
        continue
    k, v = m.group(1).lower(), m.group(2).strip()
    if k == 'canal':
        if not v:
            cur = None  # nome vazio: bloco descartado, não funde
            continue
        norm = norm_name(v)
        if norm in by_norm:
            cur = by_norm[norm]  # homônimo: funde fontes, sem duplicar
        else:
            cur = {'name': v, 'logo': '', 'cat': '', 'fontes': []}
            by_norm[norm] = cur
            channels.append(cur)
        # categoria chega depois do nome: se o homônimo já tem
        # categoria diferente, é canal distinto com mesmo nome —
        # desanexa pra fonte não fundir no canal errado (a trava
        # de sobreposição acusa se isso virar massa)
    elif cur is not None:
        if k == 'logo':
            # logo só http/https (javascript:/data: fora)
            if re.match(r"https?://[^\s\"']+$", v) and not cur['logo']:
                cur['logo'] = v
        elif k == 'categoria':
            if not cur['cat']:
                cur['cat'] = v
        elif k == 'fonte' and re.match(r"https?://[^\s\"']+$", v) \
                and not re.match(r"https?://[^/]*@", v) \
                and v not in cur['fontes']:
            # fonte com credencial embutida (user:pass@) não publica
            cur['fontes'].append(v)


if txt is None:
    # nomes da lista publicada: o EPG casa guia pelos nomes mesmo
    # sem fonte nova (fontes vazias: nada aqui reescreve a lista)
    try:
        with open(out_path('saimo-canais.m3u'), encoding='utf-8') as _f:
            for _line in _f:
                if _line.startswith('#EXTINF'):
                    _name = _line.rsplit(',', 1)[-1].strip()
                    if _name:
                        channels.append({'name': _name, 'logo': '',
                                         'cat': '', 'fontes': []})
    except Exception:
        pass
    print('canais: usando %d nomes da lista publicada' % len(channels))


def is_txt_source(f):
    path = (f or '').lower().split('#')[0].split('?')[0]
    return path.endswith('.txt')


def playable(f):
    # 1.9.22 (provado ao vivo 27/12 13:45): fonte .txt NÃO é
    # placeholder automaticamente — as 130 fontes error.txt do
    # host *.sv-nl-07-cloudfront-net.lat são playlist HLS de
    # verdade (200 mpegurl, segmentos .ts 200; HBO/SporTV/Globo
    # AM/TNT/CNN/Warner 6/6) e eram a reserva que TOCA, descartada
    # aqui enquanto sobravam fontes com segmento 404. playable()
    # segue marcando só a fonte comprovada pelo formato (.m3u8
    # etc.) pras travas de sanidade — lista só-.txt continua
    # abortando — mas a fonte .txt ENTRA na lista como reserva
    # (ordered_fontes), nunca primária se houver outra.
    return not is_txt_source(f)


def ordered_fontes(fontes):
    # Ordem do Saimo preservada (primária e reservas na ordem);
    # única exceção: .txt na frente com outra fonte atrás desce
    # pra reserva (placeholder real, se existir, não vira a
    # primária que players sem x-fallback leem). Só-.txt mantém
    # todas, na ordem — pode ser a playlist cloudfront tocando.
    fontes = list(fontes or [])
    if len(fontes) > 1 and is_txt_source(fontes[0]) and \
            any(not is_txt_source(f) for f in fontes[1:]):
        return fontes[1:] + fontes[:1]
    return fontes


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
# (url, conferida em) — reserva extra vence em 180 dias: vencida,
# sai sozinha com aviso (reauditar com lista/auditar_celular.py)
EXTRA_FALLBACKS = {
    'Discovery Channel': [
        ('https://live.lixe.net/hls/g3/DISCOVERY%20UHD%20TV/index.m3u8',
         '2026-12-25')],
    'RAI Italia': [
        ('https://d3k8wzt41aflvx.cloudfront.net/RAIEU/Live.m3u8',
         '2026-12-25')],
}
def _extra_urls(entries):
    out = []
    for url, checked in entries:
        try:
            age_days = (time.time() - time.mktime(
                time.strptime(checked, '%Y-%m-%d'))) / 86400
        except Exception:
            age_days = 9999
        if age_days > 180:
            print('::warning::reserva extra vencida (conferida em %s), '
                  'fora da lista: %s' % (checked, url))
            continue
        out.append(url)
    return out


EXTRA_BY_NORM = {norm_name(k): _extra_urls(v)
                 for k, v in EXTRA_FALLBACKS.items()}


def attr(v):
    # atributo EXTINF entre aspas: aspas/quebra/vírgula quebram a
    # linha (a vírgula separa atributos do nome no #EXTINF)
    return re.sub(r'["\r\n,]+', ' ', v or '').strip()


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
    # .txt entra como reserva na ordem do Saimo (cloudfront
    # error.txt é HLS de verdade); nunca primária se houver outra
    fontes = ordered_fontes(c['fontes'])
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
    nome = re.sub(r'["\r\n]+', ' ', c['name']).replace(',', ' -').strip()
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
# Estatísticas de fontes da lista nova (contra placeholder/http/sem
# reserva em massa, que a trava antiga não via)
_stats_ch = [c for c in channels if c['fontes']]
def _ratio(pred):
    return (sum(1 for c in _stats_ch if pred(c)) / len(_stats_ch)
            ) if _stats_ch else 0
playable_ratio = _ratio(lambda c: any(playable(f) for f in c['fontes']))
primary_ratio = _ratio(
    lambda c: playable(ordered_fontes(c['fontes'])[0]))
https_ratio = _ratio(lambda c: any(f.startswith('https://')
                                   for f in c['fontes']))
reserve_ratio = _ratio(lambda c: len([f for f in c['fontes']
                                      if playable(f)]) > 1)
logo_ratio = _ratio(lambda c: bool(c['logo']))
cat_ratio = _ratio(lambda c: bool(c['cat']))
# hosts das fontes: lista trocada por outra (mesmos nomes, fontes
# de outro lugar) não passa só pela sobreposição de nomes
def _hosts(fontes):
    out = set()
    for f in fontes:
        m = re.match(r'https?://([^/]+)', f or '')
        if m:
            out.add(m.group(1).lower())
    return out
prev_hosts = set()
try:
    with open(out_path('saimo-canais.m3u'), encoding='utf-8') as _f:
        for _line in _f:
            _line = _line.strip()
            if _line.startswith('http'):
                prev_hosts |= _hosts([_line])
except Exception:
    pass
new_hosts = set()
for c in _stats_ch:
    new_hosts |= _hosts(c['fontes'])
host_overlap = (len(prev_hosts & new_hosts) / len(prev_hosts)
                ) if prev_hosts else 1
# Piso ANCORADO (auditoria 1.8.2): a trava só-relativa deixava a
# lista encolher em degraus (392->200->101) e trocar 49% dos nomes
# por rodada. Pisos da lista saudável conhecida (392 canais, 93%
# tocáveis, 85% com https, 57% com reserva). Encolhimento legítimo
# abaixo do piso: rodar uma vez com JTV_ALLOW_SHRINK=1 (manual).
allow_shrink = os.environ.get('JTV_ALLOW_SHRINK') == '1'
problems = []
if n_canais < 100:
    problems.append('só %d canais' % n_canais)
if not allow_shrink:
    if n_canais < 300:
        problems.append('abaixo do piso ancorado de 300 canais (%d)'
                        % n_canais)
    if prev_names and overlap < 0.80:
        problems.append('sobreposição de nomes %.0f%% (< 80%%)'
                        % (overlap * 100))
    if playable_ratio < 0.80:
        problems.append('só %.0f%% dos canais com fonte tocável'
                        % (playable_ratio * 100))
    if primary_ratio < 0.80:
        problems.append('só %.0f%% com fonte principal tocável'
                        % (primary_ratio * 100))
    if https_ratio < 0.60:
        problems.append('só %.0f%% dos canais com fonte https'
                        % (https_ratio * 100))
    if reserve_ratio < 0.25:
        problems.append('só %.0f%% dos canais com fonte reserva'
                        % (reserve_ratio * 100))
    if logo_ratio < 0.50:
        problems.append('só %.0f%% dos canais com logo'
                        % (logo_ratio * 100))
    if cat_ratio < 0.80:
        problems.append('só %.0f%% dos canais com categoria'
                        % (cat_ratio * 100))
    if prev_hosts and host_overlap < 0.50:
        problems.append('hosts das fontes só %.0f%% iguais aos da '
                        'lista publicada (< 50%%)'
                        % (host_overlap * 100))
if prev_canais and n_canais < prev_canais * 0.5 and not allow_shrink:
    problems.append('queda >50%% vs anterior (%d)' % prev_canais)
if txt is not None and problems:
    print('ABORTADO: %s; lista publicada mantida.'
          % '; '.join(problems))
    print('::warning::canais: lista nova barrada pela trava; '
          'publicada mantida, EPG/novelinhas seguem')
    txt = None

if txt is not None:
    write_atomic(out_path('saimo-canais.m3u'), '\n'.join(out) + '\n')
    print(n_canais, 'canais,', n_fontes, 'fontes')

    # Relatório permanente do celular: canais só-http (mixed content na
    # página https do preview; na TV tocam) e reservas extras aplicadas.
    # Codec HEVC não dá pra sondar aqui sem ffprobe — a auditoria completa
    # (codec de todas as fontes) é lista/auditar_celular.py, rodada manual.
    so_http, com_extra = [], []
    for c in channels:
        fontes = ordered_fontes(c['fontes'])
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

# ---- Canais abertos gratuitos: ADICIONA sem apagar a atual ----
# Ordem do Juarez 02/01/2027: "apenas adiciona lista sem apagar a
# atual / pode voltar elas". Fontes abertas ja conhecidas do
# projeto (as mesmas da secao Canais gratuitos do aplicativo,
# recorte Brasil: iptv-com, Free-TV Brasil, IPTV-org Brasil). So entra canal NOVO e VIVO na sonda,
# em categoria propria no fim da lista; os canais atuais ficam
# byte a byte (nome, fonte, ordem, categoria). Rodada seguinte
# remove so as adicoes anteriores desta categoria e readiciona
# frescas (sem duplicar, sem crescer sem fim). Fonte aberta fora
# ou adicao falhando: lista publicada mantida, ciclo segue.
try:
    if os.environ.get('JTV_SKIP_ABERTOS'):
        raise RuntimeError('pulado (JTV_SKIP_ABERTOS)')
    if os.environ.get('JTV_ABERTOS_FAIL'):
        raise RuntimeError('falha simulada (JTV_ABERTOS_FAIL)')
    import concurrent.futures as _cf2
    import socket as _socket2
    import urllib.error as _uerr2
    from urllib.parse import unquote as _unquote2
    from urllib.parse import urljoin as _urljoin2

    # (url, filtro): varredura 02/01/2027 mediu ganho real em
    # IPTV-org Portugues filtrado .br (+6 vivos aqui, unico
    # equivalente p/ mortos/inconclusivos) e TV Meu Tedio CC0
    # filtrado Brasil (+27 vivos aqui, ~15 genuinos BR). FAST de
    # terceiro (RunTime/Soul/Pluto/Samsung) e Portugal fora.
    _ABERTOS_SOURCES = [
        ('https://github.com/iptv-com/iptv/raw/refs/heads/main/lists/brazil.m3u', None),
        ('https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_brazil.m3u8', None),
        ('https://iptv-org.github.io/iptv/countries/br.m3u', None),
        ('https://iptv-org.github.io/iptv/languages/por.m3u', 'br'),
        ('https://raw.githubusercontent.com/helenfernanda/gratis/main/iptvlegal.m3u', 'meutedio'),
    ]
    _ABERTOS_BLOCK = ('runtime', 'toon googles', 'soul tv',
                      'pluto', 'samsung', 'artv',
                      'assim e portugal', 'latin america',
                      'comedy central', 'discovery science',
                      'discovery world', 'dreamworks',
                      'masterchef', 'nickelodeon', 'tcm',
                      'sic tv', 'fifa', 'red bull')
    _ABERTOS_CAP = 300  # teto saneado de adicoes por rodada
    _ABERTOS_CAT = 'Canais abertos'

    def _ab_norm(s):
        # mesmo espirito do aplicativo: sem acento/caixa e sem
        # sufixo de qualidade/(1080p)/[Not 24/7] na comparacao
        s = re.sub(r'\[[^\]]*\]', ' ', s or '')
        s = re.sub(r'\([^)]*\)', ' ', s)
        n = norm_name(s)
        n = re.sub(r'\b(hd|fhd|uhd|4k|sd|1080p|720p|480p|360p)\b',
                   ' ', n)
        return re.sub(r'\s+', ' ', n).strip()

    def _ab_clean_name(s):
        s = re.sub(r'\[[^\]]*\]', ' ', s or '')
        s = re.sub(r'\(\d{3,4}p\)', ' ', s, flags=re.I)
        return re.sub(r'\s+', ' ', s).strip(' -')

    def _ab_fetch_head(url, cap=65536, timeout=6):
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0',
            'Range': 'bytes=0-%d' % (cap - 1)})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, (resp.headers.get('Content-Type') or ''), \
                resp.read(cap), resp.geturl()

    def _ab_probe(url):
        # vivo somente com manifest/segmento respondendo; 403 e
        # qualquer duvida = nao entra (inconclusivo nao vira novo)
        try:
            status, ctype, body, final = _ab_fetch_head(url)
        except Exception:
            return False
        if status not in (200, 206):
            return False
        text = body.decode('utf-8', 'replace')
        low = text.lower()
        if '<mpd' in low or 'dash+xml' in ctype.lower():
            return True
        if '#extm3u' in low:
            seg = None
            for ln in text.splitlines():
                ln = ln.strip()
                if ln and not ln.startswith('#'):
                    seg = ln
                    break
            if not seg:
                return False
            try:
                s2, _c, _b, _f = _ab_fetch_head(
                    _urljoin2(final, seg), cap=8192)
                return s2 in (200, 206)
            except Exception:
                return False
        if ('video' in ctype.lower() or 'mpegurl' in ctype.lower()
                or 'octet-stream' in ctype.lower()):
            return len(body) > 1024
        return False

    # base publicada: linhas atuais preservadas byte a byte,
    # menos adicoes anteriores desta categoria (refresh)
    with open(out_path('saimo-canais.m3u'), encoding='utf-8') as _f:
        _raw_lines = _f.read().splitlines()
    _base_lines, _base_names, _base_urls = [], set(), set()
    _prev_added = 0
    _i = 0
    while _i < len(_raw_lines):
        _line = _raw_lines[_i]
        if _line.startswith('#EXTINF'):
            _url = (_raw_lines[_i + 1].strip()
                    if _i + 1 < len(_raw_lines) else '')
            _name = _line.rsplit(',', 1)[-1].strip()
            _mcat = re.search(r'group-title="([^"]*)"', _line)
            if _mcat and _mcat.group(1) == _ABERTOS_CAT:
                _prev_added += 1
                _i += 2
                continue
            _base_lines += [_line, _url]
            _base_names.add(_ab_norm(_name))
            if _url:
                _base_urls.add(_url)
            _mfb = re.search(r'x-fallback="([^"]*)"', _line)
            if _mfb:
                for _u in _mfb.group(1).split('|'):
                    if _u:
                        _base_urls.add(_unquote2(_u))
            _i += 2
        else:
            if _line.strip():
                _base_lines.append(_line)
            _i += 1
    _n_base = sum(1 for l in _base_lines if l.startswith('#EXTINF'))
    if _n_base < 392:
        raise RuntimeError('base com %d canais (< 392): adicao '
                           'barrada, lista mantida' % _n_base)

    # candidatas das fontes abertas, dedupe nome/endereco
    _cand = {}
    _exist = {}
    _src_ok = 0
    for _src, _filtro in _ABERTOS_SOURCES:
        try:
            _txt = fetch_text(_src, cap=8_000_000, total_timeout=45)
        except Exception as e:
            print('::warning::canais-abertos: fonte aberta falhou '
                  '(segue com as outras):', e)
            continue
        _src_ok += 1
        _cur_name, _cur_logo, _cur_keep = None, '', True
        for _line in _txt.splitlines():
            _line = _line.strip()
            if _line.startswith('#EXTINF'):
                _cur_name = _ab_clean_name(
                    _line.rsplit(',', 1)[-1].strip().split('|')[0])
                _mtid = re.search(r'tvg-id="([^"]*)"', _line)
                _mgrp = re.search(r'group-title="([^"]*)"', _line)
                _tid = _mtid.group(1).lower() if _mtid else ''
                _grp = _mgrp.group(1) if _mgrp else ''
                if _filtro == 'br':
                    _cur_keep = _tid.endswith('.br')
                elif _filtro == 'meutedio':
                    _cur_keep = (_grp.startswith('Brasil:')
                                 or _tid.endswith('.br'))
                else:
                    _cur_keep = True
                if any(b in _ab_norm(_cur_name)
                       for b in _ABERTOS_BLOCK):
                    _cur_keep = False
                _mlogo = re.search(r'tvg-logo="([^"]*)"', _line)
                _cur_logo = _mlogo.group(1) if _mlogo else ''
                if not re.match(r"https?://[^\s\"']+$", _cur_logo):
                    _cur_logo = ''
            elif _line.startswith('http') and _cur_name and _cur_keep:
                _url = _line.split()[0]
                if re.match(r'https?://[^/]*@', _url):
                    _cur_name = None
                    continue  # credencial embutida nao publica
                _norm = _ab_norm(_cur_name)
                if _norm and _url not in _base_urls:
                    _dest = _exist if _norm in _base_names else _cand
                    _e = _dest.setdefault(
                        _norm, {'name': _cur_name, 'logo': _cur_logo,
                                'fontes': []})
                    if _url not in _e['fontes'] and len(_e['fontes']) < 3:
                        _e['fontes'].append(_url)
                    if not _e['logo'] and _cur_logo:
                        _e['logo'] = _cur_logo
                _cur_name = None
    if not _src_ok:
        raise RuntimeError('nenhuma fonte aberta respondeu; '
                           'lista mantida')

    # sonda: so entra quem responder (todas as fontes candidatas)
    _all_urls = []
    for _e in list(_cand.values()) + list(_exist.values()):
        for _u in _e['fontes']:
            if _u not in _all_urls:
                _all_urls.append(_u)
    _alive = {}
    with _cf2.ThreadPoolExecutor(max_workers=24) as _pool:
        _futs = {_pool.submit(_ab_probe, u): u for u in _all_urls}
        for _fut in _cf2.as_completed(_futs, timeout=320):
            try:
                _alive[_futs[_fut]] = bool(_fut.result())
            except Exception:
                _alive[_futs[_fut]] = False

    _added = []
    for _norm in sorted(_cand):
        _e = _cand[_norm]
        _live = [u for u in _e['fontes'] if _alive.get(u)]
        if not _live:
            continue
        _added.append((_e['name'], _e['logo'], _live))
        if len(_added) >= _ABERTOS_CAP:
            break
    # equivalentes vivos p/ mortos/inconclusivos da ultima sonda:
    # entram como x-fallback, principal e ordem intocadas
    _fb_names = []
    try:
        import json as _json2
        with open(out_path('saude-canais.json'), encoding='utf-8') as _f:
            _saude = _json2.load(_f)
        _alvos = {_ab_norm(n) for n in
                  _saude.get('nomes_morto', [])
                  + _saude.get('nomes_inconclusivo', [])}
    except Exception:
        _alvos = set()
    _fb_by_norm = {}
    for _norm, _e in _exist.items():
        if _norm not in _alvos:
            continue
        _live = [u for u in _e['fontes'] if _alive.get(u)]
        if _live:
            _fb_by_norm[_norm] = _live[:2]
    if _fb_by_norm:
        _new_base = []
        for _line in _base_lines:
            if _line.startswith('#EXTINF'):
                _norm = _ab_norm(_line.rsplit(',', 1)[-1].strip())
                _live = _fb_by_norm.get(_norm)
                if _live:
                    _mfb = re.search(r'x-fallback="([^"]*)"', _line)
                    _cur_fb = ([_unquote2(u)
                                for u in _mfb.group(1).split('|') if u]
                               if _mfb else [])
                    _merged = _cur_fb + [u for u in _live
                                         if u not in _cur_fb]
                    _fb_attr = ' x-fallback="%s"' % '|'.join(
                        quote(u, safe='') for u in _merged)
                    if _mfb:
                        _line = _line[:_mfb.start()] + _fb_attr.strip() \
                            + _line[_mfb.end():]
                        _line = _line.replace(
                            'x-fallback', ' x-fallback', 1) \
                            if ' x-fallback' not in _line else _line
                    else:
                        _head, _nome = _line.rsplit(',', 1)
                        _line = _head + _fb_attr + ',' + _nome
                    _fb_names.append(_line.rsplit(',', 1)[-1].strip())
            _new_base.append(_line)
        _base_lines = _new_base
    print('canais-abertos: %d mortos/inconclusivos com equivalente '
          'vivo nas fontes abertas (x-fallback): %s'
          % (len(_fb_names), ', '.join(sorted(_fb_names)) or '-'))
    if not _added and not _prev_added and not _fb_names:
        print('canais-abertos: nenhum novo vivo; lista mantida '
              '(%d canais)' % _n_base)
    else:
        _out = list(_base_lines)
        for _name, _logo, _live in _added:
            _logo_attr = (' tvg-logo="%s"' % attr(_logo)) if _logo else ''
            _fb = ''
            if len(_live) > 1:
                _fb = ' x-fallback="%s"' % '|'.join(
                    quote(u, safe='') for u in _live[1:])
            _nome = re.sub(r'["\r\n]+', ' ', _name).replace(
                ',', ' -').strip()
            _out.append('#EXTINF:-1%s group-title="%s"%s,%s'
                        % (_logo_attr, _ABERTOS_CAT, _fb, _nome))
            _out.append(_live[0])
        if len(_added) + _n_base < 392:
            raise RuntimeError('total abaixo de 392: lista mantida')
        write_atomic(out_path('saimo-canais.m3u'),
                     '\n'.join(_out) + '\n')
        print('canais-abertos: %d atuais intactos + %d novos vivos '
              'adicionados = %d canais (fontes abertas ok: %d/%d)'
              % (_n_base, len(_added), _n_base + len(_added),
                 _src_ok, len(_ABERTOS_SOURCES)))
except Exception as e:
    print('::warning::canais-abertos: adicao falhou (lista '
          'publicada mantida, ciclo segue):', e)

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
    # Rota do guia: origem primeiro; se ela cair (HTTP 522 desde
    # 27/12/2026), reserva publica BrazilTVEPG (feeds XMLTV abertos,
    # atualizados 5x/dia) casa por nome e mantem o guia vivo. As
    # travas anti-guia-magro abaixo valem igual pras duas rotas:
    # reserva fraca nao sobrescreve o epg.json publicado.
    # JTV_EPG_GUIA_URL / JTV_EPG_RESERVA_URLS: so p/ teste local.
    alias, feeds, epg_route = {}, [], 'origem'
    try:
        guia = fetch_text(os.environ.get(
            'JTV_EPG_GUIA_URL',
            'https://canais-saimo.pages.dev/guia.txt'))
        for line in guia.splitlines():
            parts = line.split('\t')
            if len(parts) == 3 and parts[0] == 'alias':
                alias[norm(parts[1])] = norm(parts[2])
            elif len(parts) == 3 and parts[0] in ('feed', 'pluto') \
                    and re.match(r"https?://[^\s\"']+$", parts[2].strip()):
                feeds.append(parts[2].strip())
        if not feeds:
            raise ValueError('guia da origem sem feeds')
    except Exception as e:
        print('::warning::epg: guia da origem falhou (%s); '
              'tentando reserva BrazilTVEPG' % e)
        epg_route = 'reserva BrazilTVEPG'
        _reserva = os.environ.get('JTV_EPG_RESERVA_URLS')
        feeds = ([u.strip() for u in _reserva.split(',') if u.strip()]
                 if _reserva else [
            'https://raw.githubusercontent.com/limaalef/BrazilTVEPG'
            '/main/claro.xml',
            'https://raw.githubusercontent.com/limaalef/BrazilTVEPG'
            '/main/vivoplay.xml',
            'https://raw.githubusercontent.com/limaalef/BrazilTVEPG'
            '/main/globo.xml',
            'https://raw.githubusercontent.com/limaalef/BrazilTVEPG'
            '/main/epg.xml',
            'https://raw.githubusercontent.com/limaalef/BrazilTVEPG'
            '/main/xsports.xml',
        ])
        # aliases minimos e seguros (nome na nossa lista -> nome no
        # feed reserva); grade nacional nunca casa canal regional
        alias = {
            'record sp': 'record sao paulo',
            'band news': 'bandnews',
            'globonews': 'globo news',
            # grade local SP real nos feeds (medido 02/01/2027);
            # regional alem de SP nao existe em fonte aberta
            'band sp': 'band sp local',
            'sbt sp': 'sbt sao paulo',
            # aliases seguros medidos 02/01/2027 contra os feeds
            # atuais (mesmo canal, nome curto no feed); nenhum
            # mapeia grade nacional/SP em afiliada regional
            'canal futura': 'futura',
            'cartoon network': 'cartoon',
            'discovery channel': 'discovery',
            'discovery id': 'id',
            'tv cultura': 'cultura',
            'tv gazeta': 'gazeta',
            'playtv': 'play tv',
            'n sports': 'nsports',
            'usa network': 'usa',
            'nhk world': 'nhk',
            'rai italia': 'rai',
            'rbi tv': 'rbi',
            'l ke': 'like',
            'times brasil': 'times exclusivo cnbc',
            'x sports': 'xsports',
            'novo tempo': 'tv novo tempo',
            'recordtv sao paulo': 'record sao paulo',
            'paramount 03': 'paramount 3',
        }
    print('epg: rota do guia:', epg_route)
    wanted = {}
    for c in channels:
        n = norm(c['name'])
        wanted.setdefault(alias.get(n, n), []).append(n)
    # defeito medido 02/01/2027: wanted nascia so dos nomes da
    # origem (392) e os abertos adicionados nunca casavam guia.
    # Uniao com os nomes da lista publicada atual (527).
    try:
        with open(out_path('saimo-canais.m3u'), encoding='utf-8') as _f:
            for _line in _f:
                if _line.startswith('#EXTINF'):
                    _n = norm(_line.rsplit(',', 1)[-1].strip())
                    if _n and _n not in wanted.get(
                            alias.get(_n, _n), []):
                        wanted.setdefault(
                            alias.get(_n, _n), []).append(_n)
    except Exception as _e:
        print('::warning::epg: nomes da lista publicada nao '
              'entraram no casamento:', _e)
    now = time.time()
    lo, hi = now - 1800, now + 48 * 3600  # passado não ocupa vaga do teto
    epg = {}
    epg_total = [0]  # teto de memória: programas coletados
    # deadline GLOBAL do EPG: feed slow-drip não trava a publicação
    # da lista (que já foi escrita; guia é desacoplado)
    epg_deadline = now + 240

    def xmltv_time(v):
        # formatos reais: YYYYMMDDHHMMSS +0000 | ... -03:00 | sem segundos
        # aceita Z (UTC) e sem fuso (XMLTV: padrão é UTC)
        m = re.match(r'^(\d{12})(\d{2})?\s*([+-]\d{2}:?\d{2}|Z)?$',
                     (v or '').strip(), re.I)
        if not m:
            return None
        base = m.group(1) + (m.group(2) or '00')
        try:
            ts = datetime.strptime(base, '%Y%m%d%H%M%S').replace(
                tzinfo=timezone.utc).timestamp()
        except Exception:
            return None
        off = (m.group(3) or '').replace(':', '')
        if off and off.upper() != 'Z':
            sign = 1 if off[0] == '+' else -1
            oh, om = int(off[1:3]), int(off[3:5])
            if oh > 14 or om > 59:
                return None
            ts -= sign * (oh * 3600 + om * 60)
        return ts

    all_orig = set()
    for _v in wanted.values():
        all_orig.update(_v)
    for feed in feeds:
        # early-break certo: só para quando TODOS os canais da lista
        # já têm guia (contagem de chaves enganava com alias)
        if all_orig and all_orig.issubset(set(epg)):
            break
        if time.time() > epg_deadline:
            print('::warning::epg: deadline global atingido, '
                  'publicando lista sem esperar o resto do guia')
            break
        try:
            req = urllib.request.Request(feed, headers={'User-Agent': 'Mozilla/5.0'})
            resp = urllib.request.urlopen(req, timeout=20)
        except Exception as e:
            print('epg: feed falhou', feed, e)
            continue
        id2names = {}
        # programa antes do <channel> dele: buffer por id (com teto),
        # aplicado quando o canal é definido
        pending = {}
        pending_total = [0]
        deadline = min(time.time() + 90, epg_deadline)
        def add_prog(hit, start, stop, title):
            if not title or start is None or stop is None:
                return
            if not (stop > start and stop - start <= 24 * 3600
                    and stop > lo and start <= hi):
                return
            title = title.strip()[:200]
            if not title:
                return
            for n in hit:
                for orig in wanted[n]:
                    lst = epg.setdefault(orig, [])
                    if len(lst) >= 200 or epg_total[0] >= 60000:
                        continue
                    lst.append([int(start), int(stop), title])
                    epg_total[0] += 1
        try:
            # lê com teto e prazo total antes de parsear: feed
            # slow-drip não segura o job até o timeout do Actions
            import io as _io
            _chunks, _total = [], 0
            while True:
                if time.time() > deadline:
                    raise TimeoutError('feed lento demais')
                _chunk = resp.read(262144)
                if not _chunk:
                    break
                _total += len(_chunk)
                if _total > 90_000_000:
                    raise ValueError('feed grande demais')
                _chunks.append(_chunk)
            context = ET.iterparse(_io.BytesIO(b''.join(_chunks)),
                                   events=('start', 'end'))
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
                        for (st_, sp_, ti_) in pending.pop(
                                elem.get('id'), []):
                            add_prog(hit, st_, sp_, ti_)
                elif elem.tag == 'programme':
                    start = xmltv_time(elem.get('start'))
                    stop = xmltv_time(elem.get('stop'))
                    title_el = elem.find('title')
                    title = title_el.text if title_el is not None else ''
                    hit = id2names.get(elem.get('channel'))
                    if hit:
                        add_prog(hit, start, stop, title)
                    elif pending_total[0] < 20000:
                        pending.setdefault(elem.get('channel'),
                                           []).append((start, stop, title))
                        pending_total[0] += 1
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
        last_stop = 0
        for prog in sorted(epg[k]):
            key = (prog[0], prog[2])
            if key in seen or prog[1] <= now:
                continue
            # dedup de sobreposição: programa que começa antes do
            # anterior terminar (mesmo canal, feeds repetidos) sai
            if prog[0] < last_stop:
                continue
            seen.add(key)
            uniq.append(prog)
            last_stop = prog[1]
        # teto 72 (era 36 e encurtava o horizonte de 48h)
        epg[k] = uniq[:72]
        if not epg[k]:
            del epg[k]
    # mesma trava pro guia: nao sobrescreve guia bom com vazio/magro
    prev_epg, prev_generated, prev_progs = 0, 0, 0
    try:
        with open(out_path('epg.json'), encoding='utf-8') as f:
            prev_data = json.load(f)
            prev_epg = len(prev_data.get('channels', {}))
            prev_generated = prev_data.get('generated', 0)
            prev_progs = sum(len(v) for v in
                             prev_data.get('channels', {}).values())
    except Exception:
        pass
    new_progs = sum(len(v) for v in epg.values())
    horizon_h = ((max(p[1] for v in epg.values() for p in v) - now) / 3600
                 if new_progs else 0)
    epg_problems = []
    if len(epg) < 60:
        epg_problems.append('só %d canais' % len(epg))
    # piso ancorado: degradação em degraus (167->90->50) não passa
    if prev_epg >= 100 and len(epg) < 100:
        epg_problems.append('abaixo do piso ancorado de 100 canais '
                            '(%d, anterior %d)' % (len(epg), prev_epg))
    if prev_progs >= 2000 and new_progs < 2000:
        epg_problems.append('abaixo do piso ancorado de 2000 '
                            'programas (%d)' % new_progs)
    if prev_epg and len(epg) < prev_epg * 0.5:
        epg_problems.append('canais caíram >50%% (%d->%d)'
                            % (prev_epg, len(epg)))
    if new_progs < 500:
        epg_problems.append('só %d programas' % new_progs)
    if prev_progs and new_progs < prev_progs * 0.5:
        epg_problems.append('programas caíram >50%% (%d->%d)'
                            % (prev_progs, new_progs))
    if horizon_h < 18:
        epg_problems.append('horizonte de só %.0fh (< 18h)' % horizon_h)
    if epg_problems:
        print('::warning::epg: guia novo fraco (%s); '
              'guia publicado mantido.' % '; '.join(epg_problems))
        if prev_generated and (now - prev_generated) / 3600 > 24:
            print('::warning::epg publicado tem %.0fh de idade (>24h) '
                  'e o guia novo não passou na guarda'
                  % ((now - prev_generated) / 3600))
    else:
        write_atomic(out_path('epg.json'), json.dumps(
            {'generated': int(now), 'channels': epg},
            ensure_ascii=False, separators=(',', ':')))
        print('epg.json:', len(epg), 'canais com guia de', len(channels),
              '(rota:', epg_route + ')')
except Exception as e:
    print('::warning::epg: falhou (lista segue sem guia novo):', e)
    try:
        with open(out_path('epg.json'), encoding='utf-8') as f:
            age_h = (time.time() - json.load(f).get('generated', 0)) / 3600
        if age_h > 24:
            print('::warning::epg publicado tem %.0fh de idade' % age_h)
    except Exception:
        pass

# ---- Novelinhas de frutas (novelinhas.json) ----
# Dramas verticais curtos de frutas falantes dos canais OFICIAIS no
# YouTube (embed liberado, conferido 2026-12-26). O RSS público
# (feeds/videos.xml?channel_id=) não tem CORS, então quem busca é
# este conversor no Actions — igual ao EPG — e o app lê o JSON
# pronto ao lado do .m3u. Nada de contornar app fechado
# (DramaBox/ReelShort): só vídeo público com embed do YouTube.
# Falha de um canal não derruba os outros, a lista nem o EPG
# (bloco desacoplado, no fim, com trava anti-vazio própria).
NOVELINHA_CHANNELS = [
    # (nome, channel_id, estrito) — estrito = canal não dedicado só
    # a frutas: título precisa citar fruta/personagem pra entrar
    ('Vila das Frutas', 'UCRX0l969tbpu2Tnelnz4M_A', False),
    ('Frutas Enlouquecidas', 'UCNzWXO87abuoR7TDoTYj0Eg', False),
    ('Avctor Studios', 'UCqentVyFdlTTAZqoLdzUp1g', True),
    ('Frutasemcena', 'UCSNiMtYMc34wxuJLxmf89Iw', False),
]
# Mundo da Gabi ficou fora: títulos só de emoji no RSS, sem como
# filtrar relevância nem montar grade legível.
NOVELINHA_KEYWORDS = re.compile(
    r'fruta|morango|moranguete|boquenilce|banana|ma[çc][ãa]|abacaxi|'
    r'laranja|melancia|lim[ãa]o|p[êe]ra|p[êe]ssego|cereja|kiwi|manga|'
    r'uva|novelinha|vila das frutas', re.I)
NOVELINHA_FRUIT_EMOJI = ('🍓', '🍌', '🍎', '🍏', '🍐', '🍊', '🍋',
                         '🍉', '🍇', '🍒', '🍑', '🥭', '🍍', '🥝')
NOVELINHA_VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
NOVELINHA_MAX = 120

def novelinha_relevant(title, strict):
    t = (title or '').strip()
    # título sem letra (só emoji/símbolo) não monta grade legível
    if not re.search(r'[A-Za-zÀ-ÿ]', t):
        return False
    # live/ao vivo não é episódio de novelinha
    if re.search(r'\b(live|ao vivo)\b', t, re.I):
        return False
    if not strict:
        return True
    return bool(NOVELINHA_KEYWORDS.search(t)) or \
        any(e in t for e in NOVELINHA_FRUIT_EMOJI)

def _novelinha_published(v):
    # RSS do YouTube: 2026-12-25T12:34:56+00:00
    try:
        return int(datetime.strptime(
            (v or '').strip()[:19], '%Y-%m-%dT%H:%M:%S').replace(
            tzinfo=timezone.utc).timestamp())
    except Exception:
        return 0

def parse_novelinhas_rss(xml_text, channel_name, channel_id, strict):
    items = []
    root = ET.fromstring(xml_text)
    for entry in root.iter():
        if not entry.tag.endswith('}entry') and entry.tag != 'entry':
            continue
        video_id = title = published = thumb = ''
        for child in entry:
            tag = child.tag.rsplit('}', 1)[-1]
            if tag == 'videoId':
                video_id = (child.text or '').strip()
            elif tag == 'title':
                title = re.sub(r'\s+', ' ', child.text or '').strip()
            elif tag == 'published':
                published = child.text or ''
            elif tag == 'group':  # media:group > media:thumbnail
                for sub in child:
                    if sub.tag.rsplit('}', 1)[-1] == 'thumbnail':
                        thumb = sub.get('url') or ''
        if not NOVELINHA_VIDEO_ID.match(video_id):
            continue
        if not novelinha_relevant(title, strict):
            continue
        if not re.match(r'https://i\.ytimg\.com/', thumb or ''):
            thumb = 'https://i.ytimg.com/vi/%s/hqdefault.jpg' % video_id
        items.append({'videoId': video_id, 'title': title[:200],
                      'channel': channel_name, 'channelId': channel_id,
                      'published': _novelinha_published(published),
                      'thumb': thumb})
    return items

def merge_novelinhas(per_channel):
    # dedupe por videoId, por (canal, título normalizado) e por
    # título longo idêntico entre canais (mesmo episódio repostado);
    # mais novos primeiro, teto NOVELINHA_MAX
    seen_id, seen_title, out = set(), set(), []
    for items in per_channel:
        for it in items:
            tnorm = norm_name(it['title'])
            long_key = ('*', tnorm) if len(tnorm) >= 25 else None
            if it['videoId'] in seen_id:
                continue
            if (it['channelId'], tnorm) in seen_title:
                continue
            if long_key and long_key in seen_title:
                continue
            seen_id.add(it['videoId'])
            seen_title.add((it['channelId'], tnorm))
            if long_key:
                seen_title.add(long_key)
            out.append(it)
    out.sort(key=lambda it: -(it['published'] or 0))
    return out[:NOVELINHA_MAX]


# ---- Novelinhas como séries (1.9.3): agrupar e ordenar ----
# O RSS vem do mais novo pro mais velho e mistura séries/canais:
# a Bruna via Ep. 10 antes do Ep. 1. Aqui cada vídeo ganha
# série/temporada/episódio extraídos do título e o JSON sai com
# "series" já agrupado e episódios em ordem crescente. "items"
# continua (formato antigo, app velho segue lendo) com os mesmos
# campos a mais. O app também sabe agrupar sozinho se receber o
# formato antigo (cache/semente), com a mesma regra.
_NOV_EP_RE = re.compile(
    r'(?:epis[oó]dios?|ep\.?|parte|cap[ií]tulos?|cap\.?|#)\s*0*(\d{1,4})(?!\d)',
    re.I)
_NOV_RANGE_RE = re.compile(
    r'epis[oó]dios?\s*0*(\d{1,4})\s*(?:ao|a|-)\s*0*(\d{1,4})\b', re.I)
_NOV_SEASON_RE = re.compile(r'temporada\s*0*(\d{1,2})\b', re.I)

def _nov_clean(text):
    t = re.sub(r'#\S+', ' ', text or '')
    t = _NOV_SEASON_RE.sub(' ', t)
    t = re.sub(r'\s+', ' ', t).strip(' \t|—–-·:,.')
    return t.strip()

def _nov_series_id(channel, series):
    return (norm_name(channel).replace(' ', '-') + '|' +
            norm_name(series).replace(' ', '-'))

def novelinha_parse(title, channel):
    raw = re.sub(r'\s+', ' ', title or '').strip()
    t = re.sub(r'#\S+', ' ', raw)
    t = re.sub(r'\s+', ' ', t).strip()
    season_m = _NOV_SEASON_RE.search(t)
    season = int(season_m.group(1)) if season_m else 1
    range_m = _NOV_RANGE_RE.search(t)
    ep_m = _NOV_EP_RE.search(t)
    episode = int(range_m.group(1)) if range_m else \
        (int(ep_m.group(1)) if ep_m else 0)
    episode_end = int(range_m.group(2)) if range_m else 0
    complete = bool(re.search(r'hist[oó]ria completa', t, re.I))
    series, ep_title, kind = '', '', 'episode'
    if complete and not range_m:
        # história fechada num vídeo só: junta todas do canal
        series, kind = 'Histórias completas', 'complete'
        ep_title = _nov_clean(re.split(
            r'\s*[-—–]\s*novela das frutas|\s*\|', t, flags=re.I)[0])
    elif '|' in t:
        left, right = [x.strip() for x in t.split('|', 1)]
        if re.match(r'especial\s*:', left, re.I):
            series = _nov_clean(re.sub(r'^especial\s*:\s*', '', left,
                                       flags=re.I))
            ep_title = _nov_clean(_NOV_RANGE_RE.sub(' ', right))
            kind = 'compilation' if range_m else 'extra'
        elif _NOV_EP_RE.search(right) and \
                len(_nov_clean(_NOV_EP_RE.sub(' ', right))) >= 3:
            # "Título do ep | Vila das Frutas — Ep. 10"
            series = _nov_clean(_NOV_EP_RE.sub(' ', right))
            ep_title = _nov_clean(left)
        elif _NOV_EP_RE.search(left) and _nov_clean(right):
            # "Parte 03 | amor bandido"
            series = _nov_clean(right)
    if not series:
        m = re.match(r'(?:parte|epis[oó]dio|ep\.?|cap[ií]tulo|cap\.?)'
                     r'\s*0*\d{1,4}\s*[-—–:]\s*(.+)$', t, re.I)
        if m:
            # "Parte 11 - A flor que ficou pobre"
            series = _nov_clean(m.group(1))
    if not series:
        m = re.match(r'^(.+?)\s*[—–-]\s*(.+?)\s*[·|]\s*'
                     r'(?:epis[oó]dios?|ep\.?)\s*0*\d{1,4}', t, re.I)
        if m:
            # "Título — As Aventuras da Boquenilce · Episódio 100"
            ep_title, series = _nov_clean(m.group(1)), _nov_clean(m.group(2))
    if not series and episode:
        base = _nov_clean(_NOV_RANGE_RE.sub(
            ' ', _NOV_EP_RE.sub(' ', t)))
        base = _nov_clean(re.sub(r'hist[oó]ria completa', ' ', base,
                                 flags=re.I))
        # "Vila das Frutas Ep. 9 - A traicao": série antes do ep
        head = _nov_clean(re.split(
            r'(?:epis[oó]dios?|ep\.?|parte|cap[ií]tulo|cap\.?)\s*0*\d',
            t, flags=re.I)[0])
        series = head if len(head) >= 3 else base
        if not ep_title and ' - ' in t and head:
            tail = _nov_clean(t.rsplit(' - ', 1)[-1])
            if tail and norm_name(tail) != norm_name(series):
                ep_title = tail
    if not series:
        if re.search(r'grava[çc][ãa]o', t, re.I):
            series, kind = 'Bastidores e gravações', 'extra'
        elif '—' in t or ' - ' in t:
            parts = re.split(r'\s*[—–-]\s*', t, maxsplit=1)
            if len(parts) == 2 and 3 <= len(_nov_clean(parts[0])) <= 40:
                series, ep_title, kind = \
                    _nov_clean(parts[0]), _nov_clean(parts[1]), 'extra'
        if not series:
            series, kind = 'Outros vídeos', 'extra'
            ep_title = _nov_clean(t)
    if not ep_title:
        ep_title = ('Episódios %d a %d' % (episode, episode_end)
                    if episode_end else
                    'Episódio %d' % episode if episode else _nov_clean(t))
    return {'series': series[:80],
            'seriesId': _nov_series_id(channel, series),
            'season': season, 'episode': episode,
            'episodeEnd': episode_end,
            'episodeTitle': ep_title[:160], 'kind': kind}

def group_novelinhas(items):
    # anota cada item e devolve (items, series) com episódios em
    # ordem crescente (temporada, episódio, publicação)
    annotated, by_id, order = [], {}, []
    for it in items:
        a = dict(it)
        a.update(novelinha_parse(it['title'], it['channel']))
        annotated.append(a)
        sid = a['seriesId']
        if sid not in by_id:
            by_id[sid] = {'id': sid, 'name': a['series'],
                          'channel': a['channel'],
                          'channelId': a['channelId'],
                          'thumb': a['thumb'], 'latest': 0,
                          '_eps': []}
            order.append(sid)
        by_id[sid]['_eps'].append(a)
        by_id[sid]['latest'] = max(by_id[sid]['latest'],
                                   a['published'] or 0)
    series = []
    for sid in order:
        s = by_id[sid]
        s['_eps'].sort(key=lambda e: (
            e['season'], e['episode'] or 9999, e['published'] or 0))
        s['thumb'] = s['_eps'][0]['thumb']
        s['episodes'] = [e['videoId'] for e in s['_eps']]
        s['count'] = len(s['episodes'])
        del s['_eps']
        series.append(s)
    series.sort(key=lambda s: -(s['latest'] or 0))
    return annotated, series

try:
    if os.environ.get('JTV_SKIP_NOVELINHAS'):
        raise RuntimeError('pulado (JTV_SKIP_NOVELINHAS)')
    per_channel, ok_channels = [], 0
    for ch_name, ch_id, ch_strict in NOVELINHA_CHANNELS:
        try:
            rss = fetch_text(
                'https://www.youtube.com/feeds/videos.xml?channel_id='
                + ch_id, cap=1_000_000, total_timeout=25)
            got = parse_novelinhas_rss(rss, ch_name, ch_id, ch_strict)
            per_channel.append(got)
            ok_channels += 1
            print('novelinhas:', ch_name, len(got), 'vídeos')
        except Exception as e:
            # um canal fora do ar não derruba os outros nem a lista
            print('::warning::novelinhas: canal falhou (%s): %s'
                  % (ch_name, e))
            per_channel.append([])
    novelinhas = merge_novelinhas(per_channel)
    prev_nov, prev_nov_generated = 0, 0
    try:
        with open(out_path('novelinhas.json'), encoding='utf-8') as f:
            prev_data = json.load(f)
            prev_nov = len(prev_data.get('items', []))
            prev_nov_generated = prev_data.get('generated', 0)
    except Exception:
        pass
    # trava anti-vazio: não sobrescreve grade boa com vazia/magra
    # (RSS fora do ar em massa); sem anterior, só grava se tiver
    # o mínimo — senão o app usa a semente embutida
    if len(novelinhas) < 8 or ok_channels < 2 or \
            (prev_nov >= 30 and len(novelinhas) < 30) or \
            (prev_nov and len(novelinhas) < prev_nov * 0.4):
        print('::warning::novelinhas: grade nova fraca (%d vídeos, '
              '%d canais ok); publicado mantido.'
              % (len(novelinhas), ok_channels))
        if prev_nov_generated and \
                (time.time() - prev_nov_generated) / 3600 > 48:
            print('::warning::novelinhas.json publicado tem %.0fh '
                  'de idade (>48h)'
                  % ((time.time() - prev_nov_generated) / 3600))
    else:
        nov_items, nov_series = group_novelinhas(novelinhas)
        write_atomic(out_path('novelinhas.json'), json.dumps(
            {'generated': int(time.time()), 'items': nov_items,
             'series': nov_series},
            ensure_ascii=False, separators=(',', ':')))
        print('novelinhas.json:', len(novelinhas), 'vídeos em',
              len(nov_series), 'séries de', ok_channels, 'canais')
except Exception as e:
    print('::warning::novelinhas: falhou (lista/EPG seguem):', e)

# ---- Sonda de saude dos canais (saude-canais.json) ----
# Missao 02/01/2027: medir toda rodada quantos canais respondem,
# sem podar/promover nada (so medir e registrar). 403/timeout =
# inconclusivo, NUNCA morto. Falha da sonda vira aviso e nao
# derruba lista/EPG/novelinhas. Relatorio sem enderecos.
try:
    if os.environ.get('JTV_SKIP_SAUDE'):
        raise RuntimeError('pulado (JTV_SKIP_SAUDE)')
    if os.environ.get('JTV_SAUDE_FAIL'):
        raise RuntimeError('falha simulada (JTV_SAUDE_FAIL)')
    import concurrent.futures as _cf
    import socket as _socket
    import urllib.error as _uerr
    from urllib.parse import unquote as _unquote, urljoin as _urljoin

    def _parse_published():
        chans, name, fallbacks = [], None, []
        with open(out_path('saimo-canais.m3u'), encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line.startswith('#EXTINF'):
                    name = line.rsplit(',', 1)[-1].strip()
                    m = re.search(r'x-fallback="([^"]*)"', line)
                    fallbacks = ([_unquote(u) for u in m.group(1).split('|') if u]
                                 if m else [])
                elif line.startswith('http') and name:
                    chans.append({'name': name,
                                  'fontes': [line] + fallbacks})
                    name, fallbacks = None, []
        return chans

    def _fetch_head(url, cap=65536, timeout=6):
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0', 'Range': 'bytes=0-%d' % (cap - 1)})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, (resp.headers.get('Content-Type') or ''), \
                resp.read(cap), resp.geturl()

    def _probe_source(url):
        # vivo | morto | inconclusivo
        try:
            status, ctype, body, final = _fetch_head(url)
        except _uerr.HTTPError as e:
            return 'morto' if e.code in (404, 410) else 'inconclusivo'
        except _uerr.URLError as e:
            if isinstance(getattr(e, 'reason', None), _socket.gaierror):
                return 'morto'  # DNS nao resolve
            return 'inconclusivo'
        except Exception:
            return 'inconclusivo'
        if status in (404, 410):
            return 'morto'
        if status != 200 and status != 206:
            return 'inconclusivo'
        text = body.decode('utf-8', 'replace')
        low = text.lower()
        is_hls = '#extm3u' in low
        is_dash = '<mpd' in low or 'dash+xml' in ctype.lower()
        if is_dash:
            return 'vivo'
        if is_hls:
            # primeiro segmento/variante: 404 = playlist oca (morto);
            # outra falha nao condena (pode ser rede/geo)
            seg = None
            for ln in text.splitlines():
                ln = ln.strip()
                if ln and not ln.startswith('#'):
                    seg = ln
                    break
            if not seg:
                return 'morto'  # playlist sem segmento = arquivo de erro
            try:
                s2, _c2, _b2, _f2 = _fetch_head(_urljoin(final, seg),
                                                cap=8192, timeout=6)
                if s2 in (404, 410):
                    return 'morto'
            except _uerr.HTTPError as e:
                if e.code in (404, 410):
                    return 'morto'
            except Exception:
                pass
            return 'vivo'
        if 'video' in ctype.lower() or 'mpegurl' in ctype.lower() \
                or 'octet-stream' in ctype.lower():
            # stream direto sem manifest legivel no trecho lido
            return 'vivo' if len(body) > 1024 else 'inconclusivo'
        # 200 mas corpo e pagina/texto de erro, nao video nem playlist
        if len(body) < 4096 and ('error' in low or 'not found' in low
                                 or '<html' in low):
            return 'morto'
        return 'inconclusivo'

    _chans = _parse_published()
    _urls = []
    for _c in _chans:
        for _u in _c['fontes']:
            if _u not in _urls:
                _urls.append(_u)
    _results = {}
    _deadline = time.time() + 300
    with _cf.ThreadPoolExecutor(max_workers=24) as _pool:
        _futs = {_pool.submit(_probe_source, u): u for u in _urls}
        for _fut in _cf.as_completed(_futs, timeout=320):
            try:
                _results[_futs[_fut]] = _fut.result()
            except Exception:
                _results[_futs[_fut]] = 'inconclusivo'
            if time.time() > _deadline:
                break
    _classes = {'respondendo': [], 'so_reserva': [],
                'morto': [], 'inconclusivo': []}
    for _c in _chans:
        _states = [_results.get(u, 'inconclusivo') for u in _c['fontes']]
        if _states and _states[0] == 'vivo':
            _classes['respondendo'].append(_c['name'])
        elif 'vivo' in _states:
            _classes['so_reserva'].append(_c['name'])
        elif _states and all(s == 'morto' for s in _states):
            _classes['morto'].append(_c['name'])
        else:
            _classes['inconclusivo'].append(_c['name'])
    _report = {
        'generated': int(time.time()),
        'total': len(_chans),
        'respondendo': len(_classes['respondendo']),
        'so_reserva': len(_classes['so_reserva']),
        'morto': len(_classes['morto']),
        'inconclusivo': len(_classes['inconclusivo']),
        'nomes_so_reserva': sorted(_classes['so_reserva']),
        'nomes_morto': sorted(_classes['morto']),
        'nomes_inconclusivo': sorted(_classes['inconclusivo']),
        'nota': 'sonda da maquina da automacao; 403/timeout = '
                'inconclusivo (pode abrir na rede do usuario), '
                'nunca poda; poda/promocao so com morto definitivo '
                'em 2 rodadas seguidas e decisao registrada',
    }
    write_atomic(out_path('saude-canais.json'), json.dumps(
        _report, ensure_ascii=False, indent=1))
    print('saude-canais.json: %d canais, %d respondendo, %d so '
          'reserva, %d mortos, %d inconclusivos'
          % (_report['total'], _report['respondendo'],
             _report['so_reserva'], _report['morto'],
             _report['inconclusivo']))
except Exception as e:
    print('::warning::saude-canais: sonda falhou (ciclo segue):', e)
