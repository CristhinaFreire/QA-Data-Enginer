// Qualidade e Conformidade Técnica (MVP 1.1): aba do projeto com indicadores (ICT e ICV), resultado do Quality Gate,
// matriz de verificações, verificações complementares, limitações, entregáveis, revisão humana, histórico e evolução.
// A tela só acompanha: quem pode aprovar política, revisar e emitir é decidido no servidor. O resultado é consultivo.
import { abas, api, badge, esc, fmtData, modal, semAcento, tabela, toast, url } from '../core.js?v=2deb5a918a';

const ESTADOS = ['conforme', 'nao_conforme', 'nao_aplicavel', 'nao_avaliado', 'parcialmente_avaliado', 'erro_execucao'];
const COR_ESTADO = { conforme: 'conforme', nao_conforme: 'nao_conforme', nao_aplicavel: 'nao_verificado', nao_avaliado: 'recomendacao',
  parcialmente_avaliado: 'recomendacao', erro_execucao: 'erro' };
const COR_RESULTADO = { apto: 'conforme', apto_com_ressalvas: 'recomendacao', nao_apto: 'erro', inconclusivo: 'nao_verificado', sem_gate: 'nao_verificado', falha: 'erro' };
const ICONE_RESULTADO = { apto: '✔', apto_com_ressalvas: '!', nao_apto: '✖', inconclusivo: '?', sem_gate: '–', falha: '✖' };
const COR_VEREDITO = { confirmada: 'erro', refutada: 'conforme', inconclusiva: 'recomendacao' };
const ALVO_REVISAO = { avaliacao: 'Avaliação', unidade: 'Unidade', complementar: 'Verificação complementar' };
const SEVERIDADES = ['critica', 'alta', 'media', 'baixa', 'info'];
const pct = (v) => v == null ? 'não calculável' : v.toFixed(1).replace('.', ',') + '%';
const num = (v) => v == null ? '—' : String(Math.round(v * 100) / 100).replace('.', ',');

async function baixar(caminho, nomePadrao) {
  try {
    const r = await fetch(url('api' + caminho));
    if (!r.ok) {
      let msg = `Não foi possível gerar o arquivo (erro ${r.status}).`;
      try { msg = (await r.json()).detail || msg; } catch { /* sem corpo */ }
      toast(msg, 'err'); return;
    }
    const conteudo = await r.blob();
    const cd = r.headers.get('content-disposition') || '';
    const m = cd.match(/filename="?([^";]+)"?/i);
    const endereco = URL.createObjectURL(conteudo);
    const a = Object.assign(document.createElement('a'), { href: endereco, download: m ? m[1] : nomePadrao });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(endereco), 1500);
  } catch (e) { toast(e.message, 'err'); }
}

// Exportação dos entregáveis — a MESMA regra na visão geral do QA e na aba do projeto: havendo parecer emitido para a
// avaliação, sai a versão formal mais recente; não havendo, sai a avaliação automatizada, que se identifica no próprio
// documento como não revisada e não emitida formalmente. Os arquivos vêm sempre do snapshot gravado da avaliação.
const parecerVigente = (av) => { const l = av.pareceres_emitidos || av.pareceres; return Array.isArray(l) && l.length ? l[l.length - 1] : null; };
export function exportarEntregavel(av, formato) {
  const par = parecerVigente(av);
  if (par) return baixar(`/qualidade/pareceres/${par.id}/arquivo.${formato}`, `${par.numero}.${formato}`);
  return baixar(`/qualidade/avaliacoes/${av.id}/${formato === 'pdf' ? 'parecer.pdf' : 'matriz.xlsx'}`, formato === 'pdf' ? 'parecer_nao_emitido.pdf' : 'matriz_nao_emitida.xlsx');
}
export function notaDaExportacao(av, revisoes) {
  const par = parecerVigente(av);
  if (par) return `Será exportada a versão formal: parecer ${par.numero}, emitido por ${par.emitido_por} em ${fmtData(par.emitido_em)} (${par.conclusao_texto}).`;
  return revisoes ? `Será exportada a avaliação automatizada, com ${revisoes} revisão(ões) registrada(s) e ainda NÃO EMITIDA formalmente — o documento informa isso.`
    : 'Será exportada a avaliação automatizada, NÃO REVISADA e NÃO EMITIDA formalmente — o documento informa isso.';
}
const botoesDeExportacao = (prefixo) => `<button class="btn btn-sm btn-primary" id="${prefixo}-pdf">Exportar Parecer de Conformidade em PDF</button>
  <button class="btn btn-sm btn-primary" id="${prefixo}-xlsx">Exportar Matriz de Conformidade em Excel</button>`;

