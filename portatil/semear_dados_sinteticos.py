"""Cria o banco da versão portátil (esquema atual) com dados EXCLUSIVAMENTE SINTÉTICOS.

Nada vem de produção nem de homologação: o banco nasce vazio, os projetos são criados pela própria aplicação a partir dos
arquivos sintéticos de ``samples/``, as contas são fictícias (domínio ``exemplo.test``) e a auditoria de acessos é GERADA
aqui, para os gráficos do Dashboard Administrativo terem histórico. Roda UMA vez: se o banco já existir, não faz nada.
Adaptado do semeador usado na homologação do MVP 1.2.
Uso: python -B portatil\\semear_dados_sinteticos.py
"""
import json
import os
import random
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comum  # noqa: E402

if comum.BANCO.exists():
    print(f"O banco já existe ({comum.BANCO.name}). Nada foi alterado.")
    sys.exit(0)
comum.aplicar_ambiente()
os.environ["ACESSO_MODO"] = "desligado"          # só durante a semeadura; a execução usa o controle de acesso ligado
os.chdir(comum.RAIZ)
sys.path.insert(0, str(comum.RAIZ))
comum.DADOS.mkdir(parents=True, exist_ok=True)
comum.CONFIG.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- identidades fictícias
GRUPO = "QA_LOCAL_ACESSO"
PESSOAS = [  # (login, nome, perfil, permissões, no grupo, habilitada)
    ("admin.local", "Administrador Local (exemplo)", "administrador", [], True, True),
    ("governanca.local", "Gestor de Governança (exemplo)", "gestor_governanca", ["regras_aprovar", "qualidade_decidir"], True, True),
    ("avaliador.senior1", "Avaliador Sênior 1 (exemplo)", "senior", ["regras_aprovar", "qualidade_decidir"], True, True),
    ("avaliador.senior2", "Avaliador Sênior 2 (exemplo)", "senior", ["regras_aprovar", "qualidade_decidir"], True, True),
    ("avaliador.senior3", "Avaliador Sênior sem aprovação (exemplo)", "senior", [], True, True),
    ("analista.local1", "Analista Local 1 (exemplo)", "analista", [], True, True),
    ("analista.local2", "Analista Local 2 (exemplo)", "analista", [], True, True),
    ("analista.local3", "Analista Local 3 (exemplo)", "analista", [], True, True),
    ("analista.local4", "Analista Local 4 (exemplo)", "analista", [], True, True),
    ("usuario.pendente", "Usuário Pendente, sem concessão (exemplo)", None, [], True, True),
    ("usuario.novo", "Usuário Novo no grupo (exemplo)", None, [], True, True),
    ("conta.desabilitada", "Conta Desabilitada (exemplo)", None, [], True, False),
    ("usuario.externo", "Usuário Externo (exemplo)", None, [], False, True),
    ("terceiro.conta1", "Terceiro Conta 1 (exemplo)", None, [], True, True),
    ("terceiro.conta2", "Terceiro Conta 2 (exemplo)", None, [], True, True),
    ("conta.automacao", "Conta de Automação (exemplo)", None, [], True, True),
]
contas = [{"sam": s, "email": f"{s}@exemplo.test", "nome": n, "grupos": [GRUPO] if g else [], "ativo": a,
           "sid": f"S-1-5-21-1111111111-2222222222-3333333333-{3101 + i}"} for i, (s, n, _, _, g, a) in enumerate(PESSOAS)]
SID = {c["sam"]: c["sid"] for c in contas}
comum.ARQ_DIRETORIO.write_text(json.dumps({"grupos": [GRUPO], "contas": contas}, ensure_ascii=False, indent=1), encoding="utf-8")
comum.ARQ_PERFIS.write_text(json.dumps({
    "versao": 1, "administradores": ["admin.local@exemplo.test"], "entrada": {"usuarios": [], "grupos_ad": [GRUPO]},
    "exclusoes": [{"sid": SID["terceiro.conta1"], "descricao": "terceiro.conta1 - terceiro (exemplo)"}, {"sid": SID["terceiro.conta2"], "descricao": "terceiro.conta2 - terceiro (exemplo)"},
                  {"sid": SID["conta.automacao"], "descricao": "conta.automacao - conta não pessoal (exemplo)"}]}, ensure_ascii=False, indent=1), encoding="utf-8")

from fastapi.testclient import TestClient  # noqa: E402

from app import migracoes  # noqa: E402
from app.db import SessionLocal, create_schema  # noqa: E402
from app.main import app  # noqa: E402
from app.seguranca import autorizacoes  # noqa: E402

create_schema()
rel = migracoes.aplicar(os.environ["DATABASE_URL"])
print(f"Banco novo criado e migrado: {rel.versao_antes} -> {rel.versao_depois}")


def ok(r, *status):
    assert r.status_code in (status or (200, 201)), f"{r.request.method} {r.request.url}: {r.status_code} {r.text[:300]}"
    return r.json()


