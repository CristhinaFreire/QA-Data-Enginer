// Importar projeto: pacote local (ZIP ou pasta, 0.6.0) ou fontes remotas JIRA/SharePoint (0.7.0; JIRA restrito ao escopo aprovado na 0.8.0)
// → prévia e revisão humana → confirmação. Rotas: #/importar, #/importar?projeto=ID, #/importar/ID (sessão).
// Fontes remotas: descoberta (só metadados) → seleção explícita → download só do selecionado → a mesma revisão.
// Nada é criado antes da confirmação; a análise dos agentes NÃO é disparada aqui.
import { api, badge, confirmar, esc, fmtBytes, fmtData, semAcento, store, tabela, toast } from '../core.js?v=2deb5a918a';
import { ICO } from '../componentes.js?v=2deb5a918a';
import { pastasSugeridas } from './pastas_sugeridas.js?v=2deb5a918a';

const ENTIDADES = ['QA Local', 'SESI', 'SENAI', 'IEL', 'CIERGS'];
const SITUACAO = {
  novo: ['Novo', 'ok'], versao_nova: ['Versão nova', 'info'], ja_importado: ['Já importado', 'neutro'],
  duplicado_no_pacote: ['Duplicado no pacote', 'neutro'], duplicado_no_projeto: ['Já existe no projeto', 'neutro'],
  nao_suportado: ['Formato não suportado', 'aviso'], acima_do_limite: ['Acima do limite', 'erro'],
  inseguro: ['Bloqueado (inseguro)', 'erro'], erro_leitura: ['Ilegível', 'erro'],
};
const BLOQUEADAS = new Set(['inseguro', 'acima_do_limite', 'erro_leitura']);
const ESTADO_SESSAO = { em_revisao: 'Em revisão', confirmada: 'Confirmada', cancelada: 'Cancelada', expirada: 'Expirada', falhou: 'Falhou' };

const CAND = {
  disponivel: ['Disponível', 'ok'], nao_suportado: ['Formato não suportado', 'aviso'], acima_do_limite: ['Acima do limite', 'erro'],
  sem_permissao: ['Sem permissão', 'erro'], bloqueado: ['Bloqueado', 'erro'],
};
const FONTE_TXT = { jira: 'JIRA', sharepoint: 'SharePoint' };
const CONF = { alta: 'ok', media: 'media', baixa: 'recomendacao' };
const FIN = { contexto: 'Contexto', qa_tecnico: 'QA técnico', documentacao: 'Documentação' };
const seloFonte = (o) => o ? `<span class="badge b-media">${esc(FONTE_TXT[o.fonte] || o.fonte)}</span>${o.simulado ? ' <span class="badge b-simulacao">simulado</span>' : ''}${String(o.versao_externa || '').startsWith('"local:') ? ' <span class="badge b-info" title="SharePoint — cópia local sincronizada pelo OneDrive. A aplicação não tem como confirmar se a cópia está atualizada.">cópia local (OneDrive)</span>' : ''}`
  + ((o.finalidades || []).length ? ` ${o.finalidades.map(f => `<span class="badge b-fin">${esc(FIN[f] || f)}</span>`).join(' ')}` : '') : '';
const linkOrigem = (url) => url && /^https:\/\//.test(url) ? ` <a href="${esc(url)}" target="_blank" rel="noopener noreferrer" class="small" title="Abrir na origem">origem ↗</a>` : '';
const selo = (sit) => { const [t, c] = SITUACAO[sit] || [sit, 'neutro']; return `<span class="selo-imp selo-${c}">${esc(t)}</span>`; };

function etapas(atual) {
  const passos = [['Projeto e pacote', 'origem dos arquivos'], ['Prévia e revisão', 'decida o que entra'], ['Confirmação', 'cria ou atualiza o projeto']];
  return `<ol class="jornada jornada-3" aria-label="Etapas da importação">${passos.map(([n, d], i) => {
    const feito = i + 1 < atual, agora = i + 1 === atual;
    return `<li class="jornada-etapa ${feito ? 'feito' : ''} ${agora ? 'atual' : ''}" ${agora ? 'aria-current="step"' : ''}>
      <span class="jornada-n" aria-hidden="true">${feito ? ICO.check : i + 1}</span>
      <div><div class="jornada-nome">${n}</div><div class="jornada-det">${d}</div></div></li>`;
  }).join('')}</ol>`;
}

export async function render(view, partes, vivo) {
  const sit = await api('/importacoes/situacao');
  if (!vivo()) return;
  if (!sit.disponivel) {
    view.innerHTML = `${etapas(1)}<div class="callout callout-warn"><div><b>Importação indisponível nesta instalação.</b>&nbsp;${esc(sit.motivo)}</div></div>`;
    return;
  }
  if (partes[0]) {
    const s = await api(`/importacoes/${+partes[0]}`);
    if (!vivo()) return;
    return s.estado === 'em_revisao' ? revisao(view, s, vivo) : resultado(view, s);
  }
  return inicio(view, sit, vivo);
}

