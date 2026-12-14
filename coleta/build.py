#!/usr/bin/env python3
"""Placar Comercial AH: monta os números e publica criptografados.

Uso:
  python3 coleta/build.py plano          -> lista as consultas a rodar (com datas) e onde salvar cada resposta
  python3 coleta/build.py montar         -> lê coleta/raw/*.json, calcula e grava data.enc.json e coleta/raw_cache.enc.json (precisa de PLACAR_CHAVE)
  python3 coleta/build.py rapido         -> venda nova: usa a Guru recém-baixada + o último retrato cifrado da Clint/Active

PLACAR_CHAVE = "login:senha" (a mesma que a página pede). Nunca grave a chave no repositório.
"""
import base64, json, os, re, sys, datetime as dt
from zoneinfo import ZoneInfo

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
RAW = os.path.join(AQUI, "raw")
TZ = ZoneInfo("America/Sao_Paulo")
FELIPE = "d1c2f9ae-9d66-4e42-a83d-3755a21add0b"
LETICIA = "2c70a62f-7002-4874-a6f2-19cbefca53e3"
VENDEDORES = [(FELIPE, "Felipe", "felipe"), (LETICIA, "Letícia", "souza")]
PERIODOS = ["hoje", "ontem", "7d", "semana_atual", "semana", "mes"]
ROTULO = {"hoje": "Hoje", "ontem": "Ontem", "7d": "Últimos 7 dias", "semana_atual": "Esta semana", "semana": "Semana passada", "mes": "Este mês"}


def intervalos(agora=None):
    hoje = (agora or dt.datetime.now(TZ)).date()
    dom = (hoje.weekday() + 1) % 7  # dias desde o último domingo: a semana vai de domingo a sábado
    r = {
        "hoje": (hoje, hoje),
        "ontem": (hoje - dt.timedelta(days=1), hoje - dt.timedelta(days=1)),
        "7d": (hoje - dt.timedelta(days=6), hoje),
        "semana_atual": (hoje - dt.timedelta(days=dom), hoje),
        "semana": (hoje - dt.timedelta(days=dom + 7), hoje - dt.timedelta(days=dom + 1)),
        "mes": (hoje.replace(day=1), hoje),
    }
    return {k: (a.isoformat(), b.isoformat()) for k, (a, b) in r.items()}