/** Seção "Qualidade e Conformidade Técnica" da visão geral do QA: a avaliação DA EXECUÇÃO consultada, lida do servidor. */
export async function secaoDaAnalise(el, a) {
  if (!el) return;
  const caixa = (corpo, classe = '') => `<div class="card qg-resumo ${classe}"><div class="card-head"><div><h2>Qualidade e Conformidade Técnica</h2>
      <p class="card-sub">Avaliação formal da execução selecionada (nº ${a.id}). É um indicador diferente da nota de conformidade do QA, que continua nesta página.</p></div></div>${corpo}</div>`;
  el.innerHTML = caixa('<span class="spinner dark"></span>');
  let d;
  try { d = await api(`/analises/${a.id}/qualidade`); }
  catch (e) { el.innerHTML = caixa(`<div class="callout callout-warn"><div>Não foi possível consultar a avaliação de qualidade: ${esc(e.message)}</div></div>`); return; }
  const aba = a.avulsa ? '' : `<a class="btn btn-sm" id="ir-qualidade" href="#/projetos/${d.projeto_id}/qualidade">Abrir a avaliação completa</a>`;
  if (['indisponivel', 'diagnostico', 'anterior'].includes(d.situacao)) {
    el.innerHTML = caixa(`<div class="callout callout-info"><div><b>${d.situacao === 'diagnostico' ? '' : d.situacao === 'anterior' ? 'Sem avaliação para esta execução.' : 'Indisponível.'}</b>
      ${esc(d.mensagem)}</div></div>`, 'qg-resumo-neutro');
    return;
  }
  if (d.situacao === 'falha') {
    el.innerHTML = caixa(`<div class="callout callout-err"><div><b>A avaliação de qualidade falhou.</b> ${esc(d.mensagem)}<div class="small mt-8"><code>${esc(d.erro)}</code></div></div></div>
      <div class="row">${aba}</div>`, 'qg-r-erro');
    return;
  }
  const v = d.avaliacao, pol = v.politica, lim = pol ? pol.limites : null;
  const par = parecerVigente(v);
  const stat = (n, rot, cor) => `<div class="stat"><div class="v">${esc(n)}</div><div class="l">${badge(cor, rot)}</div></div>`;
  el.innerHTML = caixa(`
    ${v.desatualizada.length ? `<div class="callout callout-warn"><div><b>Esta avaliação pode estar desatualizada:</b> ${esc(v.desatualizada.join('; '))}.</div></div>` : ''}
    <div class="qg-topo">
      <div class="qg-resultado qg-r-${esc(COR_RESULTADO[v.resultado] || 'nao_verificado')}">
        <div class="kpi-label">Resultado do Quality Gate</div>
        <div class="qg-res-texto"><span aria-hidden="true">${ICONE_RESULTADO[v.resultado] || ''}</span> ${esc(!pol && d.politica_vigente ? 'Sem classificação (avaliada antes da aprovação da política)' : v.resultado_texto)}</div>
        <div class="small"><b>Política aplicada:</b> ${pol ? `versão ${esc(pol.versao)}, aprovada por ${esc(pol.aprovada_por || '—')}` : d.politica_vigente ? `nenhuma — a versão ${esc(d.politica_vigente)} foi aprovada depois desta avaliação` : 'nenhuma (não há política aprovada)'}</div>
        <div class="small"><b>Revisão humana:</b> ${esc(v.revisao.texto)}</div>
        <div class="small"><b>Emissão formal:</b> ${par ? `parecer ${esc(par.numero)} (${esc(par.conclusao_texto)})${v.pareceres_emitidos.length > 1 ? ` · ${v.pareceres_emitidos.length} emissões` : ''}` : 'não emitido'}</div>
        <div class="small qg-consultivo">Consultivo: não autoriza implantação nem altera o origem externa.</div>
      </div>
      <div class="qg-indices">
        ${medidor('ICT — Índice de Conformidade Técnica', v.ict, lim && lim.ict, 'do que foi verificado, quanto está conforme (ponderado pela criticidade)')}
        ${medidor('ICV — Índice de Cobertura das Verificações', v.icv, lim && lim.icv, 'do que se aplica, quanto foi efetivamente verificado')}
        ${v.provisorio ? '<div class="muted small">Valores provisórios: calculados com os pesos iniciais, porque ainda não há política aprovada.</div>' : ''}
      </div>
    </div>
    <div class="qg-contagens qg-contagens-4">
      ${stat(v.conformes, 'Verificações conformes', 'conforme')}${stat(v.nao_conformidades, 'Não conformidades', 'nao_conforme')}
      ${stat(v.nao_avaliadas + v.parciais + v.erros_de_execucao, 'Não avaliadas', 'recomendacao')}${stat(v.bloqueantes, 'Não conformidades bloqueantes', 'erro')}
    </div>
    ${v.parciais + v.erros_de_execucao ? `<div class="muted small mb-8">"Não avaliadas" inclui ${v.nao_avaliadas} sem insumo, ${v.parciais} parcialmente avaliada(s) e ${v.erros_de_execucao} com erro de execução.</div>` : ''}
    <div class="callout callout-info"><div><b>Por que este resultado:</b> ${esc(v.justificativa)}</div></div>
    ${a.avulsa ? '<div class="callout callout-warn"><div><b>Análise avulsa (sem projeto):</b> os indicadores e a exportação da avaliação automatizada estão disponíveis aqui. Histórico, comparação entre execuções, revisão humana e emissão formal ficam na aba do projeto e não existem para arquivos avulsos.</div></div>' : ''}
    <div class="row">${botoesDeExportacao('qgr')}${v.pode_reaplicar ? `<button class="btn btn-sm" id="qgr-reaplicar">Reaplicar a política vigente (v${esc(d.politica_vigente)})</button>` : ''}${aba}</div>
    <div class="muted small mt-8">${esc(notaDaExportacao(v, v.revisao.quantidade))}
      Avaliação nº ${v.sequencia} do projeto${v.versoes_da_avaliacao > 1 ? `, a mais recente das ${v.versoes_da_avaliacao} avaliações desta execução` : ''}
      · conteúdo <code>${esc(v.snapshot_sha256.slice(0, 16))}…</code></div>`);
  el.querySelector('#qgr-pdf').onclick = () => exportarEntregavel(v, 'pdf');
  el.querySelector('#qgr-xlsx').onclick = () => exportarEntregavel(v, 'xlsx');
  const re = el.querySelector('#qgr-reaplicar');      // mesma ação da aba: nova avaliação desta execução com a política vigente; nada é reexecutado
  if (re) re.onclick = async () => {
    re.disabled = true;
    try { const n = await api(`/analises/${a.id}/qualidade`, { method: 'POST' }); toast(`Avaliação nº ${n.sequencia}: ${n.resultado_texto}.`, 'ok'); secaoDaAnalise(el, a); }
    catch (e) { toast(e.message, 'err'); re.disabled = false; }
  };
}

function medidor(titulo, valor, limites, explicacao) {
  const v = valor == null ? 0 : Math.max(0, Math.min(100, valor));
  const marca = (x, t) => x == null ? '' : `<span class="qg-marca" style="left:${x}%" title="${esc(t)} ${x}%"></span>`;
  const cor = valor == null ? 'nv' : limites && valor < limites.minimo ? 'erro' : limites && valor < limites.desejavel ? 'rec' : 'ok';
  return `<div class="qg-medidor"><div class="qg-medidor-topo"><span class="kpi-label">${esc(titulo)}</span><b class="qg-valor">${esc(pct(valor))}</b></div>
    <div class="qg-trilho" role="img" aria-label="${esc(titulo)}: ${esc(pct(valor))}"><i class="qg-${cor}" style="width:${v}%"></i>${limites ? marca(limites.minimo, 'mínimo') + marca(limites.desejavel, 'desejável') : ''}</div>
    <div class="muted small">${limites ? `mínimo ${limites.minimo}% · desejável ${limites.desejavel}%` : 'sem política aprovada: sem limites'} · ${esc(explicacao)}</div></div>`;
}