// ------------------------------------------------------------------ etapa 1
async function inicio(view, sit, vivo) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  const pre = +params.get('projeto') || 0;
  const [projetos, abertas, modulos] = await Promise.all([api('/projetos'), api('/importacoes?estado=em_revisao'),
    api('/integracoes').catch(() => [])]);
  if (!vivo()) return;
  const mod = Object.fromEntries(modulos.map(m => [m.modulo, m]));
  const ativo = (m) => mod[m] && mod[m].modo !== 'desabilitado';
  const dica = (m) => !mod[m] ? 'Estado do módulo indisponível.' : mod[m].modo === 'desabilitado'
    ? `Módulo desabilitado. Veja a <a href="#/integracoes">central de integrações</a>.`
    : `${esc(mod[m].nome)}: ${esc((mod[m].estado || '').toLowerCase())}${mod[m].modo === 'simulado' ? ' — dados sintéticos' : ''}${mod[m].copia_local ? ' — cópia local sincronizada pelo OneDrive (atualização não confirmada)' : ''}.`;
  const L = sit.limites;
  view.innerHTML = `${etapas(1)}
    <form class="card" id="f-imp" novalidate>
      <div class="card-head"><div><h2>Projeto e pacote</h2>
        <p class="card-sub">Escolha a origem dos artefatos: pacote local, JIRA, SharePoint ou ambos. Nada é criado antes da sua confirmação.</p></div></div>
      <fieldset class="opcoes" aria-label="Destino da importação">
        <legend class="small muted">Destino dos arquivos — escolha uma opção (nenhuma é marcada automaticamente)</legend>
        <label class="opcao"><input type="radio" name="modo" value="avulso"><span><b>Análise avulsa</b><small>sem projeto; só você vê estes arquivos</small></span></label>
        <label class="opcao"><input type="radio" name="modo" value="projeto_existente" ${pre ? 'checked' : ''} ${projetos.length ? '' : 'disabled'}>
          <span><b>Projeto existente</b><small>registra novas versões sem sobrescrever</small></span></label>
        <label class="opcao"><input type="radio" name="modo" value="novo_projeto"><span><b>Criar projeto</b><small>cria o projeto ao confirmar</small></span></label>
      </fieldset>
      <div class="callout callout-info" id="bloco-avulso" hidden><div>Os arquivos ficam nos seus <b>arquivos avulsos</b>, sem projeto. Não são associados a nenhum projeto existente nem misturados com arquivos de outras pessoas. Depois da confirmação, você escolhe quais deles analisar.</div></div>
      <div class="form-grid" id="bloco-novo">
        <div class="field full"><label for="i-nome">Nome do projeto *</label><input type="text" id="i-nome" maxlength="200" placeholder="Ex.: SENAI - Carga de Matrículas"></div>
        <div class="field"><label for="i-ent">Entidade</label><select id="i-ent">${ENTIDADES.map(e => `<option>${e}</option>`).join('')}</select></div>
        <div class="field"><label for="i-resp">Responsável</label><input type="text" id="i-resp" value="${esc(store.get('usuario', ''))}"></div>
        <div class="field full"><label for="i-desc">Descrição</label><textarea id="i-desc" rows="2" placeholder="Opcional"></textarea></div>
      </div>
      <div class="form-grid" id="bloco-exist" hidden>
        <div class="field full"><label for="i-proj">Projeto *</label><select id="i-proj"><option value="">Selecione o projeto…</option>${projetos.map(p => `<option value="${p.id}" ${p.id === pre ? 'selected' : ''}>${esc(p.nome)}</option>`).join('')}</select>
          <div class="hint">Arquivos com o mesmo caminho e conteúdo diferente entram como nova versão; os anteriores são preservados.</div></div>
      </div>
      <h3>Origem dos arquivos</h3>
      <div class="tabs origens" role="tablist" aria-label="Origem dos arquivos">
        <button type="button" class="tab active" role="tab" aria-selected="true" data-origem="local">Pacote local</button>
        <button type="button" class="tab" role="tab" aria-selected="false" data-origem="jira" ${ativo('jira') ? '' : 'disabled'}>JIRA</button>
        <button type="button" class="tab" role="tab" aria-selected="false" data-origem="sharepoint" ${ativo('sharepoint') ? '' : 'disabled'}>SharePoint</button>
        <button type="button" class="tab" role="tab" aria-selected="false" data-origem="ambos" ${ativo('jira') && ativo('sharepoint') ? '' : 'disabled'}>JIRA + SharePoint</button>
      </div>
      <div id="bloco-local">
      <div class="tabs tabs-sub" role="tablist" aria-label="Tipo de pacote">
        <button type="button" class="tab active" role="tab" aria-selected="true" data-fonte="zip">Arquivo ZIP</button>
        <button type="button" class="tab" role="tab" aria-selected="false" data-fonte="pasta">Pasta</button>
      </div>
      <label class="seletor" id="sel-zip"><input type="file" id="i-zip" accept=".zip,application/zip"><span>${ICO.upload}<b>Escolher arquivo .zip</b><small>ex.: a pasta do projeto baixada do SharePoint</small></span></label>
      <label class="seletor" id="sel-pasta" hidden><input type="file" id="i-pasta" webkitdirectory multiple><span>${ICO.pasta}<b>Escolher pasta</b><small>todos os arquivos e subpastas</small></span></label>
      <p class="muted small" id="resumo-pacote" aria-live="polite"></p>
      <p class="hint">Limites: pacote até ${L.pacote_mb} MB · ${L.itens} arquivos · ${L.arquivo_mb} MB por arquivo · ${L.descompactado_mb} MB descompactado.
        Prioridade para Markdown, SQL e XML de ETL; demais formatos suportados também entram.</p>
      <div class="row mt-12"><button type="submit" class="btn btn-primary" id="analisar">${ICO.analise} Analisar pacote</button></div>
      </div>
      <div id="bloco-remoto" hidden>
        <div class="form-grid">
          <div class="field full" id="campo-jira"><label for="i-jira">Projeto, épico ou demanda do JIRA</label>
            <div class="busca-jira">
              <input type="search" id="i-jira" maxlength="120" placeholder="Pesquise pelo nome do projeto (ex.: GESAD, Transporte), pela chave ou pelo ID" autocomplete="off"
                role="combobox" aria-expanded="false" aria-controls="jira-resultados" aria-autocomplete="list">
              <div id="jira-resultados" class="busca-resultados" role="listbox" aria-label="Resultados da pesquisa no JIRA" hidden></div>
            </div>
            <div class="small" id="jira-selecionado" aria-live="polite"></div>
            <div class="hint">${dica('jira')} Somente os projetos aprovados da Equipe Engenharia de Dados${mod.jira?.escopo?.regra_importacao === 'ampliada'
              ? '; issues criadas no período aprovado e em andamento, ou demandas vinculadas ao projeto, de qualquer ano e situação (exceto Pausado e Dependência)' : '; issues criadas no período aprovado, em andamento (exceto Pausado e Dependência)'}.
              Itens fora do escopo não aparecem e são recusados.</div></div>
          <div class="field full" id="campo-sp"><label>Pasta do SharePoint</label>
            <div class="hint">${dica('sharepoint')} A biblioteca já está configurada: escolha a pasta entre as sugeridas pelo nome do projeto, pesquise, ou explore a biblioteca. Nada é vinculado nem baixado nesta escolha.</div>
            <div class="small mt-8" id="sp-selecionada" aria-live="polite"></div>
            <div id="sp-painel" class="mt-8"></div>
            <details class="mt-8" id="sp-url-det"><summary class="small">Informar o endereço (URL) da pasta manualmente — opcional</summary>
              <input type="url" id="i-sp" class="mt-4" maxlength="2000" placeholder="https://…sharepoint.com/sites/…/Pasta do projeto" autocomplete="off" aria-label="Endereço da pasta no SharePoint (opcional)">
              <div class="hint">Só é usado quando nenhuma pasta foi selecionada acima.
                <span id="dica-sp-opcional" hidden> <b>Opcional em JIRA + SharePoint:</b> com um projeto do JIRA selecionado e nenhuma pasta escolhida, a aplicação usa a pasta já vinculada ou a URL válida do JIRA; sem elas, sugere pastas pelo nome do projeto para você confirmar.</span></div></details></div>
        </div>
        <p class="hint">A descoberta lê só metadados (nada é baixado). Você escolhe os itens; só eles são baixados e seguem para a mesma revisão do pacote local.
          ${(mod.jira?.modo === 'simulado' || mod.sharepoint?.modo === 'simulado') && !mod.sharepoint?.copia_local && mod.sharepoint?.modo !== 'onedrive' ? '<button type="button" class="btn btn-sm" id="exemplo-sim">Preencher exemplo simulado</button>' : ''}</p>
        <div class="row mt-12"><button type="button" class="btn btn-primary" id="descobrir">${ICO.analise} Descobrir itens</button></div>
        <div id="sp-sug" class="mt-14"></div>
        <div id="cands" class="mt-14"></div>
      </div>
    </form>
    ${abertas.length ? `<details class="secao-recolhivel card-recolhivel"><summary><span>Importações em revisão</span><span class="count">${abertas.length}</span>
      <span class="sum-sub">retome uma prévia não concluída</span></summary><div class="secao-corpo">${tabela([
        { t: 'Destino', r: s => `<b>${esc(s.nome_projeto)}</b><div class="muted small">${s.avulso ? 'sem projeto' : s.modo === 'novo_projeto' ? 'novo projeto' : 'projeto existente'}</div>` },
        { t: 'Pacote', r: s => `${esc(s.pacote_nome)}<div class="muted small">${s.resumo?.itens ?? 0} arquivo(s)</div>` },
        { t: 'Criada em', cls: 'nowrap', r: s => fmtData(s.criado_em) },
        { t: '', cls: 'right', r: s => `<a class="btn btn-sm" href="#/importar/${s.id}">Retomar</a>` },
      ], abertas)}</div></details>` : ''}`;

  const f = view.querySelector('#f-imp');
  let fonte = 'zip';
  const modo = () => f.querySelector('[name=modo]:checked')?.value || '';   // '' = destino ainda não escolhido
  const atualizarModo = () => {
    view.querySelector('#bloco-novo').hidden = modo() !== 'novo_projeto';
    view.querySelector('#bloco-exist').hidden = modo() !== 'projeto_existente';
    view.querySelector('#bloco-avulso').hidden = modo() !== 'avulso';
  };
  const destinoEscolhido = () => {
    if (!modo()) { toast('Escolha o destino dos arquivos: análise avulsa, projeto existente ou criar projeto.', 'err'); f.querySelector('[name=modo]').focus(); return false; }
    if (modo() === 'projeto_existente' && !view.querySelector('#i-proj').value) { toast('Selecione o projeto de destino.', 'err'); view.querySelector('#i-proj').focus(); return false; }
    return true;
  };
  f.querySelectorAll('[name=modo]').forEach(r => r.onchange = () => { atualizarModo(); atualizarPainelSp(); });
  atualizarModo();
  const selecionados = () => fonte === 'zip' ? [...view.querySelector('#i-zip').files] : [...view.querySelector('#i-pasta').files];
  const resumo = () => {
    const arqs = selecionados();
    const total = arqs.reduce((t, a) => t + a.size, 0);
    view.querySelector('#resumo-pacote').textContent = !arqs.length ? 'Nenhum pacote selecionado.'
      : fonte === 'zip' ? `${arqs[0].name} · ${fmtBytes(total)}` : `${arqs.length} arquivo(s) · ${fmtBytes(total)} · pasta ${(arqs[0].webkitRelativePath || '').split('/')[0]}`;
  };
  view.querySelectorAll('[data-fonte]').forEach(b => b.onclick = () => {
    fonte = b.dataset.fonte;
    view.querySelectorAll('[data-fonte]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-selected', String(x === b)); });
    view.querySelector('#sel-zip').hidden = fonte !== 'zip';
    view.querySelector('#sel-pasta').hidden = fonte !== 'pasta';
    resumo();
  });
  view.querySelector('#i-zip').onchange = resumo;
  view.querySelector('#i-pasta').onchange = resumo;
  resumo();

  let origem = 'local';
  view.querySelectorAll('[data-origem]').forEach(b => b.onclick = () => {
    origem = b.dataset.origem;
    view.querySelectorAll('[data-origem]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-selected', String(x === b)); });
    view.querySelector('#bloco-local').hidden = origem !== 'local';
    view.querySelector('#bloco-remoto').hidden = origem === 'local';
    view.querySelector('#campo-jira').hidden = !['jira', 'ambos'].includes(origem);
    view.querySelector('#campo-sp').hidden = !['sharepoint', 'ambos'].includes(origem);
    view.querySelector('#cands').innerHTML = ''; view.querySelector('#sp-sug').innerHTML = '';
    view.querySelector('#dica-sp-opcional').hidden = origem !== 'ambos';
    if (['jira', 'ambos'].includes(origem)) carregarProjetos();
    atualizarPainelSp(true);
  });
  // ---- pesquisa do JIRA por NOME (projetos autorizados) e por texto/chave (épicos e demandas). O que segue para a descoberta é
  // sempre o identificador escolhido: id do projeto ou chave da demanda — nunca o texto digitado, salvo se já for uma chave ou id.
  const TIPO_DEM = { epico: 'Épico', historia: 'História', tarefa: 'Tarefa', subtarefa: 'Subtarefa' };
  const iJira = view.querySelector('#i-jira'), resJira = view.querySelector('#jira-resultados'), selJira = view.querySelector('#jira-selecionado');
  let jiraSel = null, projetosJira = null, demandas = [], buscaSeq = 0, timerBusca = 0, simuladoJira = false;
  const nomeProj = (p) => p.nome || p.referencia?.nome || p.nome_simulado || p.chave || '';
  const marcarSelecao = () => {
    selJira.innerHTML = jiraSel ? `Selecionado: ${badge('info', jiraSel.rotulo)} <b>${esc(jiraSel.nome)}</b> <span class="muted">${esc(jiraSel.sec)}</span>
      <button type="button" class="btn btn-sm btn-ghost" id="jira-limpar">Trocar</button>` : '';
    const b = selJira.querySelector('#jira-limpar');
    if (b) b.onclick = () => { jiraSel = null; iJira.value = ''; marcarSelecao(); iJira.focus(); atualizarPainelSp(); };
  };
  const fechar = () => { resJira.hidden = true; iJira.setAttribute('aria-expanded', 'false'); };
  const escolher = (item) => { jiraSel = item; iJira.value = item.nome; fechar(); marcarSelecao(); view.querySelector('#cands').innerHTML = ''; view.querySelector('#sp-sug').innerHTML = ''; atualizarPainelSp(); };
  const desenharResultados = () => {
    const termos = semAcento(iJira.value).split(' ').filter(Boolean);
    const projs = (projetosJira || []).filter(p => { const alvo = semAcento(`${nomeProj(p)} ${p.referencia?.nome || ''} ${p.nome || ''} ${p.nome_simulado || ''} ${p.chave || ''} ${p.chave_simulada || ''} ${p.id}`);
      return termos.every(x => alvo.includes(x)); }).sort((a, c) => nomeProj(a).localeCompare(nomeProj(c))).slice(0, termos.length ? 12 : 19);
    const itens = [
      ...projs.map(p => ({ tipo: 'projeto', rotulo: 'Projeto', ref: String(p.id), nome: nomeProj(p), sec: `${p.chave} · ID ${p.id}`,
        extra: p.dados_ficticios && p.nome_simulado ? `no simulador: ${p.chave_simulada} — ${p.nome_simulado}` : p.situacao === 'nao_simulado' ? 'sem dados no simulador' : '' })),
      ...demandas.map(d => ({ tipo: 'demanda', rotulo: TIPO_DEM[d.tipo_demanda] || 'Demanda', ref: d.chave, projetoId: d.projeto.id || '', nome: d.resumo, sec: `${d.chave} · projeto ${d.projeto.chave} · ${d.status || ''}`, extra: '' })),
    ];
    resJira.innerHTML = projetosJira === null ? '<div class="busca-vazio"><span class="spinner dark"></span> Carregando os projetos autorizados…</div>'
      : !itens.length ? '<div class="busca-vazio">Nenhum projeto autorizado ou demanda com esse texto.</div>'
      : (projs.length ? `<div class="busca-grupo">Projetos autorizados (${projs.length})</div>` : '')
        + itens.map((x, i) => `${i === projs.length && demandas.length ? `<div class="busca-grupo">Épicos e demandas (${demandas.length})</div>` : ''}
          <button type="button" class="busca-item" role="option" data-res="${i}"><span class="badge ${x.tipo === 'projeto' ? 'b-jira' : 'b-info'}">${esc(x.rotulo)}</span>
            <span class="busca-txt"><b>${esc(x.nome)}</b><small>${esc(x.sec)}${x.extra ? ` · ${esc(x.extra)}` : ''}</small></span></button>`).join('');
    resJira.querySelectorAll('[data-res]').forEach(b => b.onmousedown = (ev) => { ev.preventDefault(); escolher(itens[+b.dataset.res]); });
    resJira.hidden = false; iJira.setAttribute('aria-expanded', 'true');
  };
  const carregarProjetos = async () => {
    if (projetosJira !== null || !ativo('jira')) return;
    try { const d = await api('/integracoes/jira/projetos'); projetosJira = d.projetos.filter(p => p.situacao !== 'bloqueado'); simuladoJira = !!d.simulado; }
    catch (e) { projetosJira = []; toast(e.message, 'err'); }
    if (vivo() && !resJira.hidden) desenharResultados();          // a lista estava aberta em "carregando": mostra os resultados
  };
  const buscarDemandas = () => {
    clearTimeout(timerBusca);
    const texto = iJira.value.trim(), seq = ++buscaSeq;
    if (texto.length < 3) { demandas = []; return; }
    timerBusca = setTimeout(async () => {
      const chave = /^[A-Za-z][A-Za-z0-9_]{1,19}-\d{1,9}$/.test(texto);
      const par = new URLSearchParams(chave ? { chave: texto, situacoes: 'todas' } : { texto, situacoes: 'todas' });
      const r = await api(`/integracoes/jira/pesquisa?${par}`).catch(() => ({ resultados: [] }));
      if (seq !== buscaSeq || !vivo()) return;
      demandas = r.resultados.slice(0, 12);
      if (!resJira.hidden && !jiraSel) desenharResultados();
    }, 350);
  };
  iJira.onfocus = () => { carregarProjetos(); if (!jiraSel) desenharResultados(); };
  iJira.oninput = () => { jiraSel = null; marcarSelecao(); carregarProjetos(); desenharResultados(); buscarDemandas(); };
  iJira.onblur = () => setTimeout(fechar, 150);
  iJira.onkeydown = (ev) => {
    if (ev.key === 'Escape') { fechar(); return; }
    if (ev.key === 'Enter') { ev.preventDefault(); const p = resJira.querySelector('[data-res]'); if (!resJira.hidden && p) p.onmousedown(ev); }
  };
  /** Referência enviada à descoberta: o item escolhido; ou o texto digitado, só quando já é um id ou uma chave. */
  const referenciaJira = () => {
    if (jiraSel) return jiraSel.ref;
    const t = iJira.value.trim();
    if (!t) return '';
    if (/^[A-Za-z][A-Za-z0-9_]{1,19}-\d{1,9}$/.test(t)) return t.toUpperCase();          // chave de demanda digitada por inteiro
    const p = (projetosJira || []).find(x => String(x.id) === t || semAcento(x.chave) === semAcento(t) || semAcento(x.chave_simulada) === semAcento(t));
    return p ? String(p.id) : null;                                                        // chave ou id exatos de um projeto autorizado
  };
  view.querySelector('#exemplo-sim')?.addEventListener('click', () => {
    escolher({ tipo: 'demanda', rotulo: 'Épico', ref: 'SINT-1', nome: 'Carga de matrículas (sintético)', sec: 'SINT-1 · projeto SINT' });
    view.querySelector('#i-sp').value = 'https://qa_local.simulado.invalid/sites/local-documentacao/BI  Documentao ProjetosDemandas/SENAI - SINT Carga de Matriculas';
    if (modo() === 'novo_projeto' && !view.querySelector('#i-nome').value) view.querySelector('#i-nome').value = 'SINT - Carga de Matriculas';
    view.querySelector('#i-ent').value = 'SENAI';
  });
  const dadosProjeto = () => {
    if (!destinoEscolhido()) return null;
    if (modo() === 'avulso') { toast('Itens do JIRA e do SharePoint pertencem a um projeto: escolha "Projeto existente" ou "Criar projeto". A análise avulsa recebe pacote local.', 'err'); return null; }
    const nome = view.querySelector('#i-nome').value.trim();
    if (modo() === 'novo_projeto' && !nome) { toast('Informe o nome do projeto.', 'err'); view.querySelector('#i-nome').focus(); return null; }
    if (modo() === 'projeto_existente') {
      const sel = view.querySelector('#i-proj');
      return { modo: 'projeto_existente', projeto_id: +sel.value, nome_projeto: sel.selectedOptions[0]?.textContent || '', entidade: projetos.find(p => p.id === +sel.value)?.entidade || 'QA Local' };
    }
    return { modo: 'novo_projeto', nome_projeto: nome, entidade: view.querySelector('#i-ent').value,
      responsavel: view.querySelector('#i-resp').value.trim(), descricao: view.querySelector('#i-desc').value.trim() };
  };
  // ---- JIRA + SharePoint sem endereço digitado: a pasta vem do projeto JIRA selecionado, na ordem vínculo existente → URL válida
  // do JIRA → pastas sugeridas pelo nome (a pessoa confirma). O endereço resolvido passa pelas MESMAS validações da descoberta.
  const spSug = view.querySelector('#sp-sug');
  /** Id do projeto JIRA da seleção (projeto escolhido, projeto da demanda escolhida ou id/chave digitados por inteiro). */
  const projetoJiraId = () => {
    if (jiraSel) return jiraSel.tipo === 'projeto' ? jiraSel.ref : (jiraSel.projetoId || '');
    const r = referenciaJira();
    return r && /^\d+$/.test(r) ? r : '';
  };
  // ---- Pasta do SharePoint SEM endereço digitado: ao abrir a origem, as pastas parecidas com o nome do projeto do QA aparecem
  // (vínculo existente primeiro), com pesquisa manual e navegação. A pessoa ESCOLHE a pasta; nada é vinculado nem baixado aqui.
  // Com projeto do JIRA selecionado (JIRA + SharePoint) vale a ordem homologada: vínculo → URL válida do JIRA → sugestões, e a
  // pasta confirmada fica vinculada ao projeto do JIRA, como antes.
  const spPainel = view.querySelector('#sp-painel'), spSelEl = view.querySelector('#sp-selecionada');
  let spSel = null, chavePainel = '';
  const marcarSp = () => {
    spSelEl.innerHTML = spSel ? `Pasta selecionada: <b>${esc(spSel.nome)}</b> <span class="muted">${esc(spSel.caminho || '')}</span>${mod.sharepoint?.copia_local ? ' <span class="badge b-info" title="SharePoint — cópia local sincronizada pelo OneDrive. A aplicação não tem como confirmar se a cópia está atualizada.">cópia local (OneDrive)</span>' : ''}
      <button type="button" class="btn btn-sm btn-ghost" id="sp-trocar">Trocar</button>
      <div class="muted small">Clique em <b>Descobrir itens</b> para listar os documentos desta pasta (só metadados; nada é baixado).</div>` : '';
    spPainel.hidden = !!spSel;
    const t = spSelEl.querySelector('#sp-trocar');
    if (t) t.onclick = () => { spSel = null; marcarSp(); view.querySelector('#cands').innerHTML = ''; };
  };
  const selecionarSp = (x) => {
    const url = x?.web_url || x?.url || '';
    if (!/^https:\/\//.test(url)) { toast('Esta pasta não tem endereço para a descoberta. Escolha outra ou informe o endereço manualmente.', 'err'); return; }
    spSel = { nome: x.nome || x.rotulo || 'Pasta', caminho: x.caminho || '', url };
    view.querySelector('#cands').innerHTML = ''; spSug.innerHTML = '';
    marcarSp();
    spSelEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  };
  const contextoSp = () => {
    const pj = origem === 'ambos' ? projetoJiraId() : '';
    if (pj) return { chave: `jira:${pj}`, ctx: { tipo: 'jira', id: pj } };
    const m = modo(), sel = view.querySelector('#i-proj'), nome = view.querySelector('#i-nome').value.trim();
    if (m === 'projeto_existente' && sel.value) return { chave: `projeto:${sel.value}`, ctx: { tipo: 'projeto', id: +sel.value, aoSelecionar: selecionarSp, textoInicial: sel.selectedOptions[0]?.textContent || '' } };
    if (m === 'novo_projeto' && nome) { const ent = view.querySelector('#i-ent').value; return { chave: `nome:${ent}:${nome}`, ctx: { tipo: 'nome', nome, entidade: ent, aoSelecionar: selecionarSp, textoInicial: nome } }; }
    return { chave: 'manual', ctx: { tipo: 'manual', aoSelecionar: selecionarSp } };
  };
  function atualizarPainelSp(forcar = false) {
    if (!['sharepoint', 'ambos'].includes(origem) || !ativo('sharepoint')) return;
    const { chave, ctx } = contextoSp();
    if (chave === chavePainel && !forcar) return;
    if (chave !== chavePainel) spSel = null;                    // mudou o projeto: a pasta escolhida para o anterior não vale
    chavePainel = chave;
    marcarSp();
    // projeto do JIRA: a confirmação vincula a pasta ao projeto do JIRA (regra homologada) e ela passa a ser a pasta selecionada
    pastasSugeridas(spPainel, ctx, (v) => { if (chave === chavePainel) selecionarSp({ nome: v?.pasta?.nome, caminho: v?.pasta?.caminho, web_url: v?.pasta?.web_url || v?.url }); });
  }
  view.querySelector('#i-proj').addEventListener('change', () => atualizarPainelSp());
  view.querySelector('#i-nome').addEventListener('change', () => atualizarPainelSp());
  view.querySelector('#i-ent').addEventListener('change', () => atualizarPainelSp());
  const executarDescoberta = async (dp, jira, sp, notas = []) => {
    const reg = await api('/integracoes/descobertas', { method: 'POST', body: { jira, sharepoint: sp, nome_projeto: dp.nome_projeto, entidade: dp.entidade } });
    if (!vivo()) return null;
    reg.avisos = [...notas, ...(reg.avisos || [])];
    candidatos(view, reg, dadosProjeto, vivo, L);
    return reg;
  };
  const oferecerPastas = (dp, jira, pj, motivo) => {
    spSug.innerHTML = `<div class="callout callout-info"><div>${motivo} Confirme uma das pastas abaixo para descobrir os arquivos do SharePoint. O resultado da descoberta no JIRA está mais abaixo.</div></div><div id="sp-sug-painel"></div>`;
    pastasSugeridas(spSug.querySelector('#sp-sug-painel'), { tipo: 'jira', id: pj }, async (v) => {
      const url = v?.pasta?.web_url || v?.url || '';
      if (!url) { toast('O vínculo foi registrado, mas o endereço da pasta não veio na resposta. Clique em Descobrir itens novamente.', 'err'); return; }
      spSug.innerHTML = '';
      try { await executarDescoberta(dp, jira, url, [`SharePoint: pasta “${v.pasta?.nome || ''}” vinculada ao projeto do JIRA depois da sua confirmação.`]); }
      catch (e) { toast(e.message, 'err'); }
    });
  };
  view.querySelector('#descobrir').onclick = async (ev) => {
    const dp = dadosProjeto();
    if (!dp) return;
    const jira = ['jira', 'ambos'].includes(origem) ? referenciaJira() : '';
    if (jira === null) { toast('Selecione o projeto ou a demanda na lista de resultados da pesquisa.', 'err'); iJira.focus(); return; }
    const sp = ['sharepoint', 'ambos'].includes(origem) ? (spSel?.url || view.querySelector('#i-sp').value.trim()) : '';
    if (!jira && !sp) { toast(origem === 'sharepoint' ? 'Selecione a pasta do SharePoint: use uma das sugeridas, pesquise pelo nome ou explore a biblioteca. O endereço é opcional.' : 'Informe a referência JIRA.', 'err'); return; }
    if (origem === 'ambos' && !jira) { toast('Selecione o projeto ou a demanda do JIRA. Com um projeto selecionado, o endereço do SharePoint é opcional.', 'err'); iJira.focus(); return; }
    const pj = origem === 'ambos' ? projetoJiraId() : '';
    if (origem === 'ambos' && !sp && !pj) { toast('Selecione a pasta do SharePoint (sugerida, pesquisada ou explorando a biblioteca): esta referência do JIRA não identifica o projeto para localizar a pasta.', 'err'); return; }
    spSug.innerHTML = '';
    const b = ev.currentTarget; b.disabled = true; b.innerHTML = '<span class="spinner"></span> Descobrindo…';
    try {
      if (origem === 'ambos' && !sp) {
        const d = await api(`/integracoes/jira/projetos/${encodeURIComponent(pj)}/pastas-sugeridas`);
        if (!vivo()) return;
        const pasta = ['url_jira', 'vinculo_existente'].includes(d.etapa) ? (d.pastas_do_jira || [])[0] : null;
        if (pasta?.web_url) {
          await executarDescoberta(dp, jira, pasta.web_url, [`SharePoint: pasta “${pasta.nome || ''}” reutilizada (${d.etapa === 'url_jira' ? 'URL válida cadastrada no JIRA' : 'vínculo já existente na plataforma'}). Nenhum endereço precisou ser informado.`]);
        } else {
          // os itens do JIRA seguem sendo descobertos; se o JIRA não tiver item elegível, o aviso fica na tela e as pastas são sugeridas
          try { await executarDescoberta(dp, jira, ''); }
          catch (e) { if (!vivo()) return; view.querySelector('#cands').innerHTML = `<div class="callout callout-warn"><div><b>JIRA:</b> ${esc(e.message.replace(/^Nenhuma fonte respondeu: jira: /, ''))}</div></div>`; }
          const sit = d.situacao_do_vinculo;
          if (chavePainel === `jira:${pj}` && !spPainel.hidden) {       // as pastas sugeridas já estão na tela, em "Pasta do SharePoint"
            spSug.innerHTML = '<div class="callout callout-info"><div>Para incluir documentos do SharePoint, confirme uma das pastas em <b>Pasta do SharePoint</b>, acima, e clique em Descobrir itens de novo. O resultado da descoberta no JIRA está abaixo.</div></div>';
          } else oferecerPastas(dp, jira, pj, sit === 'ausente' || !d.situacao_do_vinculo_texto ? 'O projeto do JIRA não tem pasta do SharePoint vinculada.'
            : `A pasta cadastrada no JIRA não pôde ser usada — ${esc(d.situacao_do_vinculo_texto)}${d.detalhe_do_vinculo ? ` (${esc(d.detalhe_do_vinculo)})` : ''}.`);
        }
      } else {
        const reg = await executarDescoberta(dp, jira, sp);
        const erro = reg?.erros?.sharepoint;
        // endereço digitado inválido ou pasta não encontrada: o erro fica na tela e a busca pelo nome é oferecida.
        // Endereço fora da biblioteca autorizada ("bloqueado") é só recusado.
        if (pj && erro && ['entrada', 'nao_encontrado'].includes(erro.codigo)) {
          const d = await api(`/integracoes/jira/projetos/${encodeURIComponent(pj)}/pastas-sugeridas`).catch(() => null);
          if (!vivo()) return;
          const pasta = d && ['url_jira', 'vinculo_existente'].includes(d.etapa) ? (d.pastas_do_jira || [])[0] : null;
          if (pasta?.web_url) {            // o projeto já tem pasta válida: basta um clique para usá-la no lugar do endereço digitado
            spSug.innerHTML = `<div class="callout callout-info"><div>O endereço informado para o SharePoint não foi aceito (o motivo está logo abaixo). O projeto do JIRA já tem a pasta
              <b>${esc(pasta.nome || '')}</b> (${d.etapa === 'url_jira' ? 'URL válida cadastrada no JIRA' : 'vínculo já existente na plataforma'}).
              <div class="row mt-8"><button type="button" class="btn btn-sm btn-primary" id="sp-usar">Usar a pasta do projeto</button></div></div></div>`;
            spSug.querySelector('#sp-usar').onclick = async () => {
              view.querySelector('#i-sp').value = ''; spSug.innerHTML = '';
              try { await executarDescoberta(dp, jira, pasta.web_url, [`SharePoint: pasta “${pasta.nome || ''}” reutilizada. Nenhum endereço precisou ser informado.`]); } catch (e) { toast(e.message, 'err'); }
            };
          } else oferecerPastas(dp, jira, pj, 'O endereço informado para o SharePoint não foi aceito (o motivo está logo abaixo).');
        }
      }
    } catch (e) { toast(e.message, 'err'); view.querySelector('#cands').innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; }
    b.disabled = false; b.innerHTML = `${ICO.analise} Descobrir itens`;
  };

  f.onsubmit = async (ev) => {
    ev.preventDefault();
    if (origem !== 'local') return;
    if (!destinoEscolhido()) return;
    const arqs = selecionados();
    const nome = view.querySelector('#i-nome').value.trim();
    if (modo() === 'novo_projeto' && !nome) { toast('Informe o nome do projeto.', 'err'); view.querySelector('#i-nome').focus(); return; }
    if (!arqs.length) { toast('Selecione um arquivo ZIP ou uma pasta.', 'err'); return; }
    const total = arqs.reduce((t, a) => t + a.size, 0);
    if (total > L.pacote_mb * 1024 * 1024) { toast(`O pacote tem ${fmtBytes(total)} e excede ${L.pacote_mb} MB. O pacote local é enviado inteiro: escolha uma pasta ou um ZIP menor. Para escolher documento a documento numa pasta da biblioteca, use a origem SharePoint.`, 'err'); return; }
    if (fonte === 'pasta' && arqs.length > L.itens) { toast(`A pasta tem ${arqs.length} arquivos; o limite é ${L.itens}.`, 'err'); return; }
    const fd = new FormData();
    fd.append('modo', modo());
    if (modo() === 'projeto_existente') fd.append('projeto_id', view.querySelector('#i-proj').value);
    else if (modo() === 'novo_projeto') {
      fd.append('nome_projeto', nome); fd.append('entidade', view.querySelector('#i-ent').value);
      fd.append('responsavel', view.querySelector('#i-resp').value.trim()); fd.append('descricao', view.querySelector('#i-desc').value.trim());
    }
    if (fonte === 'zip') fd.append('pacote', arqs[0], arqs[0].name);
    else arqs.forEach(a => fd.append('arquivos', a, a.webkitRelativePath || a.name));
    const b = view.querySelector('#analisar');
    b.disabled = true; b.innerHTML = '<span class="spinner"></span> Analisando pacote…';
    try {
      const s = await api('/importacoes', { method: 'POST', form: fd });
      location.hash = `#/importar/${s.id}`;
    } catch (e) {
      toast(e.message, 'err');
      b.disabled = false; b.innerHTML = `${ICO.analise} Analisar pacote`;
    }
  };
}

