import { abas, api, badge, barra, confirmar, esc, fmtBytes, fmtData, modal, pode, store, tabela, toast, url, vazio } from '../core.js?v=2deb5a918a';
import { renderFontes, renderHistoricoFontes } from './fontes.js?v=2deb5a918a';
import { renderQualidade } from './qualidade.js?v=2deb5a918a';
import { ICO, pipelineExecucao } from '../componentes.js?v=2deb5a918a';

const ENTIDADES = ['QA Local', 'SESI', 'SENAI', 'IEL', 'CIERGS'];
const FINALIDADE = { contexto: 'Contexto', qa_tecnico: 'QA técnico', documentacao: 'Documentação' };

export async function render(view, partes, vivo) {
  if (partes[0]) return detalhe(view, +partes[0], vivo, partes[1]);
  const projetos = await api('/projetos');
  if (!vivo()) return;
  view.innerHTML = `<div class="entrada-grid" role="group" aria-label="Como começar um projeto">
      <section class="card entrada-card entrada-principal" id="cartao-origem externa">
        <h2>Conectar ao origem externa</h2>
        <p class="card-sub">Consulte os projetos autorizados da Equipe Engenharia de Dados, veja andamento, contexto e documentação e selecione arquivos para análise.</p>
        <div class="row mt-12"><a class="btn btn-primary" href="#/origem externa" id="conectar-origem externa">Escolher projeto origem externa</a></div>
      </section>
      <section class="card entrada-card" id="cartao-manual">
        <h2>Importação manual</h2>
        <p class="card-sub">Crie um projeto e envie os arquivos (ZIP, pasta ou arquivos avulsos). Não exige vínculo com origem externa ou diretório externo.</p>
        <div class="row mt-12"><button class="btn" id="novo">+ Novo projeto</button><a class="btn" href="#/importar">${ICO.upload} Importar pacote</a></div>
      </section>
    </div>
    <div class="card">
    <div class="card-head"><div><h2>Seus projetos</h2><p class="card-sub">Um projeto pode conter apenas um export ETL, apenas scripts SQL ou qualquer combinação de arquivos.</p></div></div>
    <div id="lista"></div></div>`;
  view.querySelector('#lista').innerHTML = projetos.length ? tabela([
    { t: 'Projeto', r: p => `<a href="#/projetos/${p.id}"><b>${esc(p.nome)}</b></a>${p.vinculo?.projeto_jira ? ` <span class="badge b-origem externa" title="Importado pelo fluxo Conectar ao origem externa">origem externa ${esc(p.vinculo.projeto_jira.chave || '')}</span>` : ''}${seloFontes(p.fontes)}<div class="muted small">${esc(p.descricao).slice(0, 120)}</div>` },
    { t: 'Entidade', k: 'entidade' }, { t: 'Responsável', k: 'responsavel' }, { t: 'Status', r: p => badge(p.status) },
    { t: 'Artefatos', k: 'artefatos', cls: 'right' }, { t: 'Objetos', k: 'objetos', cls: 'right' },
    { t: 'Última análise', r: p => p.ultima_analise ? `${fmtData(p.ultima_analise.iniciado_em)} ${badge(p.ultima_analise.modo)}` : '<span class="muted">—</span>' },
  ], projetos, { onRow: p => location.hash = `#/projetos/${p.id}` })
    : vazio('Nenhum projeto ainda', 'Crie um projeto ou carregue o exemplo sintético pelo Dashboard.');
  view.querySelector('#novo').onclick = () => formulario();
}