def plano():
    iv = intervalos()
    ids = [FELIPE, LETICIA]
    atend = [{"member": "Message.type", "operator": "equals", "values": ["Atendente"]},
             {"member": "Message.userId", "operator": "equals", "values": ids}]
    calls = []
    for p in PERIODOS:
        a, b = iv[p]
        dr = [a, b]
        q = lambda body: {"tool": "Clint execute_indicator_query", "args": {"query": {**body, "timezone": "America/Sao_Paulo"}}}
        calls += [
            {**q({"measures": ["Chat.count", "Message.count"], "dimensions": ["User.name"], "filters": atend,
                  "timeDimensions": [{"dimension": "Message.createdAt", "dateRange": dr}]}), "salvar": f"{p}_equipe.json", "o_que": "payload.data"},
            {**q({"measures": ["ChatResponseInterval.count", "ChatResponseInterval.medianResponseTime"], "dimensions": ["User.name"],
                  "filters": [{"member": "User.name", "operator": "contains", "values": ["Felipe", "Souza"]}],
                  "timeDimensions": [{"dimension": "ChatResponseInterval.repliedAt", "dateRange": dr}]}), "salvar": f"{p}_tempo.json", "o_que": "payload.data"},
            {**q({"measures": ["Chat.count"], "dimensions": ["Origin.name", "OriginGroup.name"], "filters": atend,
                  "timeDimensions": [{"dimension": "Message.createdAt", "dateRange": dr}], "limit": 300}), "salvar": f"{p}_atendidos.json", "o_que": "payload.data"},
            {**q({"measures": ["Chat.count"], "dimensions": ["Origin.name"],
                  "filters": atend + [{"member": "Origin.name", "operator": "startsWith", "values": ["Compras aprovadas"]},
                                      {"member": "Deal.createdAt", "operator": "inDateRange", "values": dr}],
                  "timeDimensions": [{"dimension": "Message.createdAt", "dateRange": [(dt.date.fromisoformat(a) - dt.timedelta(days=30)).isoformat(), b]}],
                  "limit": 100}), "salvar": f"{p}_compradores_time.json", "o_que": "payload.data"},
            {**q({"measures": ["Chat.count"], "dimensions": ["User.name"],
                  "filters": atend + [{"member": "Origin.name", "operator": "contains", "values": ["lian"]}],
                  "timeDimensions": [{"dimension": "Message.createdAt", "dateRange": dr}], "limit": 20}), "salvar": f"{p}_ali_conversas.json", "o_que": "payload.data"},
            {"tool": "ActiveCampaign run_campaign_performance_report", "args": {"params": {"module": "campaigns", "explore": "all_campaigns_performance",
                 "columns": ["campaign_name", "total_sends"], "params": {"view_distinct_campaigns_event_date_start": a, "view_distinct_campaigns_event_date_end": b}, "limit": 1}},
             "salvar": f"{p}_emails.json", "o_que": "summaryData (objeto inteiro)"},
        ]
    ini_mes = min(dt.date.fromisoformat(iv["mes"][0]), dt.date.fromisoformat(iv["hoje"][0]) - dt.timedelta(days=30))
    corte_utc = f"{ini_mes.isoformat()} 03:00:00"
    janela = min(dt.date.fromisoformat(iv["mes"][0]), dt.date.fromisoformat(iv["hoje"][0]) - dt.timedelta(days=13)).isoformat()
    # ganhos da Aliança: uma consulta só, por dia, cobrindo todos os períodos. Consultas de períodos curtos
    # sem ganho voltavam "probe_failed" (zero não verificável); assim o zero de cada período sai do filtro por data.
    ini_ganhos = min(iv[p][0] for p in PERIODOS)
    # consultas que somam: uma só, dia a dia, cobrindo todos os períodos (o código separa hoje/ontem/7d/semana/mês)
    dd = [ini_ganhos, iv["hoje"][1]]
    qd = lambda body, nome: {"tool": "Clint execute_indicator_query", "args": {"query": {**body, "timezone": "America/Sao_Paulo"}},
                             "salvar": nome, "o_que": "payload.data"}
    api = clint_api_recente()
    calls += [] if api else [
        qd({"measures": ["Deal.count"], "dimensions": ["Origin.name", "OriginGroup.name"],
            "timeDimensions": [{"dimension": "Deal.createdAt", "granularity": "day", "dateRange": dd}], "limit": 3000}, "entradas.json")]
    calls += [
        qd({"measures": ["DealActivity.count"], "dimensions": ["DealActivity.userId", "DealActivity.activity_type_label"],
            "filters": [{"member": "DealActivity.userId", "operator": "equals", "values": ids}],
            "timeDimensions": [{"dimension": "DealActivity.completedAt", "granularity": "day", "dateRange": dd}], "limit": 2000}, "atividades.json"),
        qd({"measures": ["TrackStage.changeStage"], "dimensions": ["Origin.name", "OriginGroup.name", "TrackStage.stage"],
            "timeDimensions": [{"dimension": "TrackStage.date", "granularity": "day", "dateRange": dd}], "limit": 5000}, "etapas.json"),
        qd({"measures": ["DealActivity.meetingScheduledActivities", "DealActivity.meetingActivities", "DealActivity.noShowActivities",
                         "DealActivity.meetingRescheduledActivities"], "dimensions": ["Origin.name", "DealActivity.userId"],
            "filters": [{"member": "Origin.name", "operator": "contains", "values": ["lian"]}],
            "timeDimensions": [{"dimension": "DealActivity.completedAt", "granularity": "day", "dateRange": dd}], "limit": 1000}, "reunioes.json"),
    ]
    calls += [] if api else [
        {"tool": "Clint execute_indicator_query", "args": {"query": {"measures": ["TrackStatus.changeStatus"],
            "dimensions": ["TrackStatus.dealId", "Deal.value", "Origin.name", "Contact.email", "Contact.name", "User.name"],
            "filters": [{"member": "TrackStatus.category", "operator": "equals", "values": ["DEAL_UPDATE_STATUS"]},
                        {"member": "TrackStatus.statusLabel", "operator": "equals", "values": ["Ganho"]},
                        {"member": "Origin.name", "operator": "contains", "values": ["lian"]}],
            "timeDimensions": [{"dimension": "TrackStatus.date", "granularity": "day", "dateRange": [ini_ganhos, iv["hoje"][1]]}],
            "limit": 500, "timezone": "America/Sao_Paulo"}}, "salvar": "ganhos_alianca.json", "o_que": "payload.data"},
    ]
    calls += [] if api else [
        {"tool": "Clint execute_indicator_query", "args": {"query": {"measures": ["Deal.count"], "dimensions": ["Contact.email", "Origin.name"],
            "timeDimensions": [{"dimension": "Deal.createdAt", "granularity": "day", "dateRange": [janela, iv["hoje"][1]]}],
            "timezone": "America/Sao_Paulo", "limit": 3000}}, "salvar": "clint_emails.json", "o_que": "payload.data"}]
    calls += [
        {"tool": "Clint execute_indicator_query", "args": {"query": {"measures": ["Chat.withReply", "Chat.windowExpiredUnreplied"],
            "dimensions": ["Chat.userId"], "filters": [{"member": "Chat.userId", "operator": "equals", "values": ids}],
            "timezone": "America/Sao_Paulo"}}, "salvar": "fila.json", "o_que": "payload.data"},
    ]
    print(json.dumps({"intervalos": iv, "pasta": RAW, "consultas": calls}, ensure_ascii=False, indent=1))


# ---------- cálculo ----------

def produto(nome, clint=False):
    n = (nome or "").lower()
    if clint and n.startswith("marketing e vendas"):
        return "Formação de Vendedor"  # leads da imersão de marketing foram para a Formação
    if "gestão de pessoas" in n or "gestao de pessoas" in n:
        return "Imersão Gestão de Pessoas"
    if "planejamento estrat" in n or ("planejamento" in n and "2027" in n):
        return "Planejamento Estratégico 2027"
    if "alian" in n:
        return "Aliança"
    if "caixa preta" in n:
        return "Caixa Preta"
    if "fvc" in n or "vendedor" in n:
        return "Formação de Vendedor"
    if "gest" in n:
        return "AH Gestão"
    if "palestra" in n:
        return "AH Summit Palestras"
    if "summit" in n:
        return "AH Summit"
    if "club" in n:
        return "AH Club"
    if "marketing e vendas" in n or "imersão de marketing" in n:
        return "Imersão Marketing e Vendas"
    return "Outros"