// ------------------------------------------------------------------ etapa 1 (fontes remotas): seleção
function candidatos(view, reg, dadosProjeto, vivo, L) {
  const sel = new Set();
  const limite = (L?.pacote_mb || 0) * 1024 * 1024;
  let fonteF = '';
  const alvo = view.querySelector('#cands');
  const desenhar = () => {
    if (!vivo()) return;
    const lista = reg.candidatos.filter(c => !fonteF || c.fonte === fonteF);
    const selecionaveis = reg.candidatos.filter(c => c.selecionavel);
    // o limite do pacote vale para o que está SELECIONADO (não para a pasta descoberta); issues do JIRA não têm tamanho informado
    const acumulado = reg.candidatos.filter(c => sel.has(c.id)).reduce((t, c) => t + (c.tamanho || 0), 0);
    const excede = limite > 0 && acumulado > limite;
    const totalPasta = reg.candidatos.reduce((t, c) => t + (c.tamanho || 0), 0);
    alvo.innerHTML = `
      ${Object.entries(reg.erros || {}).map(([k, e]) => `<div class="callout callout-err"><div><b>${esc(FONTE_TXT[k] || k)}${e.codigo === 'nao_encontrado' ? ' — pasta ou item não encontrado' : e.codigo === 'bloqueado' ? ' — fora do escopo autorizado' : e.codigo === 'entrada' ? ' — endereço não aceito' : ' indisponível'}:</b> ${esc(String(e.mensagem).replace(/\.$/, ''))}. As demais fontes continuam.</div></div>`).join('')}
      ${(reg.avisos || []).map(a => `<div class="callout callout-warn"><div>${esc(a)}</div></div>`).join('')}
      ${Object.values(reg.fontes || {}).some(x => x.simulado) ? '<div class="callout callout-info"><div><b>Fonte simulada:</b> itens sintéticos, sem conexão real com JIRA/SharePoint.</div></div>' : ''}
      ${reg.fontes?.sharepoint?.copia_local ? '<div class="callout callout-info"><div><b>SharePoint — cópia local sincronizada pelo OneDrive:</b> os documentos são lidos da pasta sincronizada neste servidor. A aplicação não tem como confirmar se a cópia está atualizada em relação ao SharePoint; um documento que esteja só na nuvem depende do OneDrive para ser baixado.</div></div>' : ''}
      <h3>Itens encontrados <span class="count">${reg.candidatos.length}</span></h3>
      <div class="toolbar">
        <select id="c-fonte" aria-label="Filtrar por fonte"><option value="">Todas as fontes</option>${Object.keys(reg.fontes || {}).map(k => `<option value="${k}" ${fonteF === k ? 'selected' : ''}>${esc(FONTE_TXT[k])}</option>`).join('')}</select>
        <button type="button" class="btn btn-sm" id="c-sugeridos">Selecionar sugeridos</button>
        <button type="button" class="btn btn-sm" id="c-limpar" ${sel.size ? '' : 'disabled'}>Limpar seleção</button>
        <span class="spacer"></span><span class="muted small" aria-live="polite"><b>${sel.size}</b> de ${selecionaveis.length} selecionável(is)</span>
      </div>
      <div class="lista-imp lista-cand">${tabela([
        { t: '', cls: 'col-sel', r: c => `<input type="checkbox" data-cand="${c.id}" aria-label="Selecionar ${esc(c.nome)}" ${sel.has(c.id) ? 'checked' : ''} ${c.selecionavel ? '' : 'disabled'}>` },
        { t: 'Item', r: c => `<b class="quebra">${esc(c.nome)}</b><div class="muted small quebra">${esc(c.caminho)}${linkOrigem(c.url_web)}</div>` },
        { t: 'Fonte', r: c => `${seloFonte(c)}<div class="muted small">${esc(c.tipo_item)}</div>` },
        { t: 'Situação', r: c => { const [t, k] = CAND[c.situacao] || [c.situacao, 'neutro']; return `<span class="selo-imp selo-${k}">${esc(t)}</span><div class="muted small motivo">${esc(c.motivo)}</div>`; } },
        { t: 'Correspondência', r: c => c.correspondencia?.confianca ? `<span class="badge b-${CONF[c.correspondencia.confianca] || 'info'}">${esc(c.correspondencia.confianca)}</span> <span class="small">${esc(c.correspondencia.criterio || '')}</span><div class="muted small motivo evid-curta" title="${esc(c.correspondencia.evidencia || '')}">${esc(c.correspondencia.evidencia || '')}</div>` : '—' },
        { t: 'Tamanho', cls: 'right nowrap', r: c => c.tamanho != null ? fmtBytes(c.tamanho) : '—' },
        { t: 'Versão externa', r: c => `<span class="mono small quebra">${esc(c.versao_externa || '—')}</span>` },
      ], lista, { vazioTxt: 'Nenhum item.' })}</div>
      ${excede ? `<div class="callout callout-err" id="sel-excede"><div><b>A seleção tem ${fmtBytes(acumulado)} e excede o limite de ${L.pacote_mb} MB por importação.</b> Desmarque itens até ficar dentro do limite. Nada foi baixado.</div></div>` : ''}
      <div class="barra-acao" role="region" aria-label="Seleção">
        <span><b>${sel.size}</b> item(ns) selecionado(s) · <b id="sel-tamanho" class="${excede ? 'txt-rec' : ''}">${fmtBytes(acumulado)}</b>${limite ? ` de ${L.pacote_mb} MB` : ''}</span>
        <span class="muted small">Só os selecionados são baixados; o limite vale para a seleção, não para a pasta (itens encontrados: ${fmtBytes(totalPasta)}). A revisão vem a seguir.</span>
        <span class="spacer"></span>
        <button type="button" class="btn btn-primary" id="trazer" ${sel.size && !excede ? '' : 'disabled'}>Trazer para revisão →</button>
      </div>`;
    alvo.querySelectorAll('[data-cand]').forEach(cb => cb.onchange = () => { cb.checked ? sel.add(cb.dataset.cand) : sel.delete(cb.dataset.cand); desenhar(); });
    alvo.querySelector('#c-fonte').onchange = (ev) => { fonteF = ev.target.value; desenhar(); };
    alvo.querySelector('#c-sugeridos').onclick = () => { reg.candidatos.filter(c => c.selecionavel && c.sugestao === 'incluir').forEach(c => sel.add(c.id)); desenhar(); };
    alvo.querySelector('#c-limpar').onclick = () => { sel.clear(); desenhar(); };
    alvo.querySelector('#trazer').onclick = async (ev) => {
      const dp = dadosProjeto();
      if (!dp) return;
      const b = ev.currentTarget; b.disabled = true; b.innerHTML = `<span class="spinner"></span> Baixando ${sel.size} item(ns)…`;
      try {
        const r = await api(`/integracoes/descobertas/${reg.id}/importacao`, { method: 'POST', body: { ...dp, selecionados: [...sel] } });
        if (r.falhas?.length) toast(`${r.falhas.length} item(ns) não puderam ser obtidos: ${r.falhas.map(x => x.nome).join(', ')}`, 'err');
        location.hash = `#/importar/${r.sessao.id}`;
      } catch (e) { toast(e.message, 'err'); b.disabled = false; b.textContent = 'Trazer para revisão →'; }
    };
  };
  desenhar();
  alvo.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// ------------------------------------------------------------------ etapa 2 e 3
function revisao(view, s, vivo) {
  const filtro = { busca: '', situacao: '', decisao: '', tipo: '' };
  let etapa = 'revisar';

  const contar = (campo) => s.itens.reduce((a, i) => (a[i[campo]] = (a[i[campo]] || 0) + 1, a), {});
  const desenhar = () => {
    if (!vivo()) return;
    if (etapa === 'confirmar') return desenharConfirmacao();
    const dec = contar('decisao'), sitc = contar('situacao');
    const pend = dec.pendente || 0, incl = dec.incluir || 0;
    const tipos = [...new Set(s.itens.map(i => i.tipo_detectado))].sort();
    const pendentes = s.itens.filter(i => i.decisao === 'pendente');
    const sugIncl = pendentes.filter(i => i.sugestao === 'incluir').length, sugExcl = pendentes.length - sugIncl;
    const rotSug = pend === 1 ? 'Aceitar a sugestão para o item pendente' : `Aceitar sugestões para os ${pend} itens pendentes`;
    const passo = pend ? 1 : incl ? 2 : 1;
    view.innerHTML = `${etapas(2)}
      <div class="guia-importacao" role="status" aria-label="O que falta para concluir a importação">
        <ol class="guia-passos">
          <li class="${passo === 1 ? 'atual' : 'feito'}"><b>Decida cada arquivo.</b> ${pend ? `${pend} de ${s.itens.length} ainda sem decisão. Use Incluir/Excluir na lista ou aceite as sugestões:
            <b>${sugIncl}</b> seria(m) incluído(s) e <b>${sugExcl}</b> excluído(s) (duplicados, já importados, não suportados ou bloqueados). Você pode mudar qualquer decisão depois.`
            : !incl ? 'Todos decididos, mas nenhum arquivo está marcado para importar: marque ao menos um.' : `Todos decididos: ${incl} a importar.`}</li>
          <li class="${passo === 2 ? 'atual' : ''}"><b>Continue para a confirmação</b> e confira o resumo.</li>
          <li><b>Confirme a importação.</b> Só então o projeto e os arquivos são gravados.</li>
        </ol>
        <div class="guia-acoes">
          <button class="btn ${pend ? 'btn-primary' : ''}" id="sugestoes" ${pend ? '' : 'disabled'}>${pend ? rotSug : 'Nenhum item pendente'}</button>
          <button class="btn ${pend || !incl ? '' : 'btn-primary'}" id="avancar" ${pend || !incl ? 'disabled' : ''}>Continuar para confirmação →</button>
        </div>
      </div>
      <div class="card">
        <div class="card-head"><div><h2>Prévia do pacote</h2>
          <p class="card-sub"><b>${esc(s.nome_projeto)}</b> · ${s.avulso ? 'sem projeto (arquivos avulsos de quem importa)' : s.modo === 'novo_projeto' ? 'novo projeto' : 'projeto existente (novas versões)'} ·
            ${s.resumo?.fontes ? `origem remota: ${esc(s.pacote_nome)}${s.resumo.simulado ? ' <span class="badge b-simulacao">simulado</span>' : ''}`
              : `${s.pacote_tipo === 'pasta' ? 'pasta' : 'ZIP'} ${esc(s.pacote_nome)}`} (${fmtBytes(s.pacote_tamanho)})</p></div>
          <button class="btn btn-sm btn-danger" id="cancelar">Cancelar importação</button></div>
        ${(s.resumo?.avisos || []).map(a => `<div class="callout callout-warn"><div>${esc(a)}</div></div>`).join('')}
        <div class="badges mb-10" aria-label="Resumo por situação">${Object.entries(sitc).map(([k, n]) => `${selo(k)}<span class="muted small cont-sit">${n}</span>`).join(' ')}</div>
        <div class="filtros-lista" role="search" aria-label="Filtros da lista">
          <span class="filtros-rotulo">Filtrar a lista</span>
          <input type="search" id="f-busca" placeholder="Buscar por nome ou pasta" aria-label="Buscar arquivo" value="${esc(filtro.busca)}">
          <select id="f-sit" aria-label="Filtrar por situação"><option value="">Todas as situações</option>${Object.keys(sitc).map(k => `<option value="${k}" ${filtro.situacao === k ? 'selected' : ''}>${esc((SITUACAO[k] || [k])[0])}</option>`).join('')}</select>
          <select id="f-dec" aria-label="Filtrar por decisão"><option value="">Todas as decisões</option>${['pendente', 'incluir', 'excluir'].map(k => `<option value="${k}" ${filtro.decisao === k ? 'selected' : ''}>${k === 'pendente' ? 'Pendentes' : k === 'incluir' ? 'A importar' : 'Excluídos'}</option>`).join('')}</select>
          <select id="f-tipo" aria-label="Filtrar por tipo"><option value="">Todos os tipos</option>${tipos.map(k => `<option value="${k}" ${filtro.tipo === k ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select>
          <span class="filtros-nota">Os filtros mudam só o que aparece na lista; não alteram as decisões de importação.</span>
        </div>
        <p class="muted small" id="f-total" aria-live="polite"></p>
        <div id="itens" class="lista-imp"></div>
      </div>
      <div class="barra-acao" role="region" aria-label="Situação da revisão">
        <span><b>${incl}</b> a importar · <b>${dec.excluir || 0}</b> excluído(s) · <b class="${pend ? 'txt-rec' : ''}">${pend}</b> pendente(s)</span>
        <span class="muted small">${pend ? 'Decida todos os itens (ou aceite as sugestões) para continuar.' : !incl ? 'Marque ao menos um arquivo para importar.' : 'Falta confirmar: nada foi gravado ainda.'}</span>
        <span class="spacer"></span>
        <button class="btn btn-primary" id="avancar-2" ${pend || !incl ? 'disabled' : ''}>Continuar para confirmação →</button>
      </div>`;
    desenharItens();
    const re = () => { filtro.busca = view.querySelector('#f-busca').value; filtro.situacao = view.querySelector('#f-sit').value;
      filtro.decisao = view.querySelector('#f-dec').value; filtro.tipo = view.querySelector('#f-tipo').value; desenharItens(); };
    view.querySelector('#f-busca').oninput = re;
    ['#f-sit', '#f-dec', '#f-tipo'].forEach(x => view.querySelector(x).onchange = re);
    view.querySelector('#sugestoes').onclick = async (ev) => {
      ev.currentTarget.disabled = true;
      try { s = await api(`/importacoes/${s.id}/aplicar-sugestoes`, { method: 'POST' }); toast('Sugestões aceitas. Confira a lista e continue para a confirmação.', 'ok'); }
      catch (e) { toast(e.message, 'err'); }
      desenhar();
    };
    ['#avancar', '#avancar-2'].forEach(x => view.querySelector(x).onclick = () => { etapa = 'confirmar'; desenhar(); window.scrollTo(0, 0); });
    view.querySelector('#cancelar').onclick = async () => {
      if (!await confirmar('Cancelar importação', 'Nenhum projeto ou artefato foi criado. O pacote temporário será descartado.', 'Cancelar importação', 'btn-danger')) return;
      try { await api(`/importacoes/${s.id}/cancelar`, { method: 'POST' }); toast('Importação cancelada.'); location.hash = '#/importar'; }
      catch (e) { toast(e.message, 'err'); }
    };
  };

  const desenharItens = () => {
    const b = filtro.busca.toLowerCase();
    const lista = s.itens.filter(i => (!filtro.situacao || i.situacao === filtro.situacao) && (!filtro.decisao || i.decisao === filtro.decisao)
      && (!filtro.tipo || i.tipo_detectado === filtro.tipo) && (!b || `${i.nome} ${i.pasta_origem}`.toLowerCase().includes(b)))
      .sort((a, c) => a.prioridade - c.prioridade || a.caminho_origem.localeCompare(c.caminho_origem));
    view.querySelector('#f-total').textContent = `${lista.length} de ${s.itens.length} arquivo(s).`;
    view.querySelector('#itens').innerHTML = tabela([
      { t: 'Arquivo', r: i => `<b class="quebra">${esc(i.nome)}</b> ${seloFonte(i.origem_remota)}<div class="muted small quebra">${esc(i.pasta_origem || '(raiz do pacote)')}${linkOrigem(i.origem_remota?.url_web)}</div>` },
      { t: 'Tipo', r: i => `<span class="badge b-media">${esc(i.tipo_detectado)}</span>${i.prioridade === 1 ? '<div class="muted small">prioridade</div>' : ''}` },
      { t: 'Situação', r: i => `${selo(i.situacao)}<div class="muted small motivo">${esc(i.motivo_sugestao)}</div>` },
      { t: 'Sugestão', r: i => i.sugestao === 'incluir' ? 'Incluir' : 'Excluir' },
      { t: 'Decisão', cls: 'col-decisao', r: i => {
        const bloq = BLOQUEADAS.has(i.situacao);
        return `<div class="decisao" role="group" aria-label="Decisão para ${esc(i.nome)}">
          <button type="button" class="btn btn-sm ${i.decisao === 'incluir' ? 'sel-incluir' : ''}" data-dec="incluir" data-item="${i.id}" aria-pressed="${i.decisao === 'incluir'}" ${bloq ? `disabled title="${esc(i.motivo_sugestao)}"` : ''}>Incluir</button>
          <button type="button" class="btn btn-sm ${i.decisao === 'excluir' ? 'sel-excluir' : ''}" data-dec="excluir" data-item="${i.id}" aria-pressed="${i.decisao === 'excluir'}">Excluir</button>
        </div>${i.decisao === 'pendente' ? '<div class="muted small">pendente</div>' : ''}`;
      } },
    ], lista, { vazioTxt: 'Nenhum arquivo com estes filtros.' });
    view.querySelectorAll('[data-dec]').forEach(btn => btn.onclick = async () => {
      btn.disabled = true;
      try {
        s = await api(`/importacoes/${s.id}/decisoes`, { method: 'PUT', body: { decisoes: [{ item_id: +btn.dataset.item, decisao: btn.dataset.dec }] } });
      } catch (e) { toast(e.message, 'err'); }
      desenhar();
    });
  };

  const desenharConfirmacao = () => {
    const inc = s.itens.filter(i => i.decisao === 'incluir');
    const exc = s.itens.length - inc.length;
    const porTipo = inc.reduce((a, i) => (a[i.tipo_detectado] = (a[i.tipo_detectado] || 0) + 1, a), {});
    const versoes = inc.filter(i => i.situacao === 'versao_nova').length;
    const fp = s.fontes_propostas || [], fpNovas = fp.filter(f => !f.ja_vinculada);
    view.innerHTML = `${etapas(3)}
      <div class="card">
        <div class="card-head"><div><h2>Confirmar importação</h2><p class="card-sub">Revise o resumo. Esta é a única etapa que grava projeto e artefatos.</p></div></div>
        <div class="resumo-analise">
          <div class="resumo-item"><span class="resumo-k">${s.modo === 'novo_projeto' ? 'Projeto que será criado' : 'Projeto'}</span><span class="resumo-v" id="conf-projeto">${esc(s.nome_projeto)}${s.modo === 'novo_projeto' ? '' : ` <span class="muted small">(nº ${esc(s.projeto_id)})</span>`}</span></div>
          <div class="resumo-item"><span class="resumo-k">Destino</span><span class="resumo-v">${s.modo === 'novo_projeto' ? 'Novo projeto' : 'Projeto existente'}</span></div>
          <div class="resumo-item"><span class="resumo-k">Origem</span><span class="resumo-v">${s.resumo?.fontes ? s.resumo.fontes.map(f => FONTE_TXT[f] || f).join(' + ') : 'Pacote local'}</span></div>
          ${s.resumo?.projeto_jira ? `<div class="resumo-item"><span class="resumo-k">Projeto JIRA</span><span class="resumo-v">${esc(s.resumo.projeto_jira.chave)} <span class="muted small">(id ${esc(s.resumo.projeto_jira.id)})</span></span></div>
          <div class="resumo-item"><span class="resumo-k">Pasta vinculada</span><span class="resumo-v quebra">${esc(s.resumo.vinculo?.pasta?.caminho || '— (sem documentos do SharePoint)')}</span></div>` : ''}
          <div class="resumo-item"><span class="resumo-k">Arquivos a importar</span><span class="resumo-v">${inc.length}</span></div>
          <div class="resumo-item"><span class="resumo-k">Versões novas</span><span class="resumo-v">${versoes}</span></div>
          <div class="resumo-item"><span class="resumo-k">Excluídos</span><span class="resumo-v">${exc}</span></div>
          ${s.modo === 'novo_projeto' ? `<div class="resumo-item"><span class="resumo-k">Entidade</span><span class="resumo-v">${esc(s.entidade)}</span></div>` : ''}
        </div>
        <div class="badges mb-10">${Object.entries(porTipo).map(([k, n]) => `<span class="badge b-info">${esc(k)}: ${n}</span>`).join(' ')}</div>
        ${s.resumo?.projeto_jira ? `<div class="badges mb-10" aria-label="Finalidades">${Object.entries(FIN).map(([k, t]) => `<span class="badge b-fin">${t}: ${inc.filter(i => (i.origem_remota?.finalidades || []).includes(k)).length}</span>`).join(' ')}</div>` : ''}
        <details class="secao-recolhivel"><summary><span>Arquivos que serão importados</span><span class="count">${inc.length}</span></summary>
          <div class="secao-corpo"><ul class="lista-compacta">${inc.map(i => `<li class="quebra">${esc(i.caminho_origem)} ${i.situacao === 'versao_nova' ? selo('versao_nova') : ''}${(i.origem_remota?.finalidades || []).length ? ` <span class="muted small">· ${i.origem_remota.finalidades.map(f => esc(FIN[f] || f)).join(', ')}</span>` : ''}</li>`).join('')}</ul></div></details>
        ${fp.length ? `<div class="fontes-confirmacao" id="fontes-confirmacao"><h3 class="titulo-bloco">Fontes deste projeto</h3>
          <ul class="lista-compacta">${fp.map(f => `<li><span class="badge b-info">${esc(f.tipo_texto)}</span> <b class="quebra">${esc(f.rotulo)}</b>${f.simulado ? ' <span class="badge b-simulacao">simulado</span>' : ''}${String(f.identificador || '').startsWith('onedrive-local:') ? ' <span class="badge b-info" title="SharePoint — cópia local sincronizada pelo OneDrive. A aplicação não tem como confirmar se a cópia está atualizada.">cópia local (OneDrive)</span>' : ''}
            ${f.ja_vinculada ? '<span class="muted small">· já vinculada a este projeto</span>' : ''}
            ${f.itens_na_importacao ? `<span class="muted small">· ${f.itens_na_importacao} arquivo(s) nesta importação</span>`
              : '<span class="small txt-rec">· só o vínculo: nenhum arquivo desta fonte nesta importação (referência documental do projeto)</span>'}${f.tambem_em.length ? `<span class="small txt-rec"> · também vinculada a: ${f.tambem_em.map(o => esc(o.projeto)).join(', ')}</span>` : ''}
            <span class="muted small mono" title="Identificador estável na origem">${esc(f.identificador)}</span></li>`).join('')}</ul>
          ${fpNovas.length ? `<label class="check-label"><input type="checkbox" id="manter-fontes" checked> Manter estas fontes vinculadas ao projeto</label>
            <div class="muted small">Marcada, ${fpNovas.length === 1 ? 'a fonte fica registrada' : `as ${fpNovas.length} fontes ficam registradas`} em seu nome na aba Fontes vinculadas, junto com a importação, sem outra etapa. Vincular uma fonte não importa os arquivos dela: os arquivos são só os da lista acima. Desmarque para importar só os arquivos, sem vínculo.</div>`
            : '<div class="muted small">Todas já estão vinculadas a este projeto: nada a acrescentar.</div>'}</div>` : ''}
        <div class="callout callout-info mt-14"><div>O projeto fica disponível em Projetos assim que você confirmar. A análise dos sete agentes <b>não</b> é executada automaticamente e não é necessária para o projeto existir.</div></div>
        <label class="check-label mt-8"><input type="checkbox" id="ciente"> Revisei os arquivos e confirmo a importação.</label>
        <div class="row mt-14">
          <button class="btn" id="voltar">← Voltar à revisão</button>
          <span class="spacer"></span>
          <button class="btn btn-primary" id="confirmar" disabled>Confirmar importação</button>
        </div>
      </div>`;
    const b = view.querySelector('#confirmar');
    view.querySelector('#ciente').onchange = (ev) => { b.disabled = !ev.target.checked; };
    view.querySelector('#voltar').onclick = () => { etapa = 'revisar'; desenhar(); };
    b.onclick = async () => {
      b.disabled = true; b.innerHTML = '<span class="spinner"></span> Importando…';
      try {
        const manter = view.querySelector('#manter-fontes');
        const r = await api(`/importacoes/${s.id}/confirmar`, { method: 'POST', body: { manter_fontes: !!(manter && manter.checked) } });
        const feito = resumoDoResultado(r);
        if (r.estado === 'confirmada' && r.projeto_id && !r.avulso) {       // vai direto ao projeto de destino, com o resumo do que foi feito
          store.set('flash_projeto', { ...feito, projeto_id: r.projeto_id, importacao: r.id, novo: s.modo === 'novo_projeto', em: Date.now() });
          toast(`Importação concluída: projeto “${r.nome_projeto}” (nº ${r.projeto_id}).`, 'ok');
          location.hash = `#/projetos/${r.projeto_id}`;
          return;
        }
        toast('Importação concluída.', 'ok');
        resultado(view, r);
      } catch (e) {
        toast(e.message, 'err');
        const atual = await api(`/importacoes/${s.id}`).catch(() => null);
        if (atual && atual.estado !== 'em_revisao') resultado(view, atual);
        else { if (atual) s = atual; etapa = 'revisar'; desenhar(); }
      }
    };
  };

  desenhar();
}

