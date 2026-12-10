from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..agents import descoberta as desc_mod
from ..agents.ingestao import ingerir
from ..config import BASE_DIR, get_settings
from ..integrations.interpretacao_ia import carregar_skill
from ..integrations.llm import obter_provedor
from ..models import Descoberta, Projeto, Regra
from ..rules import nomenclatura, service
from .deps import bloquear_caminho_antigo, get_db, iso, obter_ou_404, usuario_atual

router = APIRouter(tags=["Sistema, descoberta e exemplos"])
SAMPLES = BASE_DIR / "samples"


@router.get("/saude")
def saude():
    s = get_settings()
    return {"status": "ok", "app": s.app_nome, "versao": s.app_versao, "banco": s.banco_tipo}


@router.get("/nomenclatura/fonte")
def nomenclatura_fonte():
    """Fonte normativa do padrão de nomenclatura, escopo e pendências (texto original + decisão necessária)."""
    return {"fonte": nomenclatura.FONTE, "escopo_schemas": list(nomenclatura.ESCOPO_SCHEMAS),
            "pendencias": [{"id": k, **v} for k, v in nomenclatura.PENDENCIAS.items()],
            "funcoes_tabela": sorted(nomenclatura.FUNCOES_TABELA), "funcoes_coluna": sorted(nomenclatura.FUNCOES_COLUNA)}


@router.get("/nomenclatura/modelo-declaracao", response_class=PlainTextResponse)
def nomenclatura_modelo():
    """Modelo do YAML de declaração de escopo e metadados (enviar como artefato do projeto)."""
    return PlainTextResponse(nomenclatura.MODELO_DECLARACAO, media_type="text/yaml",
                             headers={"Content-Disposition": 'attachment; filename="nomenclatura_qa_modelo.yaml"'})


@router.get("/configuracoes")
def configuracoes():
    s = get_settings()
    ia_ok, ia_motivo = obter_provedor(s).disponivel()
    return {
        "aplicacao": {"nome": s.app_nome, "versao": s.app_versao, "ambiente": s.ambiente, "usuario_padrao": s.usuario_padrao},
        "persistencia": {"tipo": s.banco_tipo, "url": s.database_url.split("@")[-1] if "@" in s.database_url else s.database_url,
                         "armazenamento": str(s.storage_dir)},
        "limites": {"upload_mb": s.max_upload_mb, "zip_itens": s.max_zip_itens, "zip_descompactado_mb": s.max_zip_descompactado_mb,
                    "texto_extraido_kb": s.max_texto_extraido_kb},
        "ia": {"provedor": s.llm_provider, "modelo": s.llm_model, "disponivel": ia_ok, "motivo": ia_motivo,
               "autorizado_dados_corporativos": s.llm_autorizado_dados_corporativos,
               "skill_documental": carregar_skill(s).publico(),
               "uso": "Complementa a análise documental determinística; nunca gera conformidade técnica."},
        "documentacao": {"padrao": "QA Local de Engenharia de Dados", "modelo_word": str(s.docx_modelo),
                         "modelo_encontrado": s.docx_modelo.is_file(), "equipe": s.doc_equipe},
        "mcp_dw": {"habilitado": False, "disponivel": False, "fora_do_escopo": True,
                   "motivo": "Conexões a bancos e serviços externos estão fora do escopo desta versão local.",
                   "modo": "somente leitura"},
        "seguranca": [
            "Nenhuma alteração em bancos ou disparo de cargas externas.",
            "A análise usa somente os artefatos enviados ou encontrados nos diretórios locais selecionados.",
            "Credenciais apenas em variáveis de ambiente/.env (fora do controle de versão).",
            "IA externa desligada por padrão; exige autorização explícita para dados corporativos.",
            "Arquivos originais preservados com hash SHA-256; ZIP com proteção contra path traversal e bombas de compressão.",
        ],
    }


class DescobertaIn(BaseModel):
    projetos_ids: list[int]


def descoberta_dict(d: Descoberta, nomes: dict[int, str] | None = None) -> dict:
    return {"id": d.id, "projetos_ids": d.projetos_ids, "projetos": [nomes.get(i, str(i)) for i in d.projetos_ids] if nomes else [],
            "solicitado_por": d.solicitado_por, "criado_em": iso(d.criado_em), "estatisticas": d.estatisticas, "achados": d.achados}