AMOSTRAS = sorted((comum.RAIZ / "samples").glob("*"))
with TestClient(app) as c:
    for nome, ent, quem, arqs, n_an in [
            ("SINT - Carga de Matrículas (fictício)", "SENAI", "analista.local1", AMOSTRAS[:4], 2),
            ("SINT - Indicadores de Atendimento (fictício)", "SESI", "analista.local2", AMOSTRAS[:2], 1),
            ("SINT - Cadastro de Unidades (fictício)", "QA Local", "avaliador.senior3", AMOSTRAS[1:3], 1),
            ("SINT - Projeto ainda sem análise (fictício)", "IEL", "analista.local3", AMOSTRAS[3:4], 0)]:
        h = {"X-Usuario": f"{quem}@exemplo.test"}
        pid = ok(c.post("/api/projetos", headers=h, json={"nome": nome, "entidade": ent, "responsavel": quem, "descricao": "Projeto fictício da versão portátil."}))["id"]
        ok(c.post(f"/api/projetos/{pid}/artefatos", headers=h, files=[("arquivos", (a.name, a.read_bytes(), "application/octet-stream")) for a in arqs]))
        for _ in range(n_an):
            ok(c.post(f"/api/projetos/{pid}/analises", headers=h, json={"modo": "diagnostico"}))
print("Projetos, artefatos e análises fictícios criados pela própria aplicação.")

with SessionLocal() as db:
    feitos = autorizacoes.migrar(db, [{"sid": SID[s], "sam": s, "email": f"{s}@exemplo.test", "nome": n, "perfil": p, "permissoes": perms}
                                      for s, n, p, perms, _, _ in PESSOAS if p], "semeadura da versão portátil (fictícia)",
                                 "Autorizações fictícias da versão portátil")
    db.commit()
print(f"Autorizações fictícias registradas: {len(feitos)}.")

# ---------------------------------------------------------------- auditoria FICTÍCIA dos últimos 45 dias (para os gráficos)
rnd = random.Random(12)
aud = comum.DADOS / "auditoria"
aud.mkdir(parents=True, exist_ok=True)
agora = datetime.now(timezone.utc).replace(microsecond=0)
ATIVOS = {"admin.local": 0.55, "governanca.local": 0.35, "avaliador.senior1": 0.5, "avaliador.senior2": 0.25, "analista.local1": 0.7, "analista.local2": 0.6, "analista.local3": 0.3}
PERFIL = {s: p for s, _, p, _, _, _ in PESSOAS if p}
OPS = [("analise.executar", "ok", "POST", "/api/projetos/1/analises"), ("artefato.enviar", "ok", "POST", "/api/projetos/1/artefatos"),
       ("importacao.confirmar", "ok", "POST", "/api/importacoes/1/confirmar"), ("download.documentacao_word", "disponibilizado", "GET", "/api/analises/1/documentacao.docx"),
       ("download.matriz_excel", "disponibilizado", "GET", "/api/qualidade/avaliacoes/1/matriz.xlsx"), ("projeto.criar", "ok", "POST", "/api/projetos")]
linhas = {}


def ev(quando, op, sam="", resultado="ok", metodo="GET", alvo="/", detalhes=None):
    e = {"em": quando.isoformat(timespec="seconds"), "operacao": op, "login": f"EXEMPLO\\{sam}" if sam else "", "email": f"{sam}@exemplo.test" if sam else "",
         "nome": next((n for s, n, *_ in PESSOAS if s == sam), ""), "perfil": PERFIL.get(sam, ""), "ip": "192.0.2.7", "metodo": metodo, "alvo": alvo,
         "resultado": resultado, "http": 200 if resultado in ("ok", "disponibilizado") else 403, "detalhes": detalhes or {}}
    linhas.setdefault(f"{quando:%Y%m}", []).append(e)


for d in range(45, 0, -1):
    dia = agora - timedelta(days=d)
    if dia.weekday() >= 5:
        continue
    for sam, prob in ATIVOS.items():
        if rnd.random() > prob:
            continue
        t = dia.replace(hour=12, minute=0) + timedelta(minutes=rnd.randint(0, 420))
        ev(t, "acesso", sam, detalhes={"origem": "semeadura"})
        for _ in range(rnd.randint(0, 3)):
            t += timedelta(minutes=rnd.randint(3, 50))
            op, res, met, alvo = rnd.choice(OPS)
            ev(t, op, sam, res, met, alvo)
        if sam in ("governanca.local", "avaliador.senior1") and rnd.random() < 0.3:
            ev(t + timedelta(minutes=5), "regra.avaliar", sam, "ok", "POST", "/api/governanca/regras/1/avaliacao")
    if rnd.random() < 0.25:
        ev(dia.replace(hour=13), "entrada", "", "recusado", "GET", "/api/saude-x", {"motivo": "sem_segredo"})
    if rnd.random() < 0.12:
        ev(dia.replace(hour=14), "entrada", "usuario.pendente", "recusado", "GET", "/", {"motivo": "aguardando_concessao"})
for mes, evs in linhas.items():
    evs.sort(key=lambda e: e["em"])
    arq = aud / f"acessos-{mes}.jsonl"
    existente = arq.read_text(encoding="utf-8") if arq.exists() else ""
    arq.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in evs) + existente, encoding="utf-8")
print(f"Auditoria fictícia gerada: {sum(len(v) for v in linhas.values())} eventos em {len(linhas)} arquivo(s) mensal(is).")
print("Pronto.")
