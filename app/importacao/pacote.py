"""Leitura e validação de um PACOTE LOCAL (ZIP ou pasta) para a importação assistida.

Nada aqui grava em banco ou no armazenamento: só lê, valida limites e caminhos e devolve os itens.
Identidade de um arquivo no pacote = caminho normalizado (``chave``) + conteúdo (SHA-256). Ver
docs/importacao/ESPECIFICACAO_IMPORTACAO.md, seção "Identidade e limitações".
"""
from __future__ import annotations

import hashlib
import io
import re
import stat
import unicodedata
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath

from ..config import get_settings
from ..ingestion.detectors import detectar

# Nomes reservados do Windows (não podem ser criados como arquivo/pasta)
_RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_UNIDADE = re.compile(r"^[A-Za-z]:")
_CTRL = re.compile(r"[\x00-\x1f]")
MAX_CAMINHO = 1000


class PacoteErro(ValueError):
    """O pacote inteiro é recusado (nenhuma sessão é criada)."""

    def __init__(self, mensagem: str, status: int = 422):
        super().__init__(mensagem)
        self.status = status


@dataclass(frozen=True)
class Limites:
    max_pacote_bytes: int
    max_arquivo_bytes: int
    max_itens: int
    max_descompactado_bytes: int
    profundidade_zip: int = 2          # igual à ingestão existente (ZIP dentro de ZIP até 2 níveis)
    razao_max_compressao: int = 200    # descompactado/compactado acima disso = possível bomba de compressão
    min_bytes_razao: int = 1024 * 1024  # a razão só é avaliada para itens com mais de 1 MB descompactados

    @classmethod
    def da_configuracao(cls) -> Limites:
        s = get_settings()
        return cls(max_pacote_bytes=s.importacao_max_pacote_mb * 1024 * 1024, max_arquivo_bytes=s.max_upload_mb * 1024 * 1024,
                   max_itens=s.max_zip_itens, max_descompactado_bytes=s.max_zip_descompactado_mb * 1024 * 1024)


@dataclass
class ItemPacote:
    indice: int                 # posição do membro no ZIP (identifica o conteúdo no pacote guardado)
    membro: str                 # nome do membro como está no ZIP
    caminho: str                # caminho normalizado para exibição (sem a pasta raiz comum)
    chave: str                  # identidade estável: caminho normalizado em minúsculas
    nome: str
    pasta: str
    tamanho: int
    compactado: int
    modificado: datetime | None
    sha256: str | None = None
    tipo: str = "desconhecido"
    confianca: str = "baixa"
    problema: str | None = None   # inseguro | acima_do_limite | erro_leitura
    motivo: str = ""
    zip_interno: dict = field(default_factory=dict)


# ------------------------------------------------------------------ caminhos
def normalizar_caminho(bruto: str) -> tuple[str, str | None]:
    """Devolve (caminho normalizado, motivo se inseguro). Não decide sobre a pasta raiz."""
    if _CTRL.search(bruto):
        return bruto, "caminho com caracteres de controle"
    p = unicodedata.normalize("NFC", bruto.replace("\\", "/")).strip()
    if p.startswith("/") or _UNIDADE.match(p):
        return p, "caminho absoluto"
    partes = [x for x in p.split("/") if x not in ("", ".")]
    if any(x == ".." for x in partes):
        return p, "caminho com '..' (sai da pasta do pacote)"
    if not partes:
        return p, "caminho vazio"
    if any(x.startswith(".") for x in partes):
        return "/".join(partes), "arquivo ou pasta oculta"
    if "__MACOSX" in partes or partes[-1].lower() in ("thumbs.db", "desktop.ini"):
        return "/".join(partes), "metadado de sistema (__MACOSX, Thumbs.db, desktop.ini)"
    if any(x.split(".")[0].lower() in _RESERVADOS or x.endswith((" ", ".")) for x in partes):
        return "/".join(partes), "nome reservado ou inválido no Windows"
    norm = "/".join(x.strip() for x in partes)
    if len(norm) > MAX_CAMINHO:
        return norm[:MAX_CAMINHO], f"caminho com mais de {MAX_CAMINHO} caracteres"
    return norm, None


def chave_de(caminho: str) -> str:
    return unicodedata.normalize("NFC", caminho).casefold()


def remover_raiz_comum(caminhos: list[str]) -> str:
    """Se TODOS os caminhos estão sob uma única pasta raiz, devolve-a (para remoção); senão ''."""
    raizes = {c.split("/", 1)[0] for c in caminhos if c}
    if len(raizes) == 1 and all("/" in c for c in caminhos):
        return raizes.pop()
    return ""


