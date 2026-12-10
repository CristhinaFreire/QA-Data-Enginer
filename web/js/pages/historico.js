import { api, badge, esc, fmtData, modal, origemDe, tabela } from '../core.js?v=2deb5a918a';
import { pipelineExecucao, resumoAnalise, snapshotRegras } from '../componentes.js?v=2deb5a918a';

export async function render(view, _p, vivo) {
  const lista = await api('/analises?limite=500');
  if (!vivo()) return;
  view.innerHTML = `<div class="card"><div class="card-head"><div><h2>Histórico de análises</h2>
    <p class="card-sub">Cada execução preserva os achados, o log dos agentes e a versão de cada regra aplicada.</p></div>
    <input type="search" id="busca" class="busca-curta" placeholder="Filtrar por projeto, nome da análise ou &quot;avulsa&quot;" aria-label="Filtrar por projeto ou nome da análise"></div><div id="lista"></div></div>`;
  const desenhar = () => {
    const b = view.querySelector('#busca').value.toLowerCase();
    view.querySelector('#lista').innerHTML = tabela([
      { t: '#', k: 'id' }, { t: 'Projeto ou análise avulsa', r: a => a.avulsa ? `<b class="quebra">${esc(a.titulo)}</b> <span class="badge b-info">Análise avulsa</span>${a.descricao ? `<div class="muted small quebra">${esc(a.descricao)}</div>` : ''}` : esc(a.projeto) },
      { t: 'Arquivos', cls: 'right', r: a => `<span title="${a.escopo_tipo === 'selecao' ? 'arquivos selecionados por quem executou' : 'projeto inteiro'}">${a.artefatos_qtd ?? '—'}</span>` },
      { t: 'Modo', r: a => badge(a.modo) }, { t: 'Status', r: a => badge(a.status) },
      { t: 'Início', cls: 'nowrap', r: a => fmtData(a.iniciado_em) }, { t: 'Solicitante', k: 'solicitado_por' },
      { t: 'Erros', r: a => a.contagem.erro_comprovado || 0, cls: 'right' }, { t: 'Não conf.', r: a => a.contagem.nao_conforme || 0, cls: 'right' },
      { t: 'Recom.', r: a => a.contagem.recomendacao || 0, cls: 'right' }, { t: 'Não verif.', r: a => a.contagem.nao_verificado || 0, cls: 'right' },
      { t: 'Conformes', r: a => a.contagem.conforme || 0, cls: 'right' },
      { t: 'Nota', r: a => a.nota_conformidade ?? '<span class="muted" title="Sem nota institucional">—</span>', cls: 'right' },
      { t: '', cls: 'nowrap', r: a => `<button class="btn btn-sm" data-log="${a.id}">Log</button> <a class="btn btn-sm" href="#/qa?${a.avulsa ? 'avulsos=1' : 'projeto=' + a.projeto_id}&analise=${a.id}">Achados</a>` },
    ], lista.filter(a => !b || `${a.projeto} ${a.titulo} ${a.descricao || ''}`.toLowerCase().includes(b)), { vazioTxt: 'Nenhuma análise executada.' });
    view.querySelectorAll('[data-log]').forEach(btn => btn.onclick = () => verLog(+btn.dataset.log));
  };
  view.querySelector('#busca').oninput = desenhar;
  desenhar();
}

async function verLog(id) {
  const a = await api(`/analises/${id}`);
  const regras = a.regras_utilizadas || [];
  modal({
    titulo: `Análise #${id} — ${a.avulsa ? a.titulo + ' (análise avulsa)' : a.projeto}`, largura: 900,
    corpo: `${resumoAnalise(a)}
      <section class="modal-secao"><h3>Arquivos analisados</h3>
        ${a.artefatos_analisados ? tabela([{ t: 'Arquivo', k: 'nome' }, { t: 'Tipo', k: 'tipo' }, { t: 'Origem e versão', r: x => esc(origemDe(x.fonte, x.versao)) }, { t: 'SHA-256', r: x => `<span class="mono small">${esc(x.sha256.slice(0, 16))}…</span>` }], a.artefatos_analisados)
          : '<div class="muted small">Execução anterior ao registro de escopo: usou todos os arquivos que o projeto tinha na data.</div>'}
      </section>
      <section class="modal-secao" aria-labelledby="t-exec-${id}">
        <h3 id="t-exec-${id}">Execução dos agentes</h3>
        ${pipelineExecucao(a.log_agentes)}
      </section>
      ${snapshotRegras(regras, tabela([{ t: 'Código', k: 'codigo' }, { t: 'Versão', r: r => 'v' + r.versao }, { t: 'Status', r: r => badge(r.status) }, { t: 'Avaliados', k: 'avaliados', cls: 'right' }, { t: 'Violações', k: 'violacoes', cls: 'right' }], regras, { vazioTxt: 'Nenhuma regra registrada nesta execução.' }))}`,
  });
}