// ------------------------------------------------------------------ resultado
/** Números do resultado de uma importação confirmada (usados na tela de resultado e no aviso do projeto). */
function resumoDoResultado(s) {
  const imp = s.itens.filter(i => i.resultado === 'importado');
  return { nome: s.nome_projeto, importados: imp.length, versoes: imp.filter(i => i.situacao === 'versao_nova').length,
    ignorados: s.itens.length - imp.length, fontes: (s.resumo?.fontes_vinculadas || []).map(f => `${f.tipo_texto}: ${f.rotulo}`) };
}

function resultado(view, s) {
  const imp = s.itens.filter(i => i.resultado === 'importado');
  const ok = s.estado === 'confirmada';
  const feito = resumoDoResultado(s);
  view.innerHTML = `${etapas(ok ? 4 : 3)}
    <div class="card">
      <div class="card-head"><div><h2>${ok ? 'Importação concluída' : `Importação ${esc((ESTADO_SESSAO[s.estado] || s.estado).toLowerCase())}`}</h2>
        <p class="card-sub">${esc(s.nome_projeto)} · ${esc(s.pacote_nome)} · ${fmtData(s.confirmado_em || s.encerrado_em || s.criado_em)}</p></div>
        ${badge(ok ? 'ok' : s.estado === 'falhou' ? 'erro' : 'nao_verificado', ESTADO_SESSAO[s.estado] || s.estado)}</div>
      ${s.estado === 'falhou' ? `<div class="callout callout-err"><div><b>Nada foi gravado.</b>&nbsp;${esc(s.resumo?.falha || '')}</div></div>` : ''}
      ${s.estado === 'cancelada' ? '<div class="callout callout-info"><div>Importação cancelada. Nenhum projeto ou artefato foi criado.</div></div>' : ''}
      ${s.estado === 'expirada' ? '<div class="callout callout-info"><div>A prévia expirou sem confirmação e o pacote temporário foi descartado.</div></div>' : ''}
      ${ok ? `<div class="resumo-analise">
          <div class="resumo-item"><span class="resumo-k">Resultado</span><span class="resumo-v">Importação concluída</span></div>
          <div class="resumo-item"><span class="resumo-k">Projeto</span><span class="resumo-v" id="res-projeto">${esc(s.nome_projeto)}${s.avulso || !s.projeto_id ? '' : ` <span class="muted small">(nº ${esc(s.projeto_id)})</span>`}</span></div>
          <div class="resumo-item"><span class="resumo-k">Artefatos importados</span><span class="resumo-v">${feito.importados}</span></div>
          <div class="resumo-item"><span class="resumo-k">Novas versões</span><span class="resumo-v">${feito.versoes}</span></div>
          <div class="resumo-item"><span class="resumo-k">Ignorados</span><span class="resumo-v">${feito.ignorados}</span></div>
          <div class="resumo-item"><span class="resumo-k">Confirmada por</span><span class="resumo-v">${esc(s.confirmado_por || '—')}</span></div>
        </div>
        <p class="small" id="res-fontes"><b>Fontes vinculadas nesta importação:</b> ${feito.fontes.length ? feito.fontes.map(esc).join(' · ') : '<span class="muted">nenhuma</span>'}</p>
        ${tabela([
          { t: 'Arquivo', r: i => `<b class="quebra">${esc(i.nome)}</b><div class="muted small quebra">${esc(i.pasta_origem || '(raiz do pacote)')}</div>` },
          { t: 'Tipo', r: i => `<span class="badge b-media">${esc(i.tipo_detectado)}</span>` },
          { t: 'Resultado', r: i => `<span class="estado estado-ok"><span class="estado-ico">${ICO.check}</span>Importado</span><div class="muted small">${esc(i.mensagem)}</div>` },
        ], imp)}
        <div class="callout callout-info mt-14"><div><b>O projeto já está disponível em Projetos.</b>&nbsp;A análise (sete agentes) é opcional e fica a seu critério.</div></div>` : ''}
      <div class="row mt-14">
        ${ok ? (s.avulso ? `<a class="btn btn-primary" href="#/qa?avulsos=1&nova=1" id="abrir-projeto">${ICO.analise} Escolher arquivos e analisar</a>`
          : `<a class="btn btn-primary" href="#/projetos/${s.projeto_id}" id="abrir-projeto">${ICO.projeto} Abrir projeto</a> <a class="btn" href="#/qa?projeto=${s.projeto_id}&nova=1">${ICO.analise} Escolher arquivos e analisar</a>`) : ''}
        ${s.resumo?.projeto_jira ? `<a class="btn" href="#/jira/${esc(s.resumo.projeto_jira.id)}">Voltar ao projeto JIRA</a>` : '<a class="btn" href="#/importar">Nova importação</a>'}
      </div>
    </div>`;
}
