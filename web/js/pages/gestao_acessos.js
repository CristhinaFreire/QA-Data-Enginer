// Configurações → Gestão de Acessos (MVP 1.2). Exclusiva do Administrador.
// A tela só mostra e pede: quem valida, grava e audita é o servidor. A listagem vem do diretório corporativo e do registro
// de autorizações individuais — não depende de a pessoa já ter acessado. O grupo do Active Directory é só elegibilidade.
import { api, badge, esc, fmtData, modal, pode, semAcento, sessao, tabela, toast } from '../core.js?v=2deb5a918a';
import { kpi } from '../componentes.js?v=2deb5a918a';

const COR_SIT = { autorizado: 'ok', elegivel: 'media', revogado: 'recomendacao', bloqueado: 'erro', nao_elegivel: 'nao_verificado' };
const CONTA = { habilitada: ['ok', 'Habilitada'], desabilitada: ['erro', 'Desabilitada'], nao_encontrada: ['erro', 'Não encontrada'], nao_verificada: ['nao_verificado', 'Não verificada'] };
const GRUPO = { direto: 'Membro', indireto: 'Membro (grupo aninhado)', fora: 'Fora do grupo', membro: 'Membro' };
const OPER = { migracao: 'Migração dos acessos do MVP 1.1', concessao: 'Concessão de acesso', alteracao_de_perfil: 'Alteração de perfil',
  alteracao_de_permissoes: 'Alteração de permissões', revogacao: 'Revogação', reativacao: 'Reativação' };
const quando = (v) => v ? fmtData(String(v).includes('T') ? v : String(v).replace(' ', 'T') + 'Z') : '—';
const cartao = (rot, valor, pe = '', cls = '', dica = '') => kpi({ rotulo: rot, valor, detalhe: pe, classe: cls, dica });