function formulario(p = null, aoSalvar) {
  modal({
    titulo: p ? 'Editar projeto' : 'Novo projeto', largura: 620,
    corpo: `<div class="form-grid">
      <div class="field full"><label>Nome *</label><input type="text" name="nome" value="${esc(p?.nome || '')}" placeholder="Ex.: Carga Gestão Educacional SENAI"></div>
      <div class="field"><label>Entidade</label><select name="entidade">${ENTIDADES.map(e => `<option ${p?.entidade === e ? 'selected' : ''}>${e}</option>`).join('')}</select></div>
      <div class="field"><label>Responsável</label><input type="text" name="responsavel" value="${esc(p?.responsavel || store.get('usuario', ''))}"></div>
      <div class="field full"><label>Descrição</label><textarea name="descricao" placeholder="Opcional — o contexto pode vir dos próprios artefatos">${esc(p?.descricao || '')}</textarea></div>
    </div>`,
    acoes: [{ texto: 'Cancelar' }, {
      texto: p ? 'Salvar' : 'Criar projeto', classe: 'btn-primary', onClick: async (m) => {
        const v = (n) => m.querySelector(`[name=${n}]`).value.trim();
        const body = { nome: v('nome'), entidade: v('entidade'), responsavel: v('responsavel'), descricao: v('descricao') };
        const r = await api(p ? `/projetos/${p.id}` : '/projetos', { method: p ? 'PUT' : 'POST', body });
        toast(p ? 'Projeto atualizado.' : 'Projeto criado.', 'ok');
        if (aoSalvar) aoSalvar(r); else location.hash = `#/projetos/${r.id}`;
      },
    }],
  });
}

