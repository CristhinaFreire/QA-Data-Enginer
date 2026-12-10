import { abas, api, badge, baixarTexto, esc, fmtData, modal, rotulo, sessao, store, tabela, toast } from '../core.js?v=2deb5a918a';
import { kpi as kpiPadrao } from '../componentes.js?v=2deb5a918a';

// Com o controle de acesso ligado, quem avalia e quem valida é a conta autenticada: a tela mostra a identidade e
// não pede nome. O servidor ignora qualquer nome enviado e recusa (403) quem não é Gestor ou Administrador.
const AUT = () => sessao.controle === 'ligado';
const SO_CONSULTA = () => AUT() && !(sessao.permissoes || {}).regras_gravar;  // perfil Analista: leitura em Padrões e Regras
// Avaliar (aprovar, rejeitar, devolver, validar) é capacidade do Sênior e dos Gestores; o Administrador cadastra e propõe.
const SEM_APROVACAO = '<p class="small" data-sem-aprovacao><b>Seu perfil não avalia regras.</b> Aprovar, rejeitar, devolver para ajuste e validar tecnicamente são ações do Sênior e dos Gestores de Governança. <a href="#/como-funciona">Como funciona</a></p>';
const QUEM = (rot) => `<div class="field"><label>${rot}</label><div><b>${esc(sessao.nome || sessao.email)}</b> <span class="muted small">${esc(sessao.email)} · ${esc(sessao.perfil_rotulo)} · identidade autenticada</span></div></div>`;
const BADGE_AP = (aut) => aut ? '<span class="badge b-ok">identidade autenticada</span>' : '<span class="badge b-naooficial">aprovação declarada</span>';
import { formulario } from './padroes.js?v=2deb5a918a';

// Padrões e Regras — área única com três seções: Visão Geral · Catálogo de Regras · Descoberta de Padrões.
// Fluxo: descoberta ou documentação → cadastro → avaliação → aprovação → catálogo de regras aprovadas → QA.
// Três informações que nunca se misturam na tela:
//   situação da regra (pendente, aprovada, rejeitada) · situação técnica (validador) · disponibilidade no QA.
// A aprovação é DECLARADA (nome digitado, sem autenticação). A regra passa a valer como conformidade no QA, sozinha,
// quando tem versão aprovada e verificação automática vigente; não existe etapa manual de liberação.

// A verificação automática é da APLICAÇÃO: comprova o validador (por família), confere os parâmetros da versão aprovada e usa os
// exemplos da regra como conferência complementar. Quem aprova nunca escreve teste nem anexa evidência.
const CAT_CLS = { ativa: 'ok', contextual: 'fin', aguardando_aplicacao: 'nao_verificado', falha_verificacao: 'erro', limitacao: 'parcial', pendente: 'parcial' };
// Método de verificação (derivado do critério): quem decide o resultado e o que a regra pode gerar.
const MET_ROT = { deterministica: 'Determinística', contextual: 'Contextual com IA', hibrida: 'Híbrida' };
const bMet = (m) => badge(m === 'deterministica' ? 'nao_verificado' : 'fin', MET_ROT[m] || m);
const SECOES = [{ id: 'governanca', t: 'Visão Geral' }, { id: 'padroes', t: 'Catálogo de Regras' }, { id: 'descoberta', t: 'Descoberta de Padrões' },
  { id: 'como-funciona', t: 'Como funciona' }];
// Estado principal da regra (calculado no servidor): um rótulo só, sem esconder aprovação nem execução técnica.
const EST_ROT = { pendente_de_aprovacao: 'Pendente de aprovação', devolvida_para_ajuste: 'Devolvida para ajuste', rejeitada: 'Rejeitada',
  aprovada_aguardando_validacao: 'Aprovada, aguardando verificação automática', aprovada_sem_validador: 'Aprovada, aguardando adequação da aplicação',
  aprovada_validacao_reprovada: 'Aprovada, com falha na verificação automática', aprovada_e_ativa_no_qa: 'Aprovada e ativa no QA',
  aprovada_disponivel_contextual: 'Aprovada, disponível para análise contextual (IA)',
  revisao_pendente_versao_ativa: 'Revisão pendente, com versão anterior ativa' };
const EST_CLS = { pendente_de_aprovacao: 'proposta', devolvida_para_ajuste: 'parcial', rejeitada: 'erro', aprovada_aguardando_validacao: 'parcial',
  aprovada_sem_validador: 'nao_verificado', aprovada_validacao_reprovada: 'erro', aprovada_e_ativa_no_qa: 'ok', aprovada_disponivel_contextual: 'fin',
  revisao_pendente_versao_ativa: 'fin' };
const bEst = (x) => badge(EST_CLS[x.estado] || 'nao_verificado', x.estado_rotulo || EST_ROT[x.estado] || x.estado);
const ETAPAS = ['Cadastro ou alteração', 'Avaliação', 'Aprovação', 'Verificação automática', 'Regra ativa no QA'];
const fluxoCompacto = (atual, rotulo = 'Etapa atual da regra') => `<ol class="fluxo-regra" aria-label="${esc(rotulo)}">${ETAPAS.map((e, i) =>
  `<li class="${i < atual ? 'feito' : i === atual ? 'atual' : ''}" ${i === atual ? 'aria-current="step"' : ''}><span class="fluxo-n">${i + 1}</span><span>${esc(e)}</span></li>`).join('')}</ol>`;
const ajuda = (txt) => `<p class="aba-ajuda">${txt}</p>`;
const SUB = [{ id: '', t: 'Resumo' }, { id: 'divergencias', t: 'Conflitos e divergências' }, { id: 'pendencias', t: 'Decisões necessárias' }, { id: 'verificacoes', t: 'Validadores' }];

const SIT_ROT = { pendente: 'Pendente', aprovada: 'Aprovada', rejeitada: 'Rejeitada' };
const SIT_CLS = { pendente: 'proposta', aprovada: 'ok', rejeitada: 'erro' };
const TEC_ROT = { sem_validador: 'Sem validador', parcial: 'Validador parcial', implementado: 'Validador implementado', validado_por_testes: 'Verificado pela aplicação', contextual: 'Sem validador (contextual)' };
const TEC_CLS = { sem_validador: 'erro', parcial: 'parcial', implementado: 'fin', validado_por_testes: 'ok', contextual: 'fin' };
const QA_ROT = { nao_utilizada: 'Não utilizada', aguardando_validacao_tecnica: 'Aguardando verificação automática', em_uso_no_qa: 'Em uso no QA',
  disponivel_analise_contextual: 'Análise contextual (IA)' };
const QA_CLS = { nao_utilizada: 'nao_verificado', aguardando_validacao_tecnica: 'parcial', em_uso_no_qa: 'ok', disponivel_analise_contextual: 'fin' };
const COR_ROT = { conflito: 'Conflito', parcial: 'Parcial', exata: 'Corresponde', sem_fonte: 'Sem fonte', nao_verificada: 'Não verificada' };
const COR_CLS = { conflito: 'erro', parcial: 'parcial', exata: 'fin', sem_fonte: 'nao_verificado', nao_verificada: 'nao_verificado' };
const FILTRO_ROT = { estado: 'Estado da regra', tecnica: 'Situação técnica', qa: 'Disponibilidade no QA', correspondencia: 'Documentação', diagnostico: 'Roda hoje no diagnóstico',
  metodo: 'Método de verificação', tecnologia: 'Tecnologia', categoria: 'Categoria', severidade: 'Severidade', origem: 'Origem', agente: 'Agente' };
const ORIGEM_ROT = { catalogo_inicial: 'Catálogo inicial', padrao_nomenclatura: 'Proposta de nomenclatura', manual: 'Cadastro manual', importacao: 'Importação', descoberta: 'Descoberta de Padrões' };
const EVENTO_ROT = { validacao_tecnica: 'Verificação automática', criacao: 'Criação', edicao: 'Edição de conteúdo', status: 'Mudança de status (fluxo anterior)', ativacao: 'Ativação no diagnóstico', avaliacao: 'Avaliação',
  revisao_proposta: 'Proposta de alteração', revisao_aceita: 'Proposta aprovada e aplicada', revisao_rejeitada: 'Proposta rejeitada', vinculo_fonte: 'Vínculo com fonte' };
const DEC_ROT = { aprovada: 'Aprovada', rejeitada: 'Rejeitada', ajustes_solicitados: 'Devolvida para ajustes' };
const DEC_CLS = { aprovada: 'ok', rejeitada: 'erro', ajustes_solicitados: 'parcial' };

const bSit = (x) => `${badge(SIT_CLS[x.situacao] || 'proposta', SIT_ROT[x.situacao] || x.situacao)}${x.ajustes_solicitados ? badge('parcial', 'Ajustes solicitados') : ''}`;
const bTec = (s) => badge(TEC_CLS[s] || 'nao_verificado', TEC_ROT[s] || s);
const bQa = (s) => badge(QA_CLS[s] || 'nao_verificado', QA_ROT[s] || s);
const bCor = (c) => badge(COR_CLS[c] || 'nao_verificado', COR_ROT[c] || c);
const valorFiltro = (k, v) => k === 'estado' ? (EST_ROT[v] || v) : k === 'diagnostico' ? (v === 'sim' ? 'Sim' : 'Não') : k === 'tecnica' ? (TEC_ROT[v] || v) : k === 'qa' ? (QA_ROT[v] || v)
  : k === 'correspondencia' ? (COR_ROT[v] || v) : k === 'origem' ? (ORIGEM_ROT[v] || v) : k === 'metodo' ? (MET_ROT[v] || v) : rotulo(v);
const texto = (v) => typeof v === 'string' ? v : JSON.stringify(v, null, 2);
const quando = (s) => fmtData(String(s || '').replace(' ', 'T'));
// Trechos entre crases dos documentos de apoio viram <code>; todo o resto é escapado.
const rico = (s) => esc(s ?? '').replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');

// Navegação comum às três seções (usada também pela Descoberta de Padrões).
export function navPadroes(ativa) {
  return `<nav class="tabs gov-nav" aria-label="Padrões e Regras">${SECOES.map(s =>
    `<a class="tab ${s.id === ativa ? 'active' : ''}" href="#/${s.id}" ${s.id === ativa ? 'aria-current="page"' : ''}>${esc(s.t)}</a>`).join('')}</nav>`;
}
const subNav = (ativa) => `<nav class="tabs tabs-sub gov-nav" aria-label="Detalhes da visão geral">${SUB.map(s =>
  `<a class="tab ${s.id === ativa ? 'active' : ''}" href="#/governanca${s.id ? '/' + s.id : ''}">${esc(s.t)}</a>`).join('')}</nav>`;

// ================================================================== VISÃO GERAL
export async function render(view, partes, vivo) {
  const [secao, arg] = partes;
  // endereços da primeira versão continuam funcionando
  if (secao === 'regra' && arg) { location.replace(`#/padroes/regra/${encodeURIComponent(arg)}`); return; }
  if (secao === 'catalogo') { location.replace('#/padroes' + (location.hash.includes('?') ? '?' + location.hash.split('?')[1] : '')); return; }
  if (secao === 'divergencias') return divergencias(view, vivo);
  if (secao === 'pendencias') return pendencias(view, vivo);
  if (secao === 'verificacoes') return verificacoes(view, vivo);
  return visaoGeral(view, vivo);
}

const kpi = (rot, valor, rodape, cls = '', href = '') => kpiPadrao({ rotulo: rot, valor, detalhe: rodape, classe: `kpi-sm gov-kpi ${cls}`, href });

