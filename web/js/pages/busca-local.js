import { api, esc } from '../core.js?v=local1';

export async function render(view) {
  const estado = await api('/busca-local/raizes');
  view.innerHTML = `<div class="page-head"><div><h2>Busca local</h2><p class="muted">Pesquisa somente-leitura em diretórios escolhidos por você.</p></div></div>
    <div class="card"><div class="form-grid"><label>Diretório local<input id="raiz" type="text" placeholder="C:\\dados\\documentacao"></label><button class="btn btn-secondary" id="add">Adicionar diretório</button></div>
    <div id="raizes" class="small muted"></div></div>
    <div class="card"><label>Termo de busca<input id="q" type="search" minlength="2" placeholder="nome de tabela, regra ou palavra-chave"></label><button class="btn btn-primary mt-10" id="buscar">Buscar</button><div id="resultado" class="mt-10"></div></div>`;
  const renderRaizes = (raizes) => { view.querySelector('#raizes').innerHTML = raizes.length ? raizes.map(r => `<div class="row"><span class="mono">${esc(r)}</span><button class="link-btn" data-remove="${esc(r)}">remover</button></div>`).join('') : 'Nenhum diretório selecionado.'; };
  renderRaizes(estado.raizes || []);
  view.querySelector('#add').onclick = async () => { const p = view.querySelector('#raiz').value.trim(); if (!p) return; const r = await api(`/busca-local/raizes?path=${encodeURIComponent(p)}`, { method: 'POST' }); renderRaizes(r.raizes); view.querySelector('#raiz').value = ''; };
  view.querySelector('#raizes').onclick = async (e) => { const b = e.target.closest('[data-remove]'); if (!b) return; const r = await api(`/busca-local/raizes?path=${encodeURIComponent(b.dataset.remove)}`, { method: 'DELETE' }); renderRaizes(r.raizes); };
  view.querySelector('#buscar').onclick = async () => { const q = view.querySelector('#q').value.trim(); if (q.length < 2) return; const r = await api(`/busca-local?q=${encodeURIComponent(q)}`); view.querySelector('#resultado').innerHTML = r.resultados.length ? `<table><thead><tr><th>Arquivo</th><th>Linhas</th></tr></thead><tbody>${r.resultados.map(x => `<tr><td class="mono">${esc(x.arquivo)}</td><td>${esc((x.linhas || []).join(', ') || 'nome do arquivo')}</td></tr>`).join('')}</tbody></table>` : '<div class="muted">Nenhum resultado.</div>'; };
}
