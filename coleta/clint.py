#!/usr/bin/env python3
"""API da Clint direto (chave CLINT_TOKEN no cofre do GitHub, nunca no código).

  python3 coleta/clint.py sonda   -> testa os endpoints e imprime SÓ status, nomes de campos e totais (o log do GitHub é público)
  python3 coleta/clint.py baixar  -> grava em coleta/raw/ entradas.json, ganhos_alianca.json e clint_emails.json
                                     no mesmo formato das consultas do Claude (substitui essas 3 consultas)
  python3 coleta/clint.py compara -> compara a API com o último retrato do Claude (só porcentagens, sem dados)
"""
import json, os, sys, time, urllib.request, urllib.parse, urllib.error, datetime as dt
from zoneinfo import ZoneInfo

BASE = "https://api.clint.digital"
AQUI = os.path.dirname(os.path.abspath(__file__))
RAW = os.path.join(AQUI, "raw")
TZ = ZoneInfo("America/Sao_Paulo")


def get(path, params=None):
    url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    req = urllib.request.Request(url, headers={"api-token": os.environ.get("CLINT_TOKEN", ""), "Accept": "application/json", "User-Agent": "placar-ah"})
    for tentativa in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, json.loads(r.read().decode() or "null")
        except urllib.error.HTTPError as e:
            if e.code == 429 and tentativa < 2:
                time.sleep(6); continue
            return e.code, {"erro": e.read().decode()[:200]}
        except Exception as e:
            if tentativa < 2:
                time.sleep(3); continue
            return 0, {"erro": str(e)[:200]}


def todas(path, params):
    itens, pag = [], 1
    while True:
        st, d = get(path, {**params, "limit": 1000, "page": pag})
        if st != 200:
            sys.exit(f"Clint respondeu {st} em {path}: {json.dumps(d)[:200]}")
        itens += d.get("data") or []
        if not d.get("hasNext") or pag > 200:
            return itens
        pag += 1


def dia_br(iso):
    if not iso:
        return ""
    t = dt.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return (t.astimezone(TZ) if t.tzinfo else t).date().isoformat()


def nome_user(u, users):
    if isinstance(u, dict):
        return u.get("id") or " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x)
    return users.get(u, u or "")


