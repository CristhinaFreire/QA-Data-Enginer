// Tela inicial (rota #/dashboard): apresentação, indicadores reais e explicação do funcionamento.
// Fontes de dados (todas já existentes, somente leitura): /dashboard, /agentes, /regras, /analises,
// /configuracoes, /nomenclatura/fonte. Nenhum valor é fixo ou simulado; o que não puder ser obtido aparece como indisponível.
import { api, badge, esc, fmtData, pode, store, tabela, toast } from '../core.js?v=2deb5a918a';
import { ETAPAS, ICO, chipTipo, fluxograma, fmtNum, kpi, ligarFluxograma, painel, semDados } from '../componentes.js?v=2deb5a918a';
import { rosca } from '../graficos.js?v=2deb5a918a';
import { estadoIA } from '../explicacoes.js?v=2deb5a918a';

const settled = (p) => p.then(v => ({ ok: true, v }), e => ({ ok: false, e }));

export async function render(view, _p, vivo) {
  const [d, agentes] = await Promise.all([api('/dashboard'), api('/agentes')]);
  const [rRegras, rAnalises, rConfig, rFonte] = await Promise.all([
    settled(api('/regras')), settled(api(`/analises?limite=${Math.max(100, d.analises)}`)),
    settled(api('/configuracoes')), settled(api('/nomenclatura/fonte'))]);
  if (!vivo()) return;

  const rs = d.regras_por_status || {};
  const regras = rRegras.ok ? rRegras.v : null;
  const analises = rAnalises.ok ? rAnalises.v : null;
  const cfg = rConfig.ok ? rConfig.v : null;
  const pendDoc = rFonte.ok ? rFonte.v.pendencias.length : null;
  const ordemReal = agentes.map(a => a.nome);
  const ordemDoc = ETAPAS.filter(e => e.n).map(e => e.id);
  const ordemConfere = ordemReal.join() === ordemDoc.join();
  const projetoAtual = store.get('projeto', 0) || d.ultimas_analises[0]?.projeto_id || 0;

  // Início como painel operacional. Explicações extensas ficam em "Como a plataforma funciona", recolhidas (nada removido).
  const sobre = (id, titulo, sub, corpo, extra = '') => `<details class="secao-recolhivel sobre-item" id="${id}">
      <summary><span>${titulo}</span><span class="sum-sub">${sub}</span></summary><div class="secao-corpo">${extra}${corpo}</div></details>`;
  view.innerHTML = `
    ${hero(d, cfg, projetoAtual)}
    <nav class="page-nav" aria-label="Seções desta página">
      ${[['sec-indicadores', 'Indicadores'], ['sec-fluxo', 'Fluxo de processamento'], ['sec-sobre', 'Como a plataforma funciona']]
        .map(([id, t]) => `<button type="button" data-ir="${id}">${t}</button>`).join('')}
    </nav>

    <section class="section" id="sec-indicadores" aria-labelledby="t-ind">
      <div class="section-head"><div><h2 id="t-ind">Indicadores</h2>
        <p>Números lidos do banco desta instalação no momento em que a página foi aberta.</p></div></div>
      ${indicadores(d, regras, analises)}
      <div class="grid grid-home mt-16">
        ${painel('Resultado das últimas análises', resultados(d.achados_ultimas_analises), { sub: 'Achados da última análise de cada projeto, por classificação',
          nota: 'Distribuição dos achados. Não é o ICT nem um índice oficial de qualidade.' })}
        <section class="card painel"><div class="painel-head painel-head-acao"><div><h3>Últimas análises</h3><p class="painel-sub">As seis execuções mais recentes. Selecione uma linha para abrir o resultado.</p></div>
          <a class="btn btn-sm" href="#/historico">Histórico completo</a></div>
          <div id="ultimas"></div></section>
      </div>
    </section>

    <section class="section" id="sec-fluxo" aria-labelledby="t-fluxo">
      <div class="section-head"><div><h2 id="t-fluxo">Fluxo de processamento</h2>
        <p>Ordem real do orquestrador. Selecione uma etapa para ver entradas, saídas, dependências e limitações. Fluxo conceitual, não monitor em tempo real.</p></div></div>
      ${ordemConfere ? '' : `<div class="callout callout-warn"><div>A ordem informada pela API (${esc(ordemReal.join(' → '))}) difere da representada aqui. Considere a ordem da API.</div></div>`}
      <div class="card" id="fluxo-card">${fluxograma('fx')}
        <div class="row mt-12">${chipTipo('det')}<span class="small muted">Código Python, parsers e regras</span>
          <span class="chip chip-ia">IA opcional</span><span class="small muted">Só no Contexto, quando habilitada e autorizada</span>
          <span class="chip chip-io">Entrada / saída</span><span class="small muted">Não são agentes</span></div>
      </div>
    </section>

    <section class="section" id="sec-sobre" aria-labelledby="t-sobre">
      <div class="section-head"><div><h2 id="t-sobre">Como a plataforma funciona</h2>
        <p>Referência para consulta. Abra apenas o tema de interesse. Inteligência artificial e integrações ficam em
          <a href="#/configuracoes">Configurações</a>, junto com a situação desta instalação.</p></div></div>
      <div class="sobre-lista">
        ${sobre('sec-porque', 'Por que usar', 'benefícios para a Equipe', `<p class="m-0 mb-10">Os artefatos do projeto passam por sete etapas especializadas que extraem a estrutura, aplicam verificações e produzem a documentação
          no padrão da aplicação. Tudo fica rastreável: cada achado aponta objeto, arquivo, linha e a versão da regra usada.</p>
          <div class="benefit">${ICO.check}<span><b>Padroniza a revisão</b> de DDL, PL/SQL e exports ETL com as mesmas verificações para todos os projetos.</span></div>
          <div class="benefit">${ICO.check}<span><b>Documenta junto com a análise</b>: Word no padrão da aplicação, sem redigir do zero.</span></div>
          <div class="benefit">${ICO.check}<span><b>Separa o comprovado do inconclusivo</b>: o que falta para verificar fica explícito.</span></div>`)}
        ${sobre('sec-agentes', 'As sete etapas', 'módulos de processamento, quase todos determinísticos', `<div class="agent-cards">${ETAPAS.filter(e => e.n).map(cardAgente).join('')}</div>
          <p class="muted small mt-10">Os agentes não são sete modelos de inteligência artificial: são módulos executados em sequência pelo orquestrador.</p>`)}
        ${sobre('sec-jornada', 'Passo a passo da análise', 'do projeto à decisão', `<div class="steps">
          ${passo('Crie ou selecione um projeto', 'Tela Projetos. O projeto agrupa artefatos e análises.')}
          ${passo('Envie os artefatos', 'Tela Upload: SQL/DDL/PL-SQL, export ETL, documentos, planilhas, CSV ou ZIP.')}
          ${passo('Extração e organização', 'No envio, cada arquivo tem o tipo identificado, o original preservado e o conteúdo extraído.')}
          ${passo('Agentes em sequência', 'Ao executar a análise: Ingestão, Contexto, DW, ETL, QA, Documentador e Revisor.')}
          ${passo('Verificações de QA', 'Verificações técnicas e regras ativas do catálogo; no modo conformidade, só regras aprovadas.')}
          ${passo('Achados consolidados', 'Cada achado traz objeto, arquivo, linha, evidência e a versão da regra usada.')}
          ${passo('Documentação produzida', 'Markdown na tela e Word no padrão da aplicação.')}
          ${passo('Consulta e decisão', 'Resultados e pendências para avaliação humana nas telas de QA e Documentação.')}
        </div>
        <div class="callout callout-info mt-14"><div><b>A qualidade da análise depende do que é enviado.</b>&nbsp;Sem SQL/DDL ou XML de ETL não há QA técnico, só análise documental.
          Sem documentação, os objetivos e regras de negócio ficam em branco. O que não puder ser verificado aparece como "não verificado", com o artefato que falta.</div></div>`)}
        ${sobre('sec-dados', 'Dados e armazenamento', `arquivo, memória e banco${cfg ? ` (${esc(cfg.persistencia.tipo)} via SQLAlchemy)` : ''}`, secaoDados())}
        ${sobre('sec-padroes', 'Padrões técnicos e catálogo de regras', 'nenhuma regra vira padrão oficial sem decisão humana', secaoPadroes(rs, regras, pendDoc),
          `<div class="row mb-10"><a class="btn btn-sm" href="#/padroes">${ICO.lista} Abrir Catálogo de Regras</a></div>`)}
      </div>
    </section>`;

  const conta = (v, cls) => v ? `<span class="conta conta-${cls}">${esc(fmtNum(v))}</span>` : '<span class="conta conta-zero">0</span>';
  view.querySelector('#ultimas').innerHTML = tabela([
    { t: 'Análise', r: a => `<span class="lin-titulo quebra">${esc(a.avulsa ? a.titulo : a.projeto)}</span>${a.avulsa ? ' <span class="badge b-info">avulsa</span>' : ''}<span class="lin-sub">Execução #${esc(a.id)} · ${esc(fmtData(a.iniciado_em))}</span>` },
    { t: 'Modo', r: a => badge(a.modo) }, { t: 'Status', r: a => badge(a.status) },
    { t: 'Erros', cls: 'centro', r: a => conta(a.contagem.erro_comprovado, 'erro') }, { t: 'Recomendações', cls: 'centro', r: a => conta(a.contagem.recomendacao, 'rec') },
    { t: 'Não verificados', cls: 'centro', r: a => conta(a.contagem.nao_verificado, 'nv') },
  ], d.ultimas_analises.slice(0, 6), { vazioTxt: 'Nenhuma análise executada ainda.', onRow: a => location.hash = `#/qa?${a.avulsa ? 'avulsos=1' : 'projeto=' + a.projeto_id}&analise=${a.id}` });

  ligarFluxograma(view.querySelector('#fluxo-card'), 'fx');
  view.querySelectorAll('[data-agente]').forEach(b => b.onclick = () => {
    const card = view.querySelector('#fluxo-card');
    card.scrollIntoView({ behavior: 'smooth', block: 'start' });
    const no = card.querySelector(`.flow-node[data-etapa="${b.dataset.agente}"]`);
    if (no.getAttribute('aria-expanded') !== 'true') no.click();
    no.focus({ preventScroll: true });
  });
  view.querySelectorAll('.page-nav [data-ir]').forEach(b => b.onclick = () => {
    const alvo = view.querySelector('#' + b.dataset.ir);
    alvo.scrollIntoView({ behavior: 'smooth', block: 'start' });
    alvo.setAttribute('tabindex', '-1'); alvo.focus({ preventScroll: true });
  });
  (view.querySelector('#btn-exemplo') || {}).onclick = async (ev) => {  // só Administrador (o servidor recusa os demais)
    const b = ev.currentTarget; b.disabled = true;
    try {
      const r = await api('/exemplos/carregar', { method: 'POST' });
      toast(`Projeto de exemplo criado com ${r.arquivos.length} artefatos.`, 'ok');
      location.hash = `#/projetos/${r.projeto_id}`;
    } catch (e) { toast(e.message, 'err'); b.disabled = false; }
  };
}