def destino(campanha):
    """Grupo de uma campanha de anúncio, pelo nome (no Gerenciador da Meta e na UTM da venda na Guru,
    que às vezes chega com acentos quebrados: "ANIVERS-RIO", "ALIAN-A")."""
    import unicodedata
    n = unicodedata.normalize("NFKD", campanha or "").encode("ascii", "ignore").decode().lower()
    if "anivers" in n:
        return "Campanha Aniversário 16 anos"
    if "black friday" in n:
        return "Campanha Black Friday"
    if "impulso" in n or "post do instagram" in n or "boost" in n:
        return "Impulsionamento (marca)"
    if "mkt e vd" in n:
        return "Imersão Marketing e Vendas"
    return produto(campanha)


ONLINE = {"AH Club", "AH Summit Palestras"}  # produtos online não têm cadeira
FOCO = ["Planejamento Estratégico 2027", "AH Gestão", "Formação de Vendedor", "AH Club", "AH Summit Palestras"]
CHECKOUT = ("abandono", "compras em aberto", "cartão recusado", "cartao recusado", "compras expiradas")
NAO_LEAD = ("compras", "assinaturas", "cartão recusado", "cartao recusado", "reembolso", "participantes",
            "acompanhamento", "onboarding", "mentorandos", "abandono")


def canal(t):
    """De onde veio a venda, pelo rastreamento da Guru."""
    o, f = (t.get("origem") or "").strip(), (t.get("fonte") or "").strip()
    m, c = (t.get("meio") or "").lower(), (t.get("campanha") or "")
    if m in ("cpc", "paid", "ads", "paid_social", "pago") or (c and "[" in c):
        return "Anúncios"
    ol = limpa(o or f).lower()
    if not ol:
        return "Sem rastreio"
    regras = (("manychat", "Manychat"), ("bio", "Bio do Instagram"), ("zap", "WhatsApp (ações)"), ("whats", "WhatsApp (ações)"),
              ("active", "E-mail (Active)"), ("e-mail", "E-mail (Active)"), ("clint", "Clint (ações)"),
              ("qr code", "Live / QR code"), ("live", "Live / QR code"), ("menu", "Site próprio"), ("site", "Site próprio"),
              ("google", "Google"), ("youtube", "YouTube"), ("insta", "Instagram"),
              ("felipe", "Link do Felipe"), ("lelê", "Link da Letícia"), ("lele", "Link da Letícia"), ("letícia", "Link da Letícia"),
              ("leticia", "Link da Letícia"), ("leo", "Link do Leo"), ("anderson", "Link do Anderson"),
              ("atendimento", "Link do time comercial"))
    for chave, nome in regras:
        if chave in ol:
            return nome
    return "Outros links"


def limpa(txt):
    """Conserta acentos que chegam quebrados da Guru (ex.: 'V-\x8dDEOS')."""
    txt = re.sub(r"-\x8d", "Í", txt or "")
    return re.sub(r"[\x80-\x9f]", "", txt).strip()


IMPORTACAO = 100  # um funil que recebe 100+ negócios num dia só é importação de lista, não lead novo


def importacao(r):
    return num(r.get("Deal.count")) >= IMPORTACAO


def funil(r):
    """Nome do funil; quando é genérico ("Lista Geral"), junta o nome do grupo para saber o produto."""
    o = (r.get("Origin.name") or "").strip()
    g = (r.get("OriginGroup.name") or "").strip()
    return f"{o} ({g})" if g and o.lower() == "lista geral" else o


_IV = []


def lerp(base, p):
    """Linhas de uma consulta dia a dia (base.json) só dos dias do período p.
    Se ainda não existir o arquivo dia a dia, usa o antigo por período (p_base.json)."""
    dias = ler(f"{base}.json", None)
    if dias is None:
        return ler(f"{p}_{base}.json", []) or []
    if not _IV:
        _IV.append(intervalos())
    a, b = _IV[0][p]
    out = []
    for r in dias or []:
        d = next((str(v)[:10] for k, v in r.items() if k.endswith(".day")), "")
        if a <= d <= b:
            out.append(r)
    return out


def ler(nome, padrao=None):
    f = os.path.join(RAW, nome)
    if not os.path.exists(f):
        return padrao
    with open(f) as h:
        d = json.load(h)
    if isinstance(d, dict) and "payload" in d:
        d = d["payload"].get("data", [])
    if isinstance(d, dict) and "data" in d and isinstance(d["data"], list):
        d = d["data"]
    return d


num = lambda x: float(x) if x not in (None, "") else 0.0


def quem(nome_ou_id):
    s = (nome_ou_id or "").lower()
    for uid, nome, chave in VENDEDORES:
        if s == uid or chave in s:
            return nome
    return None


