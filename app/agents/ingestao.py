"""Agente de Ingestão: recebe arquivos, preserva originais, identifica formato e extrai metadados."""
from __future__ import annotations

import io
import uuid
import zipfile
from pathlib import PurePosixPath

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..ingestion.detectors import detectar
from ..ingestion.extractors import extrair
from ..models import Artefato, ObjetoTecnico, Projeto
from ..storage import get_storage
from .base import ContextoExecucao, ResultadoAgente


class LimiteExcedido(ValueError):
    pass


def _aplicar_extracao(db: Session, art: Artefato, conteudo: bytes) -> None:
    s = get_settings()
    res = extrair(art.tipo_detectado, conteudo)
    limite = s.max_texto_extraido_kb * 1024
    texto = res.texto or ""
    if len(texto) > limite:
        texto = texto[:limite]
        res.metadados["texto_truncado"] = True
    art.status_extracao = res.status
    art.mensagem = res.mensagem
    art.texto_extraido = texto
    art.metadados = {**(art.metadados or {}), **res.metadados}
    for o in res.objetos:
        db.add(ObjetoTecnico(
            projeto_id=art.projeto_id, artefato_id=art.id, plataforma=o.get("plataforma", "oracle"),
            tipo=o["tipo"], esquema=o.get("esquema", ""), nome=o.get("nome") or "(sem nome)",
            linha=o.get("linha"), detalhes=o.get("detalhes", {})))


def ingerir(db: Session, projeto: Projeto, nome: str, conteudo: bytes, pai: Artefato | None = None,
            caminho_no_zip: str | None = None, profundidade: int = 0) -> list[Artefato]:
    """Ingere um arquivo (e, se ZIP, seus itens). Devolve os artefatos criados."""
    s = get_settings()
    if len(conteudo) > s.max_upload_mb * 1024 * 1024:
        raise LimiteExcedido(f"Arquivo '{nome}' excede {s.max_upload_mb} MB")
    det = detectar(nome, conteudo)
    uid = uuid.uuid4().hex[:12]
    rel, sha = get_storage().salvar(projeto.id, uid, nome, conteudo)
    ext = ("." + nome.rsplit(".", 1)[-1].lower()) if "." in nome else ""
    art = Artefato(projeto_id=projeto.id, pai_id=pai.id if pai else None, nome_original=nome,
                   caminho_relativo=rel, caminho_no_zip=caminho_no_zip, sha256=sha,
                   tamanho_bytes=len(conteudo), extensao=ext, tipo_detectado=det.tipo,
                   confianca_deteccao=det.confianca, metadados={"motivo_deteccao": det.motivo})
    duplicado = db.scalar(select(Artefato.id).where(Artefato.projeto_id == projeto.id, Artefato.sha256 == sha))
    if duplicado:
        art.metadados["duplicado_de"] = duplicado
    db.add(art)
    db.flush()
    criados = [art]
    if det.tipo == "zip":
        criados += _expandir_zip(db, projeto, art, conteudo, profundidade)
    else:
        _aplicar_extracao(db, art, conteudo)
    return criados


def _expandir_zip(db: Session, projeto: Projeto, art: Artefato, conteudo: bytes, profundidade: int) -> list[Artefato]:
    s = get_settings()
    filhos: list[Artefato] = []
    if profundidade >= 2:
        art.status_extracao, art.mensagem = "parcial", "ZIP aninhado além do limite de profundidade (2)"
        return filhos
    try:
        z = zipfile.ZipFile(io.BytesIO(conteudo))
    except zipfile.BadZipFile as e:
        art.status_extracao, art.mensagem = "erro", f"ZIP inválido: {e}"
        return filhos
    itens = [i for i in z.infolist() if not i.is_dir()]
    if len(itens) > s.max_zip_itens:
        art.status_extracao, art.mensagem = "erro", f"ZIP com {len(itens)} itens excede limite de {s.max_zip_itens}"
        return filhos
    total = sum(i.file_size for i in itens)
    if total > s.max_zip_descompactado_mb * 1024 * 1024:
        art.status_extracao, art.mensagem = "erro", "Conteúdo descompactado excede o limite configurado"
        return filhos
    ignorados = 0
    for info in itens:
        caminho = PurePosixPath(info.filename.replace("\\", "/"))
        if caminho.is_absolute() or ".." in caminho.parts or caminho.name.startswith(".") or "__MACOSX" in caminho.parts:
            ignorados += 1
            continue
        filhos += ingerir(db, projeto, caminho.name, z.read(info), pai=art, caminho_no_zip=str(caminho),
                          profundidade=profundidade + 1)
    art.status_extracao = "ok"
    art.mensagem = f"{len(itens) - ignorados} arquivo(s) extraído(s)" + (f"; {ignorados} ignorado(s) por segurança" if ignorados else "")
    art.metadados = {**art.metadados, "itens": len(itens), "ignorados": ignorados}
    return filhos


def reprocessar(db: Session, art: Artefato) -> Artefato:
    if art.tipo_detectado == "zip":
        return art
    conteudo = get_storage().ler(art.caminho_relativo)
    for o in db.scalars(select(ObjetoTecnico).where(ObjetoTecnico.artefato_id == art.id)):
        db.delete(o)
    det = detectar(art.nome_original, conteudo)
    art.tipo_detectado, art.confianca_deteccao = det.tipo, det.confianca
    art.metadados = {"motivo_deteccao": det.motivo}
    db.flush()
    _aplicar_extracao(db, art, conteudo)
    return art


class AgenteIngestao:
    nome = "ingestao"
    descricao = "Recebe arquivos, identifica formatos, preserva originais e normaliza metadados."

    def executar(self, ctx: ContextoExecucao) -> ResultadoAgente:
        res = ResultadoAgente(self.nome)
        q = select(Artefato).where(Artefato.projeto_id == ctx.projeto.id)
        if ctx.escopo is not None:  # só os artefatos selecionados para esta execução
            q = q.where(Artefato.id.in_(ctx.escopo))
        arts = list(ctx.db.scalars(q.order_by(Artefato.id)))
        pend = [a for a in arts if a.status_extracao == "pendente"]
        for a in pend:
            reprocessar(ctx.db, a)
        por_tipo: dict[str, int] = {}
        for a in arts:
            por_tipo[a.tipo_detectado] = por_tipo.get(a.tipo_detectado, 0) + 1
        problemas = [a for a in arts if a.status_extracao in ("erro", "nao_suportado")]
        res.mensagens.append(f"{len(arts)} artefato(s) {'no projeto' if ctx.escopo is None else 'no escopo da execução'}; "
                             f"{len(pend)} reprocessado(s).")
        if problemas:
            res.status = "aviso"
            res.mensagens.append(f"{len(problemas)} artefato(s) com falha ou formato não suportado.")
        if not arts:
            res.status = "aviso"
            res.mensagens.append("Projeto sem artefatos: nada a analisar.")
        res.dados = {"artefatos": arts, "por_tipo": por_tipo, "com_problema": problemas}
        ctx.compartilhado["artefatos"] = arts
        return res