@router.post("/descobertas", status_code=201)
def nova_descoberta(dados: DescobertaIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    if not dados.projetos_ids:
        raise HTTPException(422, "Selecione ao menos um projeto.")
    for pid in dados.projetos_ids:
        obter_ou_404(db, Projeto, pid, "Projeto")
    r = desc_mod.descobrir(db, dados.projetos_ids)
    d = Descoberta(projetos_ids=dados.projetos_ids, solicitado_por=usuario, estatisticas=r["estatisticas"], achados=r["achados"])
    db.add(d)
    db.commit()
    nomes = {p.id: p.nome for p in db.scalars(select(Projeto))}
    return descoberta_dict(d, nomes)


@router.get("/descobertas")
def listar_descobertas(db: Session = Depends(get_db)):
    nomes = {p.id: p.nome for p in db.scalars(select(Projeto))}
    return [{**descoberta_dict(d, nomes), "achados": len(d.achados)} for d in db.scalars(select(Descoberta).order_by(Descoberta.id.desc()))]


@router.get("/descobertas/{did}")
def obter_descoberta(did: int, db: Session = Depends(get_db)):
    nomes = {p.id: p.nome for p in db.scalars(select(Projeto))}
    return descoberta_dict(obter_ou_404(db, Descoberta, did, "Descoberta"), nomes)


class SugestaoIn(BaseModel):
    codigo: str | None = None
    titulo: str | None = None


@router.post("/descobertas/{did}/achados/{idx}/regra", status_code=201, dependencies=[Depends(bloquear_caminho_antigo(
    "criação de regra pela Descoberta no fluxo anterior (regra já ligada no diagnóstico; código repetido ganhava sufixo)",
    "Use 'Encaminhar ao catálogo como proposta' (POST /api/governanca/propostas)."))])
def gerar_regra(did: int, idx: int, dados: SugestaoIn, db: Session = Depends(get_db), usuario: str = Depends(usuario_atual)):
    d = obter_ou_404(db, Descoberta, did, "Descoberta")
    if idx < 0 or idx >= len(d.achados) or not d.achados[idx].get("sugestao_regra"):
        raise HTTPException(404, "Achado sem sugestão de regra")
    a = d.achados[idx]
    s = dict(a["sugestao_regra"])
    s["codigo"] = (dados.codigo or s["codigo"]).upper()
    if dados.titulo:
        s["titulo"] = dados.titulo
    base, n = s["codigo"], 2
    while db.scalar(select(Regra.id).where(Regra.codigo == s["codigo"])):
        s["codigo"] = f"{base}-{n}"
        n += 1
    s["descricao"] = f"[{a['tipo'].replace('_', ' ')}] {a['descricao']}"
    s["motivo"] = f"Sugerida pela Descoberta de Padrões nº {did}"
    try:
        r = service.criar_regra(db, s, usuario, origem="descoberta")
    except service.RegraErro as e:
        raise HTTPException(422, str(e)) from e
    achados = list(d.achados)
    achados[idx] = {**a, "cobertura": {"regra_id": r.id, "codigo": r.codigo, "status": r.status, "oficial": False}}
    d.achados = achados
    db.commit()
    return {"id": r.id, "codigo": r.codigo, "status": r.status}


@router.post("/exemplos/carregar", status_code=201)
def carregar_exemplo(db: Session = Depends(get_db)):
    """Cria um projeto com artefatos SINTÉTICOS para demonstração."""
    p = Projeto(nome="[EXEMPLO] Carga de Matrículas - DW Demo", entidade="SENAI", responsavel="Time de Dados (exemplo)",
                descricao="Projeto sintético para demonstração: artefatos de DW, fluxo ETL, regras de negócio e amostra CSV fictícios.")
    db.add(p)
    db.flush()
    arquivos = sorted(f for f in SAMPLES.iterdir() if f.is_file() and not f.name.startswith("."))
    for f in arquivos:
        ingerir(db, p, f.name, f.read_bytes())
    db.commit()
    return {"projeto_id": p.id, "arquivos": [f.name for f in arquivos]}