function hero(d, cfg, projetoAtual) {
  const modo = d.modo_qa_disponivel === 'conformidade'
    ? `${badge('conformidade', 'conformidade disponível')}`
    : `${badge('diagnostico', 'só diagnóstico')}`;
  const iaTxt = !cfg ? badge('nao_verificado', 'indisponível') : estadoIA(cfg).badge;
  const mcpTxt = badge('nao_verificado', 'fora do escopo');
  return `<div class="card hero hero-compacto">
    <div>
      <div class="hero-eyebrow">Equipe Engenharia de Dados · Local</div>
      <h2>Engenharia de Dados | QA Local</h2>
      <p class="hero-lead">Análise técnica, documentação e validação de cargas DW e ETL.</p>
      <div class="hero-actions">
        <a class="btn btn-primary" href="#/projetos">${ICO.projeto} 1. Criar ou selecionar projeto</a>
        <a class="btn" href="#/upload">${ICO.upload} 2. Enviar arquivos</a>
        <a class="btn" href="#/qa">${ICO.play} 3. Executar análise</a>
        <a class="btn" href="#/qa">${ICO.analise} 4. Ler o parecer</a>
        ${pode('administrar') ? `<button class="btn btn-ghost" id="btn-exemplo" title="Cria um projeto com artefatos sintéticos (SQL, export ETL, regras de negócio e CSV fictícios)">${ICO.play} Carregar projeto de exemplo</button>` : ''}
      </div>
      <p class="hero-note">Para uma revisão rápida, siga os quatro passos acima. Catálogo de regras, descoberta, documentação detalhada e configurações ficam em Recursos avançados.</p>
    </div>
    <div class="hero-side">
      <h3>Nesta instalação</h3>
      <div class="status-list">
        <div class="status-item"><span class="k">Modo de QA</span>${modo}</div>
        <div class="status-item"><span class="k">Inteligência artificial</span>${iaTxt}</div>
        <div class="status-item"><span class="k">Consulta ao banco DW</span>${mcpTxt}</div>
      </div>
    </div>
  </div>`;
}