async function visaoGeral(view, vivo) {
  const p = await api('/governanca/painel');
  if (!vivo()) return;
  const r = p.regras, t = p.tecnico.por_situacao_tecnica, q = p.qa, d = p.documentacao.por_correspondencia, pe = p.pendencias;
  const linha = (cls, rot, n, href, nota) => `<a class="gov-linha" href="${href}"><span class="badge b-${cls}">${esc(n)}</span><span><b>${esc(rot)}</b>${nota ? `<span class="muted small"> · ${esc(nota)}</span>` : ''}</span><span class="gov-seta" aria-hidden="true">›</span></a>`;
  view.innerHTML = `${navPadroes('governanca')}
    <div class="callout callout-warn gov-aviso" role="status"><div><b>${esc(p.aviso)}</b><br><span class="small">${esc(q.aviso)}</span></div></div>
    ${subNav('')}
    <div class="section mt-0"><div class="section-head"><div><div class="section-kicker">Situação das regras</div><h2>O que já foi avaliado?</h2>
      <p>Toda regra entra como pendente. A aprovação é registrada na ficha da regra e vale para a versão exata que foi avaliada.</p></div></div>
      <div class="kpi-grid kpi-grid-4">
        ${kpi('Regras no catálogo', r.total, 'cadastradas, de todas as origens', '', '#/padroes')}
        ${kpi('Pendentes', r.pendentes, r.com_ajustes_solicitados ? `${r.com_ajustes_solicitados} devolvida(s) para ajustes` : 'aguardam avaliação', r.pendentes ? 'k-warn' : '', '#/padroes?situacao=pendente')}
        ${kpi('Aprovadas', r.aprovadas, r.aprovadas ? 'aprovação declarada, sem autenticação' : 'catálogo de aprovadas vazio', r.aprovadas ? 'k-ok' : '', '#/padroes?situacao=aprovada')}
        ${kpi('Rejeitadas', r.rejeitadas, 'não serão adotadas', '', '#/padroes?situacao=rejeitada')}
      </div></div>
    <div class="section"><div class="section-head"><div><div class="section-kicker">Situação técnica e QA</div><h2>O QA consegue aplicar estas regras?</h2>
      <p>Uma regra aprovada entra no QA como conformidade, sozinha, quando o validador estiver validado por testes. Validador implementado não é validador testado.</p></div></div>
      <div class="kpi-grid kpi-grid-4">
        ${kpi('Validador implementado', t.implementado, 'existe no código; verificação automática não registrada', '', '#/padroes?tecnica=implementado')}
        ${kpi('Validador parcial', t.parcial, 'cobre só parte do texto da regra', t.parcial ? 'k-warn' : '', '#/padroes?tecnica=parcial')}
        ${kpi('Validado por testes', t.validado_por_testes, t.validado_por_testes ? 'casos positivos e negativos registrados' : 'nenhuma validação registrada', t.validado_por_testes ? 'k-ok' : '', '#/padroes?tecnica=validado_por_testes')}
        ${kpi('Em uso no QA', q.em_uso_como_conformidade, `como conformidade · ${q.por_disponibilidade.aguardando_validacao_tecnica} aprovada(s) aguardando validação`, q.em_uso_como_conformidade ? 'k-ok' : '', '#/padroes?qa=em_uso_no_qa')}
      </div></div>
    <div class="grid grid-2">
      <div class="card"><div class="card-head"><div><h2>Regras × documentação da equipe</h2><p class="card-sub">${esc(p.documentacao.aviso)}</p></div></div>
        <div class="gov-linhas">
          ${linha('erro', 'Em conflito com a documentação', d.conflito, '#/governanca/divergencias?tipo=conflito', 'critério cadastrado contradiz o documentado')}
          ${linha('parcial', 'Correspondência parcial', d.parcial, '#/governanca/divergencias?tipo=parcial', 'há diferenças a resolver')}
          ${linha('fin', 'Correspondem à documentação', d.exata, '#/padroes?correspondencia=exata', 'ainda assim estão pendentes')}
          ${linha('nao_verificado', 'Sem fonte identificada', d.sem_fonte, '#/padroes?correspondencia=sem_fonte', 'nenhum documento as sustenta')}
        </div></div>
      <div class="card"><div class="card-head"><div><h2>O que depende de decisão</h2><p class="card-sub">Nada foi decidido automaticamente. A decisão é registrada na ficha de cada regra.</p></div></div>
        <div class="gov-linhas">
          ${linha('proposta', 'Decisões necessárias', pe.decisoes_necessarias, '#/governanca/pendencias', 'material de apoio com alternativas e impactos')}
          ${linha('parcial', 'Revisões propostas no histórico', pe.revisoes_propostas_pendentes, '#/governanca/divergencias', `em ${pe.regras_com_revisao_pendente} regra(s)`)}
          ${linha('nao_verificado', 'Verificações fora do catálogo', p.tecnico.verificacoes_fora_do_catalogo, '#/governanca/verificacoes', 'existem no código, sem regra cadastrada')}
        </div></div>
    </div>
    <details class="card card-recolhivel gov-limites"><summary><b>Como ler esta área</b> <span class="muted small">— o que vale e o que ainda não existe</span></summary>
      <ul class="proc-notas">${p.limitacoes.notas.map(n => `<li>${esc(n)}</li>`).join('')}</ul></details>`;
}

// ------------------------------------------------------------------ conflitos e divergências
const lado = (tit, txt, cls) => `<div class="gov-lado ${cls}"><div class="faceta-rot">${esc(tit)}</div><div>${txt ? rico(txt) : '<span class="muted">não descrito</span>'}</div></div>`;

async function divergencias(view, vivo) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  const tipo = ['conflito', 'parcial'].includes(params.get('tipo')) ? params.get('tipo') : '';
  const [d, todas] = await Promise.all([api('/governanca/divergencias' + (tipo ? `?tipo=${tipo}` : '')), tipo ? api('/governanca/divergencias') : null]);
  if (!vivo()) return;
  const geral = todas || d;
  const filtro = (v, t, n) => `<a class="btn btn-sm ${tipo === v ? 'btn-primary' : ''}" href="#/governanca/divergencias${v ? '?tipo=' + v : ''}">${esc(t)} <span class="count-pill">${n}</span></a>`;
  const cartao = (x) => `<div class="card gov-div">
      <div class="card-head"><div><h2><a href="#/padroes/regra/${x.id}"><span class="mono">${esc(x.codigo)}</span> — ${esc(x.titulo)}</a></h2></div>
        <div class="badges">${bCor(x.correspondencia)}${bSit(x)}${x.roda_no_diagnostico_hoje ? badge('nao_verificado', 'Roda hoje no diagnóstico') : ''}</div></div>
      ${x.comparacoes.length ? x.comparacoes.map(c => `<div class="gov-comp">${lado('Critério cadastrado', c.criterio_cadastrado, 'gov-atual')}${lado('Critério na documentação', c.criterio_na_documentacao, 'gov-prop')}</div>
        ${c.comportamento_atual_do_qa ? `<p class="small"><b>O que o QA faz hoje:</b> ${rico(c.comportamento_atual_do_qa)}</p>` : ''}`).join('')
        : `<div class="gov-comp">${lado('Critério cadastrado', x.descricao, 'gov-atual')}${lado('Diferença apontada', x.nota_auditoria, 'gov-prop')}</div>`}
      ${x.comparacoes.length && x.nota_auditoria ? `<p class="small muted">${esc(x.nota_auditoria)}</p>` : ''}
      <p class="muted small">Fonte: ${x.documentos.map(doc => esc(`${doc.documento} ${doc.secao}`.trim())).join('; ') || '—'}${x.revisoes_pendentes ? ` · ${x.revisoes_pendentes} revisão(ões) proposta(s) no histórico` : ''}</p>
      <div class="row"><a class="btn btn-sm" href="#/padroes/regra/${x.id}?aba=divergencias">Abrir a ficha para avaliar</a></div>
    </div>`;
  view.innerHTML = `${navPadroes('governanca')}${subNav('divergencias')}
    <div class="pg-head"><p class="pg-desc">Regras cujo critério cadastrado difere do que a documentação da equipe propõe. Nenhum dos dois critérios é escolhido aqui: a decisão é registrada na ficha da regra. ${esc(d.aviso)}</p></div>
    <div class="row gov-filtros">${filtro('', 'Todas', geral.total)}${filtro('conflito', 'Em conflito', geral.por_tipo.conflito || 0)}${filtro('parcial', 'Correspondência parcial', geral.por_tipo.parcial || 0)}
      <span class="muted small">${d.rodam_hoje_no_diagnostico} dela(s) rodam hoje no diagnóstico e geram recomendação.</span></div>
    ${d.itens.map(cartao).join('') || '<div class="card"><p class="muted">Nenhuma divergência neste filtro.</p></div>'}`;
}

// ------------------------------------------------------------------ decisões necessárias (material de apoio)
async function pendencias(view, vivo) {
  const p = await api('/governanca/pendencias');
  if (!vivo()) return;
  const aberta = new URLSearchParams(location.hash.split('?')[1] || '').get('ficha') || '';
  const NAT = { Ambas: 'técnica e de gestão', 'Coordenação': 'de gestão', 'Técnica': 'técnica' };
  const ficha = (f) => `<details class="card card-recolhivel gov-ficha" id="ficha-${esc(f.codigo)}" ${f.codigo === aberta ? 'open' : ''}>
      <summary><span class="mono"><b>${esc(f.codigo)}</b></span> ${esc(f.titulo)}
        <span class="badges gov-ficha-b">${badge(f.prioridade === 'Alta' ? 'alta' : 'baixa', 'Prioridade ' + f.prioridade.toLowerCase())}<span class="badge b-proposta">Decisão ${esc(NAT[f.natureza] || f.natureza)}</span></span></summary>
      ${tabela([{ t: 'Campo', cls: 'col-chave', r: c => `<b>${esc(c.campo)}</b>` }, { t: 'Conteúdo', r: c => rico(c.conteudo) }], f.campos)}
      <p class="small">${f.regras.length ? 'Regras envolvidas (a avaliação é feita na ficha de cada uma): ' + f.regras.map(x => `<a href="#/padroes/regra/${x.id}?aba=divergencias"><span class="mono">${esc(x.codigo)}</span></a> ${badge(SIT_CLS[x.situacao], SIT_ROT[x.situacao])}`).join(' ') : '<span class="muted">Decisão geral, sem regra específica.</span>'}</p>
    </details>`;
  const dn = p.decisoes_necessarias;
  view.innerHTML = `${navPadroes('governanca')}${subNav('pendencias')}
    <div class="callout callout-info"><div><b>${esc(p.aviso)}</b><br><span class="small">${esc(dn.aviso)}</span></div></div>
    <div class="section mt-0"><div class="section-head"><div><h2>Decisões necessárias</h2><p>${dn.total} ponto(s), por prioridade. Clique para ver alternativas e impactos.</p></div></div>
      ${dn.itens.map(ficha).join('')}</div>
    <div class="section"><div class="section-head"><div><h2>Regras que pedem atenção</h2></div></div>
      <div class="grid grid-2">${p.grupos.filter(g => g.itens.length).map(g => `<div class="card"><h2>${esc(g.titulo)} <span class="count-pill">${g.itens.length}</span></h2>
        <div class="gov-chips">${g.itens.map(x => `<a class="chip chip-det" href="#/padroes/regra/${x.id}" title="${esc(x.titulo)}">${esc(x.codigo)}</a>`).join('')}</div></div>`).join('')}</div></div>`;
  if (aberta) view.querySelector(`#ficha-${CSS.escape(aberta)}`)?.scrollIntoView({ block: 'start' });
}

