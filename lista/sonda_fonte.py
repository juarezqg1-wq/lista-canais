#!/usr/bin/env python3
"""Sonda horaria da fonte original (decisao do Juarez 02/01/2027).

Testa so as 3 rotas ja conhecidas do projeto. Grava o estado
(up/down) num arquivo de estado (cache do Actions) e emite
dispatch=true SOMENTE na transicao fora -> dentro. Enquanto fora:
nenhum commit, nenhum disparo, nenhum spam.
"""
import os
import sys
import urllib.request

ROUTES = [
    ("canais", "https://canais-saimo.pages.dev/canais.txt"),
    ("guia", "https://canais-saimo.pages.dev/guia.txt"),
    ("indice", "https://filmes-saimo.pages.dev/indice.txt"),
]


def probe(url):
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0",
                      "Range": "bytes=0-4095"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read(4096)
            return resp.status in (200, 206) and len(body) > 100
    except Exception:
        return False


def main():
    state_path = sys.argv[1] if len(sys.argv) > 1 else ".sonda-estado"
    forced = os.environ.get("JTV_SONDA_FORCE", "").strip().lower()
    if forced in ("up", "down"):
        current = forced
        results = {name: forced == "up" for name, _ in ROUTES}
    else:
        results = {name: probe(url) for name, url in ROUTES}
        # volta de verdade = pelo menos 2 das 3 rotas respondendo
        current = "up" if sum(results.values()) >= 2 else "down"
    try:
        with open(state_path, encoding="utf-8") as f:
            previous = f.read().strip().lower()
    except Exception:
        previous = "down"
    if previous not in ("up", "down"):
        previous = "down"
    dispatch = previous == "down" and current == "up"
    with open(state_path, "w", encoding="utf-8") as f:
        f.write(current + "\n")
    print("sonda-fonte: rotas=%s anterior=%s atual=%s dispatch=%s"
          % (results, previous, current, dispatch))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as f:
            f.write("dispatch=%s\n" % ("true" if dispatch else "false"))
            f.write("estado=%s\n" % current)
    return 0


if __name__ == "__main__":
    sys.exit(main())
