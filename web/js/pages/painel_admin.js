// Configurações → Dashboard Administrativo (MVP 1.2). Exclusivo do Administrador. Só indicadores AGREGADOS:
// adoção, utilização, governança e saúde da aplicação. Nenhum ranking de pessoas. "Sem dados" nunca é mostrado como zero.
import { api, badge, esc, fmtBytes, fmtData, modal, pode, sessao, tabela, toast, url } from '../core.js?v=2deb5a918a';
import { ICO, carregando, fmtNum, kpi, painel, resumoLista, semDados } from '../componentes.js?v=2deb5a918a';
import { barrasH, barrasV, linhas, rosca } from '../graficos.js?v=2deb5a918a';

const n = (v, sufixo = '') => v === null || v === undefined ? '<span class="muted">sem dados</span>' : esc(new Intl.NumberFormat('pt-BR').format(v) + sufixo);
const dur = (s) => s === null || s === undefined ? '<span class="muted">sem dados</span>' : s < 90 ? `${esc(String(s).replace('.', ','))} s` : `${esc((s / 60).toFixed(1).replace('.', ','))} min`;
const rotPeriodo = (b, gran) => gran === 'mes' ? `${b.slice(5, 7)}/${b.slice(0, 4)}` : `${b.slice(8, 10)}/${b.slice(5, 7)}`;
const bytes = (b) => b === null || b === undefined ? '<span class="muted">sem dados</span>'
  : esc(b >= 1073741824 ? `${(b / 1073741824).toFixed(1).replace('.', ',')} GB` : fmtBytes(b).replace('.', ','));
const CLS_PERFIL = { administrador: 'gf-a', gestor_governanca: 'gf-b', senior: 'gf-c', analista: 'gf-d', '': 'gf-e' };
// situação → rótulo do painel, cor (só com significado) e explicação. As cinco situações são exclusivas: somam os usuários identificados.
const SITUACOES = { autorizado: ['Autorizados', 'gf-c', 'Concessão individual ativa.'],
  elegivel: ['Aguardando concessão', 'gf-a', 'Membros do grupo de elegibilidade sem concessão individual.'],
  revogado: ['Revogados', 'gf-d', 'Acesso individual retirado.'], bloqueado: ['Bloqueados', 'gf-f', 'Contas na lista de exclusões.'],
  nao_elegivel: ['Não elegíveis', 'gf-nv', 'Contas identificadas que não podem receber acesso: desabilitadas ou não encontradas no diretório, ou fora do grupo de elegibilidade.'] };
const MODO = { ativo: ['ok', 'Ativo'], onedrive: ['ok', 'Ativo (cópia local do OneDrive)'], simulado: ['recomendacao', 'Simulado'], desabilitado: ['nao_verificado', 'Desabilitado'] };

