import { abas, api, badge, esc, modal, seletorProjeto, tabela, vazio } from '../core.js?v=2deb5a918a';

export async function render(view, _p, vivo) {
  view.innerHTML = `<div class="card"><div class="card-head"><div><h2>Análise de artefatos DW</h2>
    <p class="card-sub">Objetos extraídos de SQL/DDL/PL-SQL: tabelas, views, constraints, índices, programas e dependências.</p></div><div id="sel"></div></div>
    <div class="callout callout-info" id="aviso-consolidado"><div><b>Visão consolidada do projeto.</b> Mostra os objetos de <b>todos</b> os arquivos que o projeto tem hoje; não corresponde a uma execução do QA. Para ver o que foi analisado numa execução, use <a href="#/qa">Quality Assurance</a>.</div></div>
    <div id="conteudo"></div></div>`;
  await seletorProjeto(view.querySelector('#sel'), async (p) => {
    const c = view.querySelector('#conteudo');
    c.innerHTML = '<span class="spinner dark"></span>';
    const cat = await api(`/projetos/${p.id}/catalogo`);
    if (!vivo()) return;
    const total = cat.tabelas.length + cat.views.length + cat.indices.length + cat.programas.length + cat.sequencias.length;
    if (!total) { c.innerHTML = vazio('Nenhum objeto Oracle', 'Envie scripts SQL/DDL ou PL/SQL para este projeto.', `<a class="btn" href="#/upload?projeto=${p.id}">Enviar artefatos</a>`); return; }
    abas(c, [
      { id: 'tab', t: 'Tabelas', n: cat.tabelas.length, render: () => tabela([
        { t: 'Tabela', r: t => `<b>${esc(t.nome)}</b>${t.esquema ? `<div class="muted small">${esc(t.esquema)}</div>` : ''}` },
        { t: 'Colunas', r: t => Object.keys(t.colunas).length, cls: 'right' },
        { t: 'PK', r: t => pk(t) || '<span class="txt-rec">ausente</span>' },
        { t: 'FKs', r: t => t.constraints.filter(c => c.tipo === 'FK').map(c => `${esc(c.colunas.join(','))} → ${esc(c.ref_tabela)}`).join('<br>') || '—' },
        { t: 'Comentário', r: t => esc(t.comentario || '—') },
        { t: 'Física', r: t => [t.detalhes.particionamento ? `partição ${t.detalhes.particionamento.tipo}` : '', t.detalhes.compress ? 'compress' : '', t.detalhes.ctas ? 'CTAS' : ''].filter(Boolean).join(', ') || '—' },
        { t: 'Fonte', r: t => `<span class="mono small">${esc(t.fonte)}</span>` },
      ], cat.tabelas, { onRow: verTabela }) },
      { id: 'views', t: 'Views', n: cat.views.length, render: () => tabela([
        { t: 'View', k: 'nome' }, { t: 'Lê de', r: v => esc((v.detalhes.le_de || []).join(', ')) },
        { t: 'SELECT *', r: v => v.detalhes.select_estrela ? badge('recomendacao', 'sim') : 'não' },
        { t: 'Fonte', r: v => `<span class="mono small">${esc(v.fonte)}</span>` },
      ], cat.views, { onRow: verView }) },
      { id: 'idx', t: 'Índices', n: cat.indices.length, render: () => tabela([
        { t: 'Índice', k: 'nome' }, { t: 'Tabela', r: i => esc(i.detalhes.tabela) }, { t: 'Colunas', r: i => esc((i.detalhes.colunas || []).join(', ')) },
        { t: 'Tipo', r: i => esc(i.detalhes.modificador || 'B-TREE') }, { t: 'Fonte', r: i => `<span class="mono small">${esc(i.fonte)}</span>` },
      ], cat.indices) },
      { id: 'prog', t: 'Programas PL/SQL', n: cat.programas.length, render: () => tabela([
        { t: 'Programa', k: 'nome' }, { t: 'Tipo', k: 'tipo' },
        { t: 'Escreve em', r: x => esc([...new Set((x.detalhes.operacoes || []).map(o => `${o.operacao} ${o.tabela}`))].join(', ') || '—') },
        { t: 'Lê de', r: x => esc((x.detalhes.le_de || []).join(', ') || '—') },
        { t: 'Exceções', r: x => x.detalhes.when_others ? (x.detalhes.raise ? 'WHEN OTHERS + RAISE' : badge('recomendacao', 'WHEN OTHERS sem RAISE')) : (x.detalhes.tem_exception ? 'sim' : badge('nao_verificado', 'não')) },
        { t: 'COMMITs', r: x => x.detalhes.commit ?? 0, cls: 'right' }, { t: 'Linhas', r: x => x.detalhes.linhas, cls: 'right' },
        { t: 'Fonte', r: x => `<span class="mono small">${esc(x.fonte)}</span>` },
      ], cat.programas) },
      { id: 'seq', t: 'Sequences', n: cat.sequencias.length, render: () => tabela([{ t: 'Sequence', k: 'nome' }, { t: 'Fonte', r: s => esc(s.fonte) }], cat.sequencias) },
      { id: 'dml', t: 'Operações de carga', n: cat.operacoes.length, render: () => tabela([
        { t: 'Operação', r: o => badge('media', o.operacao) }, { t: 'Tabela alvo', k: 'tabela' }, { t: 'Origem', k: 'origem' },
        { t: 'Lê de', r: o => esc((o.le_de || []).join(', ')) }, { t: 'Local', r: o => `<span class="mono small">${esc(o.fonte)}</span>` },
      ], cat.operacoes) },
      { id: 'lin', t: 'Linhagem', n: cat.linhagem.length, render: () => tabela([
        { t: 'Origem', k: 'origem' }, { t: '', r: () => '→' }, { t: 'Destino', k: 'destino' }, { t: 'Via', k: 'via' },
      ], cat.linhagem) },
      { id: 'dup', t: 'Duplicidades', n: cat.duplicados.length, render: () => tabela([
        { t: 'Objeto', k: 'nome' }, { t: 'Tipo', k: 'tipo' }, { t: 'Divergente', r: d => d.divergente ? badge('recomendacao', 'sim') : 'não' }, { t: 'Locais', r: d => esc(d.locais.join('; ')) },
      ], cat.duplicados, { vazioTxt: 'Nenhum objeto definido mais de uma vez.' }) },
    ]);
  });
}