// ------------------------------------------------------------------ validadores do código
async function verificacoes(view, vivo) {
  const v = await api('/governanca/verificacoes-tecnicas');
  if (!vivo()) return;
  const so = store.get('gov_fora', true);
  const ORIG = { motor: 'Tipo do motor', criterio: 'Critério de nomenclatura', diagnostico: 'Diagnóstico embutido' };
  view.innerHTML = `${navPadroes('governanca')}${subNav('verificacoes')}
    <div class="pg-head"><p class="pg-desc">Verificações que existem no código. ${v.fora_do_catalogo} de ${v.total} não têm regra no catálogo. ${esc(v.nota)}</p></div>
    <div class="card"><div class="toolbar"><label class="check-label"><input type="checkbox" id="g-fora" ${so ? 'checked' : ''}> Mostrar só as que estão fora do catálogo</label>
      <span class="spacer"></span><span class="muted small">Validadas por testes: ${v.validados_por_testes}</span></div><div id="g-val"></div></div>`;
  const desenhar = () => {
    const somente = view.querySelector('#g-fora').checked;
    store.set('gov_fora', somente);
    view.querySelector('#g-val').innerHTML = tabela([
      { t: 'Verificação', r: x => `<span class="mono">${esc(x.chave)}</span><div class="muted small">${esc(ORIG[x.origem] || x.origem)}</div>` },
      { t: 'O que confere', r: x => esc(x.descricao) },
      { t: 'Entrada necessária', r: x => `<span class="small">${esc(x.entrada_necessaria)}</span>` },
      { t: 'Regras do catálogo', r: x => x.regras.length ? `<span class="mono small">${esc(x.regras.join(', '))}</span>` : badge('parcial', 'Fora do catálogo') },
    ], v.itens.filter(x => !somente || x.fora_do_catalogo), { vazioTxt: 'Nenhuma verificação.' });
  };
  view.querySelector('#g-fora').onchange = desenhar;
  desenhar();
}

// ================================================================== CATÁLOGO DE REGRAS
export async function renderCatalogo(view, partes, vivo) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  if (partes[0] === 'regra' && partes[1]) return ficha(view, +partes[1], vivo);
  if (params.get('regra')) { location.replace(`#/padroes/regra/${encodeURIComponent(params.get('regra'))}`); return; }   // links antigos
  const chaves = Object.keys(FILTRO_ROT);
  const f = Object.fromEntries(chaves.map(k => [k, params.get(k) || '']));
  let situacao = ['pendente', 'aprovada', 'rejeitada'].includes(params.get('situacao')) ? params.get('situacao') : '';
  const [base, estado] = await Promise.all([api('/governanca/catalogo'), api('/governanca/estado')]);
  if (!vivo()) return;
  const principais = ['estado', 'tecnica', 'qa', 'correspondencia'];
  const extras = chaves.filter(k => !principais.includes(k));
  const sel = (k) => `<label>${esc(FILTRO_ROT[k])} <select class="inline-select" data-f="${k}" aria-label="Filtrar por ${esc(FILTRO_ROT[k])}">
    <option value="">Todos</option>${base.opcoes[k].map(o => `<option value="${esc(o)}" ${f[k] === o ? 'selected' : ''}>${esc(valorFiltro(k, o))}</option>`).join('')}</select></label>`;
  const nExtras = extras.filter(k => f[k]).length;
  view.innerHTML = `${navPadroes('padroes')}
    <div class="pg-head"><p class="pg-desc">Um único catálogo para regras e propostas. Toda regra entra como pendente; a avaliação é feita na ficha da regra. <a href="#/como-funciona">Como funciona</a></p>
      <div class="row"><button class="btn" id="g-exportar">⭳ Exportar (YAML)</button>${estado.cadastro_habilitado ? '<button class="btn btn-primary" id="g-nova">+ Nova regra</button>' : (SO_CONSULTA() ? '<span class="badge b-nao_verificado" title="Seu perfil (Analista) consulta Padrões e Regras; cadastro, edição e avaliação são dos Gestores de Governança e Administradores">Somente consulta</span>' : '<span class="badge b-nao_verificado" title="Cadastro, edição e avaliação estão desabilitados neste ambiente">Modo consulta</span>')}</div></div>
    <div class="card">
      <div class="row gov-filtros" id="g-sit" role="group" aria-label="Situação da regra"></div>
      <div class="toolbar" role="search">
        <input type="search" id="g-busca" placeholder="Buscar por código, título ou descrição" aria-label="Buscar regra" value="${esc(params.get('busca') || '')}">
        <button class="btn" id="g-mais" aria-expanded="${nExtras ? 'true' : 'false'}" aria-controls="g-extras">Mais filtros${nExtras ? ` <span class="count-pill">${nExtras}</span>` : ''}</button>
        <button class="btn-link" id="g-limpar">Limpar filtros</button>
      </div>
      <div class="toolbar-extra">${principais.map(sel).join('')}</div>
      <div class="toolbar-extra" id="g-extras" ${nExtras ? '' : 'hidden'}>${extras.map(sel).join('')}</div>
      <p class="muted small" id="g-resumo" aria-live="polite"></p>
      <div id="g-lista" class="lista-regras"></div>
    </div>`;
  const carregar = async () => {
    const q = new URLSearchParams();
    if (situacao) q.set('situacao', situacao);
    view.querySelectorAll('[data-f]').forEach(s => s.value && q.set(s.dataset.f, s.value));
    const b = view.querySelector('#g-busca').value.trim();
    if (b) q.set('busca', b);
    history.replaceState(null, '', '#/padroes' + (q.toString() ? '?' + q : ''));
    const r = await api('/governanca/catalogo?' + q);
    if (!vivo()) return;
    const ps = r.por_situacao;
    const chip = (v, t, n) => `<button class="btn btn-sm ${situacao === v ? 'btn-primary' : ''}" data-sit="${v}" aria-pressed="${situacao === v}">${esc(t)} <span class="count-pill">${n}</span></button>`;
    view.querySelector('#g-sit').innerHTML = chip('', 'Todas', r.total) + chip('pendente', 'Pendentes', ps.pendente) + chip('aprovada', 'Aprovadas', ps.aprovada) + chip('rejeitada', 'Rejeitadas', ps.rejeitada);
    view.querySelectorAll('[data-sit]').forEach(bt => bt.onclick = () => { situacao = bt.dataset.sit; carregar(); });
    view.querySelector('#g-resumo').textContent = r.filtrados === r.total ? `${r.total} regra(s). Clique em uma linha para abrir a ficha.` : `${r.filtrados} de ${r.total} regra(s) com os filtros atuais.`;
    view.querySelector('#g-lista').innerHTML = tabela([
      { t: 'Código', r: x => `<span class="mono"><b>${esc(x.codigo)}</b></span>` },
      { t: 'Regra', r: x => `<div class="regra-tit">${esc(x.titulo)}</div><div class="muted small">${esc(x.tecnologia)} · ${esc(rotulo(x.categoria))} · severidade ${esc(rotulo(x.severidade).toLowerCase())} · ${esc(ORIGEM_ROT[x.origem] || x.origem)}</div>` },
      { t: 'Método', r: x => bMet(x.metodo) },
      { t: 'Estado', r: x => `<div class="badges">${bEst(x)}</div>${x.versao_vigente ? `<div class="muted small">v${esc(x.versao_vigente)} em uso no QA</div>` : ''}` },
      { t: 'Situação técnica', r: x => bTec(x.situacao_tecnica) },
      { t: 'Disponibilidade no QA', r: x => bQa(x.disponibilidade_qa) },
      { t: 'Documentação', r: x => `<div class="badges">${bCor(x.correspondencia)}</div>` },
    ], r.itens, { vazioTxt: situacao === 'aprovada' ? 'Nenhuma regra aprovada ainda.' : 'Nenhuma regra com estes filtros.', onRow: x => { location.hash = `#/padroes/regra/${x.id}`; } });
  };
  view.querySelectorAll('[data-f]').forEach(s => s.onchange = carregar);
  let tm; view.querySelector('#g-busca').oninput = () => { clearTimeout(tm); tm = setTimeout(carregar, 250); };
  const btn = view.querySelector('#g-mais'), painelExtras = view.querySelector('#g-extras');
  btn.onclick = () => { painelExtras.hidden = !painelExtras.hidden; btn.setAttribute('aria-expanded', String(!painelExtras.hidden)); };
  view.querySelector('#g-limpar').onclick = () => { situacao = ''; view.querySelectorAll('[data-f]').forEach(s => { s.value = ''; }); view.querySelector('#g-busca').value = ''; carregar(); };
  const nova = view.querySelector('#g-nova');
  if (nova) nova.onclick = () => formulario(null, (id) => { location.hash = `#/padroes/regra/${id}`; });
  view.querySelector('#g-exportar').onclick = async () => baixarTexto('regras_qa_local.yaml', await api('/regras/exportar', { raw: true }), 'application/x-yaml');
  await carregar();
}

// ================================================================== FICHA ÚNICA DA REGRA
function blocoCriterio(c) {
  const params = Object.entries(c.parametros || {});
  return `<div class="kv"><div><span>Tipo de verificação</span><b class="mono">${esc(c.tipo || '—')}</b></div>
      <div><span>O que o tipo faz</span><span>${esc(c.descricao_do_tipo)}</span></div>
      <div><span>Entrada necessária</span><span>${esc(c.entrada_necessaria || '—')}</span></div></div>
    ${params.length ? tabela([{ t: 'Parâmetro', r: ([k]) => `<span class="mono">${esc(k)}</span>` }, { t: 'Valor', r: ([, v]) => `<span class="mono quebra">${esc(texto(v))}</span>` }], params) : ''}
    ${(c.pendencias_do_documento || []).length ? `<p class="muted small">Pontos em aberto no próprio documento de origem: ${esc(c.pendencias_do_documento.join(', '))}.</p>` : ''}`;
}

