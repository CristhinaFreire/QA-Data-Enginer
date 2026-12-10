// "Pastas sugeridas no SharePoint" (MVP 1.1): pastas da biblioteca autorizada com nome parecido com o do projeto.
// Usada na jornada do projeto JIRA (Conectar ao JIRA) e na aba Fontes vinculadas do projeto. A tela só sugere e pede a
// confirmação: quem relê, confere e grava o vínculo é o servidor. O percentual é similaridade textual, não probabilidade.
import { api, badge, confirmar, esc, fmtBytes, fmtData, modal, tabela, toast } from '../core.js?v=2deb5a918a';

const ETAPA = { vinculo_existente: 'Vínculo já existente na plataforma', url_jira: 'Pasta informada no JIRA', similaridade: 'Correspondência pelo nome do projeto',
  manual: 'Nenhuma correspondência satisfatória', bloqueado: 'Sugestão indisponível' };
const selos = (x) => [x.melhor ? badge('conforme', 'melhor correspondência') : '', x.exata ? badge('ok', 'correspondência exata') : (x.alta ? badge('info', 'alta similaridade') : ''),
  x.nome_repetido ? badge('recomendacao', 'mesmo nome em outro caminho') : '', x.ja_vinculada ? badge('info', 'já vinculada a este projeto') : ''].filter(Boolean).join(' ');

/** Conteúdo de uma pasta (um nível por vez; só metadados). */
function abrirPasta(x, aoSelecionar) {
  const pilha = [...(x.trilha || []), { drive_id: x.drive_id, item_id: x.item_id, nome: x.nome }];
  const m = modal({ titulo: `${aoSelecionar ? 'Explorar' : 'Pasta'}: ${x.nome}`, largura: 900, corpo: '<nav id="ap-trilha" class="small mb-8" aria-label="Caminho"></nav><div id="ap-sel" class="mb-8"></div><div id="ap-corpo"><span class="spinner dark"></span></div>',
    acoes: [{ texto: 'Fechar' }] });
  const corpo = m.el.querySelector('#ap-corpo'), trilha = m.el.querySelector('#ap-trilha'), apSel = m.el.querySelector('#ap-sel');
  const desenhar = async () => {
    trilha.innerHTML = pilha.map((p, i) => `${i ? ' › ' : ''}<button class="btn btn-sm" data-nivel="${i}">${esc(p.nome)}</button>`).join('');
    trilha.querySelectorAll('[data-nivel]').forEach(b => b.onclick = () => { pilha.length = +b.dataset.nivel + 1; desenhar(); });
    corpo.innerHTML = '<span class="spinner dark"></span>';
    const atual = pilha[pilha.length - 1];
    let r;
    try { r = await api(`/integracoes/sharepoint/pastas?${new URLSearchParams({ drive_id: atual.drive_id, item_id: atual.item_id })}`); }
    catch (e) { apSel.innerHTML = ''; corpo.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; return; }
    if (aoSelecionar) {
      apSel.innerHTML = `<button class="btn btn-sm btn-primary" id="ap-usar">Selecionar esta pasta</button> <span class="muted small">Pasta aberta: <b>${esc(atual.nome)}</b>. Selecionar não vincula nem baixa nada.</span>`;
      apSel.querySelector('#ap-usar').onclick = () => {
        m.fechar();
        aoSelecionar({ drive_id: atual.drive_id, item_id: atual.item_id, nome: atual.nome, web_url: r.pasta?.web_url || '', caminho: pilha.slice(0, -1).map(p => p.nome).join(' / ') });
      };
    }
    corpo.innerHTML = `<p class="muted small">Somente metadados; nada é baixado.${r.simulado ? ' Dados simulados.' : ''}${r.copia_local ? ' Origem: SharePoint — cópia local sincronizada pelo OneDrive; não é possível confirmar se está atualizada.' : ''}</p>
      ${tabela([{ t: 'Subpasta', r: s => `<button class="btn btn-sm" data-sub="${r.pastas.indexOf(s)}">Abrir</button> <b>${esc(s.nome)}</b>` }, { t: 'Itens', cls: 'right', r: s => esc(s.itens ?? '—') }],
        r.pastas, { vazioTxt: 'Sem subpastas.' })}
      <h4 class="titulo-bloco small mt-12">Arquivos neste nível (${r.arquivos.length})</h4>
      ${tabela([{ t: 'Arquivo', r: a => esc(a.nome) }, { t: 'Tamanho', cls: 'right', r: a => a.tamanho != null ? fmtBytes(a.tamanho) : '—' }, { t: 'Modificado em', r: a => fmtData(a.modificado_em) }],
        r.arquivos, { vazioTxt: 'Sem arquivos neste nível.' })}`;
    corpo.querySelectorAll('[data-sub]').forEach(b => b.onclick = () => { const s = r.pastas[+b.dataset.sub]; pilha.push({ drive_id: s.drive_id, item_id: s.item_id, nome: s.nome }); desenhar(); });
  };
  desenhar();
}