def montar():
    usar_clint_api()
    iv = intervalos()
    agora = dt.datetime.now(TZ)

    # vendas: direto da API da Guru (coleta/guru.py baixar), pela data de aprovação, como no painel da Guru
    METODO = {"credit_card": "Cartão de Crédito", "pix": "Pix", "billet": "Boleto", "bank_slip": "Boleto"}
    vend, reemb = {}, []
    for t in ler("guru.json", []) or []:
        if not t.get("confirmado"):
            continue
        dia = dt.datetime.fromtimestamp(int(t["confirmado"]), TZ).date().isoformat()
        item = {"dia": dia, "produto": produto(t.get("produto")), "valor": num(t.get("valor")),
                "pagamento": METODO.get(t.get("metodo"), "Outro"), "qtd": int(num(t.get("qtd")) or 1),
                "canal": canal(t), "campanha": limpa(t.get("campanha")), "link": limpa(t.get("origem")),
                "chk": t.get("checkout") or ""}
        if t.get("status") == "approved":
            vend[t["id"]] = item
        elif t.get("status") in ("refunded", "chargedback", "chargeback"):
            reemb.append(item)
    vendas = list(vend.values())

    fila = {quem(r.get("Chat.userId")): r for r in (ler("fila.json", []) or [])}

    out = {"atualizado": agora.strftime("%d/%m às %H:%M"), "periodos": {}, "serie": []}
    for p in PERIODOS:
        a, b = iv[p]
        vs = [v for v in vendas if a <= v["dia"] <= b]
        por_prod = {}
        def linha(pn):
            return por_prod.setdefault(pn, {"produto": pn, "leads": 0, "atendidos": 0, "vendas": 0, "cadeiras": 0, "faturamento": 0.0})
        for v in vs:
            l = linha(v["produto"]); l["vendas"] += 1; l["cadeiras"] += v["qtd"]; l["faturamento"] += v["valor"]
        for r in lerp("entradas", p):
            nome = funil(r)
            if not nome or nome.lower().startswith(NAO_LEAD) or importacao(r):
                continue
            linha(produto(nome, True))["leads"] += int(num(r.get("Deal.count")))
        for r in ler(f"{p}_atendidos.json", []) or []:
            nome = funil(r)
            if not nome or nome.lower().startswith(NAO_LEAD):
                continue
            linha(produto(nome, True))["atendidos"] += int(num(r.get("Chat.count")))
        # conversão: quem comprou no período e conversou com o time (até 30 dias antes) / pessoas atendidas
        for r in ler(f"{p}_compradores_time.json", []) or []:
            pn = produto(r.get("Origin.name"), True)
            x = linha(pn); x["com_time"] = x.get("com_time", 0) + int(num(r.get("Chat.count")))
        pagamentos = {}
        for v in vs:
            pg = {"Cartão de Crédito": "Cartão", "Pix": "Pix", "Boleto": "Boleto"}.get(v["pagamento"], "Outro")
            x = pagamentos.setdefault(pg, {"forma": pg, "vendas": 0, "valor": 0.0}); x["vendas"] += 1; x["valor"] += v["valor"]

        eq = {quem(r.get("User.name")): r for r in (ler(f"{p}_equipe.json", []) or [])}
        tp = {quem(r.get("User.name")): r for r in (ler(f"{p}_tempo.json", []) or [])}
        equipe = []
        for uid, nome, _ in VENDEDORES:
            at = [r for r in (lerp("atividades", p)) if r.get("DealActivity.userId") == uid]
            f = fila.get(nome) or {}
            med = (tp.get(nome) or {}).get("ChatResponseInterval.medianResponseTime")
            equipe.append({
                "nome": nome,
                "atendidos": int(num((eq.get(nome) or {}).get("Chat.count"))),
                "mensagens": int(num((eq.get(nome) or {}).get("Message.count"))),
                "resposta_min": round(num(med) / 60, 1) if med not in (None, "") else None,
                "ligacoes": int(sum(num(r.get("DealActivity.count")) for r in at if "liga" in (r.get("DealActivity.activity_type_label") or "").lower())),
                "atividades": int(sum(num(r.get("DealActivity.count")) for r in at)),
                "esperando": int(num(f.get("Chat.withReply"))),
                "janela_vencida": int(num(f.get("Chat.windowExpiredUnreplied"))),
            })
        leads_ac = ler(f"{p}_leads.json", {}) or {}
        em = ler(f"{p}_emails.json", {}) or {}
        if isinstance(em, dict) and "summaryData" in em:
            em = em["summaryData"]
        fat = sum(v["valor"] for v in vs)
        rs = [r for r in reemb if a <= r["dia"] <= b]
        produtos = sorted(por_prod.values(), key=lambda x: (x["produto"] not in FOCO + ["Aliança"], -x["faturamento"], -x["leads"], x["produto"]))
        for x in produtos:
            x["faturamento"] = round(x["faturamento"], 2)
        foco, ali = funis(p, por_prod, iv[p])
        # Aliança é vendida fora da Guru: a linha dela usa os negócios ganhos na Clint
        extra_ali = 0.0
        x = por_prod.get("Aliança")
        if ali["vendas"] and (not x or not x["vendas"]):
            x = linha("Aliança")
            x.update({"vendas": ali["vendas"], "faturamento": 0.0, "cadeiras": ali.get("cadeiras") or 0, "fonte": "clint"})
        # Aliança nunca mostra dinheiro no placar: só vendas, sessões e conversão
        ali["valor"] = 0.0; ali["sem_valor"] = 0
        for v_ in ali.get("vendedores") or []:
            v_["valor"] = 0.0; v_["sem_valor"] = 0
        if por_prod.get("Aliança"):
            por_prod["Aliança"]["faturamento"] = 0.0
            por_prod["Aliança"]["com_time"] = por_prod["Aliança"]["vendas"]  # Aliança só vende por sessão com o time
        for x in por_prod.values():
            if x["produto"] in ONLINE:
                x["cadeiras"] = None
            x["com_time"] = min(x.get("com_time", 0), x["vendas"]) if x["vendas"] else x.get("com_time", 0)
            x["direto"] = max(0, x["vendas"] - x.get("com_time", 0))
            x["conversao"] = round(100 * x["com_time"] / x["atendidos"], 1) if x["atendidos"] else None
        for fx in foco:
            src = por_prod.get(fx["produto"]) or {}
            fx.update({k: src.get(k) for k in ("com_time", "direto", "conversao", "cadeiras")})
        out["periodos"][p] = {
            "rotulo": ROTULO[p], "de": a, "ate": b,
            "faturamento": round(fat, 2), "vendas": len(vs),
            "reembolsos": len(rs), "reembolsos_valor": round(sum(r["valor"] for r in rs), 2), "ticket": round(fat / len(vs), 2) if vs else 0,
            "leads_active": int(num(leads_ac.get("total") if isinstance(leads_ac, dict) else leads_ac)),
            "atendidos": sum(e["atendidos"] for e in equipe),
            "produtos": produtos,
            "pagamentos": sorted(pagamentos.values(), key=lambda x: -x["valor"]),
            "foco": foco, "alianca": ali, "extra_alianca": round(extra_ali, 2),
            "equipe": equipe,
            "emails": {"envios": int(num(em.get("total_sends"))), "abertura": num(em.get("open_rate")),
                       "clique": num(em.get("click_rate")), "cliques": int(num(em.get("total_unique_clicks"))),
                       "descadastros": int(num(em.get("total_unsubscribes")))},
        }
    # vendas por dia, produto e forma de pagamento (para o período livre na página)
    agg = {}
    for v in vendas:
        k = (v["dia"], v["produto"], v["pagamento"], v["canal"])
        x = agg.setdefault(k, [0, 0.0, 0, 0.0, 0]); x[0] += 1; x[1] += v["valor"]; x[4] += v["qtd"]
    for r in reemb:
        k = (r["dia"], r["produto"], r["pagamento"], r["canal"])
        x = agg.setdefault(k, [0, 0.0, 0, 0.0, 0]); x[2] += 1; x[3] += r["valor"]
    out["dias"] = [{"d": k[0], "p": k[1], "m": k[2], "o": k[3], "n": x[0], "q": x[4], "v": round(x[1], 2), "r": x[2], "rv": round(x[3], 2)}
                   for k, x in sorted(agg.items())]
    camp = {}
    for v in vendas:
        if v["canal"] == "Anúncios" and v["campanha"]:
            x = camp.setdefault((v["dia"], v["campanha"], v["produto"]), [0, 0.0]); x[0] += 1; x[1] += v["valor"]
    out["campanhas"] = [{"d": k[0], "c": k[1], "p": k[2], "b": destino(k[1]), "n": x[0], "v": round(x[1], 2)} for k, x in sorted(camp.items())]
    lk = {}
    for v in vendas:
        if v["canal"] not in ("Anúncios", "Sem rastreio") and v["link"]:
            x = lk.setdefault((v["dia"], v["link"], v["canal"]), [0, 0.0]); x[0] += 1; x[1] += v["valor"]
    out["links"] = [{"d": k[0], "l": k[1], "o": k[2], "n": x[0], "v": round(x[1], 2)} for k, x in sorted(lk.items())]
    out["desde"] = min([k[0] for k in agg] or [iv["mes"][0]])
    # gasto da Meta por dia (coleta/meta.py no GitHub); o Claude usa a cópia cifrada
    gasto = ler("meta_gasto.json", None)
    if gasto is None and os.path.exists(os.path.join(AQUI, "meta_gasto.enc.json")) and os.environ.get("PLACAR_CHAVE"):
        with open(os.path.join(AQUI, "meta_gasto.enc.json")) as h:
            gasto = decifrar(json.load(h), os.environ["PLACAR_CHAVE"])
    if gasto:   # {dia: {produto ou campanha: gasto}}; o formato antigo era {dia: total}
        out["gasto_prod"] = {d: (v if isinstance(v, dict) else {"Meta": v}) for d, v in gasto.items()}
        out["gasto"] = {d: round(sum(v.values()), 2) for d, v in out["gasto_prod"].items()}
    # dinheiro na mesa: pedidos dos últimos 7 dias ainda não pagos (Pix/boleto aguardando) e os que expiraram ou foram cancelados
    mesa = ler("guru_mesa.json", None)
    if mesa is not None:
        ab = [m for m in mesa if m["status"] in ("waiting_payment", "billet_printed")]
        pe = [m for m in mesa if m["status"] in ("expired", "canceled", "abandoned", "rejected")]
        pp = {}
        for m in ab + pe:
            x = pp.setdefault(produto(m["produto"]), {"produto": produto(m["produto"]), "aberto": 0, "aberto_valor": 0.0, "perdido": 0, "perdido_valor": 0.0})
            k = "aberto" if m in ab else "perdido"; x[k] += 1; x[k + "_valor"] += num(m["valor"])
        out["mesa"] = {"aberto": len(ab), "aberto_valor": round(sum(num(m["valor"]) for m in ab), 2),
                       "perdido": len(pe), "perdido_valor": round(sum(num(m["valor"]) for m in pe), 2),
                       "produtos": sorted(({**x, "aberto_valor": round(x["aberto_valor"], 2), "perdido_valor": round(x["perdido_valor"], 2)} for x in pp.values()),
                                          key=lambda x: -(x["aberto_valor"] + x["perdido_valor"]))}
    # meta da semana e campanha ativa: vêm de coleta/config.enc.json (editado pelo Claude quando o Cadu manda)
    cfg = config()
    out["metas"] = cfg.get("metas") or {}
    cp = cfg.get("campanha")
    if cp and cp.get("padrao"):
        rx = re.compile(cp["padrao"], re.I)
        vs = [v for v in vendas if cp["de"] <= v["dia"] <= cp["ate"]
              and any(rx.search(x or "") for x in (v.get("link"), v.get("chk"), v.get("campanha")))]
        hj = iv["hoje"][0]
        pp = {}
        for v in vs:
            x = pp.setdefault(v["produto"], {"produto": v["produto"], "vendas": 0, "faturamento": 0.0}); x["vendas"] += 1; x["faturamento"] += v["valor"]
        out["campanha"] = {"nome": cp["nome"], "de": cp["de"], "ate": cp["ate"], "vendas": len(vs),
                           "faturamento": round(sum(v["valor"] for v in vs), 2),
                           "hoje_vendas": sum(1 for v in vs if v["dia"] == hj),
                           "hoje_faturamento": round(sum(v["valor"] for v in vs if v["dia"] == hj), 2),
                           "produtos": sorted(({**x, "faturamento": round(x["faturamento"], 2)} for x in pp.values()), key=lambda x: -x["faturamento"])}
    out["topo"] = topo(iv)
    # série diária do mês
    a, b = iv["mes"]
    d = dt.date.fromisoformat(a)
    while d.isoformat() <= b:
        vs = [v for v in vendas if v["dia"] == d.isoformat()]
        out["serie"].append({"dia": d.isoformat(), "vendas": len(vs), "faturamento": round(sum(v["valor"] for v in vs), 2)})
        d += dt.timedelta(days=1)
    return out


