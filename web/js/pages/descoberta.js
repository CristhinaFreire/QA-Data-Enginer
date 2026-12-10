import { api, badge, esc, fmtData, modal, rotulo, toast, vazio } from '../core.js?v=2deb5a918a';
import { navPadroes } from './governanca.js?v=2deb5a918a';

// Descoberta de Padrões — seção de "Padrões e Regras". A análise dos projetos é a mesma de sempre.
// O que mudou: a sugestão vai para o MESMO catálogo, como proposta pendente e desligada do diagnóstico,
// e antes de cadastrar o catálogo é conferido para evitar duplicidade. Nada é aprovado automaticamente.

const TIPOS = ['convencao_observada', 'boa_pratica', 'possivel_problema'];
let PODE_CADASTRAR = false;   // vem do servidor (/governanca/estado); em modo consulta não há encaminhamento
const CLASSE = { convencao_observada: 'info', boa_pratica: 'conforme', possivel_problema: 'recomendacao' };

export async function render(view, _p, vivo) {
  const [projetos, historico, estado] = await Promise.all([api('/projetos'), api('/descobertas'), api('/governanca/estado')]);
  if (!vivo()) return;
  PODE_CADASTRAR = !!estado.cadastro_habilitado;
  view.innerHTML = `${navPadroes('descoberta')}
    <div class="card"><div class="card-head"><div><h2>Descoberta de Padrões</h2>
      <p class="card-sub">Identifica convenções recorrentes nos artefatos dos projetos para alimentar o Catálogo de Regras.</p></div></div>
      <div class="callout callout-info"><div>Os achados distinguem <b>&nbsp;convenção observada</b>, <b>boa prática recomendada</b> e <b>possível problema</b>.
        Uma sugestão encaminhada entra no catálogo como <b>proposta pendente</b>, desligada do diagnóstico. Antes de cadastrar, o catálogo é conferido para evitar duplicidade. Nada é aprovado automaticamente.</div></div>
      ${projetos.length ? `<div class="field"><label>Projetos a analisar</label><div class="row">${projetos.map(p => `<label class="row small" style="gap:5px;border:1px solid var(--border);padding:5px 9px;border-radius:7px"><input type="checkbox" value="${p.id}" checked> ${esc(p.nome)}</label>`).join('')}</div></div>
      <div class="row mt-12"><button class="btn btn-primary" id="rodar">Executar descoberta</button>
      <select id="hist" class="inline-select"><option value="">Descobertas anteriores…</option>${historico.map(d => `<option value="${d.id}">#${d.id} · ${fmtData(d.criado_em)} · ${d.achados} achados</option>`).join('')}</select></div>`
      : vazio('Nenhum projeto', 'Cadastre projetos e envie artefatos para executar a descoberta.')}
    </div>
    <div id="resultado"></div>`;
  const res = view.querySelector('#resultado');
  const mostrar = (d) => renderResultado(res, d, () => api(`/descobertas/${d.id}`).then(x => mostrar(x)));
  const btn = view.querySelector('#rodar');
  if (btn) btn.onclick = async () => {
    const ids = [...view.querySelectorAll('input[type=checkbox]:checked')].map(c => +c.value);
    if (!ids.length) return toast('Selecione ao menos um projeto.', 'err');
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Analisando…';
    try { mostrar(await api('/descobertas', { method: 'POST', body: { projetos_ids: ids } })); }
    catch (e) { toast(e.message, 'err'); }
    btn.disabled = false; btn.textContent = 'Executar descoberta';
  };
  const hist = view.querySelector('#hist');
  if (hist) hist.onchange = async () => hist.value && mostrar(await api(`/descobertas/${hist.value}`));
  if (historico.length) mostrar(await api(`/descobertas/${historico[0].id}`));
}