/** Explorar toda a biblioteca autorizada a partir da raiz (modo de seleção). */
async function explorarBiblioteca(aoSelecionar) {
  let r;
  try { r = await api('/integracoes/sharepoint/bibliotecas'); } catch (e) { toast(e.message, 'err'); return; }
  const libs = r.bibliotecas || [];
  if (!libs.length) { toast('Nenhuma biblioteca autorizada disponível.', 'err'); return; }
  if (libs.length === 1) { abrirPasta({ ...libs[0], trilha: [] }, aoSelecionar); return; }
  const m = modal({ titulo: 'Bibliotecas autorizadas', largura: 600, acoes: [{ texto: 'Fechar' }],
    corpo: libs.map((l, i) => `<div class="row mb-8"><button class="btn btn-sm" data-lib="${i}">Explorar</button> <b>${esc(l.nome)}</b></div>`).join('') });
  m.el.querySelectorAll('[data-lib]').forEach(b => b.onclick = () => abrirPasta({ ...libs[+b.dataset.lib], trilha: [] }, aoSelecionar));
}

/**
 * Modo de SELEÇÃO (tela Importar): com ``ctx.aoSelecionar`` a pessoa só ESCOLHE a pasta — nada é vinculado; o botão passa a ser
 * "Selecionar pasta", a pesquisa manual pode vir preenchida (``ctx.textoInicial``) e há "Explorar toda a biblioteca".
 * ``ctx.tipo``: 'nome' (projeto que ainda será criado: { nome, entidade }) e 'manual' (sem nome: só pesquisa e navegação).
 * @param el   onde desenhar
 * @param ctx  { tipo: 'jira' | 'projeto', id, abrirManual?: () => void }  — abrirManual: navegação completa já existente (aba do projeto)
 * @param aoVincular  chamado depois que o servidor confirma o vínculo (recebe a resposta)
 */