# ---------- tags do Active que NÃO são entrada de lead ----------
ENGAJAMENTO = {"engajado", "atividade recente", "não engajado", "nao engajado", "inativo"}
NAO_ENTRADA = re.compile(
    r"^(enrollment|start|finish|completed|certificate|payment_\w+|\d+_pct)-"   # plataforma de aulas
    r"|^member_"                                                               # entrada/saída/importação de membros
    r"|^compra-aprovada|^comprou|^compradores|cancelad"                        # quem já comprou ou cancelou
    r"|data de importa|c[oó]digo fonte|tag fantasma|disparo crm|check-in"      # importações e listas internas
    r"|^mentorandos|^leads-presentes|ja-faz-um-tempo|nunca-acessou|l2quente"
    r"|cortesia", re.I)                                                         # ações pontuais já encerradas


def barulho(nome):
    n = (nome or "").strip().lower()
    return n in ENGAJAMENTO or n == "typeform-integration" or bool(NAO_ENTRADA.search(n))


_MENTORIA = []


def mentoria():
    """Mapa (hash de e-mail/nome -> pessoas da empresa) da base da mentoria, se existir."""
    if not _MENTORIA:
        f = os.path.join(AQUI, "mentoria.enc.json")
        chave = os.environ.get("PLACAR_CHAVE")
        _MENTORIA.append(decifrar(json.load(open(f)), chave)["mapa"] if os.path.exists(f) and chave else None)
        sys.path.insert(0, AQUI)
    return _MENTORIA[0]