export async function renderQualidade(body, p, recarregar) {
  body.innerHTML = '<div class="card"><span class="spinner dark"></span></div>';
  const [est, d] = await Promise.all([api('/qualidade/estado'), api(`/projetos/${p.id}/qualidade`)]);
  const R = est.rotulos;
  const cabecalho = `<div class="card-head"><div><h2>Qualidade e Conformidade</h2>
      <p class="card-sub">Avaliação formal da conformidade técnica de cada execução do QA em modo Conformidade. ${esc(est.aviso)}</p></div>
      <div class="row"><button class="btn btn-sm" id="qg-politica">Política do Quality Gate${d.propostas_pendentes ? ` ${badge('recomendacao', d.propostas_pendentes + ' proposta(s)')}` : ''}</button></div></div>`;
  const ligarPolitica = () => { const b = body.querySelector('#qg-politica'); if (b) b.onclick = () => politica(est, () => renderQualidade(body, p, recarregar)); };
  if (!d.disponivel) {
    body.innerHTML = `<div class="card"><h2>Qualidade e Conformidade</h2><div class="callout callout-warn"><div>${esc(d.motivo)}</div></div></div>`;
    return;
  }
  if (!d.avaliacoes.length) {
    body.innerHTML = `<div class="card">${cabecalho}
      <div class="callout callout-info"><div><b>Este projeto ainda não tem avaliação de qualidade.</b>
        ${d.analises ? `Há ${d.analises} análise(s), ${d.analises_conformidade} em modo Conformidade. ` : ''}A avaliação é gerada automaticamente ao executar o QA em <b>modo Conformidade</b>
        (em modo Diagnóstico não há índice nem Quality Gate). Só regras aprovadas e tecnicamente habilitadas compõem os indicadores.</div></div>
      <div class="row"><a class="btn btn-primary" href="#/projetos/${p.id}/analises">Ir para Análises</a></div></div>`;
    ligarPolitica();
    return;
  }
  body.innerHTML = `<div class="card">${cabecalho}
      <div class="row mb-8 qg-filtros"><label for="qg-sel" class="small"><b>Avaliação</b></label>
        <select id="qg-sel">${d.avaliacoes.map(a => `<option value="${a.id}">nº ${a.sequencia} · análise #${a.analise_id}${a.analise_nome ? ' — ' + esc(a.analise_nome) : ''} · ${esc(fmtData(a.criado_em))} · ${esc(a.resultado_texto)}</option>`).join('')}</select></div>
      <div id="qg-corpo"><span class="spinner dark"></span></div></div>`;
  ligarPolitica();
  const sel = body.querySelector('#qg-sel'), corpo = body.querySelector('#qg-corpo');
  const abrir = async () => {
    corpo.innerHTML = '<span class="spinner dark"></span>';
    let a;
    try { a = await api(`/qualidade/avaliacoes/${sel.value}`); } catch (e) { corpo.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; return; }
    desenhar(corpo, a, d, est, R, p, () => renderQualidade(body, p, recarregar));
  };
  sel.onchange = abrir;
  abrir();
}

function desenhar(corpo, a, d, est, R, p, recarregar) {
  const s = a.snapshot, g = s.gate, ind = s.indicadores || {}, pol = s.politica;
  if (a.resultado === 'falha') {
    corpo.innerHTML = `<div class="callout callout-err"><div><b>A avaliação de qualidade falhou nesta execução.</b> ${esc((s.falha || {}).explicacao || '')}
      <div class="small mt-8"><code>${esc((s.falha || {}).erro || '')}</code></div></div></div>`;
    return;
  }
  const pe = ind.por_estado || {};
  const livres = (lista) => (lista || []).filter(x => !x.coberta_por_unidade && !x.coberto_por);
  const contado = { regras: (s.unidades || []).filter(u => u.estado === 'nao_conforme').length,
    verificacoes_complementares: livres(s.complementares).filter(c => c.veredito === 'confirmada').length, erros_tecnicos: livres(s.erros_comprovados).length };
  const ncc = g.nao_conformidades_comprovadas || { ...contado, total: contado.regras + contado.verificacoes_complementares + contado.erros_tecnicos };
  const vigente = d.politica_vigente;
  const podeReaplicar = vigente && a.politica_versao !== vigente.versao;
  const classificada = ['apto', 'apto_com_ressalvas', 'nao_apto', 'inconclusivo'].includes(a.resultado);
  const comps = s.complementares || [];
  const vered = (v) => comps.filter(c => c.veredito === v).length;
  corpo.innerHTML = `
    ${a.desatualizada.length ? `<div class="callout callout-warn"><div><b>Esta avaliação pode estar desatualizada:</b> ${esc(a.desatualizada.join('; '))}.
      ${podeReaplicar ? 'Use <b>Reaplicar a política vigente</b> para reclassificar esta execução, ou execute uma nova análise.' : 'Execute uma nova análise em modo Conformidade para avaliar a situação atual.'}</div></div>` : ''}
    ${!a.integro ? '<div class="callout callout-err"><div>O conteúdo desta avaliação não confere com o hash registrado.</div></div>' : ''}
    <div class="qg-topo">
      <div class="qg-resultado qg-r-${esc(COR_RESULTADO[a.resultado] || 'nao_verificado')}">
        <div class="kpi-label">Resultado do Quality Gate</div>
        <div class="qg-res-texto"><span aria-hidden="true">${ICONE_RESULTADO[a.resultado] || ''}</span> ${esc(a.resultado_texto)}</div>
        <div class="small">${pol ? `Política v${pol.versao}` : 'Sem política aprovada'} · avaliação nº ${a.sequencia} · ${a.origem === 'automatica' ? 'gerada após a análise' : 'política reaplicada'}</div>
        <div class="small qg-consultivo">Consultivo: não autoriza implantação nem altera o origem externa.</div>
      </div>
      <div class="qg-indices">
        ${medidor('ICT — Índice de Conformidade Técnica', ind.ict, pol && pol.parametros.ict, 'do que foi verificado, quanto está conforme (ponderado pela criticidade)')}
        ${medidor('ICV — Índice de Cobertura das Verificações', ind.icv, pol && pol.parametros.icv, 'do que se aplica, quanto foi efetivamente verificado (sem ponderação)')}
        ${ind.provisorio ? '<div class="muted small">Valores provisórios: calculados com os pesos iniciais, porque ainda não há política aprovada.</div>' : ''}
      </div>
    </div>
    <div class="callout callout-info"><div><b>Por que este resultado:</b> ${(g.justificativas || []).map(esc).join(' ')}</div></div>
    <div class="qg-contagens">
      ${ESTADOS.map(e => `<div class="stat"><div class="v">${pe[e] || 0}</div><div class="l">${badge(COR_ESTADO[e], R.estado[e])}</div></div>`).join('')}
    </div>
    <div class="indicadores-linha">
      <span><b>Não conformidades comprovadas:</b> ${ncc.total ?? 0} (${ncc.regras ?? 0} de regras · ${ncc.verificacoes_complementares ?? 0} de verificações complementares · ${ncc.erros_tecnicos ?? 0} erro(s) técnico(s))</span>
      <span><b>Bloqueantes:</b> ${(g.bloqueantes || []).length}</span>
      <span><b>Verificações complementares:</b> ${vered('confirmada')} confirmada(s) · ${vered('refutada')} refutada(s) · ${vered('inconclusiva')} inconclusiva(s)</span>
      <span><b>Regras aprovadas e habilitadas:</b> ${(s.regras || []).length}</span>
    </div>
    <details class="secao-recolhivel"><summary><span>Distribuição por criticidade e diferença para a nota do QA</span></summary><div class="secao-corpo">
      ${tabela([{ t: 'Criticidade', r: x => esc(R.severidade[x.sev] || x.sev) }, { t: 'Peso', cls: 'right', r: x => esc(num((ind.pesos || {})[x.sev])) },
        ...ESTADOS.map(e => ({ t: R.estado[e], cls: 'right', r: x => esc(x.v[e] || 0) }))],
        Object.entries(ind.por_severidade || {}).map(([sev, v]) => ({ sev, v })), { vazioTxt: 'Nenhuma unidade de avaliação.' })}
      <p class="muted small mt-8"><b>Nota de conformidade do QA</b> (indicador que já existia): ${s.analise.nota_conformidade == null ? 'sem nota — ' + esc(s.analise.motivo_sem_nota || '') : esc(pct(s.analise.nota_conformidade))}.
        Ela conta objetos sem ponderação e usa as regras com situação "aprovada". O <b>ICT</b> é outro indicador: pondera pela criticidade e considera só regras aprovadas <i>e</i> tecnicamente habilitadas. Os dois números podem diferir.</p>
      ${(s.informativas || []).length ? `<p class="muted small">${s.informativas.length} unidade(s) de regras informativas ficam fora dos índices e aparecem na Matriz, marcadas como informativas.</p>` : ''}
    </div></details>
    ${(g.bloqueantes || []).length ? `<h3 class="titulo-bloco">Não conformidades bloqueantes</h3>${tabela([
        { t: 'Tipo', r: b => esc({ regra: 'Regra aprovada', verificacao_complementar: 'Verificação complementar', erro_comprovado: 'Erro técnico comprovado' }[b.tipo] || b.tipo) },
        { t: 'Código', r: b => `<b>${esc(b.codigo)}</b>` }, { t: 'Objeto', r: b => esc(b.objeto || '—') }, { t: 'Artefato', r: b => esc(b.artefato || '—') }], g.bloqueantes)}` : ''}
    ${(g.pendencias_bloqueantes || []).length ? `<div class="callout callout-warn"><div><b>Verificação bloqueante sem conclusão:</b> ${g.pendencias_bloqueantes.map(esc).join('; ')}</div></div>` : ''}
    <div class="row mt-12 mb-8">
      ${botoesDeExportacao('qg')}
      ${podeReaplicar ? `<button class="btn btn-sm" id="qg-reaplicar">Reaplicar a política vigente (v${vigente.versao})</button>` : ''}
      ${est.pode_aprovar ? `<button class="btn btn-sm" id="qg-revisar">Registrar revisão</button>` : ''}
      ${est.pode_aprovar && classificada ? `<button class="btn btn-sm btn-primary" id="qg-emitir">Emitir parecer</button>` : ''}
      <span class="muted small">${est.pode_aprovar ? '' : 'Revisão e emissão: Sênior e Gestor de Governança.'}</span>
    </div>
    <div class="muted small mb-8" id="qg-nota-exportacao">${esc(notaDaExportacao(a, a.revisoes.length))}</div>
    <div id="qg-abas"></div>`;
  const q = (x) => corpo.querySelector(x);
  q('#qg-pdf').onclick = () => exportarEntregavel(a, 'pdf');
  q('#qg-xlsx').onclick = () => exportarEntregavel(a, 'xlsx');
  if (q('#qg-reaplicar')) q('#qg-reaplicar').onclick = async (ev) => {
    ev.target.disabled = true;
    try { const n = await api(`/analises/${a.analise_id}/qualidade`, { method: 'POST' }); toast(`Avaliação nº ${n.sequencia}: ${n.resultado_texto}.`, 'ok'); recarregar(); }
    catch (e) { toast(e.message, 'err'); ev.target.disabled = false; }
  };
  if (q('#qg-revisar')) q('#qg-revisar').onclick = () => revisar(a, est, 'avaliacao', '', 'a avaliação', recarregar);
  if (q('#qg-emitir')) q('#qg-emitir').onclick = () => emitir(a, est, recarregar);

  const revPor = {};
  a.revisoes.forEach(r => { (revPor[r.alvo_tipo + ':' + r.alvo_chave] ||= []).push(r); });
  const selo = (tipo, chave) => (revPor[tipo + ':' + chave] || []).length ? ` ${badge('info', `${revPor[tipo + ':' + chave].length} revisão(ões)`)}` : '';
  abas(q('#qg-abas'), [
    { id: 'matriz', t: 'Matriz', n: (s.unidades || []).length, render: (b) => matriz(b, a, s, R, est, selo, recarregar) },
    { id: 'comp', t: 'Verificações complementares', n: comps.length, render: (b) => complementares(b, a, s, R, est, selo, recarregar) },
    { id: 'lim', t: 'Limitações', n: (s.limitacoes || []).length, render: (b) => limitacoes(b, s) },
    { id: 'entregaveis', t: 'Entregáveis', n: a.pareceres.length, render: (b) => entregaveis(b, a) },
    { id: 'revisao', t: 'Revisão humana', n: a.revisoes.length, render: (b) => revisoes(b, a) },
    { id: 'evolucao', t: 'Histórico e evolução', n: d.avaliacoes.length, render: (b) => evolucao(b, a, d) },
    { id: 'rastro', t: 'Escopo e regras', render: (b) => rastro(b, s, R) },
  ], 'matriz');
}

function matriz(b, a, s, R, est, selo, recarregar) {
  const todas = [...(s.unidades || []), ...(s.informativas || [])];
  b.innerHTML = `<div class="row mb-8 qg-filtros">
      <select id="m-estado" aria-label="Estado"><option value="">Todos os estados</option>${ESTADOS.map(e => `<option value="${e}">${esc(R.estado[e])}</option>`).join('')}</select>
      <select id="m-sev" aria-label="Criticidade"><option value="">Todas as criticidades</option>${SEVERIDADES.map(x => `<option value="${x}">${esc(R.severidade[x])}</option>`).join('')}</select>
      <select id="m-bloq" aria-label="Bloqueio"><option value="">Bloqueantes e não bloqueantes</option><option value="1">Só bloqueantes</option></select>
      <input type="search" id="m-texto" placeholder="Regra, objeto ou artefato" aria-label="Filtrar por texto" class="busca-curta">
      <span class="muted small" id="m-n"></span></div><div id="m-tab"></div>`;
  const desenhar = () => {
    const e = b.querySelector('#m-estado').value, sv = b.querySelector('#m-sev').value, bl = b.querySelector('#m-bloq').value, t = semAcento(b.querySelector('#m-texto').value);
    const lista = todas.filter(u => (!e || u.estado === e) && (!sv || u.severidade === sv) && (!bl || u.bloqueante)
      && (!t || semAcento(`${u.regra_codigo} ${u.regra_titulo} ${u.objeto} ${u.artefato_nome}`).includes(t)));
    b.querySelector('#m-n').textContent = `${lista.length} de ${todas.length} unidade(s)${lista.length > 300 ? ' — exibindo as 300 primeiras; a Matriz em Excel traz todas' : ''}`;
    const vis = lista.slice(0, 300);
    b.querySelector('#m-tab').innerHTML = tabela([
      { t: 'Regra', r: u => `<b>${esc(u.regra_codigo)}</b> <span class="muted small">v${esc(u.regra_versao)}</span>${u.bloqueante ? ' ' + badge('erro', 'bloqueante') : ''}${u.informativa ? ' ' + badge('info', 'informativa') : ''}<div class="small">${esc(u.regra_titulo)}</div>` },
      { t: 'Criticidade', r: u => badge(u.severidade, R.severidade[u.severidade] || u.severidade) },
      { t: 'Objeto e artefato', r: u => `<b>${esc(u.objeto)}</b><div class="muted small quebra">${esc(u.artefato_nome || '—')}${u.linha ? ' : linha ' + esc(u.linha) : ''}${u.artefato_versao ? ' · v' + esc(u.artefato_versao) : ''}</div>` },
      { t: 'Estado', r: u => `${badge(COR_ESTADO[u.estado], R.estado[u.estado])}${u.fracao != null ? `<div class="muted small">${esc(pct(u.fracao * 100))} verificado</div>` : ''}${selo('unidade', u.chave)}` },
      { t: 'Evidência ou motivo', r: u => `<div class="small quebra">${esc(u.evidencia || u.motivo || '—')}</div>${u.recomendacao ? `<div class="muted small quebra">Recomendação: ${esc(u.recomendacao)}</div>` : ''}` },
      { t: '', r: u => est.pode_aprovar ? `<button class="btn btn-sm" data-rev="${vis.indexOf(u)}">Revisar</button>` : '' },
    ], vis, { vazioTxt: 'Nenhuma unidade com estes filtros.' });
    b.querySelectorAll('[data-rev]').forEach(x => x.onclick = () => { const u = vis[+x.dataset.rev]; revisar(a, est, 'unidade', u.chave, `${u.regra_codigo} em ${u.objeto}`, recarregar); });
  };
  b.querySelectorAll('select, input').forEach(x => x.oninput = desenhar);
  desenhar();
}

function complementares(b, a, s, R, est, selo, recarregar) {
  const comps = s.complementares || [];
  if (!comps.length) { b.innerHTML = '<div class="muted small">Nenhuma hipótese acionou verificação complementar nesta execução.</div>'; return; }
  b.innerHTML = `<p class="muted small">Hipóteses levantadas na execução e conferidas por métodos distintos — estrutural (DDL), declarado (o que o projeto declara) e dados (amostras anexadas).
      Evidência de dados demonstra o comportamento do desenvolvimento diante daquela amostra; não afirma nada sobre os dados corporativos.</p>
    ${comps.map((c, i) => `<div class="qg-comp"><div class="row"><b>${esc(c.gatilho)} · ${esc(c.titulo)}</b> ${badge(COR_VEREDITO[c.veredito], R.veredito[c.veredito])}
        ${c.bloqueante ? badge('erro', 'bloqueante') : ''}${c.dados_sinteticos ? badge('info', 'dados sintéticos') : ''}${c.coberta_por_unidade ? badge('info', 'já contada na regra') : ''}${selo('complementar', c.id)}
        ${est.pode_aprovar ? `<button class="btn btn-sm" data-rev="${i}">Revisar</button>` : ''}</div>
      <div class="small"><b>Alvo:</b> ${esc(c.alvo.objeto || '—')} em ${esc(c.alvo.artefato_nome || '—')}${c.alvo.linha ? ', linha ' + esc(c.alvo.linha) : ''}${c.alvo.detalhe ? ' · ' + esc(c.alvo.detalhe) : ''}</div>
      <div class="small"><b>Hipótese:</b> ${esc(c.hipotese)} <span class="muted">(origem: ${esc((c.origem || {}).descricao || '')})</span></div>
      ${tabela([{ t: 'Método', r: e => `${esc(e.tipo)}${e.sintetico ? ' ' + badge('info', 'sintético') : ''}` }, { t: 'Verificação', r: e => `<span class="small quebra">${esc(e.descricao)}</span>` },
        { t: 'Resultado', r: e => `<span class="small quebra"><b>${esc(e.resultado)}</b>${e.explicacao ? ' — ' + esc(e.explicacao) : ''}${e.declaracao ? ' — <code>' + esc(e.declaracao) + '</code>' : ''}</span>` }], c.evidencias)}
      <div class="small mt-8"><b>Conclusão:</b> ${esc(c.justificativa)}${c.requer ? ` <b>Requer:</b> ${esc(c.requer)}.` : ''}</div></div>`).join('')}`;
  b.querySelectorAll('[data-rev]').forEach(x => x.onclick = () => { const c = comps[+x.dataset.rev]; revisar(a, est, 'complementar', c.id, `${c.gatilho} em ${c.alvo.objeto || c.alvo.artefato_nome}`, recarregar); });
}

function limitacoes(b, s) {
  const erros = (s.erros_comprovados || []);
  b.innerHTML = `${tabela([{ t: 'Limitação', r: x => `<span class="quebra">${esc(x.descricao)}</span>` },
      { t: 'Relevante para a classificação', r: x => x.relevante ? badge('recomendacao', 'sim') : '<span class="muted small">não</span>' },
      { t: 'O que é necessário', r: x => `<span class="small quebra">${esc(x.requer || '—')}</span>` }], s.limitacoes || [], { vazioTxt: 'Nenhuma limitação registrada.' })}
    <h4 class="titulo-bloco small mt-12">Unidades não avaliadas, por motivo (pesam no ICV)</h4>
    ${tabela([{ t: 'Motivo', r: x => `<span class="quebra">${esc(x.motivo)}</span>` }, { t: 'Unidades', cls: 'right', r: x => esc(x.unidades) }], s.nao_avaliadas_por_motivo || [], { vazioTxt: 'Nenhuma unidade não avaliada.' })}
    ${erros.length ? `<h4 class="titulo-bloco small mt-12">Erros técnicos comprovados pelo diagnóstico (não vêm de regra aprovada; não entram no ICT)</h4>${tabela([
      { t: 'Código', r: e => `<b>${esc(e.codigo)}</b>${e.bloqueante ? ' ' + badge('erro', 'bloqueante') : ''}` }, { t: 'Objeto e artefato', r: e => `${esc(e.objeto || '—')}<div class="muted small">${esc(e.artefato_nome || '—')}${e.linha ? ' : ' + esc(e.linha) : ''}</div>` },
      { t: 'Evidência', r: e => `<span class="small quebra">${esc(e.evidencia)}</span>` },
      { t: 'Contagem', r: e => e.coberto_por ? '<span class="muted small">contado na verificação complementar</span>' : 'não conformidade' }], erros)}` : ''}
    ${(s.fora_da_composicao || []).length ? `<h4 class="titulo-bloco small mt-12">Regras executadas fora da composição dos índices (${s.fora_da_composicao.length})</h4>${tabela([
      { t: 'Regra', r: x => `<b>${esc(x.codigo)}</b> ${esc(x.titulo || '')}` }, { t: 'Motivo', r: x => `<span class="small">${esc(x.motivo)}</span>` }], s.fora_da_composicao.slice(0, 100))}` : ''}`;
}

function entregaveis(b, a) {
  b.innerHTML = `<p class="muted small">Sem emissão formal, a exportação traz a <b>avaliação automatizada</b>, identificada no documento como não emitida (e como não revisada, se for o caso). A <b>emissão formal</b> gera o parecer numerado, com a conclusão de quem emite, e guarda o PDF e o Excel do mesmo conteúdo, com seus hashes. Os botões de exportação acima entregam a versão formal mais recente, quando existe.</p>
    <div class="row mb-8"><button class="btn btn-sm" id="en-auto-pdf">Avaliação automatizada (PDF)</button><button class="btn btn-sm" id="en-auto-xlsx">Avaliação automatizada (Excel)</button></div>
    ${tabela([{ t: 'Parecer', r: x => `<b>${esc(x.numero)}</b><div class="muted small">${esc(x.conclusao_texto)}</div>` },
      { t: 'Emitido por', r: x => `${esc(x.emitido_por)}${x.perfil ? ` <span class="muted small">(${esc(x.perfil)})</span>` : ''}<div class="muted small">${esc(fmtData(x.emitido_em))}</div>` },
      { t: 'Considerações', r: x => `<span class="small quebra">${esc(x.consideracoes || '—')}</span>` },
      { t: 'Arquivos', r: x => `<button class="btn btn-sm" data-pdf="${x.id}">PDF</button> <button class="btn btn-sm" data-xlsx="${x.id}">Excel</button><div class="muted small quebra">PDF ${esc(x.pdf_sha256.slice(0, 16))}… · Excel ${esc(x.xlsx_sha256.slice(0, 16))}…</div>` }],
      a.pareceres, { vazioTxt: 'Nenhum parecer emitido para esta avaliação.' })}
    <p class="muted small mt-8">Conteúdo avaliado (SHA-256): <code>${esc(a.snapshot_sha256)}</code></p>`;
  b.querySelector('#en-auto-pdf').onclick = () => baixar(`/qualidade/avaliacoes/${a.id}/parecer.pdf`, 'parecer_nao_emitido.pdf');
  b.querySelector('#en-auto-xlsx').onclick = () => baixar(`/qualidade/avaliacoes/${a.id}/matriz.xlsx`, 'matriz_nao_emitida.xlsx');
  b.querySelectorAll('[data-pdf]').forEach(x => x.onclick = () => baixar(`/qualidade/pareceres/${x.dataset.pdf}/arquivo.pdf`, 'parecer.pdf'));
  b.querySelectorAll('[data-xlsx]').forEach(x => x.onclick = () => baixar(`/qualidade/pareceres/${x.dataset.xlsx}/arquivo.xlsx`, 'matriz.xlsx'));
}

function revisoes(b, a) {
  b.innerHTML = `<p class="muted small">A revisão humana registra a posição de quem revisou. Ela não recalcula os indicadores nem altera a classificação automatizada, e não pode ser editada depois de registrada.</p>
    ${tabela([{ t: 'Quem e quando', r: r => `${esc(r.revisado_por)}${r.perfil ? ` <span class="muted small">(${esc(r.perfil)})</span>` : ''}<div class="muted small">${esc(fmtData(r.criado_em))}</div>` },
      { t: 'Sobre', r: r => `${esc(ALVO_REVISAO[r.alvo_tipo] || r.alvo_tipo)}${r.alvo_chave ? `<div class="muted small"><code>${esc(r.alvo_chave)}</code></div>` : ''}` },
      { t: 'Posição', r: r => badge(r.posicao === 'discordo' ? 'erro' : r.posicao === 'concordo' ? 'conforme' : 'recomendacao', r.posicao_texto) },
      { t: 'Justificativa', r: r => `<span class="small quebra">${esc(r.justificativa)}</span>` }], a.revisoes, { vazioTxt: 'Nenhuma revisão humana registrada.' })}`;
}

function evolucao(b, a, d) {
  const outras = d.avaliacoes.filter(x => x.id !== a.id && x.resultado !== 'falha');
  b.innerHTML = `${tabela([{ t: 'Avaliação', r: x => `<b>nº ${x.sequencia}</b>${x.id === a.id ? ' ' + badge('info', 'em exibição') : ''}<div class="muted small">análise #${x.analise_id} · ${esc(fmtData(x.criado_em))}</div>` },
      { t: 'Resultado', r: x => badge(COR_RESULTADO[x.resultado] || 'nao_verificado', x.resultado_texto) },
      { t: 'ICT', cls: 'right', r: x => esc(pct(x.ict)) }, { t: 'ICV', cls: 'right', r: x => esc(pct(x.icv)) },
      { t: 'Não conformidades', cls: 'right', r: x => esc(x.nao_conformidades ?? '—') }, { t: 'Política', r: x => x.politica_versao ? 'v' + esc(x.politica_versao) : '—' },
      { t: 'Escopo', r: x => `${esc(x.escopo_arquivos)} arquivo(s)` }, { t: 'Pareceres', cls: 'right', r: x => esc(x.pareceres) }], d.avaliacoes)}
    <h4 class="titulo-bloco small mt-12">Comparar com outra avaliação de escopo equivalente</h4>
    ${outras.length ? `<div class="row mb-8 qg-filtros"><select id="ev-com">${outras.map(x => `<option value="${x.id}">nº ${x.sequencia} · ${esc(fmtData(x.criado_em))} · ${esc(x.resultado_texto)}${x.escopo_hash_nomes === a.escopo_hash_nomes ? '' : ' (escopo diferente)'}</option>`).join('')}</select>
      <button class="btn btn-sm" id="ev-ir">Comparar</button></div><div id="ev-res"></div>` : '<div class="muted small">Não há outra avaliação neste projeto para comparar.</div>'}`;
  const ir = b.querySelector('#ev-ir');
  if (!ir) return;
  ir.onclick = async () => {
    const res = b.querySelector('#ev-res');
    res.innerHTML = '<span class="spinner dark"></span>';
    let c;
    try { c = await api(`/qualidade/avaliacoes/${a.id}/comparacao?com=${b.querySelector('#ev-com').value}`); } catch (e) { res.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; return; }
    if (!c.equivalente) {
      res.innerHTML = `<div class="callout callout-warn"><div><b>${esc(c.motivo)}</b>
        ${c.so_na_atual.length ? `<div class="small">Só na mais recente: ${c.so_na_atual.map(esc).join(', ')}</div>` : ''}${c.so_na_anterior.length ? `<div class="small">Só na anterior: ${c.so_na_anterior.map(esc).join(', ')}</div>` : ''}</div></div>`;
      return;
    }
    const lista = (titulo, itens, cor) => `<h4 class="titulo-bloco small mt-12">${esc(titulo)} (${itens.length})</h4>${tabela([
      { t: 'Código', r: x => `<b>${esc(x.codigo)}</b>${x.bloqueante ? ' ' + badge('erro', 'bloqueante') : ''}` }, { t: 'Objeto e artefato', r: x => `${esc(x.objeto || '—')}<div class="muted small">${esc(x.artefato || '—')}</div>` },
      { t: 'Evidência', r: x => `<span class="small quebra">${esc(x.evidencia)}</span>` }], itens, { vazioTxt: 'Nenhuma.' })}`;
    const delta = (v) => v == null ? '—' : (v >= 0 ? '+' : '') + v.toFixed(1).replace('.', ',') + ' p.p.';
    res.innerHTML = `<div class="indicadores-linha"><span><b>De</b> nº ${c.anterior.sequencia} (${esc(c.anterior.resultado_texto)}) <b>para</b> nº ${c.atual.sequencia} (${esc(c.atual.resultado_texto)})</span>
        <span><b>ICT:</b> ${esc(delta(c.variacao.ict))}</span><span><b>ICV:</b> ${esc(delta(c.variacao.icv))}</span>
        <span>${c.mesma_politica ? 'mesma política' : 'políticas diferentes'}</span><span>${c.arquivos_alterados.length} arquivo(s) com conteúdo alterado</span></div>
      ${lista('Não conformidades resolvidas', c.resolvidas)}${lista('Não conformidades novas', c.novas)}${lista('Não conformidades persistentes', c.persistentes)}`;
  };
}

function rastro(b, s, R) {
  b.innerHTML = `<h4 class="titulo-bloco small">Escopo avaliado (${s.escopo.artefatos.length} arquivo(s) · ${s.escopo.tipo === 'projeto_inteiro' ? 'projeto inteiro' : 'seleção'})</h4>
    ${tabela([{ t: 'Arquivo', r: x => esc(x.nome) }, { t: 'Tipo', r: x => esc(x.tipo) }, { t: 'Versão', r: x => esc(x.versao || '—') }, { t: 'Origem', r: x => esc(x.fonte || '—') },
      { t: 'SHA-256', r: x => `<code class="small quebra">${esc(x.sha256)}</code>` }], s.escopo.artefatos)}
    <h4 class="titulo-bloco small mt-12">Regras aprovadas e tecnicamente habilitadas na execução (${(s.regras || []).length})</h4>
    ${tabela([{ t: 'Regra', r: r => `<b>${esc(r.codigo)}</b> <span class="muted small">v${esc(r.versao)}</span><div class="small">${esc(r.titulo)}</div>` },
      { t: 'Criticidade', r: r => badge(r.severidade, R.severidade[r.severidade] || r.severidade) },
      { t: 'Bloqueante', r: r => r.bloqueante ? badge('erro', 'sim') : '<span class="muted small">não</span>' },
      { t: 'Aprovação', r: r => `<span class="small">${esc(r.aprovada_por || '—')}<br>${esc(fmtData(r.aprovada_em))}</span>` },
      { t: 'Hash do conteúdo', r: r => `<code class="small">${esc((r.hash_conteudo || '').slice(0, 16))}…</code>` }], s.regras || [], { vazioTxt: 'Não havia regra aprovada e tecnicamente habilitada no momento da execução.' })}`;
}

// ------------------------------------------------------------------ revisão humana e emissão
function revisar(a, est, alvoTipo, alvoChave, rotulo, recarregar) {
  modal({ titulo: 'Registrar revisão', largura: 600,
    corpo: `<p class="small">Sobre <b>${esc(rotulo)}</b> (avaliação nº ${a.sequencia}). A revisão fica registrada com o seu nome e não pode ser alterada. Ela não muda os indicadores nem a classificação.</p>
      <div class="field"><label for="rv-pos">Posição *</label><select id="rv-pos">${Object.entries(est.posicoes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></div>
      <div class="field"><label for="rv-just">Justificativa *</label><textarea id="rv-just" maxlength="4000" rows="4"></textarea></div>`,
    acoes: [{ texto: 'Cancelar' }, { texto: 'Registrar', classe: 'btn-primary', onClick: async (m) => {
      const just = m.querySelector('#rv-just').value.trim();
      if (just.length < 5) { toast('Descreva a justificativa (mínimo de 5 caracteres).', 'err'); return false; }
      await api(`/qualidade/avaliacoes/${a.id}/revisoes`, { method: 'POST', body: { alvo_tipo: alvoTipo, alvo_chave: alvoChave, posicao: m.querySelector('#rv-pos').value, justificativa: just } });
      toast('Revisão registrada.', 'ok'); recarregar();
    } }] });
}

function emitir(a, est, recarregar) {
  modal({ titulo: 'Emitir Parecer de Conformidade Técnica', largura: 640,
    corpo: `<p class="small">Emissão formal sobre a avaliação nº ${a.sequencia} — resultado automatizado: <b>${esc(a.resultado_texto)}</b>. O parecer recebe número, fica com o seu nome e não pode ser alterado. O PDF e o Excel são gerados do mesmo conteúdo.</p>
      ${a.desatualizada.length ? `<div class="callout callout-warn"><div>Esta avaliação pode estar desatualizada: ${esc(a.desatualizada.join('; '))}.</div></div>` : ''}
      <div class="field"><label for="em-conc">Conclusão de quem emite *</label><select id="em-conc">${Object.entries(est.conclusoes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></div>
      <div class="field"><label for="em-cons">Considerações</label><textarea id="em-cons" maxlength="4000" rows="4" placeholder="Obrigatórias quando a conclusão não for a ratificação simples"></textarea></div>
      <div class="callout callout-info"><div>${esc(est.aviso)}</div></div>`,
    acoes: [{ texto: 'Cancelar' }, { texto: 'Emitir parecer', classe: 'btn-primary', onClick: async (m) => {
      const conc = m.querySelector('#em-conc').value, cons = m.querySelector('#em-cons').value.trim();
      if (conc !== 'ratifica' && cons.length < 10) { toast('Descreva as considerações (mínimo de 10 caracteres).', 'err'); return false; }
      const p = await api(`/qualidade/avaliacoes/${a.id}/pareceres`, { method: 'POST', body: { conclusao: conc, consideracoes: cons } });
      toast(`Parecer ${p.numero} emitido.`, 'ok'); recarregar();
    } }] });
}

// ------------------------------------------------------------------ política do Quality Gate
async function politica(est, recarregar) {
  const d = await api('/qualidade/politicas');
  const base = (d.vigente || {}).parametros || d.parametros_iniciais;
  const linhaParam = (p) => `ICT ${p.ict.minimo}/${p.ict.desejavel} · ICV ${p.icv.minimo}/${p.icv.desejavel} · pesos ${SEVERIDADES.map(s => p.pesos[s]).join('/')}
    · bloqueio: regras [${esc(p.bloqueio.regras.join(', ') || '—')}], criticidades [${esc(p.bloqueio.severidades.join(', ') || '—')}], gatilhos [${esc(p.bloqueio.gatilhos.join(', ') || '—')}], diagnósticos [${esc(p.bloqueio.diagnosticos.join(', ') || '—')}]`;
  const m = modal({ titulo: 'Política do Quality Gate', largura: 1040,
    corpo: `<p class="muted small">Parâmetros versionados. Toda versão nasce como proposta e só vale depois de aprovada por Sênior ou Gestor de Governança. Avaliações já gravadas mantêm a versão que usaram.
        Criticidade e bloqueio são conceitos distintos: uma regra crítica só bloqueia se a política disser.</p>
      ${tabela([{ t: 'Versão', r: p => `<b>v${p.versao}</b> ${badge(p.situacao === 'aprovada' ? 'conforme' : p.situacao === 'proposta' ? 'recomendacao' : 'nao_verificado', p.situacao === 'aprovada' ? 'vigente' : p.situacao)}` },
        { t: 'Parâmetros (mínimo/desejável)', r: p => `<span class="small quebra">${linhaParam(p.parametros)}</span><div class="muted small quebra">${esc(p.justificativa)}</div>` },
        { t: 'Proposta', r: p => `<span class="small">${esc(p.proposta_por)}<br>${esc(fmtData(p.proposta_em))}</span>` },
        { t: 'Decisão', r: p => p.decidida_por ? `<span class="small">${esc(p.decidida_por)}<br>${esc(fmtData(p.decidida_em))}${p.observacao_decisao ? '<br>' + esc(p.observacao_decisao) : ''}</span>`
          : (est.pode_aprovar ? `<button class="btn btn-sm btn-primary" data-ap="${p.id}">Aprovar</button> <button class="btn btn-sm" data-rj="${p.id}">Rejeitar</button>` : '<span class="muted small">aguarda Sênior ou Gestor</span>') }],
        d.politicas, { vazioTxt: 'Nenhuma política cadastrada. Cadastre a proposta inicial abaixo.' })}
      ${est.pode_propor_politica ? `<details class="secao-recolhivel mt-12" ${d.politicas.length ? '' : 'open'}><summary><span>Propor nova versão</span></summary><div class="secao-corpo"><form id="pl-form" class="form-grid">
        <div class="field"><label>ICT mínimo (%)</label><input type="number" id="pl-ict-min" min="0" max="100" step="0.1" value="${base.ict.minimo}"></div>
        <div class="field"><label>ICT desejável (%)</label><input type="number" id="pl-ict-des" min="0" max="100" step="0.1" value="${base.ict.desejavel}"></div>
        <div class="field"><label>ICV mínimo (%)</label><input type="number" id="pl-icv-min" min="0" max="100" step="0.1" value="${base.icv.minimo}"></div>
        <div class="field"><label>ICV desejável (%)</label><input type="number" id="pl-icv-des" min="0" max="100" step="0.1" value="${base.icv.desejavel}"></div>
        ${SEVERIDADES.map(s => `<div class="field"><label>Peso — ${esc(est.rotulos.severidade[s])}</label><input type="number" id="pl-peso-${s}" min="0" max="100" step="0.5" value="${base.pesos[s]}"></div>`).join('')}
        <div class="field full"><label>Regras bloqueantes (códigos separados por vírgula)</label><input type="text" id="pl-b-regras" maxlength="2000" value="${esc(base.bloqueio.regras.join(', '))}"></div>
        <div class="field"><label>Criticidades bloqueantes (opcional)</label><input type="text" id="pl-b-sev" maxlength="60" placeholder="ex.: critica" value="${esc(base.bloqueio.severidades.join(', '))}"></div>
        <div class="field"><label>Gatilhos bloqueantes</label><input type="text" id="pl-b-gat" maxlength="200" value="${esc(base.bloqueio.gatilhos.join(', '))}"><div class="hint">${Object.keys(est.gatilhos).map(esc).join(', ')}</div></div>
        <div class="field full"><label>Diagnósticos bloqueantes (códigos ou prefixos, ex.: DIAG-DADOS-001)</label><input type="text" id="pl-b-diag" maxlength="400" value="${esc(base.bloqueio.diagnosticos.join(', '))}"></div>
        <div class="field full"><label>Limitações relevantes (levam a "apto com ressalvas")</label><div class="row">${Object.entries(est.tipos_limitacao).map(([k, v]) =>
          `<label class="small"><input type="checkbox" data-lim="${k}" ${base.limitacoes_relevantes.includes(k) ? 'checked' : ''}> ${esc(v)}</label>`).join('')}</div></div>
        <div class="field full"><label>Justificativa da proposta *</label><textarea id="pl-just" maxlength="2000" rows="2"></textarea></div>
        <div class="field full"><button class="btn btn-primary" type="submit">Cadastrar proposta</button></div></form></div></details>`
        : '<p class="muted small mt-12">Propostas de política: Sênior, Gestor de Governança e Administrador.</p>'}`,
    acoes: [{ texto: 'Fechar', onClick: () => recarregar() }] });
  const el = m.el, lista = (id) => el.querySelector(id).value.split(',').map(x => x.trim()).filter(Boolean), n = (id) => parseFloat(el.querySelector(id).value);
  const decidir = async (id, decisao) => {
    let observacao = '';
    if (decisao === 'rejeitar') { observacao = (prompt('Motivo da rejeição:') || '').trim(); if (observacao.length < 5) { toast('Informe o motivo (mínimo de 5 caracteres).', 'err'); return; } }
    try { const p = await api(`/qualidade/politicas/${id}/decisao`, { method: 'POST', body: { decisao, observacao } }); toast(`Política v${p.versao}: ${p.situacao}.`, 'ok'); m.fechar(); politica(est, recarregar); }
    catch (e) { toast(e.message, 'err'); }
  };
  el.querySelectorAll('[data-ap]').forEach(b => b.onclick = () => decidir(b.dataset.ap, 'aprovar'));
  el.querySelectorAll('[data-rj]').forEach(b => b.onclick = () => decidir(b.dataset.rj, 'rejeitar'));
  const form = el.querySelector('#pl-form');
  if (form) form.onsubmit = async (ev) => {
    ev.preventDefault();
    const parametros = { pesos: Object.fromEntries(SEVERIDADES.map(s => [s, n('#pl-peso-' + s)])),
      ict: { minimo: n('#pl-ict-min'), desejavel: n('#pl-ict-des') }, icv: { minimo: n('#pl-icv-min'), desejavel: n('#pl-icv-des') },
      bloqueio: { regras: lista('#pl-b-regras'), severidades: lista('#pl-b-sev'), gatilhos: lista('#pl-b-gat'), diagnosticos: lista('#pl-b-diag') },
      limitacoes_relevantes: [...el.querySelectorAll('[data-lim]:checked')].map(x => x.dataset.lim) };
    try { const p = await api('/qualidade/politicas', { method: 'POST', body: { parametros, justificativa: el.querySelector('#pl-just').value } });
      toast(`Proposta v${p.versao} cadastrada. Aguarda aprovação.`, 'ok'); m.fechar(); politica(est, recarregar); }
    catch (e) { toast(e.message, 'err'); }
  };
}
