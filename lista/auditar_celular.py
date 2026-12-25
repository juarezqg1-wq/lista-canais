#!/usr/bin/env python3
"""Auditoria: quais canais tocam no celular (hls.js/MSE em página https)?

Sonda TODAS as fontes de lista/saimo-canais.m3u com ffprobe (codec e
resolução, paralelismo moderado, timeouts reconferidos com 30 s) e
classifica: tocável no celular = fonte https, não-DASH (.mpd o hls.js
não toca), codec H.264/VP9/AV1/MPEG-4. HEVC o MSE do Chrome Android
não decodifica; http é mixed content na página https. Na TV (HLS
nativo) HEVC e http tocam normalmente — isto é só sobre o celular.

Uso: python3 lista/auditar_celular.py   (precisa de ffprobe no PATH)
Gera lista/auditoria-celular.md com a lista dos canais só-TV.
Rodada de 2026-12-25: 242 tocáveis, 150 sem fonte celular
(74 HEVC sem reserva H.264, 57 só-http, 19 fonte morta/403).
Reservas extras H.264 ficam em EXTRA_FALLBACKS no converter.py.
"""
import json, re, subprocess, sys, urllib.parse
from concurrent.futures import ThreadPoolExecutor

PHONE = {'h264', 'vp9', 'av1', 'mpeg4'}


def parse(path):
    channels, cur = [], None
    for line in open(path, encoding='utf-8'):
        line = line.strip()
        if line.startswith('#EXTINF'):
            m = re.search(r'x-fallback="([^"]*)"', line)
            fb = [urllib.parse.unquote(s) for s in m.group(1).split('|')] if m else []
            cur = {'name': line.rsplit(',', 1)[-1].strip(),
                   'sources': [], 'fallback': fb}
            channels.append(cur)
        elif line.startswith('http') and cur is not None:
            cur['sources'] = [line] + cur.pop('fallback')
    return channels


def probe(url, timeout=14):
    try:
        r = subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
             '-show_entries', 'stream=codec_name,width,height',
             '-of', 'csv=p=0', url],
            capture_output=True, text=True, timeout=timeout)
        out = r.stdout.strip().splitlines()
        if out:
            p = out[0].split(',')
            return {'codec': p[0], 'w': p[1] if len(p) > 1 else '',
                    'h': p[2] if len(p) > 2 else ''}
        return {'codec': '', 'err': r.stderr.strip()[-60:]}
    except subprocess.TimeoutExpired:
        return {'codec': '', 'err': 'timeout'}
    except Exception as e:
        return {'codec': '', 'err': str(e)[:60]}


def phone_ok(c):
    return any(u.startswith('https://') and not u.lower().split('?')[0].endswith('.mpd') and
               c['probe'][str(j)]['codec'] in PHONE
               for j, u in enumerate(c['sources']))


def main():
    channels = parse('lista/saimo-canais.m3u')
    jobs = [(i, j, u) for i, c in enumerate(channels)
            for j, u in enumerate(c['sources'])]
    print(len(channels), 'canais,', len(jobs), 'fontes')
    with ThreadPoolExecutor(max_workers=24) as ex:
        for (i, j, _), r in zip(jobs, ex.map(lambda t: probe(t[2]), jobs)):
            channels[i].setdefault('probe', {})[str(j)] = r
    # timeout pode ser fonte lenta viva: reconfere com 30 s
    slow = [(i, j, u) for i, c in enumerate(channels)
            for j, u in enumerate(c['sources'])
            if u.startswith('https://') and
            c['probe'][str(j)].get('err') == 'timeout']
    with ThreadPoolExecutor(max_workers=12) as ex:
        for (i, j, _), r in zip(slow,
                                ex.map(lambda t: probe(t[2], 30), slow)):
            channels[i]['probe'][str(j)] = r
    bad = [c for c in channels if not phone_ok(c)]

    def cat(c):
        if any(u.startswith('https://') and
               c['probe'][str(j)]['codec'] == 'hevc'
               for j, u in enumerate(c['sources'])):
            return 'HEVC sem reserva H.264'
        if c['sources'] and all(u.startswith('http://') for u in c['sources']):
            return 'só http (mixed content)'
        return 'fonte morta/403/timeout'

    lines = ['# Auditoria canais no celular', '',
             '%d canais: %d tocam no celular, %d sem fonte tocável '
             'no celular (na TV tocam).' % (len(channels),
             len(channels) - len(bad), len(bad)), '']
    for k in ['HEVC sem reserva H.264', 'só http (mixed content)',
              'fonte morta/403/timeout']:
        lst = [c['name'] for c in bad if cat(c) == k]
        lines += ['## %s (%d)' % (k, len(lst)), ''] + \
                 ['- ' + n for n in lst] + ['']
    open('lista/auditoria-celular.md', 'w', encoding='utf-8').write(
        '\n'.join(lines))
    print('tocáveis:', len(channels) - len(bad), '| só-TV:', len(bad))
    print('relatório: lista/auditoria-celular.md')


if __name__ == '__main__':
    sys.exit(main())