def funis(p, por_prod, faixa=None):
    """Funil dos produtos em foco e da Aliança, a partir das entradas, mudanças de etapa e atividades da Clint."""
    f = {pn: {"produto": pn, "leads": 0, "atendidos": 0, "responderam": 0, "aguardando": 0, "checkout": 0,
              "vendas": 0, "cadeiras": 0, "faturamento": 0.0} for pn in FOCO}
    for pn in FOCO:
        x = por_prod.get(pn) or {}
        for k in ("leads", "atendidos", "vendas", "cadeiras", "faturamento"):
            f[pn][k] = x.get(k, 0)
    for r in lerp("entradas", p):
        nome = funil(r).lower()
        pn = produto(nome, True)
        if pn in f and nome.startswith(CHECKOUT) and not importacao(r):
            f[pn]["checkout"] += int(num(r.get("Deal.count")))
    a = {"inscricoes": 0, "atendidos": 0, "formulario": 0, "qualificados": 0, "agendadas_etapa": 0, "no_show_etapa": 0,
         "negociacao": 0, "nao_avancou": 0, "agendamentos": 0, "reagendamentos": 0, "realizadas": 0, "no_show": 0,
         "vendas": 0, "valor": 0.0, "sem_valor": 0}
    x = por_prod.get("Aliança") or {}
    a["inscricoes"], a["atendidos"] = x.get("leads", 0), x.get("atendidos", 0)
    for r in lerp("etapas", p):
        org = funil(r).lower()
        st = (r.get("TrackStage.stage") or "").strip().lower()
        n = int(num(r.get("TrackStage.changeStage")))
        if not org or not st or org.startswith(NAO_LEAD):
            continue
        pn = produto(org, True)
        if pn in f:
            if st.startswith("conex") or st.startswith("respondeu"):
                f[pn]["responderam"] += n
            elif st.startswith("aguardando compra"):
                f[pn]["aguardando"] += n
        elif pn == "Aliança":
            chave = {"formulário respondido": "formulario", "qualificado para sessão estratégico": "qualificados",
                     "sessão estratégica agendada": "agendadas_etapa", "no-show": "no_show_etapa", "em negociação": "negociacao",
                     "não avançou após a sessão estratégica": "nao_avancou"}.get(st)
            if chave:
                a[chave] += n
    vend = {nome: {"nome": nome, "conversas": 0, "agendamentos": 0, "realizadas": 0, "no_show": 0, "vendas": 0,
                   "valor": 0.0, "sem_valor": 0, "cadeiras": 0} for _, nome, _ in VENDEDORES}
    for r in ler(f"{p}_ali_conversas.json", []) or []:
        q_ = quem(r.get("User.name"))
        if q_:
            vend[q_]["conversas"] += int(num(r.get("Chat.count")))
    for r in lerp("reunioes", p):
        q_ = quem(r.get("DealActivity.userId"))
        if q_:
            vend[q_]["agendamentos"] += int(num(r.get("DealActivity.meetingScheduledActivities")))
            vend[q_]["realizadas"] += int(num(r.get("DealActivity.meetingActivities")))
            vend[q_]["no_show"] += int(num(r.get("DealActivity.noShowActivities")))
        a["agendamentos"] += int(num(r.get("DealActivity.meetingScheduledActivities")))
        a["reagendamentos"] += int(num(r.get("DealActivity.meetingRescheduledActivities")))
        a["realizadas"] += int(num(r.get("DealActivity.meetingActivities")))
        a["no_show"] += int(num(r.get("DealActivity.noShowActivities")))
    vistos, cad, dono = {}, {}, {}
    mapa = mentoria()
    a_, b_ = faixa or intervalos()[p]
    ganhos = ler("ganhos_alianca.json", None)
    if ganhos is None:  # formato antigo: um arquivo por período
        ganhos = [dict(r, **{"TrackStatus.date.day": a_}) for r in (ler(f"{p}_ganhos_alianca.json", []) or [])]
    for r in ganhos or []:
        dia = (r.get("TrackStatus.date.day") or r.get("TrackStatus.date") or "")[:10]
        if not (a_ <= dia <= b_):
            continue
        if r.get("TrackStatus.dealId"):
            vistos[r["TrackStatus.dealId"]] = num(r.get("Deal.value")) / 100
            n = None
            if mapa is not None:
                from mentoria import chave
                n = mapa.get(chave("e", r.get("Contact.email"))) or mapa.get(chave("n", r.get("Contact.name"))) \
                    or mapa.get(chave("n", (r.get("Contact.name") or "").split(" - ")[0]))
            cad[r["TrackStatus.dealId"]] = n
            dono[r["TrackStatus.dealId"]] = quem(r.get("User.name"))
    for d_, v_ in vistos.items():
        q_ = dono.get(d_)
        if q_:
            vend[q_]["vendas"] += 1; vend[q_]["valor"] += v_; vend[q_]["sem_valor"] += 0 if v_ else 1
            vend[q_]["cadeiras"] += (cad.get(d_) or 1)
    for x in vend.values():
        x["valor"] = round(x["valor"], 2)
        x["conversao"] = round(100 * x["vendas"] / x["agendamentos"], 1) if x["agendamentos"] else None
    a["vendedores"] = list(vend.values())
    a["vendas"] = len(vistos)
    a["cadeiras"] = sum(n or 1 for n in cad.values()) if mapa is not None else None
    a["fora_planilha"] = sum(1 for n in cad.values() if not n) if mapa is not None else None
    a["valor"] = round(sum(vistos.values()), 2)
    a["sem_valor"] = sum(1 for v in vistos.values() if not v)
    for pn in f:
        f[pn]["faturamento"] = round(f[pn]["faturamento"], 2)
    return [f[pn] for pn in FOCO], a