async function ficha(view, id, vivo, abaInicial) {
  const r = await api(`/governanca/catalogo/${id}`);
  if (!vivo()) return;
  const pedida = abaInicial || new URLSearchParams(location.hash.split('?')[1] || '').get('aba');
  const aba = ['resumo', 'criterio', 'fontes', 'divergencias', 'avaliacao', 'tecnica', 'historico'].includes(pedida) ? pedida : 'resumo';
  const recarregar = (qual) => ficha(view, id, vivo, qual);
  const v = r.validador, ap = r.aprovacao, at = r.apontamentos_tecnicos, ud = r.ultima_decisao;
  const pendentes = r.revisoes_pendentes_detalhe;
  const propAprovaveis = pendentes.filter(x => x.pode_aprovar);
  // "Aprovar regra" aparece para quem pode aprovar quando há algo pendente: proposta de alteração ou versão ainda não aprovada
  const podeAprovarAgora = r.avaliacao.habilitada && (propAprovaveis.length > 0 || r.situacao === 'pendente');
  view.innerHTML = `${navPadroes('padroes')}
    <p><a href="#/padroes">‹ Voltar ao catálogo</a></p>
    <div class="row fluxo-linha">${fluxoCompacto(r.fluxo?.atual ?? r.etapa)}<a class="small" href="#/como-funciona">Como funciona este fluxo ›</a></div>
    <div class="card">
      <div class="card-head"><div><h2><span class="mono">${esc(r.codigo)}</span> — ${esc(r.titulo)}</h2>
        <p class="card-sub">Tecnologia ${esc(r.tecnologia)} · categoria ${esc(rotulo(r.categoria))} · severidade ${esc(rotulo(r.severidade).toLowerCase())} · origem ${esc(ORIGEM_ROT[r.origem] || r.origem)} · versão ${esc(r.versao)} · <span id="g-metodo">método de verificação: <b>${esc(r.metodo_rotulo)}</b></span></p></div>
        <div class="row" id="g-acoes">${podeAprovarAgora ? `<button class="btn btn-success" id="g-aprovar" title="${esc(propAprovaveis.length ? 'Abre a comparação entre o conteúdo vigente e o proposto' : 'Aprova a versão ' + r.versao + ' desta regra')}">Aprovar regra</button>` : ''}
          ${r.avaliacao.habilitada && !podeAprovarAgora && r.estado === 'aprovada_aguardando_validacao' ? '<button class="btn" data-ir-aba="tecnica">Ver aplicação no QA</button>' : ''}
          ${r.avaliacao.habilitada && (r.situacao !== 'rejeitada' || pendentes.length) ? '<button class="btn" data-ir-aba="avaliacao" title="Devolver para ajuste ou rejeitar, com observação">Devolver ou rejeitar…</button>' : ''}
          ${r.edicao.habilitada ? `<button class="btn" id="g-editar" title="${esc(r.edicao.aviso)}">${r.edicao.modo === 'revisao_proposta' ? 'Propor alteração' : 'Editar'}</button>` : (SO_CONSULTA() ? '<span class="badge b-nao_verificado" title="Seu perfil (Analista) consulta Padrões e Regras; cadastro, edição e avaliação são dos Gestores de Governança e Administradores">Somente consulta</span>' : '<span class="badge b-nao_verificado" title="Cadastro, edição e avaliação estão desabilitados neste ambiente">Modo consulta</span>')}</div></div>
      <div class="estado-regra estado-${esc(EST_CLS[r.estado] || 'nao_verificado')}" id="g-estado" role="status">
        <div><span class="faceta-rot">Estado da regra</span><div class="estado-rot">${bEst(r)}</div></div>
        <div class="estado-txt">${r.motivo_nao_ativa ? `<div><b>${r.estado === 'aprovada_disponivel_contextual' ? 'Como esta regra é aplicada:' : 'Por que não está ativa no QA:'}</b> ${esc(r.motivo_nao_ativa)}</div>` : ''}
          <div><b>Próxima ação:</b> ${esc(r.proxima_acao)}</div>
          ${r.responsavel_pela_proxima_acao ? `<div class="muted small"><b>Responsável:</b> ${esc(r.responsavel_pela_proxima_acao)}${!r.ativa_no_qa && !r.acao_do_aprovador ? ' — nenhuma ação sua é necessária' : ''}</div>` : ''}</div>
      </div>
      <div class="facetas gov-facetas facetas-6">
        <div class="faceta"><span class="faceta-rot">Situação da aprovação</span><div class="badges">${bSit(r)}</div>${ap ? `<div class="muted small">por ${esc(ap.declarado_por)} (${ap.autenticada ? 'identidade autenticada' : 'declarado'}) · versão ${esc(ap.versao_aprovada)}</div>` : ''}</div>
        <div class="faceta"><span class="faceta-rot">Versão vigente no QA</span><div>${r.versao_vigente ? `<b>v${esc(r.versao_vigente)}</b>${r.versao_em_execucao.conteudo_e_o_atual ? '' : ' <span class="muted small">(anterior à versão atual do cadastro)</span>'}` : '<span class="muted">nenhuma</span>'}</div><div class="muted small">cadastro na versão ${esc(r.versao)}</div></div>
        <div class="faceta"><span class="faceta-rot">Versão em avaliação</span><div>${r.versao_em_avaliacao ? esc(r.versao_em_avaliacao) : '<span class="muted">nenhuma</span>'}</div>${pendentes.length ? `<div class="muted small">${pendentes.length} proposta(s) pendente(s)${pendentes.some(x => x.desatualizada) ? ' · há proposta desatualizada' : ''}</div>` : ''}</div>
        <div class="faceta"><span class="faceta-rot">Verificação automática</span><div>${bTec(r.situacao_tecnica)}</div><div class="muted small">${r.validacao_tecnica.vigente ? 'vigente para a versão atual' : esc(r.validacao_tecnica.motivo || '')}</div></div>
        <div class="faceta"><span class="faceta-rot">Aplicação no QA</span><div>${r.ativa_no_qa ? badge('ok', 'Ativa: gera conformidade e não conformidade') + (r.metodo === 'hibrida' ? '<div class="muted small">com IA: também riscos potenciais</div>' : '')
          : r.estado === 'aprovada_disponivel_contextual' ? badge('fin', 'Análise contextual (IA): risco potencial') : (r.roda_no_diagnostico_hoje ? badge('parcial', 'Só recomendação (não oficial)') : badge('nao_verificado', 'Não é aplicada'))}</div></div>
        <div class="faceta"><span class="faceta-rot">Última decisão</span><div>${ud ? `${badge(DEC_CLS[ud.decisao] || 'nao_verificado', DEC_ROT[ud.decisao] || ud.decisao)} <span class="small">v${esc(ud.versao)}</span>` : '<span class="muted">nenhuma</span>'}</div>${ud ? `<div class="muted small">${esc(ud.por)}${ud.perfil ? ' · ' + esc(PERFIL_ROT[ud.perfil] || ud.perfil) : ''} · ${quando(ud.quando)}${ud.autoaprovacao ? ' · aprovada pelo próprio autor' : ''}</div>` : ''}</div>
      </div>
      <div id="g-abas"></div>
    </div>`;
  const editar = view.querySelector('#g-editar');
  if (editar) editar.onclick = () => formulario(r, (_id, aba) => recarregar(aba || 'historico'));
  view.querySelectorAll('[data-ir-aba]').forEach(b => b.onclick = () => recarregar(b.dataset.irAba));
  const btAprovar = view.querySelector('#g-aprovar');
  if (btAprovar) btAprovar.onclick = () => {
    const versaoPendente = r.situacao === 'pendente';
    // um único caminho possível: vai direto; mais de um (versão atual pendente e/ou várias propostas): a pessoa escolhe o que aprovar
    if (propAprovaveis.length === 1 && !versaoPendente) return decidirRevisao(r, propAprovaveis[0], 'aprovar', () => recarregar('tecnica'));
    if (!propAprovaveis.length) return aprovarVersao(r, () => recarregar('tecnica'));
    escolherAprovacao(r, propAprovaveis, versaoPendente, recarregar);
  };
  const campo = (t, val, mono) => val ? `<div class="field full"><label>${esc(t)}</label><div class="${mono ? 'evid' : ''}">${esc(val)}</div></div>` : '';

  const abaDivergencias = (body) => {
    const conflitos = r.conflitos.map(c => `<div class="gov-bloco">
        <div class="row"><b>${esc(c.titulo)}</b> <span class="muted small">${esc(c.ficha)}</span></div>
        <ol class="gov-passos">
          <li><span class="faceta-rot">1 · Critério atualmente cadastrado</span><div>${rico(c.criterio_cadastrado) || '<span class="muted">não descrito</span>'}</div></li>
          <li><span class="faceta-rot">2 · Critério identificado na documentação</span><div>${rico(c.criterio_na_documentacao) || '<span class="muted">não descrito</span>'}</div></li>
          <li><span class="faceta-rot">3 · Fonte da informação</span><div>${rico(c.fonte) || '<span class="muted">não informada</span>'}</div></li>
          <li><span class="faceta-rot">4 · Divergência encontrada</span><div>${rico(c.divergencia)}${c.comportamento_atual_do_qa ? `<div class="muted small">O que o QA faz hoje: ${rico(c.comportamento_atual_do_qa)}</div>` : ''}</div></li>
          <li><span class="faceta-rot">5 · Decisão necessária</span><div>${c.decisao_necessaria.length ? `<ul class="proc-notas">${c.decisao_necessaria.map(a => `<li><b>${esc(a.rotulo)}:</b> ${rico(a.descricao)}</li>`).join('')}</ul>` : '<span class="muted">alternativas não descritas</span>'}
            ${c.recomendacao_tecnica ? `<div class="muted small">Recomendação técnica (opinião da equipe técnica, não é decisão): ${rico(c.recomendacao_tecnica)}</div>` : ''}</div></li>
          <li><span class="faceta-rot">6 · Observação da avaliação</span><div>${r.observacao_avaliacao ? esc(r.observacao_avaliacao) : '<span class="muted">nenhuma registrada para a versão atual</span>'}
            <button class="btn-link" data-ir="avaliacao">${r.avaliacao.habilitada ? 'Registrar na aba Avaliação' : 'Ver a aba Avaliação'}</button></div></li>
        </ol></div>`).join('');
    const revs = pendentes.map(rv => `<div class="gov-bloco" data-proposta="${esc(rv.id)}"><div class="row"><b>Proposta de alteração</b> ${rv.desatualizada ? badge('erro', 'Desatualizada') : badge('parcial', 'Pendente de avaliação')}
        ${rv.propria ? badge('fin', 'Proposta sua') : ''}
        <span class="muted small">${esc(rv.fonte ? `${rv.fonte.id} · seção ${rv.fonte.secao} · ` : '')}criada sobre a versão ${esc(rv.versao_base)} · registrada por ${esc(rv.registrada_por)} em ${quando(rv.registrada_em)}</span></div>
      <p class="small">${esc(rv.motivo)}</p>
      ${rv.desatualizada ? `<div class="callout callout-err"><div><b>Proposta desatualizada.</b> Foi criada sobre a <b>versão ${esc(rv.versao_base)}</b>; a regra está na <b>versão ${esc(rv.versao_atual)}</b>.
          Ela não pode ser aprovada diretamente: é preciso revisar ou reapresentar a proposta considerando a versão atual (use "Propor alteração"). Ela pode ser rejeitada.
          ${rv.alteracoes_desde_a_base.length ? `<div class="mt-6"><b>O que mudou na regra desde que a proposta foi criada:</b></div>${comparacao(rv.alteracoes_desde_a_base.map(x => ({ ...x, atual: x.na_versao_base, proposto: x.atual })), `Versão ${rv.versao_base} (base da proposta)`, `Versão ${rv.versao_atual} (atual)`)}` : ''}</div></div>` : ''}
      ${comparacao(rv.diferencas, `Conteúdo vigente (versão ${rv.versao_atual})`, 'Conteúdo proposto')}
      ${rv.pode_avaliar ? `<div class="row"><button class="btn btn-sm btn-success" data-rev="${esc(rv.id)}" data-dec="aprovar" ${rv.pode_aprovar ? '' : 'disabled title="Proposta desatualizada"'}>Aprovar proposta</button><button class="btn btn-sm" data-rev="${esc(rv.id)}" data-dec="rejeitar">Rejeitar proposta</button>
        <span class="muted small">Aprovar aplica a proposta como nova versão aprovada e executa a verificação automática; a versão anterior fica no histórico. Enquanto a proposta não for aprovada, nada muda.</span></div>` : (r.perfil_permite_aprovar === false ? SEM_APROVACAO : '<p class="muted small">A avaliação de propostas está desabilitada neste ambiente.</p>')}</div>`).join('');
    body.innerHTML = ajuda('Diferenças entre o que está cadastrado e o que a documentação ou uma proposta de alteração sugere. É aqui que se compara o conteúdo vigente com o proposto antes de aprovar.')
      + ((conflitos || revs) ? `<div class="callout callout-info"><div>Os dois critérios são apresentados lado a lado. Nenhum foi escolhido: a decisão é de quem avalia.</div></div>${revs}${conflitos}`
      : `<p class="muted small">Nenhuma divergência identificada para esta regra${r.correspondencia === 'nao_verificada' ? ' (a correspondência com a documentação ainda não foi verificada)' : ''}.</p>`);
    body.querySelectorAll('[data-ir]').forEach(b => b.onclick = () => recarregar(b.dataset.ir));
    body.querySelectorAll('[data-rev]').forEach(b => b.onclick = () => decidirRevisao(r, pendentes.find(x => x.id === b.dataset.rev), b.dataset.dec,
      () => recarregar(b.dataset.dec === 'aprovar' ? 'tecnica' : 'divergencias')));
  };

  const abaAvaliacao = (body) => {
    const av = r.avaliacao;
    const hist = r.avaliacoes.slice().reverse();
    body.innerHTML = `${ajuda('Decisão sobre a versão atual da regra: aprovar, devolver para ajuste ou rejeitar. Uma única aprovação, do Sênior ou de um Gestor de Governança, é suficiente. Aprovar confirma o conteúdo; a verificação automática (aba seguinte) confirma o validador.')}
      <div class="kv">
        <div><span>Situação atual</span><div class="badges">${bSit(r)}</div></div>
        <div><span>Aprovada por</span>${ap ? `<b>${esc(ap.declarado_por)}</b> ${BADGE_AP(ap.autenticada)}` : '<span class="muted">—</span>'}</div>
        <div><span>Data da aprovação</span>${ap ? `<b>${quando(ap.quando)}</b>` : '<span class="muted">—</span>'}</div>
        <div><span>Versão aprovada</span>${ap ? `<b>v${esc(ap.versao_aprovada)}</b> <span class="mono small muted" title="${esc(ap.hash_aprovado)}">${esc(String(ap.hash_aprovado).slice(0, 12))}…</span>` : '<span class="muted">—</span>'}</div>
      </div>
      ${r.observacao_avaliacao ? `<div class="field full"><label>Observações da avaliação (versão atual)</label><div>${esc(r.observacao_avaliacao)}</div></div>` : ''}
      ${r.aprovacao_anterior ? `<div class="callout callout-warn"><div>Havia aprovação declarada de <b>${esc(r.aprovacao_anterior.declarado_por)}</b> para a versão ${esc(r.aprovacao_anterior.versao_aprovada)} (${quando(r.aprovacao_anterior.quando)}). Ela deixou de valer porque ${esc(r.aprovacao_anterior.motivo_da_perda)}; continua no histórico abaixo.</div></div>` : ''}
      ${av.habilitada ? `<div class="gov-bloco" id="g-form-avaliacao"><h3 class="m-0">Avaliar a versão ${esc(av.versao_a_avaliar)}</h3>
        ${r.situacao === 'aprovada' ? `<div class="callout callout-info"><div><b>Esta versão já está aprovada.</b> Não há o que aprovar de novo. A situação da aplicação no QA está na aba <button class="btn-link" data-ir-av="tecnica">Aplicação no QA</button>. Se necessário, você pode devolvê-la para ajuste ou rejeitá-la, com observação.</div></div>` : ''}
        ${pendentes.length ? `<div class="callout callout-warn"><div>Há ${pendentes.length} proposta(s) de alteração pendente(s). Para aprovar uma proposta, use a aba <button class="btn-link" data-ir-av="divergencias">Divergências</button>; aqui a decisão é sobre a versão ${esc(av.versao_a_avaliar)}, já cadastrada.</div></div>` : ''}
        ${av.autoaprovacao ? '<div class="callout callout-warn"><div><b>Você é o autor desta versão.</b> A aprovação da própria proposta é permitida, pede confirmação e fica registrada no histórico como aprovada pelo próprio autor.</div></div>' : ''}
        <p class="muted small">${AUT() ? 'A decisão é registrada com a sua conta autenticada, o seu perfil, a data, a versão e o conteúdo avaliado.' : esc(av.aviso)} Depois de aprovada, a verificação automática desta versão é executada automaticamente; se passar, a regra vale nas próximas análises.</p>
        <div class="form-grid">
          ${AUT() ? QUEM('Quem avalia') : `<div class="field"><label>Nome de quem avalia (declarado) *</label><input type="text" name="declarado_por" maxlength="120" autocomplete="off" ${av.habilitada ? '' : 'disabled'}></div>`}
          <div class="field full"><label>Observações da avaliação <span class="muted">(obrigatórias para rejeitar ou devolver para ajustes)</span></label><textarea name="observacao" maxlength="4000" ${av.habilitada ? '' : 'disabled'}></textarea></div>
        </div>
        <div class="row">
          ${r.situacao === 'aprovada' ? '' : `<button class="btn btn-success" data-av="aprovar" ${av.habilitada ? '' : 'disabled'}>Aprovar esta versão</button>`}
          <button class="btn" data-av="ajustes" ${av.habilitada ? '' : 'disabled'}>Devolver para ajustes</button>
          <button class="btn btn-danger" data-av="rejeitar" ${av.habilitada ? '' : 'disabled'}>Rejeitar</button>
        </div>
      </div>` : (r.perfil_permite_aprovar === false ? SEM_APROVACAO : '<p class="small"><b>Avaliação desabilitada neste ambiente.</b> Nenhum registro é feito.</p>')}
      <h3>Histórico de avaliações</h3>
      ${hist.length ? `<div class="timeline">${hist.map(a => `<div class="timeline-item"><b>${badge(DEC_CLS[a.decisao] || 'nao_verificado', DEC_ROT[a.decisao] || a.decisao)} versão ${esc(a.versao_avaliada)}</b>
          <span class="muted">${quando(a.quando)} · ${esc(a.nome || a.declarado_por)}${a.nome ? ' · ' + esc(a.declarado_por) : ''}${a.perfil ? ' · ' + esc(PERFIL_ROT[a.perfil] || a.perfil) : ''} (${esc(a.identidade)})</span>
          ${a.autoaprovacao ? `<div>${badge('fin', 'Aprovada pelo próprio autor da proposta')}</div>` : ''}
          ${a.observacao ? `<div>${esc(a.observacao)}</div>` : ''}
          <div class="muted small">${a.vale_para_o_conteudo_atual ? 'Vale para o conteúdo atual.' : 'Refere-se a um conteúdo anterior: não vale para a versão atual.'}</div></div>`).join('')}</div>`
        : '<p class="muted small">Nenhuma avaliação registrada.</p>'}`;
    body.querySelectorAll('[data-ir-av]').forEach(b => b.onclick = () => recarregar(b.dataset.irAv));
    body.querySelectorAll('[data-av]').forEach(b => b.onclick = async () => {
      const nome = AUT() ? '' : body.querySelector('[name=declarado_por]').value.trim(), obs = body.querySelector('[name=observacao]').value.trim();
      if (!AUT() && !nome) return toast('Informe o nome de quem está avaliando.', 'err');
      if (b.dataset.av !== 'aprovar' && !obs) return toast('Registre a observação: é obrigatória para rejeitar ou devolver para ajustes.', 'err');
      if (b.dataset.av === 'aprovar') return aprovarVersao(r, () => recarregar('tecnica'), { nome, obs });
      b.disabled = true;
      try {
        const res = await api(`/governanca/regras/${r.id}/avaliacao`, { method: 'POST', body: { decisao: b.dataset.av, declarado_por: nome, observacao: obs, hash_conteudo: av.hash_a_avaliar } });
        toast(`${res.codigo}: ${DEC_ROT[res.decisao] || res.decisao} (${AUT() ? 'identidade autenticada' : 'registro declarado'}).`, 'ok');
        recarregar('avaliacao');
      } catch (e) { toast(e.message, 'err'); b.disabled = false; }
    });
  };

  const abaTecnica = (body) => {
    const vt = r.validacao_tecnica, u = vt.ultima, ex = r.versao_em_execucao;
    const doAtual = u && u.do_conteudo_atual;
    const cat = r.ativa_no_qa ? 'ativa' : (doAtual ? u.categoria : 'pendente');
    const casos = u ? tabela([
      { t: 'Verificação', r: c => `<b>${esc(c.nome)}</b><div class="muted small">${esc(c.papel)}${c.tipo !== 'estados' ? ' · ' + esc({ positivo: 'não pode haver apontamento', negativo: 'tem de apontar', nao_aplicavel: 'sem objeto aplicável' }[c.tipo] || c.tipo) : ''}</div>` },
      { t: 'Esperado', r: c => `<span class="small">${esc(c.esperado)}</span>` },
      { t: 'Obtido', r: c => c.estados.length ? `<span class="small">${c.estados.map(e => `${esc(e.objeto)}: ${esc(e.obtido)}`).join('; ')}</span>`
          : `<span class="small">${esc(c.avaliados)} avaliado(s)${c.violacoes.length ? '; ' + c.violacoes.map(x => esc(x.evidencia)).join(' | ') : '; nenhum apontamento'}</span>` },
      { t: 'Resultado', r: c => c.aprovado ? badge('ok', 'Passou') : badge('erro', 'Falhou') },
    ], u.casos) : '';
    const params = (doAtual && u.parametros_conferidos.length ? u.parametros_conferidos : vt.parametros) || [];
    body.innerHTML = `${ajuda('Mostra se a regra está sendo aplicada pelo QA e guarda as evidências da verificação automática. Essa verificação é feita pela aplicação logo após a aprovação: <b>não pede evidência, exemplo nem teste a quem aprova</b>.')}
      <div class="estado-regra estado-${CAT_CLS[cat]}" id="g-aplicacao">
        <div><span class="faceta-rot">Aplicação no QA</span><div class="estado-rot">${r.ativa_no_qa ? badge('ok', 'Ativa no QA') : badge(CAT_CLS[cat], { contextual: 'Disponível para análise contextual (IA)', aguardando_aplicacao: 'Aguardando adequação da aplicação', falha_verificacao: 'Falha na verificação automática', limitacao: 'Não operacional por limitação', pendente: 'Verificação ainda não executada' }[cat])}</div></div>
        <div class="estado-txt">${r.ativa_no_qa ? `<div>A versão <b>${esc(ex.versao)}</b> gera conformidade e não conformidade nas análises aplicáveis${ex.conteudo_e_o_atual ? '' : ' (é anterior à versão atual do cadastro)'}.</div>` : `<div>${esc(r.motivo_nao_ativa)}</div>`}
          <div><b>Próxima ação:</b> ${esc(r.proxima_acao)}</div>
          ${r.responsavel_pela_proxima_acao ? `<div><b>Responsável:</b> ${esc(r.responsavel_pela_proxima_acao)}</div>` : ''}
          ${!r.ativa_no_qa && !r.acao_do_aprovador && r.situacao === 'aprovada' ? '<div><b>Nenhuma ação sua é necessária.</b> Você não precisa cadastrar evidências nem casos de teste.</div>' : ''}</div>
      </div>
      ${vt.limitacao ? `<div class="callout callout-info" id="g-limitacao"><div><b>Limitação conhecida deste critério.</b> ${esc(vt.limitacao)}</div></div>` : ''}
      ${v.limitacao ? `<div class="callout callout-warn"><div><b>O que fica sem verificação.</b> ${esc(v.limitacao)}<br><span class="small muted">Origem: ${esc(v.origem_apontamento)}</span></div></div>` : ''}
      <div class="kv"><div><span>Versão em execução</span>${ex ? `<b>v${esc(ex.versao)}</b> <span class="mono small muted" title="${esc(ex.hash_conteudo)}">${esc(ex.hash_conteudo.slice(0, 12))}…</span>` : '<span class="muted">nenhuma</span>'}</div>
        <div><span>Aprovada por</span>${ex ? `<b>${esc(ex.aprovacao.declarado_por)}</b> ${BADGE_AP(((r.avaliacoes || []).find(a => a.evento_id === ex.aprovacao.evento_id) || {}).autenticada)}` : '<span class="muted">—</span>'}</div>
        <div><span>Validador</span><b class="mono">${esc(vt.comprovacao.familia)}</b> ${r.metodo === 'contextual' ? badge('fin', 'sem validador: avaliado pela IA') : vt.comprovacao.comprovado ? badge('ok', 'comprovado pela aplicação') : badge('nao_verificado', 'aguardando a aplicação')}</div>
        <div><span>Método de verificação</span><b>${esc(r.metodo_rotulo)}</b></div>
        <div><span>Roda no diagnóstico técnico</span><b>${r.roda_no_diagnostico_hoje ? 'Sim' : 'Não'}</b></div></div>
      <h3>Evidências da verificação automática</h3>
      ${u ? `<p class="muted small" id="g-evidencia-meta">${u.automatica ? 'Executada automaticamente' : 'Executada'} em ${quando(u.quando)} por ${esc(u.executado_por)} (${esc(u.identidade)}) · versão ${esc(u.versao)} da regra${doAtual ? '' : ' — <b>refere-se a uma versão anterior</b>'}
          · mecanismo <span class="mono">${esc(u.familia || (u.validadores || []).join(', ') || '—')}</span> · versão do validador <span class="mono" title="${esc(u.implementacao)}">${esc(String(u.implementacao || '').slice(0, 12))}…</span></p>
        ${u.verificacoes.length ? tabela([{ t: 'Etapa da verificação', r: x => `<b>${esc(x.etapa)}</b>` }, { t: 'Itens', k: 'itens', cls: 'right' }, { t: 'Resultado', r: x => x.ok ? badge('ok', 'Passou') : badge('erro', 'Falhou') }], u.verificacoes) : ''}
        ${doAtual && u.motivo ? `<div class="callout callout-err"><div><b>Motivo:</b> ${esc(u.motivo)}</div></div>` : ''}`
        : '<p class="muted small">Nenhuma verificação registrada para esta regra.</p>'}
      <details class="secao-recolhivel" id="g-parametros"><summary><span>Parâmetros conferidos nesta versão</span><span class="sum-sub">${params.length} conferência(s) · critério <span class="mono">${esc(r.criterio.tipo || '—')}</span></span></summary>
        <div class="secao-corpo">${tabela([{ t: 'Conferência', k: 'verificacao' }, { t: 'Detalhe', r: p => `<span class="small quebra">${esc(p.detalhe)}</span>` }, { t: 'Resultado', r: p => p.ok ? badge('ok', 'Passou') : badge('erro', 'Falhou') }], params, { vazioTxt: 'Sem conferências.' })}
          <p class="muted small">Parâmetros executados: <span class="mono quebra">${esc(texto(r.verificacao))}</span></p></div></details>
      ${u ? `<details class="secao-recolhivel" id="g-casos"><summary><span>Casos executados</span><span class="sum-sub">${u.casos.length} caso(s): ${u.casos.filter(c => c.papel === 'comprovação do validador').length} de comprovação do validador, ${u.casos.filter(c => c.papel === 'caso da regra').length} da regra, ${u.casos.filter(c => c.papel === 'exemplo da regra').length} de exemplos</span></summary>
        <div class="secao-corpo">${casos}${(u.exemplos_nao_executaveis || []).length ? `<p class="muted small">Exemplos da regra que não são SQL executável e por isso não entraram como conferência (isso não impede a ativação): ${u.exemplos_nao_executaveis.map(esc).join('; ')}.</p>` : ''}</div></details>` : ''}
      <details class="secao-recolhivel"><summary><span>Validador no código</span><span class="sum-sub">cobertura ${esc(v.cobertura)}</span></summary><div class="secao-corpo">
        ${tabela([{ t: 'Validador', r: x => `<span class="mono">${esc(x.chave)}</span>` }, { t: 'O que faz', r: x => esc(x.descricao) },
          { t: 'Onde está', r: x => `<span class="mono small">${esc(x.modulo)} · ${esc(x.funcao)}</span>` },
          { t: 'Hash do código', r: x => `<span class="mono small" title="${esc(x.hash_codigo)}">${esc(x.hash_codigo.slice(0, 12))}…</span>` }], r.validadores_detalhe, { vazioTxt: 'Esta regra não tem validador no código.' })}
        <p class="muted small">Comprovação do validador: ${esc(vt.comprovacao.casos)} caso(s) mantido(s) pelo desenvolvimento${vt.comprovacao.fonte ? ' · referência: ' + esc(vt.comprovacao.fonte) : ''}.</p></div></details>
      ${vt.habilitada && r.situacao === 'aprovada' ? `<details class="secao-recolhivel" id="g-reexecutar" ${cat === 'pendente' ? 'open' : ''}><summary><span>Executar a verificação novamente</span><span class="sum-sub">ação secundária · ${vt.execucoes} execução(ões) registrada(s)</span></summary>
        <div class="secao-corpo"><p class="muted small">Normalmente não é necessário: a verificação roda sozinha após a aprovação. Use depois de uma atualização da aplicação, quando a verificação anterior deixa de valer.</p>
        <div class="form-grid">${AUT() ? QUEM('Quem executa') : '<div class="field"><label>Nome de quem executa (declarado) *</label><input type="text" name="executado_por" maxlength="120" autocomplete="off"></div>'}</div>
        <div class="row"><button class="btn" id="g-validar">Executar a verificação</button></div></div></details>` : (r.perfil_permite_aprovar === false && r.situacao === 'aprovada' ? SEM_APROVACAO : '')}
      <p class="muted small">${esc(r.aviso_qa)}</p>`;
    const bt = body.querySelector('#g-validar');
    if (bt) bt.onclick = async () => {
      const nome = AUT() ? '' : body.querySelector('[name=executado_por]').value.trim();
      if (!AUT() && !nome) return toast('Informe o nome de quem está executando a verificação.', 'err');
      bt.disabled = true;
      try {
        const res = await api(`/governanca/regras/${r.id}/validacao-tecnica`, { method: 'POST', body: { executado_por: nome } });
        recarregar('tecnica');
        dialogoResultado(r.codigo, res, false);
      } catch (e) { toast(e.message, 'err'); bt.disabled = false; }
    };
  };

  abas(view.querySelector('#g-abas'), [
    { id: 'resumo', t: 'Resumo', render: () => `${ajuda('O que a regra diz, em texto: descrição, justificativa e exemplos. É o conteúdo que os responsáveis aprovam.')}
        <div class="form-grid">${campo('Descrição', r.descricao)}${campo('Justificativa técnica', r.justificativa)}${campo('Evidências registradas no cadastro', r.evidencias)}
          ${campo('Exemplo conforme', r.exemplo_conforme, true)}${campo('Exemplo não conforme', r.exemplo_nao_conforme, true)}</div>
        <div class="kv"><div><span>Origem</span><b>${esc(ORIGEM_ROT[r.origem] || r.origem)}</b></div><div><span>Tecnologia</span><b>${esc(r.tecnologia)}</b> <span class="muted small">(derivada do critério)</span></div>
          <div><span>Categoria</span><b>${esc(rotulo(r.categoria))}</b></div><div><span>Severidade</span>${badge(r.severidade)}</div>
          <div><span>Agente</span><b>${esc(r.agente)}</b></div><div><span>Cadastrada em</span><b>${quando(r.criado_em)}</b> <span class="muted small">${esc(r.criado_por)}</span></div></div>` },
    { id: 'criterio', t: 'Critério', render: () => ajuda('O que o QA executa de fato: o tipo de verificação e os parâmetros. Se o texto do Resumo e o critério disserem coisas diferentes, vale o critério — e a verificação automática acusa a contradição.')
        + `<div class="callout callout-info" id="g-metodo-explicacao"><div><b>Método de verificação: ${esc(r.metodo_rotulo)}.</b> ${esc(r.metodo_explicacao)} <a href="#/como-funciona">Como funcionam os três métodos</a></div></div>` + blocoCriterio(r.criterio) },
    { id: 'fontes', t: 'Fontes e apontamentos', n: r.fontes.length, render: () => `${ajuda('De onde a regra vem (documento e seção) e o que a auditoria técnica apontou sobre ela. Serve de evidência para quem avalia; não é decisão.')}
        <div class="callout callout-info"><div>${esc(at.aviso)}</div></div>
        <p><b>${esc(r.correspondencia_rotulo)}.</b> ${esc(at.nota)}</p>
        ${at.limitacao_do_validador ? `<p><b>Validador:</b> ${esc(at.limitacao_do_validador)}</p>` : ''}
        ${at.recomendacao_tecnica ? `<p class="muted small">Recomendação técnica da auditoria (opinião, não é decisão): ${esc(at.recomendacao_tecnica)}</p>` : ''}
        <h3>Fonte documental</h3>
        ${tabela([{ t: 'Documento', r: x => esc(x.fonte.replace(/^DocAgente:/, '')) }, { t: 'Seção', r: x => esc(x.secao) },
          { t: 'Correspondência', r: x => x.correspondencia === 'não verificada' ? badge('nao_verificado', 'Não verificada') : bCor(x.correspondencia) },
          { t: 'Quem registrou', r: x => `${esc(x.registro)}<div class="muted small">${esc(x.conferencia)}</div>` }], r.fontes, { vazioTxt: 'Nenhuma fonte documental identificada para esta regra.' })}
        <p class="muted small">Só o nome do documento e a seção são exibidos; o conteúdo dos documentos não é reproduzido aqui.</p>` },
    { id: 'divergencias', t: 'Divergências', n: (r.conflitos.length + r.revisoes_pendentes_detalhe.length) || undefined, render: abaDivergencias },
    { id: 'avaliacao', t: 'Avaliação', n: r.avaliacoes.length || undefined, render: abaAvaliacao },
    { id: 'tecnica', t: 'Aplicação no QA', render: abaTecnica },
    { id: 'historico', t: 'Histórico', n: r.historico.length, render: () => `${ajuda('Todas as versões, propostas, decisões e validações da regra, com quem fez e quando. Nada é apagado nem reescrito.')}
        <p class="muted small">Do mais recente para o mais antigo.</p>
        <div class="timeline">${r.historico.slice().reverse().map(h => `<div class="timeline-item"><b>v${esc(h.versao)} · ${esc(EVENTO_ROT[h.evento] || h.evento)}</b>
          <span class="muted">${quando(h.quando)} · ${esc(h.registrado_por)}</span><div>${esc(h.motivo)}</div>
          <div class="muted small mono" title="${esc(h.hash_evento)}">hash ${esc(h.hash_evento.slice(0, 16))}…</div></div>`).join('')}</div>` },
  ], aba);
}