// Rosca dos resultados: as cinco classificações, com quantidade e percentual. É a distribuição dos achados — não é ICT nem índice de qualidade.
const RESULTADOS = [['erro_comprovado', 'Erro técnico comprovado', 'gf-erro'], ['nao_conforme', 'Não conforme oficial', 'gf-nconf'], ['recomendacao', 'Recomendação', 'gf-rec'],
  ['nao_verificado', 'Não verificado', 'gf-nv'], ['conforme', 'Conforme', 'gf-ok']];
const resultados = (c) => RESULTADOS.some(([k]) => (c || {})[k]) ? rosca(RESULTADOS.map(([k, r, cls]) => ({ rotulo: r, valor: c[k] || 0, classe: cls })), { centro: 'achados' })
  : semDados('Nenhuma análise executada ainda.');

function indicadores(d, regras, analises) {
  const rs = d.regras_por_status || {};
  let comPend = null, limPend = '';
  if (analises) {
    comPend = analises.filter(a => a.pendencias_qtd > 0).length;
    if (analises.length < d.analises) limPend = `Calculado sobre ${analises.length} de ${d.analises} análises.`;
  } else limPend = 'Lista de análises indisponível.';
  const inativas = regras ? regras.filter(r => !r.ativa).length : null;
  const ativas = regras ? regras.length - inativas : null;
  return `<div class="kpi-grid">
    ${kpi({ rotulo: 'Projetos cadastrados', valor: d.projetos, detalhe: `${fmtNum(d.artefatos)} artefato(s) · ${fmtNum(d.objetos)} objeto(s)`, href: '#/projetos', icone: ICO.pasta, semDado: '—' })}
    ${kpi({ rotulo: 'Análises executadas', valor: d.analises, detalhe: 'execuções registradas', href: '#/historico', icone: ICO.analise, semDado: '—' })}
    ${kpi({ rotulo: 'Análises com pendências', valor: comPend, detalhe: 'pendências do Revisor', href: '#/historico', icone: ICO.alerta, classe: comPend ? 'k-warn' : '', limite: limPend, semDado: '—',
      dica: 'Análises com ao menos uma pendência registrada pelo Revisor.' })}
    ${kpi({ rotulo: 'Regras em conformidade', valor: d.regras_em_conformidade ?? (rs.aprovada || 0), detalhe: 'em uso pelo QA', href: '#/padroes?qa=em_uso_no_qa', icone: ICO.check, classe: 'k-ok',
      dica: 'Regras aprovadas e validadas por testes, usadas pelo QA como conformidade.' })}
    ${kpi({ rotulo: 'Regras propostas', valor: rs.proposta || 0, detalhe: `${rs.em_revisao || 0} em revisão · ${rs.descontinuada || 0} descontinuada(s)`, href: '#/padroes', icone: ICO.regra })}
    ${kpi({ rotulo: 'Regras inativas', valor: inativas, detalhe: ativas === null ? 'catálogo indisponível' : `${fmtNum(ativas)} ativa(s) no motor de QA`, href: '#/padroes', icone: ICO.pausa, classe: 'k-nv', semDado: '—' })}
  </div>`;
}