def topo(iv):
    """Leads do Active (coleta/active.py). A página calcula qualquer período a partir das linhas."""
    ac = ler("active.json")
    if not ac:
        return None
    inicio = dt.date.fromisoformat("2026-01-01")
    off = lambda d: (dt.date.fromisoformat(d) - inicio).days
    ac["linhas"] = [l for l in ac["linhas"] if not barulho(ac["tags"].get(str(l[2])))]
    usadas = sorted({l[2] for l in ac["linhas"]})
    idx = {t: i for i, t in enumerate(usadas)}
    nomes = [ac["tags"].get(str(t), f"tag {t}") for t in usadas]
    linhas = [[off(l[3]), idx[l[2]], l[1]] for l in ac["linhas"] if l[3] >= inicio.isoformat()]
    novos = [[off(n[1]), n[0]] for n in ac["novos"] if n[1] >= inicio.isoformat()]
    # passagem para o comercial: quem ganhou tag no período e tem negócio de lead criado na Clint no período
    emails = {int(k): v for k, v in (ac.get("emails") or {}).items()}
    clint = {}
    # dia + funil que foram importação de lista (100+ negócios num dia) não contam como passagem
    imp = set()
    for r in ler("entradas.json", []) or []:
        if importacao(r):
            imp.add((str(r.get("Deal.createdAt.day") or r.get("Deal.createdAt") or "")[:10], (r.get("Origin.name") or "").strip().lower()))
    for r in ler("clint_emails.json", []) or []:
        em = (r.get("Contact.email") or "").strip().lower()
        org = (r.get("Origin.name") or "").lower()
        d = (r.get("Deal.createdAt.day") or r.get("Deal.createdAt") or "")[:10]
        if (d, org.strip()) in imp:
            continue
        if em and d and not org.startswith(NAO_LEAD):
            clint.setdefault(em, set()).add(d)
    passagem = {}
    if clint or emails:
        for p in PERIODOS:
            a, b = iv[p]
            pess = {l[1] for l in ac["linhas"] if a <= l[3] <= b}
            com = [c for c in pess if c in emails]
            na = [c for c in com if any(a <= d <= b for d in clint.get(emails[c], ()))]
            passagem[p] = {"pessoas": len(pess), "na_clint": len(na)}
    return {"inicio": inicio.isoformat(), "tags": nomes, "linhas": linhas, "novos": novos,
            "base_ativa": ac.get("base_ativa") or 0, "passagem": passagem}


