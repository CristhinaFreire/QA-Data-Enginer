// Componentes de apresentação compartilhados (home, QA, projeto, histórico).
// Os textos dos agentes foram conferidos no código da versão 0.5.0:
//   app/agents/orquestrador.py (PIPELINE, DEPENDENCIAS_CRITICAS), ingestao.py, especialistas.py,
//   app/integrations/interpretacao_ia.py e llm.py (IA), oracle_mcp.py (MCP: FonteDesabilitada).
// Nada aqui chama APIs nem altera comportamento: só desenha o que recebe.
import { badge, esc, rotulo } from './core.js?v=2deb5a918a';

const I = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
export const ICO = {
  arquivos: I('<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><path d="M12 18v-6M9 15l3-3 3 3"/>'),
  ingestao: I('<path d="M12 3v12M7 10l5 5 5-5"/><path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"/>'),
  contexto: I('<path d="M4 5h11M4 9h16M4 13h9"/><circle cx="17" cy="16" r="3.5"/><path d="M19.5 18.5L22 21"/>'),
  oracle: I('<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'),
  odi: I('<circle cx="5" cy="6" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="12" r="2.5"/><path d="M7.5 6h3a3 3 0 0 1 3 3v0a3 3 0 0 0 3 3M7.5 18h3a3 3 0 0 0 3-3v0a3 3 0 0 1 3-3"/>'),
  qa: I('<path d="M9 12l2 2 4-4"/><path d="M12 3l7 3v5c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6z"/>'),
  documentador: I('<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h6"/>'),
  revisor: I('<path d="M9 11l2 2 4-4"/><rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 17h8"/>'),
  resultados: I('<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
  seta: I('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  projeto: I('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 10v6M9 13h6"/>'),
  upload: I('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'),
  play: I('<path d="M7 4l12 8-12 8z"/>'),
  lista: I('<path d="M4 6h16M4 12h10M4 18h7"/><circle cx="18" cy="16" r="3"/><path d="M20.2 18.2L22 20"/>'),
  check: I('<path d="M20 6L9 17l-5-5"/>'),
  alerta: I('<path d="M12 3l9 16H3z"/><path d="M12 10v4M12 17v.5"/>'),
  pasta: I('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
  analise: I('<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>'),
  regra: I('<path d="M4 6h16M4 12h16M4 18h10"/>'),
  pausa: I('<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>'),
  usuarios: I('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.2a6.5 6.5 0 0 1 3.5 5.8"/>'),
  atividade: I('<path d="M3 12h4l3-8 4 16 3-8h4"/>'),
  adocao: I('<circle cx="12" cy="12" r="9"/><path d="M12 3v9l6.4 6.4"/>'),
  acesso: I('<path d="M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4"/><path d="M10 8l4 4-4 4M14 12H3"/>'),
  operacoes: I('<rect x="3" y="4" width="7" height="7" rx="1.5"/><rect x="14" y="4" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="6" rx="1.5"/><rect x="14" y="14" width="7" height="6" rx="1.5"/>'),
};

// ---------- Padrão global de indicadores e painéis (MVP 1.2, refinamento visual). Toda página usa estes componentes:
// nenhuma página desenha o próprio cartão de indicador. As medidas e cores ficam em web/css/app.css (só tokens).
export const fmtNum = (v, casas) => new Intl.NumberFormat('pt-BR', casas === undefined ? {} : { minimumFractionDigits: casas, maximumFractionDigits: casas }).format(v);

/** Cartão de indicador: ícone (opcional), título, valor em destaque e descrição curta, centralizados e em coluna.
 *  valor: número (formatado em pt-BR), texto, ou null/undefined = sem dado (nunca mostrado como zero).
 *  dica: explicação longa — aparece como dica ao passar o mouse ou focar, em vez de ocupar o cartão. */
export function kpi({ rotulo: rot, valor, sufixo = '', detalhe = '', icone = '', classe = '', href = '', botao = false, attrs = '', dica = '', limite = '', semDado = 'sem dados' }) {
  const tag = href ? 'a' : botao ? 'button' : 'div';
  const sem = valor === null || valor === undefined;
  const txt = sem ? esc(semDado) : `${esc(typeof valor === 'number' ? fmtNum(valor) : valor)}${sufixo ? `<span class="kpi-un">${esc(sufixo)}</span>` : ''}`;
  return `<${tag} class="kpi ${classe}"${href ? ` href="${esc(href)}"` : ''}${botao ? ' type="button"' : ''}${dica ? ` data-dica="${esc(dica)}"${tag === 'div' ? ' tabindex="0"' : ''}` : ''} ${attrs}>
    ${icone ? `<span class="kpi-icon" aria-hidden="true">${icone}</span>` : ''}<div class="kpi-label">${esc(rot)}</div>
    <div class="kpi-value${sem ? ' kpi-sem' : ''}">${txt}</div>${detalhe ? `<div class="kpi-foot">${esc(detalhe)}</div>` : ''}
    ${limite ? `<div class="kpi-limit">${esc(limite)}</div>` : ''}${dica ? `<span class="kpi-dica" aria-hidden="true">i</span><span class="sr-only">${esc(dica)}</span>` : ''}</${tag}>`;
}

/** Painel (container de gráfico ou de resumo): título objetivo, subtítulo com o recorte dos dados, corpo e nota de rodapé. */
export const painel = (titulo, corpo, { sub = '', nota = '', classe = '' } = {}) => `<section class="card painel ${classe}">
  <div class="painel-head"><h3>${esc(titulo)}</h3>${sub ? `<p class="painel-sub">${esc(sub)}</p>` : ''}</div>
  <div class="painel-corpo">${corpo}</div>${nota ? `<p class="painel-nota">${esc(nota)}</p>` : ''}</section>`;

/** Lista de resumo: indicadores secundários agrupados num só painel. itens = [{ rotulo, valor (HTML já escapado), detalhe, dica }]. */
export const resumoLista = (itens, { colunas = 1 } = {}) => `<ul class="resumo-lista${colunas > 1 ? ' resumo-2col' : ''}">${itens.map(i =>
  `<li${i.dica ? ` data-dica="${esc(i.dica)}" tabindex="0"` : ''}><span class="resumo-rot">${esc(i.rotulo)}${i.dica ? ' <span class="resumo-i" aria-hidden="true">i</span>' : ''}</span><span class="resumo-val">${i.valor}</span>${i.detalhe ? `<span class="resumo-det">${esc(i.detalhe)}</span>` : ''}</li>`).join('')}</ul>`;

export const semDados = (txt = 'Sem dados.') => `<div class="estado-vazio">${esc(txt)}</div>`;
export const carregando = (txt = 'Carregando…') => `<div class="estado-carregando" role="status"><span class="spinner dark"></span> ${esc(txt)}</div>`;

/** Dicas (tooltips) de toda a aplicação: qualquer elemento com data-dica, inclusive pontos e barras dos gráficos em SVG.
 *  Um único elemento flutuante, por delegação; funciona com mouse e com teclado (foco) e some com Esc ou rolagem. */
export function ativarDicas() {
  if (document.getElementById('dica-flutuante')) return;
  const el = Object.assign(document.createElement('div'), { id: 'dica-flutuante', className: 'dica-flutuante', hidden: true });
  el.setAttribute('role', 'tooltip');
  document.body.appendChild(el);
  let alvo = null;
  const ocultar = () => { alvo = null; el.hidden = true; };
  const mostrar = (t) => {
    alvo = t; el.textContent = t.getAttribute('data-dica'); el.hidden = false;
    const r = t.getBoundingClientRect(), d = el.getBoundingClientRect();
    const x = Math.max(8, Math.min(r.left + r.width / 2 - d.width / 2, window.innerWidth - d.width - 8));
    const y = r.top - d.height - 8 < 8 ? r.bottom + 8 : r.top - d.height - 8;
    el.style.left = `${x}px`; el.style.top = `${y}px`;
  };
  const sobre = (ev) => { const t = ev.target instanceof Element ? ev.target.closest('[data-dica]') : null; if (t) { if (t !== alvo) mostrar(t); } else if (alvo) ocultar(); };
  document.addEventListener('mouseover', sobre);
  document.addEventListener('focusin', sobre);
  document.addEventListener('focusout', ocultar);
  document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape') ocultar(); });
  window.addEventListener('scroll', ocultar, true);
  window.addEventListener('hashchange', ocultar);
}

// tipo: det = determinístico; ia = determinístico + IA opcional; io = entrada/saída do fluxo (não é agente)
export const ETAPAS = [
  {
    id: 'arquivos', nome: 'Arquivos do projeto', tipo: 'io', curto: 'SQL, DDL, PL-SQL, export ODI, documentos, planilhas e ZIP.',
    objetivo: 'Reunir no projeto os artefatos técnicos e documentos que serão analisados.',
    entradas: ['Arquivos enviados na tela Upload, associados a um projeto.'],
    processamento: 'Ainda não é análise: no envio, a Ingestão já identifica o tipo e extrai texto e objetos.',
    saidas: ['Original preservado na pasta de armazenamento, com hash SHA-256.'],
    dependencias: 'Um projeto cadastrado.',
    limitacoes: 'A análise só enxerga o que foi enviado. Sem SQL/DDL ou XML de ETL não há QA técnico.',
    ia: 'Não se aplica.',
  },
  {
    id: 'ingestao', n: 1, nome: 'Ingestão', tipo: 'det', curto: 'Identifica formatos, preserva originais e extrai conteúdo.',
    objetivo: 'Receber os arquivos e prepará-los para as próximas etapas.',
    entradas: ['SQL/DDL/PL-SQL, XML de ETL, MD, TXT, PDF, DOCX, XLSX, CSV, JSON, YAML e ZIP.'],
    processamento: 'Identifica o tipo por assinatura, extensão e conteúdo; guarda o original com SHA-256; expande ZIP com limites de segurança; extrai texto e objetos técnicos (parsers SQL e ODI). Na análise, reprocessa os artefatos com extração pendente.',
    saidas: ['Artefatos com situação da extração e objetos técnicos gravados no banco.', 'Lista de artefatos para os demais agentes.'],
    dependencias: 'Nenhuma: é o primeiro agente.',
    limitacoes: 'Formato sem extrator fica preservado como "não suportado". O texto extraído guardado tem tamanho máximo configurável.',
    ia: 'Não utiliza.',
  },
  {
    id: 'contexto', n: 2, nome: 'Contexto', tipo: 'ia', curto: 'Lê a documentação: objetivo, origem, destino, regras e lacunas.',
    objetivo: 'Descrever o que a documentação do projeto afirma.',
    entradas: ['Documentos textuais: MD, TXT, PDF, DOCX e XLSX.'],
    processamento: 'Heurísticas em Python identificam objetivo, sistemas de origem e destino, objetos citados, regras, transformações, dependências, completude (13 itens) e inconsistências.',
    saidas: ['Visão documental consolidada, usada pelo QA e pelo Documentador.'],
    dependencias: 'Ingestão.',
    limitacoes: 'Mostra o que o documento diz, não o que foi implementado. Sem documento textual, a etapa registra que não foi executada.',
    ia: 'Opcional. Só quando LLM_PROVIDER=anthropic, a chave está definida e LLM_AUTORIZADO_DADOS_CORPORATIVOS=true. Orientada pela skill qa_local-oracle-odi; os itens da IA ficam marcados e nunca geram conformidade técnica.',
  },
  {
    id: 'oracle', n: 3, nome: 'Oracle', tipo: 'det', curto: 'Monta o catálogo de tabelas, views, programas e linhagem.',
    objetivo: 'Montar o catálogo técnico Oracle do projeto a partir dos scripts.',
    entradas: ['Objetos extraídos de SQL, DDL e PL/SQL.'],
    processamento: 'Consolida tabelas, colunas, constraints, comentários, índices, sequences, views e programas PL/SQL; identifica operações de carga (DML) e a linhagem entre objetos.',
    saidas: ['Catálogo e linhagem em memória durante a análise.'],
    dependencias: 'Ingestão. Se esta etapa falhar, ODI, QA, Documentador e Revisor são ignorados.',
    limitacoes: 'Trabalha só sobre os scripts enviados. Não consulta DBPROD nem DBGER: a integração MCP está pendente de implementação.',
    ia: 'Não utiliza.',
  },
  {
    id: 'odi', n: 4, nome: 'ODI', tipo: 'det', curto: 'Interpreta exports: mappings, packages, procedures e variáveis.',
    objetivo: 'Interpretar os exports XML do ODI enviados ao projeto.',
    entradas: ['XML de exportação do ODI (Smart Export / SunopsisExport).'],
    processamento: 'Identifica projetos, pastas, modelos, mappings e interfaces, packages e passos, procedures, variáveis, cenários, datastores, KMs e load plans; deriva os fluxos de carga.',
    saidas: ['Objetos ODI e fluxos no catálogo em memória.'],
    dependencias: 'Oracle (catálogo).',
    limitacoes: 'Não acessa o repositório ODI. Classes do XML não interpretadas são apenas contadas.',
    ia: 'Não utiliza.',
  },
  {
    id: 'qa', n: 5, nome: 'QA', tipo: 'det', curto: 'Executa verificações técnicas e as regras ativas do catálogo.',
    objetivo: 'Verificar os objetos e classificar cada achado.',
    entradas: ['Catálogo DW e ETL, visão documental, CSV de amostra, regras ativas do catálogo (só aprovadas no modo conformidade) e declaração de escopo de nomenclatura.'],
    processamento: 'Verificações diagnósticas (DIAG-*) e motor de regras declarativas. Cada achado vira erro comprovado, não conforme (só regra aprovada), recomendação, não verificado ou conforme.',
    saidas: ['Achados gravados no banco, com a versão de cada regra usada.', 'Nota de conformidade só no modo conformidade e com regras aprovadas.'],
    dependencias: 'DW e ETL.',
    limitacoes: 'Só verifica o que os artefatos permitem; o que falta vira "não verificado", com o artefato necessário.',
    ia: 'Não utiliza.',
  },
  {
    id: 'documentador', n: 6, nome: 'Documentador', tipo: 'det', curto: 'Gera a documentação técnica no padrão da aplicação.',
    objetivo: 'Produzir a documentação técnica no padrão da aplicação Engenharia de Dados.',
    entradas: ['Catálogo, linhagem, visão documental, resultados do QA e regras aprovadas.'],
    processamento: 'Monta as seções do modelo (contexto, fluxo da carga, padrões, matriz fato × dimensão, fatos, dimensões, ordem da carga, regras, limitações e pontos a confirmar) e desenha os diagramas.',
    saidas: ['Markdown gravado na análise.', 'Word timbrado na pasta de armazenamento.'],
    dependencias: 'Resultados do QA.',
    limitacoes: 'Sem SQL/DDL nem XML de ETL o documento sai como preliminar; o que não foi informado vira "ponto a confirmar".',
    ia: 'Não utiliza.',
  },
  {
    id: 'revisor', n: 7, nome: 'Revisor', tipo: 'det', curto: 'Consolida pendências para avaliação humana.',
    objetivo: 'Organizar o que precisa de avaliação humana.',
    entradas: ['Situação da extração dos artefatos, achados do QA e completude documental.'],
    processamento: 'Reúne falhas de ingestão, erros comprovados, não conformidades, verificações sem informação suficiente e lacunas documentais, por prioridade.',
    saidas: ['Lista de pendências gravada na análise.'],
    dependencias: 'Resultados do QA.',
    limitacoes: 'Não decide nem aprova: só organiza o que precisa de decisão.',
    ia: 'Não utiliza.',
  },
  {
    id: 'resultados', nome: 'Resultados', tipo: 'io', curto: 'Achados, pendências, documentação e histórico.',
    objetivo: 'Disponibilizar o resultado para consulta e decisão.',
    entradas: ['Análise concluída.'],
    processamento: 'Consulta nas telas Quality Assurance, Documentação Técnica e Histórico.',
    saidas: ['Achados por classificação e origem, pendências, Markdown e Word, log de cada agente e versão das regras usadas.'],
    dependencias: 'Execução dos sete agentes.',
    limitacoes: 'Resultado de uma execução: novos arquivos ou regras exigem nova análise.',
    ia: 'Não se aplica.',
  },
];

export const chipTipo = (tipo) => tipo === 'ia'
  ? '<span class="chip chip-det">Determinístico</span> <span class="chip chip-ia">IA opcional</span>'
  : tipo === 'io' ? '<span class="chip chip-io">Entrada / saída</span>' : '<span class="chip chip-det">Determinístico</span>';

const seta = `<div class="flow-arrow" aria-hidden="true">${ICO.seta}</div>`;

/** Fluxograma conceitual (ordem real do PIPELINE). Botões acessíveis por teclado; painel de detalhes abaixo. */
export function fluxograma(prefixo = 'fx') {
  return `<div class="flow" role="list" aria-label="Fluxo de processamento: arquivos, sete agentes e resultados">
    ${ETAPAS.map(e => `<div class="flow-step" role="listitem">
      <button type="button" class="flow-node ${e.tipo === 'io' ? 'endpoint' : ''} ${e.tipo === 'ia' ? 'ia' : ''}" data-etapa="${e.id}"
        aria-expanded="false" aria-controls="${prefixo}-painel">
        <span class="flow-num">${e.n ? `Agente ${e.n}` : (e.id === 'arquivos' ? 'Entrada' : 'Saída')}</span>
        <span class="flow-ico">${ICO[e.id]}</span>
        <span class="flow-title">${esc(e.nome)}</span>
        <span class="flow-desc">${esc(e.curto)}</span>
      </button>${seta}</div>`).join('')}
  </div>
  <div class="flow-panel" id="${prefixo}-painel" hidden aria-live="polite"></div>`;
}

export function detalheEtapa(e) {
  const lista = (l) => `<ul>${l.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
  return `<div class="row"><h3>${e.n ? `${e.n}. ` : ''}${esc(e.nome)}</h3>${chipTipo(e.tipo)}<span class="spacer"></span>
      <button type="button" class="btn btn-sm" data-fechar-painel>Fechar</button></div>
    <p class="muted m-0 mt-6">${esc(e.objetivo)}</p>
    <dl class="flow-facts">
      <div><dt>Entradas</dt><dd>${lista(e.entradas)}</dd></div>
      <div><dt>Processamento</dt><dd>${esc(e.processamento)}</dd></div>
      <div><dt>Saídas</dt><dd>${lista(e.saidas)}</dd></div>
      <div><dt>Dependências</dt><dd>${esc(e.dependencias)}</dd></div>
      <div><dt>Limitações</dt><dd>${esc(e.limitacoes)}</dd></div>
      <div><dt>Inteligência artificial</dt><dd>${esc(e.ia)}</dd></div>
    </dl>`;
}

/** Liga os nós do fluxograma ao painel (clique, Enter/Espaço nativos de <button>, Esc fecha). */
export function ligarFluxograma(raiz, prefixo = 'fx') {
  const painel = raiz.querySelector(`#${prefixo}-painel`);
  const nos = [...raiz.querySelectorAll('.flow-node')];
  const fechar = (foco) => {
    painel.hidden = true; painel.innerHTML = '';
    nos.forEach(n => n.setAttribute('aria-expanded', 'false'));
    if (foco) foco.focus();
  };
  const abrir = (id) => {
    const e = ETAPAS.find(x => x.id === id);
    const no = nos.find(n => n.dataset.etapa === id);
    if (!e) return;
    if (no.getAttribute('aria-expanded') === 'true') return fechar(no);
    nos.forEach(n => n.setAttribute('aria-expanded', String(n === no)));
    painel.innerHTML = detalheEtapa(e);
    painel.hidden = false;
    painel.querySelector('[data-fechar-painel]').onclick = () => fechar(no);
  };
  nos.forEach(n => n.addEventListener('click', () => abrir(n.dataset.etapa)));
  raiz.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape' && !painel.hidden) fechar(nos.find(n => n.getAttribute('aria-expanded') === 'true'));
  });
  return { abrir };
}

// Estados reais do log_agentes (app/agents/base.py e orquestrador.py). Não existem "aguardando" nem "executando"
// no log: a execução é síncrona e o log só é gravado ao fim, então esses estados não são exibidos.
const ESTADO_AGENTE = {
  ok: { txt: 'Concluído', cls: 'ok', ico: 'check' },
  aviso: { txt: 'Concluído com avisos', cls: 'aviso', ico: 'alerta' },
  erro: { txt: 'Falhou', cls: 'erro', ico: 'alerta' },
  ignorado: { txt: 'Não executado (dependência anterior falhou)', cls: 'ignorado', ico: 'pausa' },
};
const ROTULO_ANALISE = { concluida: 'Concluída', concluida_com_falhas: 'Concluída com falhas', erro: 'Falhou', executando: 'Executando' };
const NOME_AGENTE = (id) => { const e = ETAPAS.find(x => x.id === id); return e ? `Agente ${e.nome}` : `Agente ${rotulo('ag_' + id)}`; };
const fmtDur = (ms) => !Number.isFinite(ms) ? '—' : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toLocaleString('pt-BR', { maximumFractionDigits: 1 })} s`;
const quando = (iso) => { if (!iso) return '—'; const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z'); return d.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'medium' }); };

/** Selo de estado com ícone e rótulo completo (cor é reforço, nunca a única informação). */
export function seloEstado(status) {
  const e = ESTADO_AGENTE[status] || { txt: status, cls: 'ignorado', ico: 'pausa' };
  return `<span class="estado estado-${e.cls}"><span class="estado-ico">${ICO[e.ico]}</span>${esc(e.txt)}</span>`;
}

/** Resumo da análise: só campos devolvidos por GET /analises/{id}.
 *  Os horários são gravados com precisão de segundos; por isso a duração exibida é a soma das durações registradas no log dos agentes. */
export function resumoAnalise(a) {
  const log = a.log_agentes || [];
  const dur = log.length && log.every(l => Number.isFinite(l.duracao_ms)) ? log.reduce((t, l) => t + l.duracao_ms, 0) : NaN;
  const item = (k, v) => `<div class="resumo-item"><span class="resumo-k">${k}</span><span class="resumo-v">${v}</span></div>`;
  return `<div class="resumo-analise">
    ${item('Análise', `#${esc(a.id)}`)}
    ${a.avulsa ? item('Análise avulsa', esc(a.titulo || '—')) + (a.descricao ? item('Descrição', esc(a.descricao)) : '') : item('Projeto', esc(a.projeto || '—'))}
    ${item('Início', esc(quando(a.iniciado_em)))}
    ${item('Fim', esc(quando(a.finalizado_em)))}
    ${item('Modo', esc(rotulo(a.modo)))}
    ${item('Status geral', badge(a.status, ROTULO_ANALISE[a.status] || rotulo(a.status)))}
    ${item('Duração (soma dos agentes)', esc(fmtDur(dur)))}
    ${a.solicitado_por ? item('Solicitada por', esc(a.solicitado_por)) : ''}
  </div>`;
}

/** Pipeline da execução a partir do log REAL (log_agentes) devolvido pela API ao fim da análise.
 *  Sequência vertical numerada; mensagens em área expansível (details nativo). */
export function pipelineExecucao(log) {
  if (!log || !log.length) return '<div class="muted small">Esta análise não registrou o log dos agentes.</div>';
  const cont = log.reduce((a, l) => (a[l.status] = (a[l.status] || 0) + 1, a), {});
  const resumo = Object.keys(ESTADO_AGENTE).filter(k => cont[k]).map(k => `${cont[k]} ${ESTADO_AGENTE[k].txt.toLowerCase()}`).join(' · ');
  return `<p class="pipe-resumo">${log.length} agente(s) registrados: ${esc(resumo)}.</p>
  <ol class="pipeline-v" aria-label="Execução dos agentes nesta análise, na ordem do orquestrador">
    ${log.map((l, i) => {
      const n = (l.mensagens || []).length;
      return `<li class="agente-linha">
        <span class="agente-n" aria-hidden="true">${i + 1}</span>
        <div class="agente-corpo">
          <div class="agente-topo">
            <span class="agente-nome">${esc(NOME_AGENTE(l.agente))}</span>
            ${seloEstado(l.status)}
            <span class="agente-dur" title="Duração registrada">${esc(fmtDur(l.duracao_ms))}</span>
          </div>
          ${n ? `<details class="agente-msgs"><summary>${n} mensagem(ns) do agente</summary><ul>${l.mensagens.map(m => `<li>${esc(m)}</li>`).join('')}</ul></details>`
            : '<div class="agente-sem-msg">Sem mensagens registradas.</div>'}
        </div>
      </li>`;
    }).join('')}
  </ol>
  <p class="pipe-note">Estado e duração registrados ao fim da execução, que é síncrona e sequencial. A plataforma não acompanha o progresso em tempo real.</p>`;
}

/** Snapshot das regras usadas, em seção própria e recolhida, separada do estado dos agentes. */
export function snapshotRegras(regras, linhasTabela) {
  const lista = regras || [];
  return `<details class="secao-recolhivel">
    <summary><span>Regras utilizadas (snapshot desta execução)</span><span class="count">${lista.length}</span></summary>
    <div class="secao-corpo">${linhasTabela}</div>
  </details>`;
}