export async function render(view, _partes, vivo) {
  if (!pode('painel_administrativo') || sessao.controle !== 'ligado') {
    view.innerHTML = '<div class="callout callout-warn"><div><b>Dashboard Administrativo indisponível.</b> A página é exclusiva do perfil Administrador.</div></div><p><a class="btn" href="#/configuracoes">← Configurações</a></p>';
    return;
  }
  const f = { dias: '30', de: '', ate: '', perfil: '', funcionalidade: '', origem: '', granularidade: 'dia' };
  const consulta = () => { const p = new URLSearchParams({ granularidade: f.granularidade });
    if (f.dias === 'custom') { if (f.de) p.set('de', f.de); if (f.ate) p.set('ate', f.ate); } else p.set('dias', f.dias);
    ['perfil', 'funcionalidade', 'origem'].forEach(k => { if (f[k]) p.set(k, f[k]); });
    return p.toString(); };

  const carregar = async () => {
    const corpo = view.querySelector('#pa-corpo');
    if (corpo) corpo.setAttribute('aria-busy', 'true');
    let d;
    try { d = await api('/administracao/painel?' + consulta()); }
    catch (e) { if (corpo) { corpo.removeAttribute('aria-busy'); corpo.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; } else throw e; return; }
    if (vivo()) desenhar(d);
  };

  function desenhar(d) {
    const p = d.periodo, a = d.autorizacoes, ac = d.acessos, u = d.utilizacao, o = d.operacao, g = d.governanca, s = d.saude, arm = s.armazenamento;
    const op = (lst, atual) => lst.map(([v, r]) => `<option value="${esc(v)}" ${v === atual ? 'selected' : ''}>${esc(r)}</option>`).join('');
    const rots = ac.serie.map(x => rotPeriodo(x.periodo, p.granularidade));
    const taxa = a && a.taxa_de_adocao;
    const dataBR = (x) => x.split('-').reverse().join('/');
    const recorte = `${{ dia: 'Por dia', semana: 'Por semana', mes: 'Por mês' }[p.granularidade] || ''} · ${dataBR(p.de)} a ${dataBR(p.ate)}`;
    const comUso = taxa && taxa.numerador !== null && taxa.numerador !== undefined ? taxa.numerador : null;
    const somaSit = a ? a.por_situacao.reduce((tot, x) => tot + x.quantidade, 0) : 0;
    const temResultado = [o.analises_concluidas, o.analises_com_falha, o.analises_interrompidas].every(v => v !== null && v !== undefined);
    view.innerHTML = `<p><a class="btn btn-sm" href="#/configuracoes">← Configurações</a></p>
      <div class="section-head"><div><h2>Dashboard Administrativo</h2><p>${esc(d.privacidade)}</p></div>
        <div class="row"><button class="btn" id="pa-catalogo">Catálogo dos indicadores</button><button class="btn btn-primary" id="pa-exportar">Exportar em Excel</button></div></div>
      <div class="card"><div class="toolbar pa-filtros" role="search" aria-label="Filtros do dashboard">
        <select id="pa-dias" aria-label="Período">${op([['7', 'Últimos 7 dias'], ['30', 'Últimos 30 dias'], ['90', 'Últimos 90 dias'], ['custom', 'Período personalizado']], f.dias)}</select>
        <span id="pa-custom" ${f.dias === 'custom' ? '' : 'hidden'}><input type="date" id="pa-de" value="${esc(f.de)}" aria-label="Data inicial"> a <input type="date" id="pa-ate" value="${esc(f.ate)}" aria-label="Data final">
          <button class="btn btn-sm" id="pa-aplicar">Aplicar</button></span>
        <select id="pa-gran" aria-label="Granularidade">${op([['dia', 'Por dia'], ['semana', 'Por semana'], ['mes', 'Por mês']], f.granularidade)}</select>
        <select id="pa-perfil" aria-label="Perfil de acesso">${op([['', 'Todos os perfis'], ...d.filtros.perfis.map(x => [x.id, x.rotulo])], f.perfil)}</select>
        <select id="pa-func" aria-label="Funcionalidade">${op([['', 'Todas as funcionalidades'], ...d.filtros.funcionalidades.map(x => [x.id, x.rotulo])], f.funcionalidade)}</select>
        <select id="pa-origem" aria-label="Origem da importação">${op([['', 'Todas as origens de importação'], ...d.filtros.origens.map(x => [x.id, x.rotulo])], f.origem)}</select></div>
        <p class="muted small">Período: ${esc(p.de.split('-').reverse().join('/'))} a ${esc(p.ate.split('-').reverse().join('/'))} (${p.dias} dia(s)). ${d.dados_desde.auditoria_de_acessos ? `Primeiro registro de auditoria no período: ${esc(fmtData(d.dados_desde.auditoria_de_acessos))}.` : esc(d.dados_desde.observacao)}
          O filtro de perfil vale para acessos e operações (perfil registrado no evento); o de funcionalidade, para as operações funcionais; o de origem, para as importações.</p>
        ${d.notas.map(x => `<div class="callout callout-info"><div>${esc(x)}</div></div>`).join('')}</div>
      <div id="pa-corpo">
      <section class="section" aria-labelledby="pa-s1"><h2 class="titulo-bloco" id="pa-s1">1. Visão geral</h2>
        <div class="kpi-grid">
          ${kpi({ rotulo: 'Usuários autorizados', valor: a ? a.cartoes.autorizados : null, detalhe: 'posição atual', icone: ICO.usuarios, classe: 'k-ok' })}
          ${kpi({ rotulo: 'Usuários ativos', valor: ac.usuarios_ativos, detalhe: 'no período', icone: ICO.atividade })}
          ${kpi({ rotulo: 'Taxa de adoção', valor: taxa ? taxa.percentual : null, sufixo: '%', icone: ICO.adocao,
            detalhe: comUso !== null ? `${fmtNum(comUso)} de ${fmtNum(taxa.denominador)} autorizados` : 'autorizados atuais', dica: taxa ? taxa.base : '' })}
          ${kpi({ rotulo: 'Acessos registrados', valor: ac.total, detalhe: 'no período', icone: ICO.acesso, dica: 'Aberturas da aplicação registradas na auditoria de acessos, no período.' })}
          ${kpi({ rotulo: 'Análises executadas', valor: u.analises_executadas, detalhe: 'no período', icone: ICO.analise })}
          ${kpi({ rotulo: 'Operações funcionais', valor: u.operacoes_funcionais, detalhe: 'no período', icone: ICO.operacoes, dica: 'Gravações, execuções e downloads registrados na auditoria, no período.' })}
        </div></section>

      <section class="section" aria-labelledby="pa-s2"><h2 class="titulo-bloco" id="pa-s2">2. Acessos e adoção</h2>
        <div class="paineis">
          ${painel('Taxa de adoção', comUso === null ? semDados('Sem dados: autorização individual não está em vigor.')
            : rosca([{ rotulo: 'Com utilização', valor: comUso, classe: 'gf-c' }, { rotulo: 'Sem utilização', valor: taxa.denominador - comUso, classe: 'gf-nv' }],
              { centro: 'de adoção', valorCentro: `${fmtNum(taxa.percentual)} %`, rotuloTotal: 'População autorizada' }),
            { sub: 'Autorizados atuais com atividade no período', nota: taxa ? taxa.base : '', classe: 'p-4' })}
          ${painel('Situação das autorizações', a ? barrasH(a.por_situacao.map(x => ({ rotulo: (SITUACOES[x.situacao] || [x.rotulo])[0], valor: x.quantidade,
              classe: (SITUACOES[x.situacao] || [])[1], dica: (SITUACOES[x.situacao] || [])[2] })), { percentual: true, mostrarZeros: true })
            : semDados('Sem dados: autorização individual não está em vigor.'),
            { sub: a ? `${fmtNum(a.cartoes.identificados)} usuários identificados · posição atual` : 'posição atual', classe: 'p-4', nota: !a ? '' : somaSit === a.cartoes.identificados
              ? `As cinco situações somam ${fmtNum(somaSit)}, o total de usuários identificados: cada pessoa está em uma única situação.`
              : `Atenção: as situações somam ${fmtNum(somaSit)} e há ${fmtNum(a.cartoes.identificados)} usuários identificados. A diferença deve ser conferida na Gestão de Acessos.` })}
          ${painel('Autorizados por perfil', a ? rosca(a.por_perfil.map(x => ({ rotulo: x.rotulo, valor: x.quantidade, classe: CLS_PERFIL[x.perfil] })), { centro: 'autorizados' }) : semDados('Sem dados.'),
            { sub: 'posição atual', classe: 'p-4 p-largo' })}
          ${painel('Acessos por período', linhas(rots, [{ nome: 'Acessos', classe: 'gf-a', valores: ac.serie.map(x => x.acessos) }]), { sub: recorte, classe: 'p-6' })}
          ${painel('Usuários ativos por período', linhas(rots, [{ nome: 'Usuários ativos', classe: 'gf-c', valores: ac.serie.map(x => x.usuarios_ativos) }]),
            { sub: recorte, classe: 'p-6', nota: 'Pessoas distintas com atividade em cada período. Cada gráfico tem a própria escala.' })}
          ${painel('Acessos por perfil', barrasH(ac.por_perfil.map(x => ({ rotulo: x.rotulo, valor: x.quantidade })), { percentual: true }), { sub: 'perfil registrado no evento · no período', classe: 'p-4' })}
          ${painel('Indicadores complementares', resumoLista([
            ...(a ? [{ rotulo: 'Já acessaram', valor: n(a.ja_acessaram), detalhe: 'autorizados atuais com algum acesso registrado' },
              { rotulo: 'Novos autorizados', valor: n(a.novos_autorizados_no_periodo), detalhe: 'concessões no período' },
              { rotulo: 'Autorizados sem utilização', valor: n(a.autorizados_sem_utilizacao_no_periodo), detalhe: 'sem atividade no período' }] : []),
            { rotulo: 'Sessões (estimativa)', valor: n(ac.sessoes), detalhe: 'não é dado coletado', dica: 'Estimativa: blocos de atividade com intervalo de até 30 minutos. Não é dado coletado.' },
            { rotulo: 'Recusas sem identidade', valor: n(ac.recusados_sem_identidade), detalhe: 'acesso direto ao serviço', dica: 'Acesso direto ao serviço, sem passar pela autenticação (inclui verificações técnicas). Não é uma pessoa.' },
            { rotulo: 'Recusas de pessoas identificadas', valor: n(ac.recusados_de_pessoas_identificadas), detalhe: 'no período' }], { colunas: 2 }), { sub: 'acesso e segurança', classe: 'p-8' })}
        </div></section>

      <section class="section" aria-labelledby="pa-s3"><h2 class="titulo-bloco" id="pa-s3">3. Utilização das funcionalidades</h2>
        <div class="paineis">
          ${painel('Produção no período', resumoLista([
            { rotulo: 'Projetos cadastrados', valor: n(u.projetos_cadastrados) }, { rotulo: 'Projetos analisados', valor: n(u.projetos_analisados), detalhe: 'projetos distintos' },
            { rotulo: 'Artefatos importados', valor: n(u.artefatos_importados), detalhe: 'cada versão conta' }, { rotulo: 'Análises avulsas', valor: n(u.analises_avulsas) },
            { rotulo: 'Documentos técnicos', valor: n(u.documentos_tecnicos_entregues), detalhe: 'entregues (downloads)' }, { rotulo: 'Pareceres emitidos', valor: n(u.pareceres_emitidos) },
            { rotulo: 'Matrizes de conformidade', valor: n(u.matrizes_entregues), detalhe: 'entregues (downloads)' }]), { sub: recorte, classe: 'p-4' })}
          ${painel('Operações por funcionalidade', barrasH(u.por_funcionalidade.map(x => ({ rotulo: x.rotulo, valor: x.quantidade })), { percentual: true }), { sub: 'gravações, execuções e downloads · no período', classe: 'p-4' })}
          ${painel('Importações por origem', barrasH(u.importacoes_por_origem.map(x => ({ rotulo: x.rotulo, valor: x.quantidade })), { classe: 'gf-c', percentual: true }), { sub: 'importações concluídas · no período', classe: 'p-4 p-largo' })}
          ${painel('Análises executadas por período', barrasV(u.serie_analises.map(x => ({ rotulo: rotPeriodo(x.periodo, p.granularidade), valor: x.quantidade })), { titulo: 'Análises por período' }), { sub: recorte, classe: 'p-6' })}
          ${painel('Documentos técnicos entregues por período', barrasV(u.serie_documentos.map(x => ({ rotulo: rotPeriodo(x.periodo, p.granularidade), valor: x.quantidade })), { classe: 'gf-b', titulo: 'Documentos técnicos entregues por período' }), { sub: recorte, classe: 'p-6' })}
          ${painel('Resultado das execuções', temResultado ? rosca([{ rotulo: 'Concluídas', valor: o.analises_concluidas, classe: 'gf-ok' }, { rotulo: 'Com falha', valor: o.analises_com_falha, classe: 'gf-erro' },
              { rotulo: 'Interrompidas', valor: o.analises_interrompidas, classe: 'gf-nv' }], o.taxa_de_sucesso === null || o.taxa_de_sucesso === undefined ? { centro: 'análises' } : { centro: 'de sucesso', valorCentro: `${fmtNum(o.taxa_de_sucesso)} %` })
            : semDados('Sem dados: indicador indisponível neste período.'), { sub: 'análises do período', classe: 'p-4', nota: 'Interrompida: execução sem data de término registrada.' })}
          ${painel('Tempo de execução e importações', resumoLista([
            { rotulo: 'Duração média', valor: dur(o.duracao_media_s), detalhe: `${fmtNum(o.duracoes_consideradas)} execução(ões) consideradas` }, { rotulo: 'Duração mediana', valor: dur(o.duracao_mediana_s) },
            { rotulo: 'Duração — percentil 95', valor: dur(o.duracao_p95_s), detalhe: `exige ${o.minimo_para_p95} execuções ou mais` },
            { rotulo: 'Importações concluídas', valor: n(o.importacoes_concluidas) }, { rotulo: 'Importações com falha', valor: n(o.importacoes_com_falha) }], { colunas: 2 }), { sub: 'análises e importações do período', classe: 'p-8' })}
        </div></section>

      <section class="section" aria-labelledby="pa-s4"><h2 class="titulo-bloco" id="pa-s4">4. Governança e segurança</h2>
        <div class="paineis">
          ${painel('Regras e pareceres', resumoLista([
            ...(g.regras ? [{ rotulo: 'Regras cadastradas', valor: n(g.regras.cadastradas) }, { rotulo: 'Regras aprovadas', valor: n(g.regras.aprovadas) }, { rotulo: 'Regras pendentes', valor: n(g.regras.pendentes) },
              { rotulo: 'Habilitadas no QA', valor: n(g.regras.habilitadas_no_qa), detalhe: 'em uso como conformidade' }, { rotulo: 'Não habilitadas no QA', valor: n(g.regras.nao_habilitadas_no_qa), detalhe: 'cadastradas sem uso no QA' }]
              : [{ rotulo: 'Regras', valor: n(null) }]),
            { rotulo: 'Pareceres emitidos', valor: n(g.pareceres_emitidos), detalhe: 'no período' },
            { rotulo: 'Aprovam regras', valor: n(g.com_permissao_de_aprovar_regras), detalhe: 'pessoas com a permissão individual' }]), { sub: 'regras: posição atual', classe: 'p-4', nota: g.regras ? g.regras.observacao : '' })}
          ${painel('Alterações administrativas de acesso', g.gestao_de_acessos ? barrasH([['Concessões', 'concessoes'], ['Migrações do MVP 1.1', 'migracoes'], ['Revogações', 'revogacoes'],
            ['Reativações', 'reativacoes'], ['Alterações de perfil', 'alteracoes_de_perfil'], ['Alterações de permissões', 'alteracoes_de_permissoes'], ['Tentativas recusadas', 'tentativas_recusadas']]
            .map(([r, k]) => ({ rotulo: r, valor: g.gestao_de_acessos[k] || 0 })), { classe: 'gf-b' }) : semDados('Sem dados: autorização individual não está em vigor.'), { sub: 'no período', classe: 'p-4' })}
          ${painel('Recusas por motivo', barrasH(ac.recusas_por_motivo.map(x => ({ rotulo: x.motivo, valor: x.quantidade })), { classe: 'gf-d' }),
            { sub: 'no período', classe: 'p-4 p-largo', nota: 'Recusa sem identidade é acesso direto ao serviço (inclui verificações técnicas), não é uma pessoa.' })}
        </div></section>

      <section class="section" aria-labelledby="pa-s5"><h2 class="titulo-bloco" id="pa-s5">5. Saúde da aplicação <span class="muted small">(coleta de ${esc(fmtData(s.coletado_em))})</span></h2>
        <div class="paineis">
          ${painel('Serviço e recursos', resumoLista([
            { rotulo: 'Serviço QACargas', valor: badge('ok', 'Em execução'), detalhe: `processo desde ${fmtData(s.servico.processo_iniciado_em)}` },
            { rotulo: 'Memória do processo', valor: bytes(s.memoria.processo_bytes), detalhe: 'instantâneo; só o QA Local' },
            { rotulo: 'CPU do processo', valor: s.cpu.percentual_no_intervalo === null ? n(s.cpu.percentual_medio_desde_o_inicio, ' %') : n(s.cpu.percentual_no_intervalo, ' %'),
              detalhe: s.cpu.percentual_no_intervalo === null ? 'média desde o início do processo' : `últimos ${s.cpu.intervalo_s} s` },
            { rotulo: 'Disponibilidade histórica', valor: n(null), detalhe: 'não medida: não há coleta periódica' }]), { sub: 'só o processo do QA Local', classe: 'p-6' })}
          ${painel('Armazenamento', resumoLista([
            { rotulo: 'Banco de dados', valor: bytes(arm.banco_bytes) }, { rotulo: 'Artefatos', valor: bytes(arm.artefatos_bytes), detalhe: `${fmtNum(arm.artefatos_arquivos)} arquivo(s)` },
            { rotulo: 'Logs', valor: bytes(arm.logs_bytes), detalhe: `auditoria: ${fmtBytes(arm.auditoria_bytes || 0).replace('.', ',')}` },
            { rotulo: 'Espaço livre', valor: arm.disco ? bytes(arm.disco.livre_bytes) : n(null), detalhe: arm.disco ? `volume ${arm.disco.volume}` : '' }]),
            { sub: `medido em ${fmtData(arm.medido_em)}`, classe: 'p-6', nota: 'Os tamanhos em disco valem por dez minutos.' })}
          ${painel('Integrações e inteligência artificial', tabela([{ t: 'Módulo', r: x => `<span class="lin-titulo">${esc(x.nome)}</span>` },
          { t: 'Modo configurado', r: x => badge(...(MODO[x.modo_configurado] || ['nao_verificado', x.modo_configurado])) },
          { t: 'Última operação registrada', r: x => x.ultima_operacao_registrada ? `${esc(x.ultima_operacao_registrada.operacao)} — ${x.ultima_operacao_registrada.resultado === 'ok' ? badge('ok', 'ok') : badge('erro', x.ultima_operacao_registrada.resultado)} <span class="small muted">${esc(fmtData(x.ultima_operacao_registrada.em))}</span>` : '<span class="muted">nenhuma registrada</span>' },
          { t: 'No período (sucessos / falhas)', r: x => { const i = o.integracoes.find(y => y.integracao === x.id); return i ? `${i.sucessos} / ${i.falhas}` : '<span class="muted">sem registros</span>'; } }],
          Object.entries(s.integracoes).map(([id, x]) => ({ id, ...x }))),
            { sub: 'modo configurado e operações registradas', classe: 'p-12', nota: 'O modo configurado não é prova de disponibilidade: nenhuma consulta é feita ao JIRA nem ao SharePoint ao abrir esta página.' })}
        </div></section>
      </div>`;
    const q = (x) => view.querySelector(x);
    q('#pa-dias').onchange = (ev) => { f.dias = ev.target.value; if (f.dias === 'custom') { q('#pa-custom').hidden = false; return; } carregar(); };
    q('#pa-aplicar').onclick = () => { f.de = q('#pa-de').value; f.ate = q('#pa-ate').value; if (!f.de || !f.ate) { toast('Informe a data inicial e a final.', 'err'); return; } carregar(); };
    [['#pa-gran', 'granularidade'], ['#pa-perfil', 'perfil'], ['#pa-func', 'funcionalidade'], ['#pa-origem', 'origem']].forEach(([sel, k]) => q(sel).onchange = (ev) => { f[k] = ev.target.value; carregar(); });
    q('#pa-catalogo').onclick = () => modal({ titulo: 'Catálogo dos indicadores', largura: 1100, acoes: [{ texto: 'Fechar' }],
      corpo: tabela([{ t: 'Indicador', r: x => `<b>${esc(x.nome)}</b><div class="small muted">${esc(x.descricao)}</div>` }, { t: 'Regra de cálculo', r: x => `<span class="small">${esc(x.regra)}</span>` },
        { t: 'Fonte', r: x => `<span class="small">${esc(x.fonte)}</span>` }, { t: 'Granularidade e dimensões', r: x => `<span class="small">${esc(x.granularidade)} · ${esc(x.dimensoes)}</span>` },
        { t: 'Duplicidades', r: x => `<span class="small">${esc(x.duplicidades)}</span>` }, { t: 'Limitações', r: x => `<span class="small">${esc(x.limitacoes)}</span>` },
        { t: 'Disponível desde', r: x => `<span class="small">${esc(x.disponivel_desde)}</span>` }], d.catalogo) });
    q('#pa-exportar').onclick = async (ev) => {
      const b = ev.currentTarget; b.disabled = true;
      try {
        const r = await fetch(url('api/administracao/painel/exportar?' + consulta()));
        if (!r.ok) { let msg = `Não foi possível exportar (erro ${r.status}).`; try { msg = (await r.json()).detail || msg; } catch { /* sem corpo */ } throw new Error(msg); }
        const m = (r.headers.get('content-disposition') || '').match(/filename="?([^";]+)"?/i);
        const end = URL.createObjectURL(await r.blob());
        const lk = Object.assign(document.createElement('a'), { href: end, download: m ? m[1] : 'qa_cargas_dashboard_administrativo.xlsx' });
        document.body.appendChild(lk); lk.click(); lk.remove(); setTimeout(() => URL.revokeObjectURL(end), 4000);
        toast('Planilha gerada. A exportação foi registrada na auditoria.', 'ok');
      } catch (e) { toast(e.message, 'err'); }
      b.disabled = false;
    };
  }
  view.innerHTML = `<div id="pa-corpo">${carregando('Calculando os indicadores…')}</div>`;
  await carregar();
}
