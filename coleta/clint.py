#!/usr/bin/env python3
"""API da Clint direto (chave CLINT_TOKEN no cofre do GitHub, nunca no código).

  python3 coleta/clint.py sonda -> testa os endpoints e imprime SÓ status, nomes de campos e totais (o log do GitHub é público)
"""
import json, os, sys, urllib.request, urllib.parse, urllib.error

BASE = "https://api.clint.digital/v1"


def get(path, params=None):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"api-token": os.environ.get("CLINT_TOKEN", ""), "Accept": "application/json", "User-Agent": "placar-ah"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.status, json.loads(r.read().decode() or "null")
    except urllib.error.HTTPError as e:
        return e.code, {"erro": e.read().decode()[:200]}
    except Exception as e:
        return 0, {"erro": str(e)[:200]}


def forma(o):
    """Só a estrutura: chaves e tipos, sem nenhum valor."""
    if isinstance(o, dict):
        return {k: forma(v) if isinstance(v, (dict, list)) else type(v).__name__ for k, v in o.items()}
    if isinstance(o, list):
        return [forma(o[0])] if o else []
    return type(o).__name__


def sonda():
    for path in ["/deals", "/origins", "/groups", "/users", "/tags", "/lost_status", "/chats", "/messages", "/activities", "/dashboards", "/account"]:
        st, d = get(path, {"limit": 1})
        meta = {k: v for k, v in d.items() if k in ("totalCount", "total", "count", "page", "limit", "hasNext", "totalPages")} if isinstance(d, dict) else {}
        erro = d.get("erro", "")[:120] if isinstance(d, dict) and "erro" in d else ""
        print(json.dumps({"endpoint": path, "http": st, "meta": meta, "estrutura": forma(d) if st == 200 else None, "erro": erro}, ensure_ascii=False)[:1500])


if __name__ == "__main__":
    if sys.argv[1:2] == ["sonda"]:
        sonda()
    else:
        print(__doc__)