const cardAgente = (e) => `<article class="agent-card">
  <div class="agent-card-head"><span class="flow-ico" style="${e.tipo === 'ia' ? 'background:var(--violet-soft);color:var(--violet)' : ''}">${ICO[e.id]}</span>
    <div><div class="agent-num">Agente ${e.n}</div><h3>${esc(e.nome)}</h3></div></div>
  <p>${esc(e.objetivo)} ${esc(e.processamento.split('. ')[0].replace(/\.$/, ''))}.</p>
  <div class="agent-ia"><b>IA:</b> ${esc(e.tipo === 'ia' ? 'opcional, conforme configuração (só complementa a leitura de documentos).' : 'não utilizada.')}</div>
  <div class="agent-meta">${chipTipo(e.tipo)}<span class="spacer"></span><button type="button" class="btn btn-sm" data-agente="${e.id}">Detalhes no fluxo</button></div>
</article>`;

const passo = (t, s) => `<div class="step"><b>${esc(t)}</b><span>${esc(s)}</span></div>`;

function secaoDados() {
  const s = (cls, t) => `<span class="store store-${cls}">${t}</span>`;
  const no = (t, txt, st) => `<div class="data-step"><div class="data-node"><b>${t}</b><span>${txt}</span>${st}</div><div class="flow-arrow" aria-hidden="true">${ICO.seta}</div></div>`;
  return `<div class="card">
    <div class="datamap" role="list" aria-label="Fluxo de dados">
      ${no('Upload', 'Arquivo original enviado ao projeto, guardado sem alteração com hash SHA-256.', s('arquivo', 'Arquivo original'))}
      ${no('Extração', 'Tipo identificado; texto e metadados extraídos (ZIP expandido com limites).', s('banco', 'Banco: artefatos'))}
      ${no('Objetos técnicos', 'Tabelas, views, programas e objetos ETL extraídos pelos parsers.', s('banco', 'Banco: objetos técnicos'))}
      ${no('Análises', 'Catálogo, linhagem e visão documental montados durante a execução; resumo e log gravados ao final.', `${s('memoria', 'Memória')} ${s('banco', 'Banco: análises')}`)}
      ${no('Achados', 'Resultado do QA com evidência, classificação e versão da regra.', s('banco', 'Banco: achados'))}
      ${no('Documentação', 'Markdown gravado na análise; Word gerado na pasta de armazenamento.', s('gerado', 'Documento gerado'))}
    </div>
    <div class="row mt-14">${s('arquivo', 'Arquivo original')}<span class="small muted">pasta de armazenamento (STORAGE_DIR)</span>
      ${s('memoria', 'Memória')}<span class="small muted">existe só durante a análise</span>
      ${s('banco', 'Banco')}<span class="small muted">SQLAlchemy</span>
      ${s('gerado', 'Documento gerado')}<span class="small muted">derivado da análise</span></div>
    <div class="who">
      <div><b>Upload (API)</b><span class="muted">grava o original, o artefato e os objetos técnicos</span></div>
      <div><b>Orquestrador</b><span class="muted">grava a análise: resumo, log dos agentes e regras usadas</span></div>
      <div><b>QA</b><span class="muted">grava os achados</span></div>
      <div><b>Documentador</b><span class="muted">grava o Markdown na análise e o Word no armazenamento</span></div>
      <div><b>Revisor</b><span class="muted">grava as pendências na análise</span></div>
      <div><b>Contexto, DW, ETL</b><span class="muted">trabalham em memória, sem gravar no banco</span></div>
    </div>
    <p class="small muted m-0 mt-12">Também ficam no banco: regras do catálogo e seu histórico de versões, revisões propostas e descobertas de padrões.</p>
  </div>`;
}