const PERFIL_ROT = { senior: 'Sênior', gestor_governanca: 'Gestor de Governança', administrador: 'Administrador', analista: 'Analista' };

// Comparação objetiva entre dois conteúdos, campo a campo. Título, descrição, critério e exemplos vêm destacados.
function comparacao(difs, rotAtual, rotNovo) {
  if (!difs.length) return '<p class="muted small">Nenhuma diferença em relação ao conteúdo vigente.</p>';
  return tabela([{ t: 'Campo', r: d => `<b>${esc(d.rotulo || d.campo)}</b>${d.destaque ? ' <span class="badge b-parcial" title="Muda o que a regra diz ou o que o QA executa">atenção</span>' : ''}` },
    { t: rotAtual, r: d => `<div class="gov-celula gov-antes">${esc(texto(d.atual)) || '<span class="muted">vazio</span>'}</div>` },
    { t: rotNovo, r: d => `<div class="gov-celula gov-depois">${esc(texto(d.proposto)) || '<span class="muted">vazio</span>'}</div>` }], difs);
}

// Quem aprova a própria proposta confirma de forma explícita. Sem autenticação (nome digitado), a tela não sabe quem é o
// autor: oferece a confirmação e o servidor exige quando os nomes coincidem.
const blocoAutoaprovacao = (propria, oque = 'proposta') => (propria || !AUT()) ? `<label class="check-label confirma-auto"><input type="checkbox" name="confirmo_auto">
    <span>${propria ? `<b>Esta ${oque} é sua.</b> Confirmo que estou aprovando a minha própria ${oque}; isso fica registrado no histórico.`
      : `Sou o autor desta ${oque} e confirmo a aprovação da minha própria ${oque} (marque só se for o caso; fica registrado no histórico).`}</span></label>` : '';