def baixar(destino=RAW):
    sys.path.insert(0, AQUI)
    from build import intervalos
    iv = intervalos()
    ini = min(a for a, b in iv.values())
    ini = min(ini, (dt.date.fromisoformat(iv["hoje"][0]) - dt.timedelta(days=30)).isoformat())
    fim = iv["hoje"][1]
    origens = {o["id"]: o for o in todas("/v1/origins", {})}
    users = {u["id"]: " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) for u in todas("/v1/users", {})}
    faixa = {"created_at_start": f"{ini}T00:00:00-03:00", "created_at_end": f"{fim}T23:59:59-03:00"}
    deals = {}
    for st in ("OPEN", "WON", "LOST"):
        for d in todas("/v1/deals", {**faixa, "status": st}):
            deals[d["id"]] = d
    ganhos = {}
    for d in todas("/v1/deals", {"status": "WON", "won_at_start": f"{ini}T00:00:00-03:00", "won_at_end": f"{fim}T23:59:59-03:00"}):
        ganhos[d["id"]] = d
    org = lambda d: origens.get(d.get("origin_id")) or {}
    ent, em = {}, {}
    for d in deals.values():
        o = org(d); dia = dia_br(d.get("created_at"))
        k = (o.get("name") or "", (o.get("group") or {}).get("name") or "", dia)
        ent[k] = ent.get(k, 0) + 1
        mail = ((d.get("contact") or {}).get("email") or "").strip().lower()
        if mail:
            k2 = (mail, o.get("name") or "", dia)
            em[k2] = em.get(k2, 0) + 1
    entradas = [{"Origin.name": a, "OriginGroup.name": g, "Deal.createdAt.day": dia, "Deal.count": n} for (a, g, dia), n in sorted(ent.items())]
    emails = [{"Contact.email": m, "Origin.name": a, "Deal.createdAt.day": dia, "Deal.count": n} for (m, a, dia), n in sorted(em.items())]
    gan = []
    for d in ganhos.values():
        o = org(d)
        if "lian" not in (o.get("name") or "").lower():
            continue
        c = d.get("contact") or {}
        gan.append({"TrackStatus.dealId": d["id"], "Deal.value": d.get("value") or 0, "Origin.name": o.get("name") or "",
                    "Contact.email": c.get("email") or "", "Contact.name": c.get("name") or "",
                    "User.name": nome_user(d.get("user") or d.get("won_by"), users),
                    "TrackStatus.date.day": dia_br(d.get("won_at")), "TrackStatus.changeStatus": 1})
    os.makedirs(destino, exist_ok=True)
    for nome, dados in (("entradas.json", entradas), ("clint_emails.json", emails), ("ganhos_alianca.json", gan)):
        with open(os.path.join(destino, nome), "w") as h:
            json.dump(dados, h, ensure_ascii=False)
    print("clint ok", len(deals), "negócios,", len(gan), "ganhos da Aliança, desde", ini)
    chave = os.environ.get("PLACAR_CHAVE")
    if chave:  # cópia cifrada no repositório: a tarefa do Claude usa e não precisa mais dessas 3 consultas
        from build import cifrar
        pacote = {"gerado": dt.datetime.now(TZ).isoformat(timespec="minutes"),
                  "arquivos": {"entradas.json": entradas, "clint_emails.json": emails, "ganhos_alianca.json": gan}}
        with open(os.path.join(AQUI, "clint_api.enc.json"), "w") as h:
            json.dump(cifrar(pacote, chave), h)


def compara():
    """API x último retrato do Claude, por período e produto. Só porcentagens (o log é público)."""
    sys.path.insert(0, AQUI)
    import build
    chave = os.environ["PLACAR_CHAVE"]
    with open(os.path.join(AQUI, "raw_cache.enc.json")) as h:
        cache = build.decifrar(json.load(h), chave)
    tmp = os.path.join(AQUI, "raw_api")
    baixar(tmp)
    def soma(linhas, p):
        a, b = build.intervalos()[p]
        out = {}
        for r in linhas or []:
            d = str(r.get("Deal.createdAt.day") or "")[:10]
            nome = build.funil(r)
            if a <= d <= b and nome and not nome.lower().startswith(build.NAO_LEAD):
                k = build.produto(nome, True); out[k] = out.get(k, 0) + int(build.num(r.get("Deal.count")))
        return out
    api = json.load(open(os.path.join(tmp, "entradas.json")))
    for p in ("hoje", "ontem", "7d", "mes"):
        x, y = soma(cache.get("entradas.json"), p), soma(api, p)
        tx, ty = sum(x.values()), sum(y.values())
        dif = {k: f"{round(100 * (y.get(k, 0) - x.get(k, 0)) / x[k])}%" for k in x if x[k] >= 5}
        print(p, "leads: API/Claude =", f"{round(100 * ty / tx)}%" if tx else "sem base", "| por produto:", json.dumps(dif, ensure_ascii=False))
    g1 = {r["TrackStatus.dealId"] for r in cache.get("ganhos_alianca.json") or []}
    g2 = {r["TrackStatus.dealId"] for r in json.load(open(os.path.join(tmp, "ganhos_alianca.json")))}
    print("ganhos Aliança: iguais", len(g1 & g2), "| só no Claude", len(g1 - g2), "| só na API", len(g2 - g1))
    print("vendedor reconhecido nos ganhos da API:", sum(1 for r in json.load(open(os.path.join(tmp, "ganhos_alianca.json"))) if build.quem(r["User.name"])), "de", len(g2))


def forma(o):
    if isinstance(o, dict):
        return {k: forma(v) if isinstance(v, (dict, list)) else type(v).__name__ for k, v in o.items()}
    if isinstance(o, list):
        return [forma(o[0])] if o else []
    return type(o).__name__


def sonda():
    for path in ["/v1/deals", "/v1/origins", "/v1/users", "/v2/activities", "/v2/dashboards", "/v2/channel-accounts"]:
        st, d = get(path, {"limit": 1})
        meta = {k: v for k, v in d.items() if k in ("totalCount", "total", "hasNext")} if isinstance(d, dict) else {}
        print(json.dumps({"endpoint": path, "http": st, "meta": meta, "estrutura": forma(d) if st == 200 else None,
                          "erro": d.get("erro", "")[:120] if isinstance(d, dict) and "erro" in d else ""}, ensure_ascii=False)[:1500])


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["sonda"]:
        sonda()
    elif cmd == ["baixar"]:
        baixar()
    elif cmd == ["compara"]:
        compara()
    else:
        print(__doc__)