const LIMITE_SQL_VIEW = 4000;   // analysis/sql_parser.py guarda, para exibição, os primeiros 4000 caracteres do comando da view

// View: quando o comando guardado no catálogo está cortado, o código INTEGRAL é lido do texto do arquivo (só consulta).
// Se o texto do arquivo não estiver disponível, a tela mostra o trecho guardado e avisa que é parcial.
async function verView(v) {
  const cortado = (v.detalhes.sql || '').length >= LIMITE_SQL_VIEW;
  let codigo = v.detalhes.sql || '', aviso = '';
  if (cortado) {
    try {
      const r = await api(`/artefatos/${v.artefato_id}/comando?linha=${v.linha}`);
      codigo = r.codigo;
      aviso = `<div class="callout callout-info" id="view-completa"><div><b>Código completo</b> (${r.caracteres.toLocaleString('pt-BR')} caracteres), lido do arquivo <span class="mono">${esc(v.fonte)}</span>.${r.texto_do_arquivo_parcial ? ' <b>Atenção:</b> o texto guardado deste arquivo atingiu o limite de armazenamento; o final pode estar incompleto.' : ''}</div></div>`;
    } catch (e) {
      aviso = `<div class="callout callout-warn" id="view-parcial"><div><b>Código exibido em parte</b> (primeiros ${LIMITE_SQL_VIEW.toLocaleString('pt-BR')} caracteres). Não foi possível ler o código completo do arquivo <span class="mono">${esc(v.fonte)}</span>: ${esc(e.message)}</div></div>`;
    }
  }
  modal({ titulo: `View ${v.nome}`, largura: 980, corpo: `${aviso}<pre class="evid">${esc(codigo)}</pre>` });
}
const pk = (t) => { const c = t.constraints.find(c => c.tipo === 'PK'); return c ? esc(c.colunas.join(', ')) : ''; };

function verTabela(t) {
  modal({
    titulo: `Tabela ${t.esquema ? t.esquema + '.' : ''}${t.nome}`, largura: 980,
    corpo: `<p class="muted">${esc(t.comentario || 'Sem COMMENT ON TABLE.')} · <span class="mono">${esc(t.fonte)}</span></p>
      ${tabela([{ t: 'Coluna', k: 'nome' }, { t: 'Tipo', k: 'tipo' }, { t: 'Nulo', r: c => c.nulo ? 'S' : 'N' }, { t: 'Default', r: c => esc(c.default || '') }, { t: 'Comentário', r: c => esc(c.comentario || '') }], Object.values(t.colunas))}
      <h3>Constraints</h3>
      ${tabela([{ t: 'Tipo', k: 'tipo' }, { t: 'Nome', r: c => esc(c.nome || '(sem nome)') }, { t: 'Colunas', r: c => esc((c.colunas || []).join(', ') || c.expressao || '') }, { t: 'Referência', r: c => c.ref_tabela ? esc(`${c.ref_tabela} (${(c.ref_colunas || []).join(', ') || 'PK'})`) : '' }], t.constraints, { vazioTxt: 'Nenhuma constraint declarada.' })}`,
  });
}