# ------------------------------------------------------------------ leitura
def _eh_link(info: zipfile.ZipInfo) -> bool:
    return info.create_system == 3 and stat.S_ISLNK(info.external_attr >> 16)


def ler_limitado(z: zipfile.ZipFile, info: zipfile.ZipInfo, limite: int) -> bytes:
    """Lê o membro em blocos, sem confiar no tamanho declarado no cabeçalho."""
    buf = io.BytesIO()
    with z.open(info) as f:
        while True:
            bloco = f.read(1024 * 1024)
            if not bloco:
                break
            buf.write(bloco)
            if buf.tell() > limite:
                raise PacoteErro("conteúdo maior que o declarado/limite")
    return buf.getvalue()


def inspecionar_zip_interno(conteudo: bytes, limites: Limites, profundidade: int) -> tuple[str | None, str, dict]:
    """Valida um ZIP dentro do pacote SEM extrair para disco. Devolve (problema, motivo, resumo)."""
    try:
        z = zipfile.ZipFile(io.BytesIO(conteudo))
        infos = [i for i in z.infolist() if not i.is_dir()]
    except (zipfile.BadZipFile, ValueError) as e:
        return "erro_leitura", f"ZIP interno inválido: {e}", {}
    resumo = {"itens": len(infos), "descompactado": sum(i.file_size for i in infos)}
    if len(infos) > limites.max_itens:
        return "acima_do_limite", f"ZIP interno com {len(infos)} itens (limite {limites.max_itens})", resumo
    if resumo["descompactado"] > limites.max_descompactado_bytes:
        return "acima_do_limite", "ZIP interno excede o volume descompactado permitido", resumo
    for i in infos:
        _, motivo = normalizar_caminho(i.filename)
        if motivo and motivo.startswith(("caminho absoluto", "caminho com '..'", "caminho com caracteres")):
            return "inseguro", f"ZIP interno com caminho inseguro: {i.filename!r} ({motivo})", resumo
        if _eh_link(i):
            return "inseguro", f"ZIP interno com link simbólico: {i.filename!r}", resumo
        if i.flag_bits & 0x1:
            return "erro_leitura", "ZIP interno criptografado", resumo
        if i.file_size > limites.min_bytes_razao and i.compress_size and i.file_size / i.compress_size > limites.razao_max_compressao:
            return "inseguro", "ZIP interno com taxa de compressão suspeita (possível bomba de compressão)", resumo
        if i.filename.lower().endswith(".zip"):
            if profundidade + 1 >= limites.profundidade_zip:
                return "acima_do_limite", f"ZIP aninhado além de {limites.profundidade_zip} níveis", resumo
            try:
                interno = ler_limitado(z, i, limites.max_arquivo_bytes)
            except Exception as e:
                return "erro_leitura", f"ZIP interno ilegível: {e}", resumo
            prob, mot, _ = inspecionar_zip_interno(interno, limites, profundidade + 1)
            if prob:
                return prob, mot, resumo
    return None, "", resumo