export async function pastasSugeridas(el, ctx, aoVincular) {
  if (!el) return;
  const base = ctx.tipo === 'jira' ? `/integracoes/jira/projetos/${encodeURIComponent(ctx.id)}` : `/projetos/${ctx.id}/fontes`;
  const sel = typeof ctx.aoSelecionar === 'function';
  const escolherPasta = (x) => ctx.aoSelecionar({ ...x, web_url: x.web_url || x.url || '' });
  const moldura = (corpo) => `<div class="card pastas-sugeridas"><div class="card-head"><div><h2>Pastas sugeridas no SharePoint</h2>
      <p class="card-sub">${sel ? 'Pastas da biblioteca configurada com nome parecido com o do projeto, da mais parecida para a menos. São sugestões: nenhuma pasta é selecionada ou vinculada automaticamente, e nada é baixado.'
        : 'Pastas da biblioteca autorizada com nome parecido com o do projeto. São sugestões: nenhuma pasta é vinculada sem a sua confirmação, e nada é baixado.'}</p></div></div>${corpo}</div>`;
  const carregar = async (forcar = false) => {
    if (ctx.tipo === 'manual') {
      el.innerHTML = moldura(`<div class="callout callout-info"><div>O projeto ainda não tem nome: pesquise a pasta pelo nome, explore a biblioteca ou informe o endereço.</div></div>${blocoManual()}`);
      ligarManual(); return;
    }
    el.innerHTML = moldura('<span class="spinner dark"></span>');
    let d;
    try {
      d = ctx.tipo === 'nome' ? await api(`/integracoes/sharepoint/pastas-sugeridas?${new URLSearchParams({ nome: ctx.nome || '', entidade: ctx.entidade || '' })}`)
        : await api(`${base}/pastas-sugeridas${forcar ? '?forcar=true' : ''}`);
    }
    catch (e) { el.innerHTML = moldura(`<div class="callout callout-warn"><div>Não foi possível buscar as pastas sugeridas: ${esc(e.message)}</div></div>${blocoManual()}`); ligarManual(); return; }
    desenhar(d);
  };
  const blocoManual = () => `<div class="mt-12"><label for="ps-texto" class="small"><b>Pesquisa manual</b> — nome da pasta ou o endereço https:// da pasta</label>
      <div id="ps-form" class="row mt-4" role="search"><input type="text" id="ps-texto" maxlength="2000" placeholder="Ex.: GESAD transporte" class="busca-curta" value="${esc(ctx.textoInicial || '')}">
        <button class="btn btn-sm" type="button" id="ps-buscar">Pesquisar pastas</button>${ctx.abrirManual ? '<button class="btn btn-sm" type="button" id="ps-navegar">Navegar pela biblioteca…</button>' : ''}${sel ? '<button class="btn btn-sm" type="button" id="ps-explorar">Explorar toda a biblioteca…</button>' : ''}</div>
      <div id="ps-res" class="mt-8"></div></div>`;
  const linhas = (lista, comSimilaridade, origem) => tabela([
    { t: 'Pasta', r: x => `<b>${esc(x.nome)}</b> ${selos(x)}<div class="muted small quebra">Caminho: ${esc(x.caminho || [x.biblioteca, ...(x.pais || [])].filter(Boolean).join(' / ') || '—')}</div>
        ${(x.contexto || []).length ? `<div class="muted small">O caminho contém: ${x.contexto.map(esc).join(', ')}</div>` : ''}` },
    ...(comSimilaridade ? [{ t: 'Similaridade textual', cls: 'right', r: x => `<b>${esc(x.similaridade_pct)}%</b>` }] : []),
    { t: '', r: x => `<div class="row">${sel ? (x.web_url || x.url ? `<button class="btn btn-sm btn-primary" data-sel="${origem}:${lista.indexOf(x)}">Selecionar pasta</button>` : '')
        : x.ja_vinculada ? '' : `<button class="btn btn-sm btn-primary" data-vinc="${origem}:${lista.indexOf(x)}">Vincular pasta</button>`}
        ${x.drive_id && x.item_id ? `<button class="btn btn-sm" data-abrir="${origem}:${lista.indexOf(x)}">${sel ? 'Explorar' : 'Abrir pasta'}</button>` : ''}</div>` },
  ], lista, { vazioTxt: 'Nenhuma pasta.' });
  const listas = {};
  const ligar = (raiz) => {
    raiz.querySelectorAll('[data-abrir]').forEach(b => b.onclick = () => { const [o, i] = b.dataset.abrir.split(':'); abrirPasta(listas[o][+i], sel ? escolherPasta : undefined); });
    raiz.querySelectorAll('[data-sel]').forEach(b => b.onclick = () => { const [o, i] = b.dataset.sel.split(':'); escolherPasta(listas[o][+i]); });
    raiz.querySelectorAll('[data-vinc]').forEach(b => b.onclick = () => { const [o, i] = b.dataset.vinc.split(':'); vincular(listas[o][+i], o, b); });
  };
  const vincular = async (x, origem, botao) => {
    const caminho = x.caminho || [x.biblioteca, ...(x.pais || [])].filter(Boolean).join(' / ');
    const ok = await confirmar('Vincular pasta', `Confirma o vínculo com a pasta <b>${esc(x.nome)}</b>?<br><span class="small">Caminho: ${esc(caminho || '—')}</span>
      ${origem === 'sugestao' && x.similaridade_pct != null ? `<br><span class="small">Similaridade textual com o nome do projeto: <b>${esc(x.similaridade_pct)}%</b>. Esse número compara os nomes; não é a probabilidade de a pasta ser a do projeto.</span>` : ''}
      <br><span class="small">A pasta será relida e conferida na origem. Vínculos existentes não são substituídos e nenhum arquivo é alterado no SharePoint.</span>`, 'Vincular pasta');
    if (!ok) return;
    botao.disabled = true;
    try {
      let r;
      if (ctx.tipo === 'jira') {
        r = await api(`${base}/vinculo-por-escolha`, { method: 'POST', body: { drive_id: x.drive_id, item_id: x.item_id, origem: origem === 'pesquisa' ? 'pesquisa' : 'sugestao',
          similaridade_pct: origem === 'sugestao' ? (x.similaridade_pct ?? null) : null } });
      } else {
        const corpo = { tipo: 'sharepoint_pasta', drive_id: x.drive_id, item_id: x.item_id, origem_vinculo: origem === 'pesquisa' ? 'pesquisa' : 'sugestao',
          observacao: origem === 'sugestao' && x.similaridade_pct != null ? `Sugerida pelo nome do projeto (similaridade textual de ${x.similaridade_pct}%) e confirmada.` : '' };
        try { r = await api(`${base}`, { method: 'POST', body: corpo }); }
        catch (e) {
          if (!/outro projeto/.test(e.message)) throw e;
          if (!await confirmar('Pasta já vinculada a outro projeto', esc(e.message), 'Vincular mesmo assim')) { botao.disabled = false; return; }
          r = await api(`${base}`, { method: 'POST', body: { ...corpo, confirmar_compartilhada: true } });
        }
      }
      toast(`Pasta “${x.nome}” vinculada.`, 'ok');
      if (aoVincular) aoVincular(r);
    } catch (e) { toast(e.message, 'err'); botao.disabled = false; }
  };
  const ligarManual = () => {
    const f = el.querySelector('#ps-form');
    if (!f) return;
    const nav = el.querySelector('#ps-navegar');
    if (nav) nav.onclick = () => ctx.abrirManual();
    const exp = el.querySelector('#ps-explorar');
    if (exp) exp.onclick = () => explorarBiblioteca(escolherPasta);
    const pesquisar = async () => {
      const res = el.querySelector('#ps-res'), texto = el.querySelector('#ps-texto').value.trim();
      if (!texto) { res.innerHTML = '<div class="muted small">Informe parte do nome da pasta ou o endereço.</div>'; return; }
      res.innerHTML = '<span class="spinner dark"></span>';
      let r;
      try { r = await api(`/integracoes/sharepoint/pesquisa?${new URLSearchParams({ texto })}`); }
      catch (e) { res.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; return; }
      listas.pesquisa = r.pastas.map(x => ({ ...x, caminho: [x.biblioteca, ...(x.pais || [])].join(' / ') }));
      res.innerHTML = `<div class="muted small mb-8">${r.total} pasta(s) encontrada(s)${r.limite_atingido ? ' — resultado limitado: refine o nome' : ''}. ${esc(r.aviso)}</div>${linhas(listas.pesquisa.slice(0, 20), false, 'pesquisa')}`;
      ligar(res);
    };
    f.querySelector('#ps-buscar').onclick = pesquisar;
    f.querySelector('#ps-texto').onkeydown = (ev) => { if (ev.key === 'Enter') { ev.preventDefault(); pesquisar(); } };
  };
  const desenhar = (d) => {
    const existentes = d.etapa === 'vinculo_existente' ? (d.vinculos.length ? d.vinculos : d.pastas_do_jira) : d.etapa === 'url_jira' ? d.pastas_do_jira : [];
    listas.sugestao = d.sugestoes || [];
    // no modo de seleção, a pasta já vinculada ao projeto vem primeiro e pode ser escolhida pelo endereço registrado no vínculo
    const comIds = (x) => { if (x.drive_id && x.item_id) return x; const [dr, it] = String(x.identificador || '').split(/:(?=[^:]*$)/); return dr && it ? { ...x, drive_id: dr, item_id: it } : x; };
    listas.existente = (sel ? existentes.map(comIds).filter(x => x.web_url || x.url) : existentes.filter(x => x.drive_id && x.item_id))
      .map(x => ({ ...x, nome: x.nome || x.rotulo, caminho: x.caminho || x.url || '' }));
    const podeConfirmarExistente = (sel && listas.existente.length) || (ctx.tipo === 'projeto' && d.etapa === 'url_jira') || (ctx.tipo === 'jira' && d.etapa === 'vinculo_existente' && d.vinculos.length);
    const info = `<div class="indicadores-linha"><span><b>Como foi resolvido:</b> ${esc(ETAPA[d.etapa] || d.etapa)}</span>
        ${d.pesquisou ? `<span>${esc(d.alcance || '')}</span>` : '<span>pesquisa por nome não realizada</span>'}${d.simulado ? '<span>dados simulados</span>' : ''}${d.copia_local ? '<span>cópia local sincronizada pelo OneDrive (atualização não confirmada)</span>' : ''}</div>`;
    let corpo = info;
    if (d.mensagem) corpo += `<div class="callout ${d.etapa === 'bloqueado' ? 'callout-warn' : 'callout-info'}"><div>${esc(sel && d.etapa === 'vinculo_existente' ? 'Este projeto já tem pasta do SharePoint vinculada: ela aparece primeiro. Selecione-a ou busque outra pasta.' : d.mensagem)}</div></div>`;
    if (existentes.length) {
      corpo += podeConfirmarExistente ? linhas(listas.existente, false, 'existente')
        : tabela([{ t: 'Pasta vinculada', r: x => `<b>${esc(x.nome || x.rotulo)}</b><div class="muted small quebra">${esc(x.caminho || x.url || x.identificador || '')}</div>` },
          { t: 'Origem', r: x => `<span class="small">${esc(x.origem || (x.projeto_qa ? 'projeto ' + x.projeto_qa.nome : '') || '—')}</span>` }], existentes);
      if (ctx.tipo === 'projeto' && d.etapa !== 'similaridade') corpo += '<div class="row mt-8"><button class="btn btn-sm" id="ps-forcar">Buscar outras pastas pelo nome</button></div>';
    }
    if (d.etapa === 'similaridade') {
      corpo += `${d.proximas ? '<div class="callout callout-warn"><div><b>Há correspondências próximas.</b> Confira os caminhos completos antes de escolher: nenhuma foi marcada como a melhor.</div></div>' : ''}
        ${linhas(listas.sugestao, true, 'sugestao')}
        <p class="muted small mt-8">O percentual é <b>similaridade textual</b> entre o nome do projeto (${(d.nomes_comparados || []).map(n => '“' + esc(n) + '”').join(' ou ')}) e o nome da pasta.
          Não é a probabilidade de a pasta pertencer ao projeto. São exibidas até ${esc(d.criterios.maximo_de_sugestoes)} pastas com pelo menos ${esc(d.criterios.minimo_pct)}%.</p>`;
    }
    corpo += (d.limitacoes || []).map(l => `<div class="callout callout-warn"><div><b>Pesquisa incompleta:</b> ${esc(l)}</div></div>`).join('');
    if (d.etapa !== 'bloqueado') corpo += blocoManual();
    el.innerHTML = moldura(corpo);
    ligar(el);
    ligarManual();
    const forcar = el.querySelector('#ps-forcar');
    if (forcar) forcar.onclick = () => carregar(true);
  };
  await carregar(false);
}