function renderResultado(c, d, recarregar) {
  const e = d.estatisticas;
  c.innerHTML = `<div class="card"><div class="card-head"><div><h2>Descoberta #${d.id}</h2>
      <p class="card-sub">${fmtData(d.criado_em)} · projetos: ${esc(d.projetos.join(', '))} · ${e.artefatos} artefatos, ${e.tabelas} tabelas, ${e.views} views, ${e.programas} programas, ${e.objetos_etl} objetos ETL, ${e.colunas} colunas</p></div>
      <div class="row">${TIPOS.map(t => `${badge(CLASSE[t], rotulo(t))} <b>${e.por_tipo?.[t] || 0}</b>`).join('&nbsp;&nbsp;')}</div></div>
      <div class="small muted mb-10">IA: ${e.ia?.disponivel ? 'habilitada' : 'não utilizada'} — ${esc(e.ia?.motivo || '')}</div>
      ${d.achados.map((a, i) => `<div class="finding ${a.tipo === 'possivel_problema' ? 'recomendacao' : a.tipo === 'boa_pratica' ? 'conforme' : ''}">
        <div class="finding-head">${badge(CLASSE[a.tipo], rotulo(a.tipo))} <span class="badge b-info">${rotulo(a.categoria)}</span>
          <span class="finding-title">${esc(a.titulo)}</span><span class="spacer"></span>${a.frequencia ? `<span class="small muted">${esc(a.frequencia)}</span>` : ''}</div>
        <div class="finding-body"><div>${esc(a.descricao)}</div>
          ${a.evidencias?.length ? `<div class="small muted">Evidências: ${esc(a.evidencias.join(', '))}</div>` : ''}
          <div><b>No catálogo:</b> ${a.cobertura ? `<a href="#/padroes/regra/${a.cobertura.regra_id}"><span class="mono">${esc(a.cobertura.codigo)}</span></a> <span class="muted small">já cadastrada — abra a ficha para ver a situação</span>` : '<span class="muted">nenhuma regra correspondente cadastrada</span>'}</div>
          ${a.sugestao_regra ? `<details class="raw"><summary>Sugestão de regra (${esc(a.sugestao_regra.verificacao.tipo)})</summary><pre class="evid">${esc(JSON.stringify(a.sugestao_regra.verificacao, null, 2))}</pre></details>
            ${a.cobertura ? '' : (PODE_CADASTRAR ? `<div><button class="btn btn-sm" data-sug="${i}">Encaminhar ao catálogo como proposta</button></div>` : '<div class="muted small">Modo consulta: o encaminhamento ao catálogo está desabilitado neste ambiente.</div>')}` : ''}
        </div></div>`).join('') || '<div class="muted">Nenhum achado.</div>'}
    </div>`;
  c.querySelectorAll('[data-sug]').forEach(b => b.onclick = () => encaminhar(d, +b.dataset.sug, recarregar));
}

// Confere duplicidade no catálogo ANTES de qualquer gravação; só então oferece o cadastro.
async function encaminhar(d, idx, recarregar) {
  const a = d.achados[idx];
  let c;
  try { c = await api(`/governanca/descobertas/${d.id}/achados/${idx}/correspondencias`); }
  catch (e) { return toast(e.message, 'err'); }
  const lista = c.total ? `<div class="callout ${c.bloqueia_cadastro ? 'callout-err' : 'callout-warn'}"><div>${c.bloqueia_cadastro
      ? 'Já existe regra equivalente no catálogo. O cadastro não será feito: use a regra existente.'
      : 'Há regras parecidas no catálogo. Confira se alguma já cobre este achado antes de cadastrar outra.'}</div></div>
    <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Regra existente</th><th>Por que parece a mesma</th></tr></thead><tbody>
    ${c.itens.map(x => `<tr><td><a href="#/padroes/regra/${x.id}" target="_blank" rel="noopener"><span class="mono">${esc(x.codigo)}</span></a><div>${esc(x.titulo)}</div></td><td>${esc(x.motivos.join('; '))}</td></tr>`).join('')}</tbody></table></div>`
    : '<div class="callout callout-ok"><div>Nenhuma regra parecida foi encontrada no catálogo.</div></div>';
  modal({
    titulo: 'Encaminhar ao Catálogo de Regras', largura: 760,
    corpo: `${lista}
      ${c.bloqueia_cadastro ? '' : `<p class="small">A regra entra como <b>proposta pendente</b>, desligada do diagnóstico, com origem "Descoberta de Padrões". A avaliação é feita depois, na ficha da regra.</p>
      <div class="form-grid"><div class="field"><label>Código</label><input type="text" name="codigo" value="${esc(a.sugestao_regra.codigo)}"></div>
      <div class="field full"><label>Título</label><input type="text" name="titulo" value="${esc(a.sugestao_regra.titulo)}"></div></div>`}`,
    acoes: c.bloqueia_cadastro ? [{ texto: 'Fechar' }] : [{ texto: 'Cancelar' }, {
      texto: c.total ? 'Cadastrar mesmo assim, como proposta' : 'Cadastrar como proposta', classe: 'btn-primary', onClick: async (m) => {
        const r = await api('/governanca/propostas', { method: 'POST', body: { codigo: m.querySelector('[name=codigo]').value, titulo: m.querySelector('[name=titulo]').value,
          descoberta_id: d.id, descoberta_indice: idx, ciente_correspondencias: true } });
        toast(`Regra ${r.codigo} cadastrada como proposta (pendente, desligada do diagnóstico).`, 'ok'); recarregar();
      },
    }],
  });
}