def ler_pacote_zip(conteudo: bytes, limites: Limites) -> list[ItemPacote]:
    """Valida o pacote inteiro e devolve os itens (com SHA-256). Recusa o pacote em violações globais."""
    if len(conteudo) > limites.max_pacote_bytes:
        raise PacoteErro(f"Pacote com {len(conteudo) // (1024 * 1024)} MB excede o limite de "
                         f"{limites.max_pacote_bytes // (1024 * 1024)} MB.", 413)
    try:
        z = zipfile.ZipFile(io.BytesIO(conteudo))
        infos = z.infolist()
    except (zipfile.BadZipFile, ValueError) as e:
        raise PacoteErro(f"Pacote não é um ZIP válido: {e}") from e
    arquivos = [(idx, i) for idx, i in enumerate(infos) if not i.is_dir()]
    if not arquivos:
        raise PacoteErro("Pacote vazio.")
    if len(arquivos) > limites.max_itens:
        raise PacoteErro(f"Pacote com {len(arquivos)} arquivos excede o limite de {limites.max_itens}.", 413)
    total = sum(i.file_size for _, i in arquivos)
    if total > limites.max_descompactado_bytes:
        raise PacoteErro(f"Conteúdo descompactado ({total // (1024 * 1024)} MB) excede o limite de "
                         f"{limites.max_descompactado_bytes // (1024 * 1024)} MB.", 413)

    itens: list[ItemPacote] = []
    normalizados = {}
    for idx, info in arquivos:
        caminho, motivo = normalizar_caminho(info.filename)
        normalizados[idx] = (caminho, motivo)
    seguros = [c for c, m in normalizados.values() if not m]
    raiz = remover_raiz_comum(seguros)

    vistos: dict[str, int] = {}
    lido_total = 0
    for idx, info in arquivos:
        caminho, motivo = normalizados[idx]
        if raiz and not motivo and caminho.startswith(raiz + "/"):
            caminho = caminho[len(raiz) + 1:]
        pp = PurePosixPath(caminho)
        try:
            mod = datetime(*info.date_time)
        except ValueError:
            mod = None
        it = ItemPacote(indice=idx, membro=info.filename, caminho=caminho, chave=chave_de(caminho), nome=pp.name or caminho,
                        pasta=str(pp.parent) if str(pp.parent) != "." else "", tamanho=info.file_size,
                        compactado=info.compress_size, modificado=mod)
        itens.append(it)
        if motivo:
            it.problema, it.motivo = "inseguro", motivo
            continue
        if it.chave in vistos:
            it.problema, it.motivo = "inseguro", f"caminho repetido após normalização (igual ao item {vistos[it.chave]})"
            continue
        vistos[it.chave] = idx
        if _eh_link(info):
            it.problema, it.motivo = "inseguro", "link simbólico"
            continue
        if info.flag_bits & 0x1:
            it.problema, it.motivo = "erro_leitura", "arquivo criptografado no ZIP"
            continue
        if info.file_size > limites.max_arquivo_bytes:
            it.problema, it.motivo = "acima_do_limite", (f"{info.file_size // (1024 * 1024)} MB excede o limite por arquivo "
                                                         f"de {limites.max_arquivo_bytes // (1024 * 1024)} MB")
            continue
        if (info.file_size > limites.min_bytes_razao and info.compress_size
                and info.file_size / info.compress_size > limites.razao_max_compressao):
            it.problema, it.motivo = "inseguro", "taxa de compressão suspeita (possível bomba de compressão)"
            continue
        try:
            dados = ler_limitado(z, info, min(limites.max_arquivo_bytes, info.file_size + 1))
        except Exception as e:
            it.problema, it.motivo = "erro_leitura", f"não foi possível ler: {e}"
            continue
        lido_total += len(dados)
        if lido_total > limites.max_descompactado_bytes:
            raise PacoteErro("Conteúdo real descompactado excede o limite (cabeçalhos do ZIP inconsistentes).", 413)
        it.sha256 = hashlib.sha256(dados).hexdigest()
        it.tamanho = len(dados)
        det = detectar(it.nome, dados)          # mesmo detector do Upload
        it.tipo, it.confianca = det.tipo, det.confianca
        if it.nome.lower().endswith(".zip"):
            prob, mot, resumo = inspecionar_zip_interno(dados, limites, 0)
            it.zip_interno = resumo
            if prob:
                it.problema, it.motivo = prob, mot
    return itens


def montar_zip_de_pasta(arquivos: list[tuple[str, bytes]], limites: Limites) -> bytes:
    """Converte uma pasta enviada pelo navegador (caminho relativo, conteúdo) em ZIP, para tratamento único.

    Os caminhos são gravados como vieram: a validação de segurança acontece em ``ler_pacote_zip``.
    """
    if not arquivos:
        raise PacoteErro("Nenhum arquivo selecionado.")
    if len(arquivos) > limites.max_itens:
        raise PacoteErro(f"Pasta com {len(arquivos)} arquivos excede o limite de {limites.max_itens}.", 413)
    total = sum(len(c) for _, c in arquivos)
    if total > limites.max_pacote_bytes or total > limites.max_descompactado_bytes:
        raise PacoteErro("Pasta excede o tamanho máximo do pacote.", 413)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for caminho, conteudo in arquivos:
            z.writestr(zipfile.ZipInfo(caminho.replace("\\", "/"), date_time=(1980, 1, 1, 0, 0, 0)), conteudo)
    return buf.getvalue()


def ler_membro(conteudo_pacote: bytes, indice: int, limite: int) -> bytes:
    z = zipfile.ZipFile(io.BytesIO(conteudo_pacote))
    info = z.infolist()[indice]
    return ler_limitado(z, info, limite)