// Resultado conclusivo depois de aprovar (ou de reexecutar a verificação): o que aconteceu, por quê, próxima ação e de quem ela é.
function dialogoResultado(codigo, vt, aprovacao = true, autoaprovacao = false) {
  const cat = vt.categoria || (vt.ativa_no_qa ? 'ativa' : 'pendente');
  modal({ titulo: `${codigo}: ${vt.titulo || 'resultado da verificação'}`, largura: 640, corpo: `
      <div class="estado-regra estado-${CAT_CLS[cat] || 'nao_verificado'}" id="g-resultado" data-categoria="${esc(cat)}">
        <div><span class="faceta-rot">Resultado</span><div class="estado-rot">${badge(CAT_CLS[cat] || 'nao_verificado', vt.titulo || cat)}</div></div>
        <div class="estado-txt">${aprovacao ? `<div>A aprovação foi registrada${autoaprovacao ? ' (aprovada pelo próprio autor da proposta)' : ''}.</div>` : ''}
          ${vt.motivo && cat !== 'pendente' ? `<div><b>Motivo:</b> ${esc(vt.motivo)}</div>` : ''}
          <div><b>Próxima ação:</b> ${esc(vt.proxima_acao || '—')}</div>
          ${vt.responsavel ? `<div><b>Responsável:</b> ${esc(vt.responsavel)}</div>` : ''}
          ${cat !== 'ativa' && !vt.acao_do_aprovador ? '<div><b>Nenhuma ação sua é necessária.</b></div>' : ''}</div>
      </div>
      ${vt.limitacao ? `<div class="callout callout-info"><div><b>Limitação conhecida deste critério.</b> ${esc(vt.limitacao)}</div></div>` : ''}
      ${(vt.verificacoes || []).length ? tabela([{ t: 'Verificação feita pela aplicação', r: x => esc(x.etapa) }, { t: 'Itens', k: 'itens', cls: 'right' }, { t: 'Resultado', r: x => x.ok ? badge('ok', 'Passou') : badge('erro', 'Falhou') }], vt.verificacoes) : ''}
      <p class="muted small">As evidências ficam na aba Aplicação no QA e no Histórico da regra.</p>`, acoes: [{ texto: 'Fechar', classe: 'btn-primary' }] });
}

