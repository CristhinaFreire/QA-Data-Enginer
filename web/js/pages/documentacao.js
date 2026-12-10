import { api, baixarTexto, baixarWord, copiarTexto, esc, fmtData, markdown, rotulo, seletorEscopo, toast, vazio } from '../core.js?v=2deb5a918a';

export async function render(view, _p, vivo) {
  view.innerHTML = `<div class="card"><div class="card-head"><div><h2>Documentação Técnica</h2>
      <p class="card-sub">Padrão QA Local (Equipe Engenharia de Dados — Local), gerada pelo Agente Documentador a cada análise.</p></div>
      <div class="row"><div id="sel"></div><select id="sel-an" class="inline-select" style="min-width:220px"></select>
      <button class="btn btn-primary" id="baixar-word">⭳ Word (padrão QA Local)</button><button class="btn" id="baixar">⭳ .md</button><button class="btn" id="copiar">Copiar Markdown</button></div></div></div>
    <div class="card"><div id="doc-cab" class="small muted mb-8"></div><div id="doc-word"></div><div id="doc" class="md"></div></div>`;
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  let md = '', anId = 0, lista = [], escopo = null;
  const selAn = view.querySelector('#sel-an');
  const carregar = async (id) => {
    anId = id;
    const doc = view.querySelector('#doc');
    const cab = view.querySelector('#doc-cab');
    cab.textContent = '';
    const avisoWord = view.querySelector('#doc-word'), btWord = view.querySelector('#baixar-word');
    avisoWord.innerHTML = ''; btWord.disabled = false;
    if (!escopo) { md = ''; doc.innerHTML = vazio('Escolha o escopo', 'Selecione <b>Arquivos avulsos (sem projeto)</b> ou um <b>projeto</b> para ver a documentação de uma execução.'); return; }
    if (!id) { md = ''; doc.innerHTML = vazio('Sem documentação', 'Execute uma análise para gerar a documentação técnica.', '<a class="btn btn-primary" href="#/qa">Ir para Quality Assurance</a>'); return; }
    md = await api(`/analises/${id}/documentacao`, { raw: true });
    if (!vivo()) return;
    const a = lista.find(x => x.id === id);
    if (a) cab.innerHTML = `Documentação da <b>execução #${a.id}</b> · ${a.avulsa ? `Análise avulsa: <b>${esc(a.titulo)}</b>` : 'Projeto: ' + esc(a.projeto)} · ${a.artefatos_qtd ?? '—'} arquivo(s) analisado(s) · ${fmtData(a.iniciado_em)} · gerada só com as evidências desta execução.`;
    try {   // se o Word desta execução não existe, a tela diz por quê (em vez de o botão simplesmente não entregar nada)
      const w = (await api(`/analises/${id}`)).documento_word;
      if (vivo() && anId === id && w && !w.disponivel) {
        avisoWord.innerHTML = `<div class="callout callout-warn" id="word-indisponivel"><div><b>Documento Word não disponível nesta execução.</b> ${esc(w.motivo || '')}</div></div>`;
        btWord.disabled = true;
      }
    } catch { /* a situação do Word é complementar: a documentação em Markdown já foi carregada */ }
    doc.innerHTML = markdown(md);
  };
  await seletorEscopo(view.querySelector('#sel'), async (e) => {
    escopo = e;
    lista = e && e.id ? await api(`/analises?projeto_id=${e.id}&limite=50`) : [];
    if (!vivo()) return;
    selAn.innerHTML = lista.length ? lista.map(a => `<option value="${a.id}">${a.avulsa ? `${esc(a.titulo)} · execução #${a.id}` : `Execução #${a.id}`} · ${rotulo(a.modo)} · ${fmtData(a.iniciado_em)}</option>`).join('') : '<option value="">(sem execuções)</option>';
    const pedida = +params.get('analise');
    if (pedida && lista.find(a => a.id === pedida)) selAn.value = pedida;
    params.delete('analise');
    carregar(+selAn.value || 0);
  });
  selAn.onchange = () => carregar(+selAn.value);
  // O arquivo .md é pedido de novo ao servidor (?download=true) para que a exportação fique na auditoria de downloads.
  view.querySelector('#baixar').onclick = async () => {
    if (!md) { toast('Nada para baixar.', 'err'); return; }
    try { baixarTexto(`documentacao_analise_${anId}.md`, await api(`/analises/${anId}/documentacao?download=true`, { raw: true }), 'text/markdown'); }
    catch (e) { toast(e.message, 'err'); }
  };
  view.querySelector('#baixar-word').onclick = () => anId ? baixarWord(anId) : toast('Execute uma análise primeiro.', 'err');
  view.querySelector('#copiar').onclick = async () => {
    if (!md) return toast('Nada para copiar.', 'err');
    const ok = await copiarTexto(md);
    toast(ok ? 'Markdown copiado.' : 'Não foi possível copiar. Use o botão ".md" para baixar o arquivo.', ok ? 'ok' : 'err');
  };
}
