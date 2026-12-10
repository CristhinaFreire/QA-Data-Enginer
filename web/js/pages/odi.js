import { abas, api, badge, esc, modal, seletorProjeto, tabela, vazio } from '../core.js?v=2deb5a918a';

export async function render(view, _p, vivo) {
  view.innerHTML = `<div class="card"><div class="card-head"><div><h2>Análise de ETL</h2>
    <p class="card-sub">Interpretação de exports XML do ODI: mappings, packages, procedures, variáveis e datastores.</p></div><div id="sel"></div></div>
    <div class="callout callout-info">O formato do export ODI não é documentado oficialmente; a leitura é heurística e deve ser validada com exports reais. Campos e classes não reconhecidos são preservados.</div>
    <div class="callout callout-info" id="aviso-consolidado"><div><b>Visão consolidada do projeto.</b> Mostra os objetos de <b>todos</b> os arquivos que o projeto tem hoje; não corresponde a uma execução do QA. Para ver o que foi analisado numa execução, use <a href="#/qa">Quality Assurance</a>.</div></div>
    <div id="conteudo"></div></div>`;
  await seletorProjeto(view.querySelector('#sel'), async (p) => {
    const c = view.querySelector('#conteudo');
    c.innerHTML = '<span class="spinner dark"></span>';
    const cat = await api(`/projetos/${p.id}/catalogo`);
    if (!vivo()) return;
    const o = cat.odi;
    const g = (k) => o[k] || [];
    if (!Object.values(o).some(v => v.length)) { c.innerHTML = vazio('Nenhum objeto ODI', 'Envie um export XML do ODI (Smart Export ou export de objeto).', `<a class="btn" href="#/upload?projeto=${p.id}">Enviar artefatos</a>`); return; }
    const maps = [...g('ODI_MAPPING'), ...g('ODI_INTERFACE')];
    abas(c, [
      { id: 'map', t: 'Mappings', n: maps.length, render: () => tabela([
        { t: 'Mapping', r: m => `<b>${esc(m.nome)}</b><div class="muted small">${esc(m.detalhes.descricao || 'sem descrição')}</div>` },
        { t: 'Fontes', r: m => esc((m.detalhes.fontes || []).join(', ') || '—') },
        { t: 'Alvo', r: m => `${esc(m.detalhes.alvo || '—')}${m.detalhes.alvo_inferido ? ' ' + badge('nao_verificado', 'inferido') : ''}` },
        { t: 'KM', r: m => esc(m.detalhes.km || '—') },
        { t: 'Componentes', r: m => (m.detalhes.componentes || []).length, cls: 'right' },
      ], maps, { onRow: verMapping }) },
      { id: 'pkg', t: 'Packages', n: g('ODI_PACKAGE').length, render: () => g('ODI_PACKAGE').map(pk => `
        <div class="card sem-sombra"><div class="card-head"><div><h2>${esc(pk.nome)}</h2><p class="card-sub">${esc(pk.detalhes.descricao || 'sem descrição')}</p></div>
          ${(pk.detalhes.passos || []).some(s => s.proximo_ko) ? badge('conforme', 'trata falha (KO)') : badge('recomendacao', 'sem caminho KO')}</div>
          ${tabela([{ t: 'Ordem', r: s => esc(s.ordem) }, { t: 'Passo', r: s => `${s.inicio ? '▶ ' : ''}${esc(s.nome)}` }, { t: 'Tipo', k: 'tipo' }, { t: 'Objeto', k: 'objeto' }, { t: 'Em caso de erro', r: s => esc(s.proximo_ko || '—') }], pk.detalhes.passos || [])}
        </div>`).join('') },
      { id: 'proc', t: 'Procedures', n: g('ODI_PROCEDURE').length, render: () => g('ODI_PROCEDURE').map(pr => `
        <div class="card sem-sombra"><h2>${esc(pr.nome)}</h2><p class="card-sub">${esc(pr.detalhes.descricao || '')}</p>
          ${tabela([{ t: 'Ordem', k: 'ordem' }, { t: 'Comando', k: 'nome' }, { t: 'Tecnologia', k: 'tecnologia' }, { t: 'Ignora erros', r: x => x.ignora_erros ? badge('recomendacao', 'sim') : 'não' }, { t: 'Código', r: x => `<pre class="evid m-0">${esc(x.texto)}</pre>` }], pr.detalhes.comandos || [])}
        </div>`).join('') || '<div class="muted">Nenhuma procedure.</div>' },
      { id: 'var', t: 'Variáveis', n: g('ODI_VARIABLE').length, render: () => tabela([
        { t: 'Variável', k: 'nome' }, { t: 'Tipo', r: v => esc(v.detalhes.tipo_dado) }, { t: 'Valor padrão', r: v => esc(v.detalhes.valor_padrao || '—') },
        { t: 'Consulta de refresh', r: v => v.detalhes.consulta_refresh ? `<span class="mono small">${esc(v.detalhes.consulta_refresh)}</span>` : badge('nao_verificado', 'ausente') },
      ], g('ODI_VARIABLE')) },
      { id: 'ds', t: 'Datastores', n: g('ODI_DATASTORE').length, render: () => tabela([
        { t: 'Datastore', k: 'nome' }, { t: 'Recurso', r: d => esc(d.detalhes.recurso) }, { t: 'Modelo', r: d => esc(d.detalhes.modelo) },
        { t: 'Colunas', r: d => esc((d.detalhes.colunas || []).map(c => `${c.nome} ${c.tipo}`).join(', ')) },
      ], g('ODI_DATASTORE')) },
      { id: 'outros', t: 'Outros', n: ['ODI_KM', 'ODI_SCENARIO', 'ODI_PROJECT', 'ODI_FOLDER', 'ODI_MODEL'].reduce((s, k) => s + g(k).length, 0), render: () => tabela([
        { t: 'Tipo', k: 'tipo' }, { t: 'Nome', k: 'nome' }, { t: 'Fonte', r: x => esc(x.fonte) },
      ], ['ODI_KM', 'ODI_SCENARIO', 'ODI_PROJECT', 'ODI_FOLDER', 'ODI_MODEL'].flatMap(g)) },
    ]);
  });
}

function verMapping(m) {
  modal({
    titulo: `Mapping ${m.nome}`, largura: 900,
    corpo: `<p>${esc(m.detalhes.descricao || 'Sem descrição.')}</p>
      <p><b>Fluxo:</b> ${esc((m.detalhes.fontes || []).join(' + ') || '?')} → <b>${esc(m.detalhes.alvo || '?')}</b></p>
      ${tabela([{ t: 'Componente', k: 'nome' }, { t: 'Tipo', k: 'tipo' }, { t: 'Objeto', k: 'tabela' }, { t: 'Alvo', r: c => c.alvo ? 'sim' : '' }, { t: 'Expressão', r: c => `<span class="mono small">${esc(c.expressao || '')}</span>` }], m.detalhes.componentes || [])}`,
  });
}