export async function render(view, _partes, vivo) {
  if (sessao.controle !== 'ligado' || !pode('gestao_de_acessos')) {
    view.innerHTML = '<div class="callout callout-warn"><div><b>Gestão de Acessos indisponível.</b> A página é exclusiva do perfil Administrador e exige a autorização individual em vigor.</div></div><p><a class="btn" href="#/configuracoes">← Configurações</a></p>';
    return;
  }
  const filtro = { busca: '', perfil: '', situacao: '', aprova: '', uso: '' };
  let d = null;

  const carregar = async (atualizar = false) => {
    d = await api('/acesso/gestao' + (atualizar ? '?atualizar=true' : ''));
    if (vivo()) desenhar();
  };
  const rotPerm = (id) => (d.permissoes.find(p => p.id === id) || {}).rotulo || id;
  const resumoPerm = (lista) => lista.length ? lista.map(p => `<li>${esc(rotPerm(p))}</li>`).join('') : '<li class="muted">nenhuma permissão individual</li>';
  const estado = (perfil, permissoes, situacao) => `<table class="tbl"><tr><td class="muted col-chave">Perfil</td><td>${esc((d.perfis.find(p => p.id === perfil) || {}).rotulo || '—')}</td></tr>
    <tr><td class="muted col-chave">Situação</td><td>${esc(situacao)}</td></tr><tr><td class="muted col-chave">Permissões individuais</td><td><ul class="lista-compacta">${resumoPerm(permissoes)}</ul></td></tr></table>`;
  const antesDepois = (u, novo) => `<div class="grid grid-2 mt-8"><div><h4 class="titulo-bloco small">Hoje</h4>${estado(u.perfil, u.permissoes, u.situacao_rotulo)}</div>
    <div><h4 class="titulo-bloco small">Depois da confirmação</h4>${estado(novo.perfil, novo.permissoes, novo.situacao)}</div></div>`;
  const campoJust = '<div class="field full mt-8"><label for="ga-just">Justificativa <span class="muted">(obrigatória; fica no histórico e na auditoria)</span></label><textarea id="ga-just" rows="3" maxlength="1000"></textarea></div>';
  const campoFontes = () => `<div class="callout callout-warn mt-8"><div>${esc(d.aviso_fontes)}</div></div>
    <label class="check-label"><input type="checkbox" id="ga-fontes"> Confirmo que esta pessoa está autorizada a acessar essas fontes.</label>`;
  const justificativa = (el) => { const j = el.querySelector('#ga-just').value.trim(); if (j.length < 10) throw new Error('Informe a justificativa (mínimo de 10 caracteres).'); return j; };
  const concluir = async (texto) => { toast(texto, 'ok'); await carregar(); };
  const opcoesPerfil = (atual) => d.perfis.map(p => `<option value="${p.id}" ${p.id === atual ? 'selected' : ''}>${esc(p.rotulo)}</option>`).join('');
  const caixasPerm = (marcadas, perfil) => {
    const pode = d.perfis_que_podem_receber_permissao.includes(perfil);
    return `<div id="ga-perms">${d.permissoes.map(p => `<label class="check-label"><input type="checkbox" data-perm="${p.id}" ${marcadas.includes(p.id) && pode ? 'checked' : ''} ${pode ? '' : 'disabled'}> ${esc(p.rotulo)}</label>
        <ul class="lista-compacta small muted">${p.operacoes.map(o => `<li>${esc(o)}</li>`).join('')}</ul>`).join('')}
      <div class="muted small">${pode ? 'Permissões individuais: nenhum perfil as concede sozinho.' : 'Este perfil não pode receber permissões de aprovação nem de decisão de qualidade (só Coordenador e Sênior).'}</div></div>`;
  };
  const marcadas = (el) => [...el.querySelectorAll('[data-perm]:checked')].map(c => c.dataset.perm);

  // ---------------------------------------------------------------- ações sobre um registro
  const alterarPerfil = (u) => {
    const m = modal({ titulo: `Alterar perfil — ${u.nome || u.login}`, largura: 760, corpo: `<div class="field"><label for="ga-perfil">Novo perfil profissional</label><select id="ga-perfil">${opcoesPerfil(u.perfil)}</select></div>
      <div id="ga-previa"></div><p class="muted small">Alterar o perfil nunca concede permissão de aprovação. Permissões que o novo perfil não pode ter são retiradas.</p>${campoJust}`,
      acoes: [{ texto: 'Cancelar' }, { texto: 'Confirmar alteração', classe: 'btn-primary', onClick: async (el) => {
        const perfil = el.querySelector('#ga-perfil').value;
        if (perfil === u.perfil) throw new Error('Escolha um perfil diferente do atual.');
        await api(`/acesso/gestao/usuarios/${encodeURIComponent(u.sid)}/perfil`, { method: 'PUT', body: { perfil, justificativa: justificativa(el), versao: u.versao } });
        await concluir('Perfil alterado e registrado.');
      } }] });
    const previa = () => { const perfil = m.el.querySelector('#ga-perfil').value;
      m.el.querySelector('#ga-previa').innerHTML = antesDepois(u, { perfil, permissoes: d.perfis_que_podem_receber_permissao.includes(perfil) ? u.permissoes : [], situacao: u.situacao_rotulo }); };
    m.el.querySelector('#ga-perfil').onchange = previa; previa();
  };
  const gerenciarPermissoes = (u) => {
    const m = modal({ titulo: `Gerenciar permissões — ${u.nome || u.login}`, largura: 760, corpo: `<p class="small">Perfil: <b>${esc(u.perfil_rotulo)}</b></p>${caixasPerm(u.permissoes, u.perfil)}<div id="ga-previa"></div>${campoJust}`,
      acoes: [{ texto: 'Cancelar' }, { texto: 'Confirmar permissões', classe: 'btn-primary', onClick: async (el) => {
        await api(`/acesso/gestao/usuarios/${encodeURIComponent(u.sid)}/permissoes`, { method: 'PUT', body: { permissoes: marcadas(el), justificativa: justificativa(el), versao: u.versao } });
        await concluir('Permissões alteradas e registradas.');
      } }] });
    const previa = () => { m.el.querySelector('#ga-previa').innerHTML = antesDepois(u, { perfil: u.perfil, permissoes: marcadas(m.el), situacao: u.situacao_rotulo }); };
    m.el.querySelectorAll('[data-perm]').forEach(c => c.onchange = previa); previa();
  };
  const revogar = (u) => modal({ titulo: `Revogar acesso — ${u.nome || u.login}`, largura: 640,
    corpo: `<p>A revogação vale a partir do próximo pedido, mesmo com a página aberta, e prevalece sobre o grupo do Active Directory. Nada é excluído: projetos, análises, aprovações e registros dessa pessoa ficam preservados.</p>${campoJust}`,
    acoes: [{ texto: 'Cancelar' }, { texto: 'Revogar acesso', classe: 'btn-danger', onClick: async (el) => {
      await api(`/acesso/gestao/usuarios/${encodeURIComponent(u.sid)}/revogacao`, { method: 'POST', body: { justificativa: justificativa(el), versao: u.versao } });
      await concluir('Acesso revogado e registrado.');
    } }] });
  const reativar = (u) => modal({ titulo: `Reativar acesso — ${u.nome || u.login}`, largura: 720,
    corpo: `<p>A conta é conferida de novo no diretório corporativo (habilitada, elegível e fora das exclusões). O perfil e as permissões voltam como estavam:</p>
      ${estado(u.perfil, u.permissoes, 'Autorizado')}${campoFontes()}${campoJust}`,
    acoes: [{ texto: 'Cancelar' }, { texto: 'Reativar acesso', classe: 'btn-primary', onClick: async (el) => {
      if (!el.querySelector('#ga-fontes').checked) throw new Error('Confirme a autorização de acesso às fontes integradas.');
      await api(`/acesso/gestao/usuarios/${encodeURIComponent(u.sid)}/reativacao`, { method: 'POST', body: { justificativa: justificativa(el), confirmacao_fontes: true, versao: u.versao } });
      await concluir('Acesso reativado e registrado.');
    } }] });
  const conceder = (c) => {
    const m = modal({ titulo: `Conceder acesso — ${c.nome || c.login}`, largura: 760, corpo: `<table class="tbl">
        <tr><td class="muted col-chave">Identidade corporativa</td><td>${esc(c.nome || '—')} · <span class="mono small">${esc(c.login)}</span> · ${esc(c.email || 'sem e-mail')}</td></tr>
        <tr><td class="muted col-chave">Conta no Active Directory</td><td>${badge(...(CONTA[c.conta_ad] || CONTA.nao_verificada))}</td></tr>
        <tr><td class="muted col-chave">Elegibilidade</td><td>${c.excepcional ? badge('recomendacao', 'Fora do grupo — concessão excepcional') : badge('ok', 'Membro do grupo de elegibilidade')}</td></tr></table>
      <div class="field mt-8"><label for="ga-perfil">Perfil profissional</label><select id="ga-perfil">${opcoesPerfil('analista')}</select></div>
      <div id="ga-caixa"></div>${campoFontes()}${campoJust}`,
      acoes: [{ texto: 'Cancelar' }, { texto: 'Conceder acesso', classe: 'btn-primary', onClick: async (el) => {
        if (!el.querySelector('#ga-fontes').checked) throw new Error('Confirme a autorização de acesso às fontes integradas.');
        await api('/acesso/gestao/concessoes', { method: 'POST', body: { sid: c.sid, perfil: el.querySelector('#ga-perfil').value, permissoes: marcadas(el),
          justificativa: justificativa(el), confirmacao_fontes: true, excepcional: !!c.excepcional } });
        await concluir('Acesso concedido e registrado.');
      } }] });
    const caixa = () => { m.el.querySelector('#ga-caixa').innerHTML = caixasPerm([], m.el.querySelector('#ga-perfil').value); };
    m.el.querySelector('#ga-perfil').onchange = caixa; caixa();
  };
  const pesquisarParaConceder = () => {
    const m = modal({ titulo: 'Conceder acesso', largura: 860, corpo: `<p class="small">Pesquise o colaborador pelo nome ou e-mail corporativo no diretório. ${d.concessao_excepcional ? 'A concessão excepcional a contas fora do grupo está habilitada nesta instalação.'
        : 'Só membros do grupo de elegibilidade podem receber acesso: a concessão excepcional a contas fora do grupo está desabilitada.'}</p>
      <div class="toolbar"><input type="search" id="ga-q" placeholder="Nome ou e-mail (mínimo de 3 caracteres)" aria-label="Pesquisar no diretório"><button class="btn btn-sm" type="button" id="ga-buscar">Pesquisar</button></div><div id="ga-res"></div>`,
      acoes: [{ texto: 'Fechar' }] });
    const buscar = async () => {
      const res = m.el.querySelector('#ga-res'), q = m.el.querySelector('#ga-q').value.trim();
      if (q.length < 3) { res.innerHTML = '<p class="muted small">Informe ao menos 3 caracteres.</p>'; return; }
      res.innerHTML = '<span class="spinner dark"></span>';
      let r;
      try { r = await api('/acesso/gestao/pesquisa?' + new URLSearchParams({ texto: q })); } catch (e) { res.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; return; }
      res.innerHTML = tabela([{ t: 'Colaborador', r: x => `<b>${esc(x.nome || '—')}</b><div class="mono small muted">${esc(x.email || x.login)}</div>` },
        { t: 'Conta', r: x => badge(...(CONTA[x.conta_ad] || CONTA.nao_verificada)) }, { t: 'Grupo', r: x => esc(GRUPO[x.grupo] || x.grupo) },
        { t: 'Situação', r: x => `${badge(COR_SIT[x.situacao], x.situacao_rotulo)}<div class="small muted">${esc(x.motivo || '')}</div>` },
        { t: '', r: x => x.pode_conceder ? `<button class="btn btn-sm btn-primary" data-conc="${r.resultados.indexOf(x)}">Selecionar</button>` : '' }], r.resultados, { vazioTxt: 'Nenhuma conta encontrada.' });
      res.querySelectorAll('[data-conc]').forEach(b => b.onclick = () => conceder(r.resultados[+b.dataset.conc]));
    };
    m.el.querySelector('#ga-buscar').onclick = buscar;
    m.el.querySelector('#ga-q').onkeydown = (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); buscar(); } };
  };
  const abrirMatriz = async () => {
    const mt = await api('/acesso/gestao/matriz');
    const cel = (v) => v === 'sim' ? badge('ok', 'Sim') : v === 'individual' ? badge('media', 'Permissão individual') : '<span class="muted">Não</span>';
    modal({ titulo: 'Permissões de cada perfil', largura: 980, acoes: [{ texto: 'Fechar' }],
      corpo: `${tabela([{ t: 'Operação', r: l => `${esc(l.operacao)}${l.exige ? `<div class="small muted">Exige: ${esc(l.exige)}</div>` : ''}` },
        ...mt.perfis.map(p => ({ t: p.rotulo, r: l => cel(l.perfis[p.id]) }))], mt.linhas)}
        <h4 class="titulo-bloco small mt-12">O que cada permissão individual abrange</h4>
        ${mt.permissoes_individuais.map(p => `<p class="small"><b>${esc(p.rotulo)}</b></p><ul class="lista-compacta small">${p.operacoes.map(o => `<li>${esc(o)}</li>`).join('')}</ul>`).join('')}
        <p class="small muted">${esc(mt.nao_depende_de_permissao)}</p>
        <ul class="lista-compacta small mt-8">${mt.observacoes.map(o => `<li>${esc(o)}</li>`).join('')}</ul>` });
  };
  const abrirHistorico = async (u) => {
    const h = await api('/acesso/gestao/historico?limite=200' + (u ? '&sid=' + encodeURIComponent(u.sid) : ''));
    const ret = (x) => x ? `${esc(x.perfil_rotulo || '')} · ${esc(x.situacao === 'ativa' ? 'ativa' : 'revogada')}${(x.permissoes || []).length ? ' · ' + x.permissoes.map(p => esc(rotPerm(p))).join('; ') : ''}` : '—';
    modal({ titulo: u ? `Histórico administrativo — ${u.nome || u.login}` : 'Histórico das alterações administrativas', largura: 1040, acoes: [{ texto: 'Fechar' }],
      corpo: `<p class="muted small">Registro só de acréscimo: não pode ser alterado nem excluído pela aplicação.</p>${tabela([{ t: 'Quando', cls: 'nowrap', r: e => quando(e.em) },
        { t: 'Operação', r: e => `${esc(OPER[e.operacao] || e.operacao)}<div class="small muted">${esc(e.origem)}</div>` },
        { t: 'Usuário afetado', r: e => `${esc(e.alvo_nome || '—')}<div class="mono small muted">${esc(e.alvo_email || e.alvo_sam || e.alvo_sid)}</div>` },
        { t: 'Antes → depois', r: e => `<span class="small">${ret(e.antes)} → ${ret(e.depois)}</span>` },
        { t: 'Justificativa', r: e => `<span class="small">${esc(e.justificativa || '—')}</span>${e.confirmacao_fontes ? '<div class="small muted">acesso às fontes confirmado</div>' : ''}` },
        { t: 'Responsável', r: e => `<span class="mono small">${esc(e.administrador_email || e.administrador_login)}</span>` },
        { t: 'Resultado', r: e => e.resultado === 'ok' ? badge('ok', 'Concluída') : `${badge('erro', 'Recusada')}<div class="small muted">${esc(e.motivo || '')}</div>` }], h.eventos, { vazioTxt: 'Nenhuma alteração registrada.' })}` });
  };

  // ---------------------------------------------------------------- tela
  function desenhar() {
    const c = d.cartoes, b = semAcento(filtro.busca);
    const lista = d.usuarios.filter(u => (!b || semAcento(`${u.nome} ${u.email} ${u.login}`).includes(b)) && (!filtro.perfil || u.perfil === filtro.perfil)
      && (!filtro.situacao || u.situacao === filtro.situacao) && (!filtro.aprova || (filtro.aprova === 'sim') === u.aprova_regras)
      && (!filtro.uso || (filtro.uso === 'sim') === u.ja_acessou));
    const op = (lst, atual) => lst.map(([v, r]) => `<option value="${v}" ${v === atual ? 'selected' : ''}>${esc(r)}</option>`).join('');
    view.innerHTML = `<p><a class="btn btn-sm" href="#/configuracoes">← Configurações</a></p>
      <div class="section-head"><div><h2>Gestão de Acessos</h2><p>A autenticação é a do Windows. O grupo ${d.grupos_de_elegibilidade.map(g => `<b>${esc(g)}</b>`).join(', ') || '(nenhum)'} define quem é <b>elegível</b>; o acesso só existe com a concessão individual feita aqui.</p></div>
        <div class="row"><button class="btn btn-primary" id="ga-conceder">Conceder acesso</button><button class="btn" id="ga-matriz">Permissões de cada perfil</button>
          <button class="btn" id="ga-hist">Histórico das alterações</button><button class="btn" id="ga-atualizar" title="Consulta de novo o diretório corporativo (no máximo uma vez a cada 30 segundos)">Atualizar do Active Directory</button></div></div>
      ${d.diretorio === 'simulado' ? '<div class="callout callout-warn"><div><b>Diretório simulado:</b> as contas abaixo são fictícias (ambiente de desenvolvimento e homologação).</div></div>' : ''}
      ${d.aviso ? `<div class="callout callout-warn"><div>${esc(d.aviso)}</div></div>` : ''}
      <div class="kpi-grid kpi-grid-7" id="ga-cartoes">${cartao('Usuários identificados', c.identificados, 'grupo e registros', '', 'Pessoas do grupo de elegibilidade e pessoas com registro de autorização. É a soma das cinco situações: autorizados, aguardando concessão, revogados, bloqueados e não elegíveis.')}${cartao('Autorizados', c.autorizados, 'concessão individual ativa', 'k-ok')}
        ${cartao('Aguardando concessão', c.aguardando_concessao, 'elegíveis sem acesso')}${cartao('Revogados', c.revogados, 'acesso retirado', c.revogados ? 'k-warn' : '')}
        ${cartao('Bloqueados', c.bloqueados, 'lista de exclusões', c.bloqueados ? 'k-warn' : '')}${cartao('Não elegíveis', c.nao_elegiveis, 'não podem receber acesso', '', 'Contas identificadas que não podem receber acesso: desabilitadas ou não encontradas no diretório, ou fora do grupo de elegibilidade.')}
        ${cartao('Autorizados sem utilização', c.autorizados_sem_utilizacao, 'nenhum acesso registrado', 'k-nv')}</div>
      <div class="card mt-14"><div class="toolbar pa-filtros" role="search" aria-label="Filtros da listagem">
          <input type="search" id="ga-busca" placeholder="Pesquisar por nome ou e-mail" value="${esc(filtro.busca)}" aria-label="Pesquisar colaborador">
          <select id="ga-f-perfil" aria-label="Filtrar por perfil">${op([['', 'Todos os perfis'], ...d.perfis.map(p => [p.id, p.rotulo])], filtro.perfil)}</select>
          <select id="ga-f-sit" aria-label="Filtrar por situação">${op([['', 'Todas as situações'], ...Object.entries(d.situacoes)], filtro.situacao)}</select>
          <select id="ga-f-aprova" aria-label="Filtrar por aprovação de regras">${op([['', 'Aprovação de regras: todos'], ['sim', 'Aprova regras'], ['nao', 'Não aprova regras']], filtro.aprova)}</select>
          <select id="ga-f-uso" aria-label="Filtrar por utilização">${op([['', 'Utilização: todos'], ['sim', 'Já acessou'], ['nao', 'Nenhum acesso registrado']], filtro.uso)}</select></div>
        <p class="muted small" aria-live="polite">${lista.length} de ${d.usuarios.length} colaborador(es). Lista do diretório obtida em ${quando(d.membros_obtidos_em)}. O último acesso vem da auditoria e não decide a situação.</p>
        <div id="ga-lista">${tabela([
          { t: 'Colaborador', r: u => `<b>${esc(u.nome || '—')}</b><div class="mono small muted">${esc(u.email || 'sem e-mail')}</div><div class="mono small muted">${esc(u.login)}</div>` },
          { t: 'Perfil', cls: 'nowrap', r: u => u.perfil ? `<b>${esc(u.perfil_rotulo)}</b>` : '<span class="muted">—</span>' },
          { t: 'Conta no AD e grupo', r: u => `${badge(...(CONTA[u.conta_ad] || CONTA.nao_verificada))}<div class="small muted nowrap">${esc(GRUPO[u.grupo] || u.grupo)}</div>` },
          { t: 'Situação da autorização', r: u => `${badge(COR_SIT[u.situacao], u.situacao_rotulo)}${u.motivo ? `<div class="small muted">${esc(u.motivo)}</div>` : ''}${u.registro_sem_efeito ? '<div class="small txt-rec">há registro de autorização, sem efeito</div>' : ''}` },
          { t: 'Permissões adicionais', r: u => u.situacao !== 'autorizado' ? '<span class="muted">—</span>'
            : [u.aprova_regras ? badge('ok', 'Aprovar regras') : '', u.decide_qualidade ? badge('ok', 'Decidir qualidade') : '', u.administra ? badge('media', 'Administração') : '']
              .filter(Boolean).join(' ') || '<span class="muted">Nenhuma</span>' },
          { t: 'Concessão', r: u => u.concedido_em ? `${quando(u.concedido_em)}<div class="small muted">${esc(u.origem_rotulo)}</div>` : '<span class="muted">—</span>' },
          { t: 'Utilização', r: u => u.ja_acessou ? `Já acessou<div class="small muted">último: ${quando(u.ultimo_acesso)}</div>` : '<span class="muted">Nenhum acesso registrado</span>' },
          { t: 'Ações', r: u => { const i = d.usuarios.indexOf(u); const a = [];
            if (u.situacao === 'elegivel') a.push(['conc', 'Conceder acesso', 'btn-primary']);
            const eu = (u.login || '').toLowerCase() === (sessao.login || '').toLowerCase();   // o próprio perfil e as próprias permissões dependem de outro Administrador
            if (u.situacao === 'autorizado') a.push(...(eu ? [] : [['perfil', 'Alterar perfil', ''], ['perms', 'Gerenciar permissões', '']]), ['revogar', 'Revogar acesso', 'btn-danger']);
            if (u.situacao === 'revogado') a.push(['reativar', 'Reativar acesso', 'btn-primary']);
            if (u.registro_sem_efeito && u.situacao !== 'revogado') a.push(['revogar', 'Revogar acesso', 'btn-danger']);
            if (u.versao) a.push(['hist', 'Histórico', '']);
            return `<div class="ga-acoes">${a.map(([k, r, cls]) => `<button class="btn btn-sm ${cls}" data-acao="${k}:${i}">${r}</button>`).join('')}</div>${eu ? '<div class="small muted">Seu perfil e suas permissões só podem ser alterados por outro Administrador.</div>' : ''}`; } }],
          lista, { vazioTxt: 'Nenhum colaborador com estes filtros.' })}</div></div>`;
    const q = (s) => view.querySelector(s);
    q('#ga-busca').oninput = (ev) => { filtro.busca = ev.target.value; const pos = ev.target.selectionStart; desenhar(); const n = q('#ga-busca'); n.focus(); n.setSelectionRange(pos, pos); };
    [['#ga-f-perfil', 'perfil'], ['#ga-f-sit', 'situacao'], ['#ga-f-aprova', 'aprova'], ['#ga-f-uso', 'uso']].forEach(([s, k]) => q(s).onchange = (ev) => { filtro[k] = ev.target.value; desenhar(); });
    q('#ga-conceder').onclick = pesquisarParaConceder;
    q('#ga-matriz').onclick = () => abrirMatriz().catch(e => toast(e.message, 'err'));
    q('#ga-hist').onclick = () => abrirHistorico(null).catch(e => toast(e.message, 'err'));
    q('#ga-atualizar').onclick = async (ev) => { ev.currentTarget.disabled = true; try { await carregar(true); toast('Listagem atualizada.', 'ok'); } catch (e) { toast(e.message, 'err'); } };
    const ACOES = { conc: (u) => conceder({ ...u, excepcional: false }), perfil: alterarPerfil, perms: gerenciarPermissoes, revogar, reativar,
      hist: (u) => abrirHistorico(u).catch(e => toast(e.message, 'err')) };
    view.querySelectorAll('[data-acao]').forEach(bt => bt.onclick = () => { const [k, i] = bt.dataset.acao.split(':'); ACOES[k](d.usuarios[+i]); });
  }
  await carregar();
}
