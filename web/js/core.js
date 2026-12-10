// Núcleo da interface: API, utilitários de renderização, modal, toast e markdown.

export const store = {
  get(k, d = null) { try { const v = localStorage.getItem('fdq.' + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('fdq.' + k, JSON.stringify(v)); } catch { /* armazenamento indisponível */ } },
};

// Raiz da aplicação no endereço em que ela foi publicada: "/" (direto) ou, atrás do IIS num caminho, "/qa-carga/".
// É deduzida do endereço deste próprio arquivo (<raiz>static/js/core.js); nada é fixo no código nem depende de configuração.
// TODA chamada à API e todo link para o servidor passam por url(): nunca escrever "/api/..." ou "/static/..." direto.
export const RAIZ = new URL('../../', import.meta.url).pathname;
export const url = (caminho) => RAIZ + String(caminho).replace(/^\/+/, '');

// Sessão do usuário. Com o controle de acesso ligado, a identidade é a conta do Windows conferida no servidor
// (nada digitado aqui é identidade) e ``permissoes`` só serve para a tela não oferecer o que o servidor recusaria.
export const sessao = { controle: 'desligado', autenticado: false, permissoes: {}, csrf: '' };
export const pode = (p) => sessao.controle !== 'ligado' || !!(sessao.permissoes || {})[p];
export async function carregarSessao() {
  // A versão pública é local e não depende de identidade corporativa ou diretório externo.
  Object.assign(sessao, { controle: 'desligado', autenticado: false, permissoes: {}, csrf: '' });
  return sessao;
}

export async function api(path, { method = 'GET', body, form, raw } = {}) {
  // Ligado: toda gravação leva o valor que só esta página conhece (proteção contra requisição forjada por outro site).
  const headers = sessao.controle === 'ligado' ? { 'X-QA-CSRF': sessao.csrf || '' } : { 'X-Usuario': store.get('usuario', '') || '' };
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers['Content-Type'] = 'application/json'; payload = JSON.stringify(body); }
  const r = await fetch(url('api' + path), { method, headers, body: payload });
  if (raw) { if (!r.ok) throw new Error(`Erro ${r.status}`); return r.text(); }
  if (r.status === 204) return null;
  let data = null;
  try { data = await r.json(); } catch { /* sem corpo */ }
  if (!r.ok) {
    const det = data && data.detail;
    const msg = Array.isArray(det) ? det.map(d => `${(d.loc || []).slice(-1)[0]}: ${d.msg}`).join('; ') : (det || `Erro ${r.status}`);
    throw new Error(msg);
  }
  return data;
}