function secaoPadroes(rs, regras, pendDoc) {
  const no = (t, txt, humano) => `<div class="lc-step"><div class="lc-node ${humano ? 'human' : ''}"><b>${t}</b><span>${txt}</span></div><div class="flow-arrow" aria-hidden="true">${ICO.seta}</div></div>`;
  const st = (v, l) => `<div class="stat"><div class="v">${v === null || v === undefined ? '—' : esc(v)}</div><div class="l">${esc(l)}</div></div>`;
  const total = regras ? regras.length : Object.values(rs).reduce((a, b) => a + b, 0);
  const inativas = regras ? regras.filter(r => !r.ativa).length : null;
  const revisoes = regras ? regras.reduce((s, r) => s + (r.revisoes_pendentes || 0), 0) : null;
  return `<div class="card">
    <div class="lifecycle" role="list" aria-label="Ciclo de vida de um padrão">
      ${no('Definição técnica', 'A equipe define a prática (ex.: documento de nomenclatura).')}
      ${no('Documentação', 'Texto, exemplos, exceções e pontos ambíguos registrados.')}
      ${no('Proposta de regra', 'Entra no catálogo como proposta; as do padrão de nomenclatura entram inativas.')}
      ${no('Revisão humana', 'Pessoa leva para "em revisão", aceita ou rejeita revisões propostas.', true)}
      ${no('Aprovação', 'Exige responsável e justificativa; vira padrão oficial.', true)}
      ${no('Aplicação nas verificações', 'Regra aprovada e ativa entra no modo conformidade, quando há objetos aplicáveis.')}
    </div>
    <div class="catalog-stats">
      ${st(total, 'regras no catálogo')}${st(rs.aprovada || 0, 'aprovadas (oficiais)')}${st(rs.proposta || 0, 'propostas')}
      ${st(rs.em_revisao || 0, 'em revisão')}${st(inativas, 'inativas (não executam)')}${st(revisoes, 'revisões propostas pendentes')}
      ${st(pendDoc, 'pontos do padrão de nomenclatura a definir')}
    </div>
    <div class="grid grid-2 mt-14">
      <ul class="small lista-compacta">
        <li><b>Proposta não é padrão:</b> no diagnóstico gera recomendação rotulada como não oficial; nunca "não conforme".</li>
        <li><b>Inativa não executa</b> no fluxo regular; só aparece se a simulação de propostas for marcada no diagnóstico.</li>
        <li><b>Aprovada não se aplica a tudo:</b> só avalia objetos do tipo e escopo da regra; sem objetos aplicáveis, fica "não verificável".</li>
      </ul>
      <ul class="small lista-compacta">
        <li><b>Versionamento:</b> cada edição gera nova versão; editar regra aprovada a devolve para revisão.</li>
        <li><b>Rastreabilidade:</b> cada análise grava a versão de cada regra usada.</li>
        <li><b>IA não aprova regras.</b> A aprovação é sempre de uma pessoa, na ficha da regra, no Catálogo de Regras.</li>
      </ul>
    </div>
  </div>`;
}
