#!/usr/bin/env python3
"""Gasto diário da conta de anúncios da Meta (chave META_TOKEN no cofre do GitHub, só leitura).

  python3 coleta/meta.py baixar -> grava coleta/raw/meta_gasto.json ({dia: gasto}) e a cópia cifrada coleta/meta_gasto.enc.json
"""
import json, os, sys, urllib.request, urllib.parse, urllib.error, datetime as dt
from zoneinfo import ZoneInfo

CONTA = "act_2274019804614"   # Anderson Batista: onde rodam os anúncios da AH
AQUI = os.path.dirname(os.path.abspath(__file__))
TZ = ZoneInfo("America/Sao_Paulo")


def get(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "placar-ah"}), timeout=60) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, {"erro": e.read().decode()[:300]}


def destino(campanha):
    """Para onde vai o gasto de cada campanha (pelo nome que o time usa no Gerenciador)."""
    import unicodedata
    n = unicodedata.normalize("NFKD", campanha or "").encode("ascii", "ignore").decode().lower()
    if "aniversario" in n:
        return "Campanha Aniversário 16 anos"
    if "black friday" in n:
        return "Campanha Black Friday"
    if n.startswith("impulso") or n.startswith("post do instagram"):
        return "Impulsionamento (marca)"
    if "mkt e vd" in n:
        return "Imersão Marketing e Vendas"
    sys.path.insert(0, AQUI)
    from build import produto
    return produto(campanha)


def baixar():
    tok = os.environ.get("META_TOKEN")
    if not tok:
        print("meta: sem META_TOKEN, pulando"); return
    hoje = dt.datetime.now(TZ).date()
    gasto = {}
    ini = dt.date(2025, 1, 1)
    while ini <= hoje:   # a Meta devolve no máximo ~3 anos; pedimos de 6 em 6 meses
        fim = min(hoje, ini + dt.timedelta(days=180))
        q = {"fields": "campaign_name,spend", "time_increment": 1, "level": "campaign", "limit": 500,
             "time_range": json.dumps({"since": ini.isoformat(), "until": fim.isoformat()}), "access_token": tok}
        url = f"https://graph.facebook.com/v27.0/{CONTA}/insights?" + urllib.parse.urlencode(q)
        while url:
            st, d = get(url)
            if st != 200:
                print(f"Meta respondeu {st}: {json.dumps(d)[:200]}"); return  # sem gasto, o placar segue sem a faixa
            for r in d.get("data", []):
                v = float(r.get("spend") or 0)
                if v:
                    dia = gasto.setdefault(r["date_start"], {})
                    k = destino(r.get("campaign_name"))
                    dia[k] = round(dia.get(k, 0) + v, 2)
            url = (d.get("paging") or {}).get("next")
        ini = fim + dt.timedelta(days=1)
    os.makedirs(os.path.join(AQUI, "raw"), exist_ok=True)
    with open(os.path.join(AQUI, "raw", "meta_gasto.json"), "w") as h:
        json.dump(gasto, h)
    chave = os.environ.get("PLACAR_CHAVE")
    if chave:
        sys.path.insert(0, AQUI)
        from build import cifrar
        with open(os.path.join(AQUI, "meta_gasto.enc.json"), "w") as h:
            json.dump(cifrar(gasto, chave), h)
    print("meta ok", len(gasto), "dias")  # o log do GitHub é público: sem valores


if __name__ == "__main__":
    if sys.argv[1:2] == ["baixar"]:
        baixar()
    else:
        print(__doc__)