def decifrar(env, chave):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    b = lambda x: base64.b64decode(x)
    k = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=b(env["sal"]), iterations=env["it"]).derive(chave.encode())
    return json.loads(AESGCM(k).decrypt(b(env["iv"]), b(env["dados"]), None))


def clint_api_recente(horas=3):
    """Leads, ganhos da Aliança e e-mails da Clint que o GitHub baixa pela API (coleta/clint_api.enc.json)."""
    f, chave = os.path.join(AQUI, "clint_api.enc.json"), os.environ.get("PLACAR_CHAVE")
    if not (os.path.exists(f) and chave):
        return None
    try:
        with open(f) as h:
            pac = decifrar(json.load(h), chave)
        if dt.datetime.now(TZ) - dt.datetime.fromisoformat(pac["gerado"]) > dt.timedelta(hours=horas):
            return None
        return pac["arquivos"]
    except Exception:
        return None


def usar_clint_api():
    arq = clint_api_recente(horas=4)
    if arq:
        os.makedirs(RAW, exist_ok=True)
        for nome, dados in arq.items():
            with open(os.path.join(RAW, nome), "w") as h:
                json.dump(dados, h, ensure_ascii=False)
    return bool(arq)


def config():
    f, chave = os.path.join(AQUI, "config.enc.json"), os.environ.get("PLACAR_CHAVE")
    if not (os.path.exists(f) and chave):
        return {}
    with open(f) as h:
        return decifrar(json.load(h), chave)


def cifrar(obj, chave):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    sal, iv = os.urandom(16), os.urandom(12)
    it = 400000
    k = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sal, iterations=it).derive(chave.encode())
    ct = AESGCM(k).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode(), None)
    b = lambda x: base64.b64encode(x).decode()
    return {"v": 1, "it": it, "sal": b(sal), "iv": b(iv), "dados": b(ct)}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "plano":
        plano()
    elif cmd in ("montar", "rapido"):
        from pyok import garantir; garantir()
        chave = os.environ.get("PLACAR_CHAVE")
        if not chave:
            sys.exit("Falta PLACAR_CHAVE (login:senha).")
        if cmd == "rapido":
            # venda nova: Guru fresca + último retrato da Clint/Active (coleta/raw_cache.enc.json)
            if not os.path.exists(os.path.join(AQUI, "raw_cache.enc.json")):
                sys.exit(print("sem retrato da Clint ainda: espera a próxima atualização dos horários") or 0)
            with open(os.path.join(AQUI, "raw_cache.enc.json")) as h:
                cache = decifrar(json.load(h), chave)
            os.makedirs(RAW, exist_ok=True)
            for nome, conteudo in cache.items():
                with open(os.path.join(RAW, nome), "w") as h:
                    json.dump(conteudo, h, ensure_ascii=False)
            if os.environ.get("CLINT_TOKEN"):
                import clint; clint.baixar()
        dados = montar()
        with open(os.path.join(RAIZ, "data.enc.json"), "w") as h:
            json.dump(cifrar(dados, chave), h)
        if cmd == "montar":
            cache = {}
            for nome in sorted(os.listdir(RAW)):
                if nome.endswith(".json") and nome != "guru.json":
                    with open(os.path.join(RAW, nome)) as h:
                        cache[nome] = json.load(h)
            with open(os.path.join(AQUI, "raw_cache.enc.json"), "w") as h:
                json.dump(cifrar(cache, chave), h)
        if "--mostrar" in sys.argv:
            print(json.dumps(dados, ensure_ascii=False, indent=1))
        print("ok", dados["atualizado"])
    elif cmd in ("cifrar", "decifrar") and len(sys.argv) == 4:
        from pyok import garantir; garantir()
        chave = os.environ.get("PLACAR_CHAVE") or sys.exit("Falta PLACAR_CHAVE (login:senha).")
        with open(sys.argv[2]) as h:
            obj = json.load(h)
        with open(sys.argv[3], "w") as h:
            json.dump(cifrar(obj, chave) if cmd == "cifrar" else decifrar(obj, chave), h)
    else:
        print(__doc__)