// Data ISO da API → número (as datas vêm em UTC sem sufixo).
const ts = (iso) => iso ? Date.parse(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z') : NaN;

/** Próxima ação derivada somente do estado real já carregado (artefatos e última análise). Não cria estados novos. */
function proximaAcao(arts, ult) {
  if (!arts.length) return { chave: 'enviar', titulo: 'Envie os artefatos do projeto', texto: 'O projeto ainda não tem arquivos. A análise fica disponível depois do primeiro envio.' };
  if (!ult) return { chave: 'analisar', titulo: 'Execute a primeira análise', texto: `${arts.length} artefato(s) enviado(s) e nenhuma análise executada.` };
  const novos = arts.filter(a => ts(a.criado_em) > ts(ult.iniciado_em)).length;
  if (novos) return { chave: 'analisar', titulo: 'Execute uma nova análise', texto: `${novos} artefato(s) enviado(s) depois da última análise (#${ult.id}) ainda não foram analisados.` };
  return { chave: 'resultados', titulo: 'Consulte os resultados', texto: `A análise #${ult.id} cobre todos os artefatos enviados.` };
}

/** Selo com a quantidade de fontes vinculadas (demandas origem externa e pastas diretório externo) confirmadas no projeto. */
const seloFontes = (f) => f && (f['origem externa'] || f['diretório externo']) ? ` <span class="badge b-info" title="Fontes vinculadas ao projeto">${f['origem externa'] ? `${f['origem externa']} origem externa` : ''}${f['origem externa'] && f['diretório externo'] ? ' · ' : ''}${f['diretório externo'] ? `${f['diretório externo']} diretório externo` : ''}</span>` : '';
const ABAS = ['geral', 'fontes', 'artefatos', 'analises', 'qualidade', 'historico'];

async function abaAnalises(body, id) {
  body.innerHTML = '<span class="spinner dark"></span>';
  const lista = await api(`/analises?projeto_id=${id}&limite=200`);
  body.innerHTML = `<div class="card"><div class="card-head"><div><h2>Análises do projeto (${lista.length})</h2>
      <p class="card-sub">Todas as execuções, da mais recente para a mais antiga. Os arquivos e versões analisados em cada uma estão no Quality Assurance e no Histórico.</p></div>
      <a class="btn btn-sm" href="#/historico">Histórico geral</a></div>
    ${tabela([
      { t: 'Análise', r: a => `<a href="#/qa?projeto=${id}&analise=${a.id}"><b>#${a.id}</b></a>${a.nome ? ` ${esc(a.nome)}` : ''}` },
      { t: 'Quando', r: a => fmtData(a.iniciado_em) }, { t: 'Modo', r: a => badge(a.modo) }, { t: 'Situação', r: a => badge(a.status) },
      { t: 'Arquivos', cls: 'right', r: a => esc(a.artefatos_qtd ?? '—') }, { t: 'Pendências', cls: 'right', r: a => esc(a.pendencias_qtd ?? '—') },
      { t: 'Resultado', r: a => barra(a.contagem || {}) },
    ], lista, { vazioTxt: 'Nenhuma análise executada neste projeto.' })}</div>`;
}

async function detalhe(view, id, vivo, aba) {
  const [p, arts, analises, modulos] = await Promise.all([api(`/projetos/${id}`), api(`/projetos/${id}/artefatos`),
    api(`/analises?projeto_id=${id}&limite=5`), api('/integracoes').catch(() => [])]);
  if (!vivo()) return;
  const mod = Object.fromEntries(modulos.map(m => [m.modulo, m]));
  const usavel = (m) => mod[m] && mod[m].modo !== 'desabilitado';
  const estadoMod = (m) => !mod[m] ? 'indisponível' : mod[m].modo === 'desabilitado' ? 'desabilitado na central de integrações'
    : mod[m].modo === 'simulado' ? 'modo simulado (dados sintéticos)' : `estado: ${mod[m].estado}`;
  store.set('projeto', id);
  const fl = store.get('flash_projeto');          // resumo deixado pela confirmação da importação (mostrado uma vez)
  if (fl) store.set('flash_projeto', null);
  const feito = fl && fl.projeto_id === id && Date.now() - fl.em < 600000 ? fl : null;
  const ult = analises[0];
  const prox = proximaAcao(arts, ult);
  const falhas = arts.filter(a => a.status === 'erro' || a.status === 'nao_suportado').length;
  const porTipo = Object.entries(arts.reduce((a, x) => (a[x.tipo] = (a[x.tipo] || 0) + 1, a), {}));
  const porStatus = Object.entries(arts.reduce((a, x) => (a[x.status] = (a[x.status] || 0) + 1, a), {}));
  const etapa = (n, nome, feito, atual, detalheTxt) => `<li class="jornada-etapa ${feito ? 'feito' : ''} ${atual ? 'atual' : ''}" ${atual ? 'aria-current="step"' : ''}>
      <span class="jornada-n" aria-hidden="true">${feito ? ICO.check : n}</span>
      <div><div class="jornada-nome">${nome}<span class="sr-only">${feito ? ' (concluída)' : atual ? ' (próxima etapa)' : ' (pendente)'}</span></div><div class="jornada-det">${detalheTxt}</div></div></li>`;
  const execPrimario = prox.chave === 'analisar';
  const blocoExecutar = `<div class="exec-bloco">
      <a class="btn ${execPrimario ? 'btn-primary' : ''}" id="analisar" ${arts.length ? `href="#/qa?projeto=${id}&nova=1"` : 'aria-disabled="true"'}>▶ Escolher arquivos e analisar…</a>
      <span class="muted small">Você escolhe quais arquivos entram na execução, o modo e as opções (simulação de nomenclatura; IA: ${esc(estadoMod('ia'))}).</span>
    </div>`;
  const acaoPrincipal = prox.chave === 'enviar' ? `<div class="row"><a class="btn btn-primary" href="#/upload?projeto=${id}">${ICO.upload} Enviar artefatos</a><a class="btn" href="#/importar?projeto=${id}">Importar pacote</a></div>`
    : prox.chave === 'resultados' ? `<a class="btn btn-primary" href="#/qa?projeto=${id}&analise=${ult.id}">${ICO.analise} Ver resultados no Quality Assurance</a>` : '';
  view.innerHTML = `
    ${feito ? `<div class="callout callout-ok" id="importacao-concluida" role="status"><div><b>Importação concluída.</b> Projeto <b>${esc(p.nome)}</b> (nº ${id}) ${feito.novo ? 'criado' : 'atualizado'}:
      <b>${feito.importados}</b> artefato(s) importado(s) · <b>${feito.versoes}</b> nova(s) versão(ões) · <b>${feito.ignorados}</b> item(ns) ignorado(s) ·
      fontes vinculadas: ${feito.fontes.length ? feito.fontes.map(esc).join('; ') : 'nenhuma nesta importação'}.
      <a href="#/importar/${esc(feito.importacao)}">Ver a importação nº ${esc(feito.importacao)}</a></div></div>` : ''}
    <div class="proj-topo">
      <a href="#/projetos" class="btn btn-sm">← Projetos</a><span class="spacer"></span>
      <details class="dropdown"><summary class="btn btn-sm">Mais ações <span aria-hidden="true">▾</span></summary>
        <div class="dropdown-menu" role="menu"><button role="menuitem" id="editar">Editar projeto</button>
          <a role="menuitem" href="#/importar?projeto=${id}">Importar pacote (novas versões)</a>
          ${pode('excluir_projeto') ? '<button role="menuitem" class="perigo" id="excluir">Excluir projeto…</button>' : ''}</div></details>
    </div>
    <div class="card">
      <div class="card-head"><div><h2>${esc(p.nome)} ${badge(p.status)}</h2>
        <p class="card-sub">${esc(p.entidade)} · Responsável: ${esc(p.responsavel || '—')} · Criado em ${fmtData(p.criado_em)}</p></div></div>
      ${p.descricao ? `<p class="proj-desc">${esc(p.descricao)}</p>` : ''}
      ${p.vinculo?.projeto_jira?.id ? `<p class="small">Vinculado ao projeto origem externa <a href="#/origem externa/${esc(p.vinculo.projeto_jira.id)}"><b>${esc(p.vinculo.projeto_jira.chave)}</b></a>
        <span class="muted">(id ${esc(p.vinculo.projeto_jira.id)})</span>${p.vinculo.pasta ? ` · pasta diretório externo <span class="quebra">${esc(p.vinculo.pasta)}</span> <span class="muted">(${esc(p.vinculo.fonte_vinculo_texto || p.vinculo.fonte_vinculo || '')})</span>` : ''}
        · última importação ${fmtData(p.vinculo.confirmado_em)}</p>` : ''}
      ${p.fontes && (p.fontes['origem externa'] || p.fontes['diretório externo']) ? `<p class="small">Fontes vinculadas:${seloFontes(p.fontes)} <a href="#/projetos/${id}/fontes">ver fontes</a></p>` : ''}
      <ol class="jornada" aria-label="Jornada do projeto">
        ${etapa(1, 'Projeto', true, false, `criado em ${fmtData(p.criado_em)}`)}
        ${etapa(2, 'Artefatos', arts.length > 0, prox.chave === 'enviar', arts.length ? `${arts.length} arquivo(s)${falhas ? ` · ${falhas} com falha na extração` : ''}` : 'nenhum arquivo enviado')}
        ${etapa(3, 'Análise', !!ult && prox.chave !== 'analisar', prox.chave === 'analisar', ult ? `última: #${ult.id} · ${fmtData(ult.iniciado_em)}` : 'não executada')}
        ${etapa(4, 'Resultados', !!ult && prox.chave === 'resultados', false, ult ? `${ult.pendencias_qtd} pendência(s) registradas` : 'disponíveis após a análise')}
      </ol>
      <div class="proxima">
        <div class="proxima-txt"><span class="proxima-k">Próxima ação</span><b>${esc(prox.titulo)}</b><span class="muted small">${esc(prox.texto)}</span></div>
        <div class="proxima-acoes">${acaoPrincipal}${blocoExecutar}</div>
      </div>
    </div>
    <div id="proj-abas"></div>`;
  const recarregar = (a) => detalhe(view, id, vivo, a);
  const geral = `<div class="grid grid-2">
      <div class="card"><div class="card-head"><div><h2>Última análise</h2></div>${ult ? `<a class="btn btn-sm" href="#/qa?projeto=${id}&analise=${ult.id}">Ver QA</a>` : ''}</div>
        ${ult ? `<div class="small muted mb-8">#${ult.id} · ${fmtData(ult.iniciado_em)} · ${badge(ult.modo)} ${badge(ult.status)} · ${ult.pendencias_qtd} pendência(s)</div>${barra(ult.contagem)}
          <div class="row mt-12"><a class="btn btn-sm" href="#/documentacao?projeto=${id}">Documentação</a><a class="btn btn-sm" href="#/DW?projeto=${id}">Objetos DW</a><a class="btn btn-sm" href="#/ETL?projeto=${id}">Objetos ETL</a></div>`
          : '<div class="muted">Nenhuma análise executada.</div>'}</div>
      <div class="card"><div class="card-head"><div><h2>Resumo de artefatos</h2></div><div class="row"><a class="btn btn-sm" href="#/importar?projeto=${id}">Importar pacote</a><a class="btn btn-sm" href="#/upload?projeto=${id}">Enviar artefatos</a></div></div>
        ${arts.length ? `<div class="resumo-arts"><span class="muted small">Por tipo</span><div class="row">${porTipo.map(([k, v]) => `<span class="badge b-info">${esc(k)}: ${v}</span>`).join(' ')}</div>
          <span class="muted small">Por extração</span><div class="row">${porStatus.map(([k, v]) => `${badge(k, `${rotuloSt(k)}: ${v}`)}`).join(' ')}</div></div>`
          : '<span class="muted">Sem artefatos.</span>'}
      </div>
    </div>
    ${ult ? `<details class="secao-recolhivel card-recolhivel" id="exec-ult"><summary><span>Execução da última análise</span><span class="sum-sub">análise #${ult.id} · log registrado pelo orquestrador</span></summary>
      <div class="secao-corpo" id="pipe-ult"><span class="spinner dark"></span></div></details>` : ''}`;
  const falhou = (body) => (e) => { if (vivo()) body.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; };
  // Áreas do projeto (MVP 1.1). A aba vem do endereço (#/projetos/<id>/<aba>); importação manual e análise avulsa seguem nas telas próprias.
  abas(view.querySelector('#proj-abas'), [
    { id: 'geral', t: 'Visão geral', render: (body) => {
      body.innerHTML = geral;
      if (ult) {
        const pipe = (html) => { const el = body.querySelector('#pipe-ult'); if (vivo() && el) el.innerHTML = html; };
        api(`/analises/${ult.id}`).then(a => pipe(pipelineExecucao(a.log_agentes))).catch(() => pipe('<div class="muted small">Log da execução indisponível.</div>'));
      }
    } },
    { id: 'fontes', t: 'Fontes vinculadas', n: p.fontes ? p.fontes['origem externa'] + p.fontes['diretório externo'] : undefined,
      render: (body) => { renderFontes(body, p, () => recarregar('fontes')).catch(falhou(body)); } },
    { id: 'artefatos', t: 'Artefatos', n: arts.length, render: (body) => {
      body.innerHTML = `<div class="card"><div class="card-head"><div><h2>Artefatos (${arts.length})</h2><p class="card-sub">Originais preservados com hash SHA-256. Origem e versão em cada linha; detalhes técnicos ao expandir.</p></div>
        <div class="row"><a class="btn btn-sm" href="#/importar?projeto=${id}">Importar pacote</a><a class="btn btn-sm" href="#/upload?projeto=${id}">Enviar artefatos</a></div></div>
        <div id="arts">${tabelaArtefatos(arts, () => recarregar('artefatos'))}</div></div>`;
    } },
    { id: 'analises', t: 'Análises', render: (body) => { abaAnalises(body, id).catch(falhou(body)); } },
    { id: 'qualidade', t: 'Qualidade e Conformidade', render: (body) => { renderQualidade(body, p, () => recarregar('qualidade')).catch(falhou(body)); } },
    { id: 'historico', t: 'Histórico', render: (body) => { renderHistoricoFontes(body, p).catch(falhou(body)); } },
  ], ABAS.includes(aba) ? aba : 'geral');
  view.querySelector('#editar').onclick = () => formulario(p, () => detalhe(view, id, vivo));
  (view.querySelector('#excluir') || {}).onclick = async () => {  // só o Administrador vê o botão; o servidor recusa os demais
    if (!await confirmar('Excluir projeto', `O projeto <b>${esc(p.nome)}</b>, seus artefatos, análises e arquivos armazenados serão excluídos.`, 'Excluir', 'btn-danger')) return;
    await api(`/projetos/${id}`, { method: 'DELETE' }); toast('Projeto excluído.'); location.hash = '#/projetos';
  };
}

const FONTE_ORIGEM = { pacote_local: 'importado', 'origem externa': 'origem externa', 'diretório externo': 'diretório externo' };
const FONTE_DESC = { pacote_local: 'pacote local', 'origem externa': 'origem externa', 'diretório externo': 'diretório externo' };
const ROT_EXTRACAO = { ok: 'Extraído', parcial: 'Parcial', erro: 'Erro', nao_suportado: 'Não suportado', pendente: 'Pendente' };
const rotuloSt = (k) => ROT_EXTRACAO[k] || k;

export function tabelaArtefatos(arts, recarregar) {
  setTimeout(() => {
    document.querySelectorAll('[data-art-ver]').forEach(b => b.onclick = () => verArtefato(+b.dataset.artVer));
    document.querySelectorAll('[data-art-rep]').forEach(b => b.onclick = async () => { await api(`/artefatos/${b.dataset.artRep}/reprocessar`, { method: 'POST' }); toast('Artefato reprocessado.', 'ok'); recarregar(); });
    document.querySelectorAll('[data-art-del]').forEach(b => b.onclick = async () => {
      if (!await confirmar('Excluir artefato', 'O arquivo original e os objetos extraídos dele serão removidos.', 'Excluir', 'btn-danger')) return;
      await api(`/artefatos/${b.dataset.artDel}`, { method: 'DELETE' }); toast('Artefato excluído.'); recarregar();
    });
  });
  return `<div class="lista-arts">${tabela([
    { t: 'Arquivo', r: a => `${a.pai_id ? '<span class="muted" title="Extraído de um ZIP">↳ </span>' : ''}<b>${esc(a.nome)}</b>${a.origem ? ` <span class="badge b-info origem" title="${esc(a.origem.caminho)}">${esc(FONTE_ORIGEM[a.origem.fonte] || 'importado')} · v${a.origem.versao}</span>${a.origem.simulado ? ' <span class="badge b-simulacao">simulado</span>' : ''}` : ''}${(a.finalidades || []).length ? ` ${a.finalidades.map(f => `<span class="badge b-fin">${esc(FINALIDADE[f] || f)}</span>`).join(' ')}` : ''}
      <details class="det-tec"><summary>Detalhes técnicos</summary><dl>
        ${a.origem ? `<dt>Origem</dt><dd class="mono">${esc(a.origem.caminho)}</dd><dt>Versão da origem</dt><dd>v${a.origem.versao} · ${esc(FONTE_DESC[a.origem.fonte] || a.origem.fonte)} · importação #${esc(a.origem.importacao_id ?? '—')} · ${fmtData(a.origem.obtido_em)}</dd>
          ${a.origem.fonte !== 'pacote_local' ? `<dt>Versão externa</dt><dd class="mono">${esc(a.origem.versao_externa || '—')}</dd>${a.origem.url ? `<dt>Link de origem</dt><dd class="quebra">${/^https:\/\//.test(a.origem.url) ? `<a href="${esc(a.origem.url)}" target="_blank" rel="noopener noreferrer">${esc(a.origem.url)}</a>` : esc(a.origem.url)}</dd>` : ''}` : ''}` : ''}
        ${a.caminho_no_zip ? `<dt>Caminho no ZIP</dt><dd class="mono">${esc(a.caminho_no_zip)}</dd>` : ''}
        ${a.subtipo ? `<dt>Subtipo</dt><dd>${esc(a.subtipo)}</dd>` : ''}
        <dt>Confiança da identificação</dt><dd>${esc(a.confianca)}</dd>
        <dt>Resultado da extração</dt><dd>${esc(a.mensagem)}</dd>
        <dt>Tamanho</dt><dd>${fmtBytes(a.tamanho_bytes)}</dd>
        ${a.duplicado_de ? '<dt>Observação</dt><dd class="txt-rec">conteúdo idêntico a outro artefato</dd>' : ''}
      </dl></details>` },
    { t: 'Tipo', r: a => badge('media', a.tipo) },
    { t: 'Status', r: a => badge(a.status, rotuloSt(a.status)) },
    { t: 'Ações', cls: 'acoes-art', r: a => `<div class="acoes-linha"><button class="btn btn-sm" data-art-ver="${a.id}">Detalhes</button>
      ${a.arquivo_disponivel === false ? `<span class="badge b-nao_verificado" data-original-indisponivel="${a.id}" title="O arquivo original não está mais no armazenamento. O registro, os objetos e as análises foram preservados; para baixar ou reprocessar, envie o arquivo novamente.">original indisponível</span>`
        : `<a class="btn btn-sm" href="${url('api/artefatos/' + a.id + '/original')}" title="Baixar original" aria-label="Baixar original de ${esc(a.nome)}">⭳</a>`}</div>
      <details class="acoes-mais"><summary>Mais</summary><div class="acoes-mais-corpo">
        ${a.tipo !== 'zip' && a.arquivo_disponivel !== false ? `<button class="btn btn-sm" data-art-rep="${a.id}">↻ Reprocessar</button>` : ''}
        <button class="btn btn-sm btn-danger" data-art-del="${a.id}">✕ Excluir</button></div></details>` },
  ], arts, { vazioTxt: 'Nenhum artefato enviado. Use "Enviar artefatos".' })}</div>`;
}

async function verArtefato(id) {
  const a = await api(`/artefatos/${id}`);
  const meta = { ...a.metadados };
  modal({
    titulo: a.nome, largura: 980,
    corpo: `<div class="small muted">SHA-256 <span class="mono">${esc(a.sha256)}</span> · ${fmtBytes(a.tamanho_bytes)} · ${badge('media', a.tipo)} ${badge(a.status)}</div>
      <p>${esc(a.mensagem)}</p>
      ${a.arquivo_disponivel === false ? `<div class="callout callout-warn" id="original-indisponivel"><div><b>Arquivo original indisponível.</b> ${esc(a.arquivo_indisponivel_motivo || '')}</div></div>` : ''}
      <h3>Objetos extraídos (${a.objetos.length})</h3>
      ${tabela([{ t: 'Tipo', k: 'tipo' }, { t: 'Esquema', k: 'esquema' }, { t: 'Nome', k: 'nome' }, { t: 'Linha', k: 'linha' }], a.objetos, { vazioTxt: 'Nenhum objeto técnico (documento de contexto ou formato sem objetos).' })}
      <h3>Metadados normalizados</h3><details class="raw"><summary>Ver JSON</summary><pre class="evid">${esc(JSON.stringify(meta, null, 2)).slice(0, 60000)}</pre></details>
      ${a.texto_extraido ? `<h3>Texto extraído</h3><details class="raw"><summary>Ver conteúdo (até 20 mil caracteres)</summary><pre class="evid">${esc(a.texto_extraido)}</pre></details>` : ''}`,
  });
}