/** Texto para comparação em buscas: sem acentos, sem diferença de maiúsculas e com espaços normalizados. */
export const semAcento = (v) => String(v ?? '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();

export const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export const ROTULOS = {
  erro_comprovado: 'Erro técnico comprovado', recomendacao: 'Recomendação', nao_verificado: 'Não verificado',
  conforme: 'Conforme', nao_conforme: 'Não conforme (oficial)',
  proposta: 'Proposta', em_revisao: 'Em revisão', aprovada: 'Aprovada', descontinuada: 'Descontinuada', simulacao: 'Simulação',
  critica: 'Crítica', alta: 'Alta', media: 'Média', baixa: 'Baixa', info: 'Info',
  ok: 'OK', parcial: 'Parcial', erro: 'Erro', nao_suportado: 'Não suportado', pendente: 'Pendente',
  novo: 'Novo', em_analise: 'Em análise', analisado: 'Analisado', com_pendencias: 'Com pendências',
  diagnostico: 'Diagnóstico', conformidade: 'Conformidade', concluida: 'Concluída', concluida_com_falhas: 'Concluída c/ falhas',
  executando: 'Executando', aviso: 'Aviso', ignorado: 'Ignorado',
  convencao_observada: 'Convenção observada', boa_pratica: 'Boa prática recomendada', possivel_problema: 'Possível problema',
  ag_ingestao: 'Ingestão', ag_contexto: 'Contexto', ag_oracle: 'DW', ag_odi: 'ETL', ag_qa: 'QA', ag_documentador: 'Documentador', ag_revisor: 'Revisor',
  DW: 'DW', ETL: 'ETL', sql: 'SQL', modelagem: 'Modelagem', qualidade: 'Qualidade', documentacao: 'Documentação',
};
export const rotulo = (k) => ROTULOS[k] || k;
export const badge = (k, txt) => `<span class="badge b-${esc(k)}">${esc(txt ?? rotulo(k))}</span>`;
export const CORES = { erro_comprovado: '#c62f2f', nao_conforme: '#9b2c8f', recomendacao: '#e89a1c', nao_verificado: '#8a97a8', conforme: '#17855f' };
export const ORDEM_CLASS = ['erro_comprovado', 'nao_conforme', 'recomendacao', 'nao_verificado', 'conforme'];

export function fmtData(iso) {
  if (!iso) return '—';
  const d = new Date(iso.endsWith('Z') || iso.includes('+') ? iso : iso + 'Z');
  return d.toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
}
export const fmtBytes = (n) => n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;

export function toast(msg, tipo = '') {
  const el = document.createElement('div');
  el.className = 'toast ' + tipo;
  el.textContent = msg;
  document.getElementById('toasts').appendChild(el);
  setTimeout(() => el.remove(), tipo === 'err' ? 7000 : 3500);
}

// Modal único da aplicação (#modal). Fecha por: botão ×, clique no fundo, tecla Esc e troca de tela (fecharModal()).
// O foco fica preso dentro do modal enquanto aberto e volta ao elemento de origem ao fechar.
// aoFechar: chamado quando o modal é fechado sem uma ação (×, fundo, Esc, troca de tela).
let ATUAL = null;
const FOCAVEIS = 'a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), summary, [tabindex]:not([tabindex="-1"])';

export function fecharModal() { if (ATUAL) ATUAL.fechar(true); }

export function modal({ titulo, corpo, acoes = [], largura, aoFechar }) {
  const bd = document.getElementById('modal');
  if (ATUAL) ATUAL.fechar(false, true);
  const origem = document.activeElement instanceof HTMLElement && !bd.contains(document.activeElement) ? document.activeElement : null;
  const idTit = 'modal-tit-' + Math.random().toString(36).slice(2, 8);
  bd.innerHTML = `<div class="modal" role="dialog" aria-modal="true" aria-labelledby="${idTit}" tabindex="-1" ${largura ? `style="width:min(${largura}px,100%)"` : ''}>
    <div class="modal-head"><h3 id="${idTit}">${esc(titulo)}</h3><span class="spacer"></span><button class="icon-btn" data-fechar aria-label="Fechar (Esc)">×</button></div>
    <div class="modal-body">${corpo}</div>
    ${acoes.length ? `<div class="modal-foot">${acoes.map((a, i) => `<button class="btn ${a.classe || ''}" data-acao="${i}">${esc(a.texto)}</button>`).join('')}</div>` : ''}
  </div>`;
  bd.hidden = false;
  const el = bd.querySelector('.modal');
  const estado = {};
  const teclado = (ev) => {
    if (ev.key === 'Escape') { ev.preventDefault(); ev.stopPropagation(); estado.fechar(true); return; }
    if (ev.key !== 'Tab') return;
    const f = [...el.querySelectorAll(FOCAVEIS)].filter(x => x.offsetParent !== null || x === document.activeElement);
    if (!f.length) { ev.preventDefault(); el.focus(); return; }
    const [pri, ult] = [f[0], f[f.length - 1]];
    if (ev.shiftKey && (document.activeElement === pri || document.activeElement === el)) { ev.preventDefault(); ult.focus(); }
    else if (!ev.shiftKey && document.activeElement === ult) { ev.preventDefault(); pri.focus(); }
  };
  // semAcao: fechado sem executar uma ação (dispara aoFechar). substituido: outro modal abriu no lugar (não devolve o foco).
  estado.fechar = (semAcao = false, substituido = false) => {
    if (ATUAL !== estado) return;
    ATUAL = null;
    document.removeEventListener('keydown', teclado, true);
    if (!substituido) { bd.hidden = true; bd.innerHTML = ''; }
    if (semAcao && aoFechar) aoFechar();
    if (!substituido && origem && origem.isConnected) origem.focus({ preventScroll: true });
  };
  ATUAL = estado;
  document.addEventListener('keydown', teclado, true);
  bd.onclick = async (ev) => {
    if (ev.target === bd || ev.target.closest('[data-fechar]')) return estado.fechar(true);
    const b = ev.target.closest('[data-acao]');
    if (!b) return;
    const acao = acoes[+b.dataset.acao];
    if (!acao.onClick) return estado.fechar(true);
    b.disabled = true;
    try { const r = await acao.onClick(el); if (r !== false) estado.fechar(false); }
    catch (e) { toast(e.message, 'err'); }
    finally { b.disabled = false; }
  };
  const primeiro = el.querySelector('.modal-body input:not([disabled]), .modal-body select, .modal-body textarea') || el.querySelector('[data-fechar]');
  setTimeout(() => { if (ATUAL === estado) (primeiro || el).focus({ preventScroll: true }); });
  return { el, fechar: () => estado.fechar(false) };
}

export function confirmar(titulo, texto, textoBotao = 'Confirmar', classe = 'btn-primary') {
  return new Promise((ok) => {
    modal({ titulo, corpo: `<p>${texto}</p>`, largura: 480, aoFechar: () => ok(false), acoes: [
      { texto: 'Cancelar', onClick: () => ok(false) },
      { texto: textoBotao, classe, onClick: () => ok(true) },
    ] });
  });
}

export function vazio(titulo, texto, acaoHtml = '') {
  return `<div class="empty"><strong>${esc(titulo)}</strong><div>${texto}</div>${acaoHtml ? `<div class="mt-14">${acaoHtml}</div>` : ''}</div>`;
}

export function barra(contagem, ordem = ORDEM_CLASS) {
  const total = ordem.reduce((s, k) => s + (contagem[k] || 0), 0);
  if (!total) return '<div class="muted small">Sem resultados.</div>';
  return `<div class="bar">${ordem.map(k => contagem[k] ? `<span title="${rotulo(k)}: ${contagem[k]}" style="width:${100 * contagem[k] / total}%;background:${CORES[k]}"></span>` : '').join('')}</div>
  <div class="legend">${ordem.map(k => `<span><i style="background:${CORES[k]}"></i>${rotulo(k)}: <b>${contagem[k] || 0}</b></span>`).join('')}</div>`;
}

// ---------- seletor de projeto compartilhado entre páginas
export async function seletorProjeto(container, onChange, { rotuloTxt = 'Projeto' } = {}) {
  const projetos = await api('/projetos');
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  let atual = +(params.get('projeto') || store.get('projeto', 0));
  if (!projetos.find(p => p.id === atual)) atual = projetos[0]?.id || 0;
  if (!projetos.length) {
    container.innerHTML = `<div class="callout callout-info">Nenhum projeto cadastrado. <a href="#/projetos">Crie um projeto</a> ou carregue o projeto de exemplo no Dashboard.</div>`;
    return null;
  }
  container.innerHTML = `<div class="row"><label class="muted small" for="sel-proj">${esc(rotuloTxt)}</label>
    <select id="sel-proj" class="inline-select">${projetos.map(p => `<option value="${p.id}" ${p.id === atual ? 'selected' : ''}>${esc(p.nome)}</option>`).join('')}</select></div>`;
  const sel = container.querySelector('select');
  sel.onchange = () => { store.set('projeto', +sel.value); onChange(projetos.find(p => p.id === +sel.value)); };
  store.set('projeto', atual);
  const p = projetos.find(x => x.id === atual);
  onChange(p);
  return p;
}

// ---------- escopo de consulta: arquivos avulsos (sem projeto) ou um projeto
// Vale para CONSULTAR resultados e iniciar análises. Vem do endereço (?avulsos=1 / ?projeto=) ou do último escopo consultado;
// sem nenhum dos dois, fica em "Selecione…". Nunca decide o destino de arquivos enviados (isso é escolha explícita no envio).
export async function seletorEscopo(container, onChange) {
  const [projetos, av] = await Promise.all([api('/projetos'), api('/avulsos').catch(() => ({ disponivel: false, id: null }))]);
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  let atual = params.get('avulsos') ? 'avulsos' : params.get('projeto') ? 'p' + params.get('projeto') : store.get('escopo_consulta', '');
  const resolver = (v) => v === 'avulsos' ? { tipo: 'avulsos', id: av.id || null, nome: 'Análise avulsa', disponivel: av.disponivel !== false, motivo: av.motivo || '' }
    : (() => { const p = projetos.find(x => 'p' + x.id === v); return p ? { tipo: 'projeto', id: p.id, nome: p.nome } : null; })();
  if (!resolver(atual)) atual = '';
  container.innerHTML = `<div class="row"><label class="muted small" for="sel-escopo">Escopo</label>
    <select id="sel-escopo" class="inline-select"><option value="">Selecione o escopo…</option>
      <option value="avulsos" ${atual === 'avulsos' ? 'selected' : ''}>Arquivos avulsos (sem projeto)</option>
      ${projetos.length ? `<optgroup label="Projetos">${projetos.map(p => `<option value="p${p.id}" ${atual === 'p' + p.id ? 'selected' : ''}>${esc(p.nome)}</option>`).join('')}</optgroup>` : ''}</select></div>`;
  const sel = container.querySelector('select');
  sel.onchange = () => { store.set('escopo_consulta', sel.value); onChange(resolver(sel.value)); };
  if (atual) store.set('escopo_consulta', atual);
  const e = resolver(atual);
  await onChange(e);
  return e;
}

export const tecnologiaDe = (tipo) => ['sql', 'plsql', 'ddl'].includes(tipo) ? 'DW' : String(tipo || '').startsWith('ETL') ? 'ETL' : tipo === 'zip' ? 'Pacote' : 'Documento';
const FONTES_ARQUIVO = { pacote_local: 'pacote local', 'origem externa': 'origem externa', 'diretório externo': 'diretório externo', envio_direto: 'envio direto' };
export const origemDe = (fonte, versao) => (FONTES_ARQUIVO[fonte] || fonte || 'envio direto') + (versao ? ` · v${versao}` : '');

export function tabela(colunas, linhas, { vazioTxt = 'Nenhum registro.', onRow } = {}) {
  if (!linhas.length) return `<div class="muted small" style="padding:10px 0">${esc(vazioTxt)}</div>`;
  const id = 't' + Math.random().toString(36).slice(2, 8);
  setTimeout(() => {
    const t = document.getElementById(id);
    if (t && onRow) t.querySelectorAll('tbody tr').forEach((tr, i) => tr.onclick = (ev) => { if (!ev.target.closest('a,button,input,select')) onRow(linhas[i]); });
  });
  return `<div class="tbl-wrap"><table class="tbl" id="${id}"><thead><tr>${colunas.map(c => `<th class="${c.cls || ''}">${esc(c.t)}</th>`).join('')}</tr></thead>
  <tbody>${linhas.map(l => `<tr class="${onRow ? 'clickable' : ''}">${colunas.map(c => `<td class="${c.cls || ''}">${c.r ? c.r(l) : esc(l[c.k])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
}

export function abas(container, definicoes, ativa) {
  let atual = ativa || definicoes[0].id;
  const render = () => {
    container.innerHTML = `<div class="tabs" role="tablist">${definicoes.map(d => `<button class="tab ${d.id === atual ? 'active' : ''}" role="tab" aria-selected="${d.id === atual}" data-tab="${d.id}">${esc(d.t)}${d.n !== undefined ? `<span class="count">${d.n}</span>` : ''}</button>`).join('')}</div><div class="tab-body" role="tabpanel"></div>`;
    container.querySelectorAll('[data-tab]').forEach(b => b.onclick = () => { atual = b.dataset.tab; render(); });
    const def = definicoes.find(d => d.id === atual);
    const body = container.querySelector('.tab-body');
    const r = def.render(body);
    if (typeof r === 'string') body.innerHTML = r;
  };
  render();
}

// ---------- markdown mínimo (títulos, tabelas, listas, citações, código, ênfase)
export function markdown(src) {
  const linhas = src.replace(/\r/g, '').split('\n');
  const out = [];
  const inline = (t) => esc(t)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/(^|[\s(])_([^_]+)_(?=[\s).,;:]|$)/g, '$1<em>$2</em>')
    .replace(/ {2}$/, '<br>');
  let i = 0;
  while (i < linhas.length) {
    const l = linhas[i];
    if (/^#{1,6}\s/.test(l)) { const n = l.match(/^#+/)[0].length; out.push(`<h${n}>${inline(l.slice(n + 1))}</h${n}>`); i++; continue; }
    if (l.startsWith('|') && linhas[i + 1] && /^\|[-:| ]+\|$/.test(linhas[i + 1].trim())) {
      const cel = (x) => x.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
      const cab = cel(l); i += 2;
      const rows = [];
      while (i < linhas.length && linhas[i].startsWith('|')) rows.push(cel(linhas[i++]));
      out.push(`<table><thead><tr>${cab.map(c => `<th>${inline(c)}</th>`).join('')}</tr></thead><tbody>${rows.map(r => `<tr>${r.map(c => `<td>${inline(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>`);
      continue;
    }
    if (/^\s*[-*]\s/.test(l)) {
      const itens = [];
      while (i < linhas.length && /^\s*[-*]\s/.test(linhas[i])) itens.push(linhas[i++].replace(/^\s*[-*]\s/, ''));
      out.push(`<ul>${itens.map(t => `<li>${inline(t)}</li>`).join('')}</ul>`); continue;
    }
    if (l.startsWith('>')) {
      const q = [];
      while (i < linhas.length && linhas[i].startsWith('>')) q.push(linhas[i++].replace(/^>\s?/, ''));
      out.push(`<blockquote>${inline(q.join(' '))}</blockquote>`); continue;
    }
    if (l.startsWith('```')) {
      const c = []; i++;
      while (i < linhas.length && !linhas[i].startsWith('```')) c.push(linhas[i++]);
      i++; out.push(`<pre><code>${esc(c.join('\n'))}</code></pre>`); continue;
    }
    if (!l.trim()) { i++; continue; }
    const p = [];
    while (i < linhas.length && linhas[i].trim() && !/^(#|\||>|```|\s*[-*]\s)/.test(linhas[i])) p.push(inline(linhas[i++]));
    out.push(`<p>${p.join(' ')}</p>`);
  }
  return out.join('\n');
}

export function baixarTexto(nome, texto, tipo = 'text/plain') {
  const url = URL.createObjectURL(new Blob([texto], { type: tipo + ';charset=utf-8' }));
  const a = Object.assign(document.createElement('a'), { href: url, download: nome });
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Baixa o Word da execução. Devolve true quando o arquivo foi entregue ao navegador; em qualquer falha, informa o motivo.
// (Correção de 26/11/2026: uma constante local chamada "url" escondia a função url() deste módulo e o clique não fazia nada.)
export async function baixarWord(analiseId) {
  try {
    const r = await fetch(url(`api/analises/${analiseId}/documentacao.docx`));
    if (!r.ok) {
      let msg = `Não foi possível baixar o documento Word (erro ${r.status}).`;
      try { msg = (await r.json()).detail || msg; } catch { /* sem corpo */ }
      toast(msg, 'err');
      return false;
    }
    const conteudo = await r.blob();
    if (!conteudo.size) { toast('O documento Word desta execução veio vazio. Execute uma nova análise.', 'err'); return false; }
    const cd = r.headers.get('content-disposition') || '';
    const m = cd.match(/filename\*=UTF-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i);
    const nome = m ? decodeURIComponent(m[1]) : `documentacao_analise_${analiseId}.docx`;
    const endereco = URL.createObjectURL(conteudo);
    const a = Object.assign(document.createElement('a'), { href: endereco, download: nome });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(endereco), 1000);
    toast(`Documento Word baixado: ${nome}`, 'ok');
    return true;
  } catch (e) {
    toast(`Não foi possível baixar o documento Word: ${e.message || e}`, 'err');
    return false;
  }
}

// ------------------------------------------------------------------ copiar código (componente único da aplicação)
// Todo bloco de código ou evidência (<pre> e .evid) ganha o botão "Copiar código" no canto superior direito, em qualquer tela
// e em qualquer diálogo, sem que cada página precise implementar nada. Copia o texto integral do bloco, com a indentação e
// as quebras de linha, sem elementos da interface.
// A publicação usa HTTP, onde navigator.clipboard não existe: nesse caso a cópia é feita por seleção + execCommand('copy'),
// que funciona no clique do usuário sem nenhuma configuração do navegador.
export async function copiarTexto(texto) {
  const valor = String(texto ?? '');
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(valor); return true; } catch { /* tenta o método compatível */ }
  }
  const ta = document.createElement('textarea');
  ta.value = valor;
  ta.setAttribute('readonly', '');
  ta.setAttribute('aria-hidden', 'true');
  ta.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;padding:0;border:0;opacity:0;white-space:pre';
  const modalAberto = document.querySelector('#modal:not([hidden]) .modal');   // o foco fica preso no diálogo aberto
  const foco = document.activeElement;
  (modalAberto || document.body).appendChild(ta);
  let ok = false;
  try {
    ta.focus({ preventScroll: true });
    ta.select();
    ta.setSelectionRange(0, valor.length);
    ok = document.execCommand('copy');
  } catch { ok = false; }
  ta.remove();
  if (foco instanceof HTMLElement) foco.focus({ preventScroll: true });
  return ok;
}

const SELETOR_CODIGO = 'pre, .evid';
function prepararBloco(el) {
  if (el.dataset.copia || el.parentElement?.classList.contains('codigo-bloco') || el.closest('pre') !== (el.matches('pre') ? el : null)) return;
  if (!el.textContent.trim()) return;
  el.dataset.copia = '1';
  const caixa = document.createElement('div');
  caixa.className = 'codigo-bloco';
  const b = document.createElement('button');
  b.type = 'button';
  b.className = 'btn-copiar';
  b.textContent = 'Copiar código';
  b.title = 'Copiar o conteúdo integral deste bloco';
  el.replaceWith(caixa);
  caixa.append(b, el);
}

export function ativarCopiaDeCodigo() {
  const varrer = (no) => {
    if (!(no instanceof Element)) return;
    if (no.matches(SELETOR_CODIGO)) prepararBloco(no);
    no.querySelectorAll(SELETOR_CODIGO).forEach(prepararBloco);
  };
  new MutationObserver((ms) => ms.forEach(m => m.addedNodes.forEach(varrer))).observe(document.body, { childList: true, subtree: true });
  varrer(document.body);
  document.addEventListener('click', async (ev) => {
    const b = ev.target instanceof Element ? ev.target.closest('.btn-copiar') : null;
    if (!b) return;
    ev.preventDefault(); ev.stopPropagation();
    const bloco = [...b.parentElement.children].find(x => x !== b);
    const ok = bloco ? await copiarTexto(bloco.textContent) : false;
    clearTimeout(b._volta);
    b.textContent = ok ? 'Copiado ✓' : 'Não copiado';
    b.classList.toggle('copiado', ok);
    b.classList.toggle('falhou', !ok);
    b._volta = setTimeout(() => { b.textContent = 'Copiar código'; b.classList.remove('copiado', 'falhou'); }, 2500);
    if (ok) toast('Código copiado.', 'ok');
    else {
      if (bloco) { const sel = window.getSelection(); const faixa = document.createRange(); faixa.selectNodeContents(bloco); sel.removeAllRanges(); sel.addRange(faixa); }
      toast('Não foi possível copiar automaticamente. O conteúdo foi selecionado: use Ctrl+C.', 'err');
    }
  });
}