const mensagemPosAprovacao = (res) => dialogoResultado(res.codigo, res.validacao_tecnica || {}, true, !!res.autoaprovacao);

function decidirRevisao(r, rv, decisao, aoConcluir) {
  const aprovar = decisao === 'aprovar';
  if (!rv) return toast('Proposta não encontrada. Recarregue a ficha.', 'err');
  if (aprovar && rv.desatualizada) return toast(`Proposta desatualizada: criada sobre a versão ${rv.versao_base}; a regra está na versão ${rv.versao_atual}. Reapresente a proposta sobre a versão atual.`, 'err');
  modal({
    titulo: `${r.codigo}: ${aprovar ? 'aprovar a proposta de alteração' : 'rejeitar a proposta de alteração'}`, largura: aprovar ? 920 : 640,
    corpo: `${aprovar ? `<p class="small"><b>Confira a comparação antes de aprovar.</b> Proposta de ${esc(rv.registrada_por)}, criada sobre a versão ${esc(rv.versao_base)} (a versão atual).</p>
        ${comparacao(rv.diferencas, `Conteúdo vigente (versão ${rv.versao_atual})`, 'Conteúdo proposto')}
        <div class="callout callout-warn"><div>Aprovar aplica o conteúdo proposto como <b>nova versão aprovada</b>. Em seguida a aplicação faz a <b>verificação automática</b> (não exige nada de você) e informa o resultado:
        ativa no QA, aguardando adequação da aplicação ou falha — caso em que a regra fica aprovada mas não gera não conformidades${r.versao_em_execucao ? `, e o QA continua usando a versão ${esc(r.versao_em_execucao.versao)}` : ''}. A versão anterior fica no histórico.</div></div>
        ${blocoAutoaprovacao(rv.propria)}` : ''}
      <div class="form-grid">${AUT() ? QUEM('Quem avalia') : '<div class="field"><label>Nome de quem avalia (declarado) *</label><input type="text" name="declarado_por" maxlength="120" autocomplete="off"></div>'}
        <div class="field full"><label>${aprovar ? 'Justificativa da decisão *' : 'Observação da decisão *'}</label><textarea name="observacao" maxlength="4000"></textarea></div></div>
      <p class="muted small">${AUT() ? 'A decisão é registrada com a sua conta autenticada, o seu perfil, a data e a versão.' : 'Aprovação declarada: o nome é informado manualmente, sem autenticação.'}</p>`,
    acoes: [{ texto: 'Cancelar' }, {
      texto: aprovar ? 'Aprovar proposta' : 'Rejeitar proposta', classe: aprovar ? 'btn-success' : 'btn-primary',
      onClick: async (el) => {
        const nome = AUT() ? '' : el.querySelector('[name=declarado_por]').value.trim(), obs = el.querySelector('[name=observacao]').value.trim();
        if ((!AUT() && !nome) || !obs) throw new Error(AUT() ? 'Informe a justificativa da decisão.' : 'Informe o nome e a justificativa da decisão.');
        const confirmo = !!el.querySelector('[name=confirmo_auto]')?.checked;
        if (aprovar && rv.propria && !confirmo) throw new Error('Esta proposta é sua: marque a confirmação para aprovar a própria proposta.');
        const res = await api(`/governanca/regras/${r.id}/revisoes/${rv.id}/avaliacao`, { method: 'POST',
          body: { decisao, declarado_por: nome, observacao: obs, confirmo_autoaprovacao: confirmo, hash_vigente: aprovar ? r.hash_conteudo : '' } });
        aoConcluir();
        if (aprovar) mensagemPosAprovacao(res); else toast(`${res.codigo}: proposta rejeitada; a regra não mudou.`, 'ok');
      },
    }],
  });
}

// Há mais de uma coisa que pode ser aprovada: a versão já cadastrada e/ou propostas de alteração. Nada é presumido.
function escolherAprovacao(r, propostas, versaoPendente, recarregar) {
  const m = modal({ titulo: `${r.codigo}: o que você quer aprovar?`, largura: 680, corpo: `
      <p class="small">Esta regra tem mais de um conteúdo aguardando decisão. Escolha um; os demais continuam como estão.</p>
      <div class="gov-linhas">
        ${versaoPendente ? `<button type="button" class="btn" data-escolha="versao">Aprovar a versão atual (v${esc(r.versao)}) — <span class="muted">${esc(r.titulo)}</span></button>` : ''}
        ${propostas.map(p => `<button type="button" class="btn" data-escolha="${esc(p.id)}">Aprovar a proposta de ${esc(p.registrada_por)}${p.propria ? ' (sua)' : ''} — <span class="muted">${esc((p.diferencas.find(d => d.campo === 'titulo') || {}).proposto || p.motivo).slice(0, 90)}</span></button>`).join('')}
      </div>`, acoes: [{ texto: 'Fechar' }] });
  m.el.querySelectorAll('[data-escolha]').forEach(b => b.onclick = () => {
    const e = b.dataset.escolha;
    if (e === 'versao') aprovarVersao(r, () => recarregar('tecnica'));
    else decidirRevisao(r, propostas.find(p => p.id === e), 'aprovar', () => recarregar('tecnica'));
  });
}

// Aprovação da versão já cadastrada (sem proposta pendente): mostra o que está sendo aprovado e pede a confirmação.
function aprovarVersao(r, aoConcluir, pre = {}) {
  const av = r.avaliacao;
  const conteudo = [['Título', r.titulo], ['Descrição', r.descricao], ['Critério e parâmetros', texto(r.verificacao)], ['Exemplo conforme', r.exemplo_conforme], ['Exemplo não conforme', r.exemplo_nao_conforme]];
  modal({
    titulo: `${r.codigo}: aprovar a versão ${av.versao_a_avaliar}`, largura: 820,
    corpo: `<p class="small"><b>Conteúdo que será aprovado</b> (versão ${esc(av.versao_a_avaliar)}):</p>
      ${tabela([{ t: 'Campo', r: ([k]) => `<b>${esc(k)}</b>` }, { t: 'Conteúdo', r: ([, val]) => `<div class="gov-celula">${esc(val) || '<span class="muted">vazio</span>'}</div>` }], conteudo)}
      <div class="callout callout-warn"><div>Aprovar confirma este conteúdo. Em seguida a aplicação faz a <b>verificação automática</b> (não exige nada de você) e informa o resultado: ativa no QA, aguardando adequação da aplicação ou falha.</div></div>
      ${blocoAutoaprovacao(av.autoaprovacao, 'versão')}
      <div class="form-grid">${AUT() ? QUEM('Quem aprova') : `<div class="field"><label>Nome de quem aprova (declarado) *</label><input type="text" name="declarado_por" maxlength="120" autocomplete="off" value="${esc(pre.nome || '')}"></div>`}
        <div class="field full"><label>Justificativa <span class="muted">(opcional)</span></label><textarea name="observacao" maxlength="4000">${esc(pre.obs || '')}</textarea></div></div>`,
    acoes: [{ texto: 'Cancelar' }, { texto: 'Aprovar regra', classe: 'btn-success', onClick: async (el) => {
      const nome = AUT() ? '' : el.querySelector('[name=declarado_por]').value.trim();
      if (!AUT() && !nome) throw new Error('Informe o nome de quem está aprovando.');
      const confirmo = !!el.querySelector('[name=confirmo_auto]')?.checked;
      if (av.autoaprovacao && !confirmo) throw new Error('Você é o autor desta versão: marque a confirmação para aprovar.');
      const res = await api(`/governanca/regras/${r.id}/avaliacao`, { method: 'POST', body: { decisao: 'aprovar', declarado_por: nome,
        observacao: el.querySelector('[name=observacao]').value.trim(), hash_conteudo: av.hash_a_avaliar, confirmo_autoaprovacao: confirmo } });
      aoConcluir();
      mensagemPosAprovacao(res);
    } }],
  });
}

// ================================================================== COMO FUNCIONA
// Página didática: fluxo desenhado, um exemplo real (nomenclatura de Views) e as responsabilidades de cada perfil.
// As permissões mostradas são as que o servidor aplica (seguranca/politica.py); a tela só descreve.
const PAPEIS = [
  { id: 'administrador', nome: 'Administrador', faz: ['Administra a ferramenta: configurações, manutenção, controle de acesso e auditoria', 'Consulta o catálogo', 'Cadastra regras e propõe alterações'], nao: 'Não aprova, não rejeita, não devolve e não valida regras' },
  { id: 'senior', nome: 'Sênior', faz: ['Consulta, cadastra e propõe alterações', 'Avalia: aprova, rejeita ou devolve para ajuste', 'Consulta as evidências da aplicação no QA e o histórico'], nao: 'Sem poderes administrativos' },
  { id: 'gestor_governanca', nome: 'Gestor de Governança', faz: ['Consulta, cadastra e propõe alterações', 'Avalia: aprova, rejeita ou devolve para ajuste', 'Consulta as evidências da aplicação no QA e o histórico'], nao: 'Sem poderes administrativos' },
  { id: 'analista', nome: 'Analista', faz: ['Consulta o catálogo, as fichas e o histórico', 'Envia arquivos e executa análises do QA'], nao: 'Não cadastra, não propõe e não avalia regras' },
];

function desenhoDoFluxo() {
  const caixa = (x, y, w, h, cls, linhas) => `<g class="cf-caixa ${cls}"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="10"/>
    ${linhas.map((t, i) => `<text x="${x + w / 2}" y="${y + h / 2 + (i - (linhas.length - 1) / 2) * 17 + 5}" text-anchor="middle" class="${i ? 'cf-sub' : 'cf-tit'}">${esc(t)}</text>`).join('')}</g>`;
  const seta = (d, cls = '') => `<path d="${d}" class="cf-seta ${cls}" marker-end="url(#cf-ponta)"/>`;
  const rot = (x, y, t, ancora = 'start') => `<text x="${x}" y="${y}" text-anchor="${ancora}" class="cf-rot">${esc(t)}</text>`;
  const X = [10, 208, 406, 604, 802], W = 188, Y = 36, H = 66;
  return `<div class="cf-desenho" role="img" aria-label="Fluxo: cadastro ou alteração, avaliação, aprovação, verificação automática e regra ativa no QA, com os caminhos de devolução, rejeição, adequação da aplicação e falha na verificação automática">
    <svg viewBox="0 0 1000 322" xmlns="http://www.w3.org/2000/svg" focusable="false">
      <defs><marker id="cf-ponta" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" class="cf-ponta"/></marker></defs>
      ${caixa(X[0], Y, W, H, 'cf-etapa', ['1 · Cadastro ou alteração', 'Sênior, Gestor ou Administrador'])}
      ${caixa(X[1], Y, W, H, 'cf-etapa', ['2 · Avaliação', 'Sênior ou Gestor confere'])}
      ${caixa(X[2], Y, W, H, 'cf-etapa', ['3 · Aprovação', 'uma pessoa basta'])}
      ${caixa(X[3], Y, W, H, 'cf-etapa', ['4 · Verificação automática', 'feita pela aplicação'])}
      ${caixa(X[4], Y, W, H, 'cf-ok', ['5 · Regra ativa no QA', 'nas próximas análises'])}
      ${[0, 1, 2, 3].map(i => seta(`M${X[i] + W} ${Y + H / 2}H${X[i + 1] - 3}`)).join('')}
      ${caixa(96, 196, 196, 82, 'cf-volta', ['Devolvida para ajuste', 'continua pendente;', 'volta ao cadastro'])}
      ${caixa(306, 196, 176, 82, 'cf-fim', ['Rejeitada', 'não será adotada;', 'sai do QA'])}
      ${seta(`M${X[1] + 70} ${Y + H}V193`, 'cf-alt')}${rot(X[1] + 62, 150, 'precisa de ajuste', 'end')}
      ${seta(`M${X[1] + 150} ${Y + H}C${X[1] + 150} 150 394 150 394 193`, 'cf-alt')}${rot(398, 150, 'não aceita')}
      ${seta(`M96 237H56V${Y + H + 3}`, 'cf-alt')}
      ${caixa(520, 196, 212, 82, 'cf-espera', ['Aguardando a aplicação', 'aprovada; nenhuma ação', 'do aprovador'])}
      ${caixa(748, 196, 212, 82, 'cf-espera', ['Falha na verificação', 'aprovada, fora do QA;', 'versão anterior segue ativa'])}
      ${seta(`M${X[3] + 50} ${Y + H}C${X[3] + 50} 150 626 150 626 193`, 'cf-alt')}${rot(630, 150, 'validador não comprovado', 'end')}
      ${seta(`M${X[3] + 140} ${Y + H}C${X[3] + 140} 150 854 150 854 193`, 'cf-alt')}${rot(826, 140, 'parâmetro ou exemplo')}
    </svg></div>`;
}

export async function renderComoFunciona(view, _partes, vivo) {
  const est = await api('/governanca/estado').catch(() => ({}));
  if (!vivo()) return;
  const meu = AUT() ? sessao.perfil : '';
  const cartao = (tit, txt) => `<div class="cf-cartao"><b>${esc(tit)}</b><p>${txt}</p></div>`;
  const passo = (n, tit, txt) => `<li><span class="cf-n">${n}</span><div><b>${esc(tit)}</b><div class="small">${txt}</div></div></li>`;
  view.innerHTML = `${navPadroes('como-funciona')}
    <div class="card"><div class="card-head"><div><h2>Como funcionam os Padrões e Regras</h2>
      <p class="card-sub">O catálogo guarda os padrões técnicos da equipe. Uma regra só gera <b>não conformidade</b> no QA depois de <b>aprovada</b> por um responsável e <b>verificada pela aplicação</b>.</p></div>
      <a class="btn" href="#/padroes">Abrir o Catálogo de Regras</a></div>
      ${desenhoDoFluxo()}
      <p class="muted small">Uma única aprovação é suficiente: do Sênior ou de um Gestor de Governança. Não há votação nem aprovação complementar. Quem aprova a própria proposta confirma isso na tela, e o histórico registra.</p>
    </div>

    <div class="section"><div class="section-head"><div><div class="section-kicker">Exemplo prático</div><h2>Nomenclatura de Views Oracle: de prefixo para sufixo</h2>
      <p>O padrão desejado: o nome de toda view termina com <code>_VW</code>.</p></div></div>
      <div class="card"><ol class="cf-passos">
        ${passo(1, 'Alteração proposta', 'Na ficha da regra, <b>Propor alteração</b>: título "Sufixo _VW para views", critério <span class="mono">nomenclatura · VIEW · ^[A-Z0-9_]+_VW$</span> e os exemplos em SQL. A regra em vigor não muda enquanto a proposta está pendente.')}
        ${passo(2, 'Comparação e aprovação', 'O responsável abre <b>Aprovar regra</b>, confere lado a lado o conteúdo vigente e o proposto (título, descrição, critério e exemplos) e aprova com a justificativa.')}
        ${passo(3, 'Verificação automática', 'A aplicação confere os parâmetros da versão aprovada, comprova o validador com os casos que ela mesma mantém e usa os exemplos da regra como conferência. Conformes: <code>CREATE VIEW SSBI_MATRICULA_CURSO_VW AS ...</code> e <code>CREATE VIEW MATRICULA_CURSO_VW AS ...</code>. Não conformes: <code>CREATE VIEW MATRICULA_CURSO AS ...</code> e <code>CREATE VIEW VW_MATRICULA_CURSO AS ...</code>. Ninguém precisa escrever teste.')}
        ${passo(4, 'Regra ativa no QA', 'Nas próximas análises, uma view <code>VW_TURMAS</code> aparece como <b>não conformidade</b>, com o código e a versão da regra. Análises anteriores não são alteradas.')}
      </ol>
      <div class="callout callout-warn"><div><b>E se texto e critério se contradisserem?</b> Se a regra disser "sufixo _VW" no exemplo, mas o critério continuar exigindo prefixo <code>VW_</code>, o exemplo conforme falha no teste: a validação <b>reprova</b>, a regra não entra no QA e a tela diz qual exemplo falhou.</div></div></div>
    </div>

    <div class="section" id="cf-metodos"><div class="section-head"><div><div class="section-kicker">Métodos de verificação</div><h2>Três formas de verificar uma regra</h2>
      <p>O método vem do critério cadastrado e aparece no catálogo e na ficha de cada regra.</p></div></div>
      <div class="cf-grade">
        ${cartao('Determinística', 'A aplicação tem um <b>validador</b> para o critério. O resultado é objetivo: <b>conformidade</b> ou <b>não conformidade</b>, com a evidência (objeto, arquivo e linha). Exemplo: nome de view termina com <code>_VW</code>.')}
        ${cartao('Contextual com IA', 'Não há validador: a regra traz uma <b>orientação</b> do que observar. A IA lê os arquivos da análise e aponta <b>riscos potenciais</b> ou <b>recomendações</b>, com o trecho do arquivo. Uma pessoa confirma. Nunca gera não conformidade. Exemplo: uso de <code>SELECT DISTINCT</code> para esconder duplicidade.')}
        ${cartao('Híbrida', 'O <b>validador decide</b> conformidade e não conformidade. A IA <b>só complementa</b> com riscos potenciais, seguindo a orientação da regra, e não altera o resultado do validador.')}
      </div>
      <div class="callout callout-info"><div><b>Não conformidade comprovada × risco potencial.</b> <b>Não conformidade</b>: vem do validador de uma regra aprovada; é um fato verificado, com evidência, e entra na nota de conformidade.
        <b>Risco potencial</b> (ou recomendação): vem da análise contextual; é classificado como fato, inferência ou hipótese, fica em aba separada, <b>não reprova</b> nada e não entra na nota. Se a IA não aponta nada, isso <b>não confirma conformidade</b>.</div></div>
      <div class="callout callout-warn"><div><b>Sem IA, o critério contextual não é avaliado.</b> Quando a análise é executada sem IA, ou a IA está desabilitada ou indisponível, a execução mostra os critérios contextuais como <b>não avaliados</b>, com o motivo. Neste ambiente a IA só funciona com o provedor <b>simulado</b> (sem modelo de IA).</div></div>
    </div>

    <div class="section"><div class="section-head"><div><div class="section-kicker">Perguntas frequentes</div><h2>O que acontece em cada situação</h2></div></div>
      <div class="cf-grade">
        ${cartao('Aprovação × verificação automática', 'A <b>aprovação</b> é a decisão de uma pessoa sobre o padrão. A <b>verificação automática</b> é da aplicação: ela prova que consegue verificar o que foi aprovado. Quem aprova <b>não cadastra evidência nem caso de teste</b>.')}
        ${cartao('Quando a regra começa a valer', 'Logo depois de aprovada, se a verificação automática passar. Vale para as <b>próximas</b> análises, sem reiniciar nada. O estado da ficha passa a "Aprovada e ativa no QA".')}
        ${cartao('Aguardando adequação da aplicação', 'Acontece quando a aplicação ainda não comprova o validador daquele critério. A regra fica <b>aprovada</b>, fora do QA, e a tela informa que a pendência é do desenvolvimento: <b>nenhuma ação do aprovador é necessária</b>.')}
        ${cartao('Falha na verificação automática', 'Acontece quando um parâmetro da regra é inválido ou um exemplo contradiz o critério. A regra fica aprovada, fora do QA; se havia uma versão anterior ativa, ela continua valendo. Corrige-se numa nova proposta.')}
        ${cartao('Versionamento', 'Toda alteração gera uma versão nova; as anteriores ficam no histórico. Uma proposta escrita sobre uma versão que já mudou fica <b>desatualizada</b> e não pode ser aprovada: é preciso reapresentá-la.')}
        ${cartao('Evidências e histórico', 'Na ficha: <b>Fontes e apontamentos</b> (de onde a regra vem), <b>Aplicação no QA</b> (o que a aplicação verificou, com o mecanismo, os parâmetros e a versão do validador) e <b>Histórico</b> (quem fez o quê, quando e em qual versão).')}
        ${cartao('Recomendação × não conformidade', '<b>Recomendação</b>: regra ainda não oficial ou verificação técnica — orienta, não reprova. <b>Não conformidade</b>: só de regra aprovada e ativa no QA, com a versão registrada no resultado.')}
        ${cartao('Testar critério (opcional)', 'No cadastro e em <b>Propor alteração</b>, o botão <b>Testar critério</b> confere os parâmetros, roda os exemplos em SQL e mostra o que seria apontado num trecho que você colar. <b>Nada é gravado</b> e não é etapa obrigatória.')}
        ${cartao('Onde consultar as evidências', 'Na ficha, aba <b>Aplicação no QA</b>: situação, motivo, parâmetros conferidos, casos executados, versão da regra e do validador. Em cada execução do QA: as regras utilizadas, as não utilizadas e, na aba <b>Análise contextual</b>, os critérios avaliados e não avaliados.')}
        ${cartao('Disponível, indisponível ou não aplicável', '<b>Disponível</b>: aprovada e verificada — entra nas próximas análises. <b>Indisponível</b>: pendente, rejeitada, aguardando a aplicação ou com falha na verificação; a ficha diz o motivo e de quem é a próxima ação. <b>Não aplicável</b>: disponível, mas a análise não tem o tipo de arquivo ou de objeto que a regra examina.')}
        ${cartao('Objetos novos e já existentes', 'As regras do Padrão de Nomenclatura valem só para <b>objetos novos</b>. A aplicação não presume: em <b>Nova análise</b>, quem executa declara, por arquivo, se os objetos são novos ou já existiam (com exceções por objeto). Sem declaração, o resultado é <b>aplicabilidade indeterminada</b>, nunca não conformidade.')}
        ${cartao('O que o resultado da análise mostra', 'Cada execução lista as regras utilizadas, com a versão, e as <b>não utilizadas</b>, com o motivo. Assim fica claro por que uma regra aprovada gerou, ou não, apontamentos.')}
      </div>
    </div>

    <div class="section"><div class="section-head"><div><div class="section-kicker">Responsabilidades</div><h2>Quem faz o quê</h2>
      <p>${AUT() ? `Você está como <b>${esc(PERFIL_ROT[meu] || meu)}</b>${est.perfil_permite_aprovar ? ' e pode aprovar regras' : ' e não aprova regras'}.` : 'Controle de acesso desligado neste ambiente: não há perfis, e a aprovação é declarada (nome digitado).'}</p></div></div>
      <div class="cf-grade cf-papeis">${PAPEIS.map(p => `<div class="cf-cartao ${p.id === meu ? 'cf-meu' : ''}"><b>${esc(p.nome)}</b>${p.id === meu ? ' <span class="badge b-info">seu perfil</span>' : ''}
        ${['senior', 'gestor_governanca'].includes(p.id) ? ' <span class="badge b-ok">aprova regras</span>' : ''}
        <ul class="proc-notas">${p.faz.map(x => `<li>${esc(x)}</li>`).join('')}</ul><p class="muted small">${esc(p.nao)}.</p></div>`).join('')}</div>
      <p class="muted small">As permissões são aplicadas no servidor; a tela apenas deixa de oferecer o que seria recusado.</p>
    </div>`;
}
