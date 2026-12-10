import { api, esc, toast, url } from '../core.js?v=2deb5a918a';
import { tabelaArtefatos } from './projetos.js?v=2deb5a918a';

const FORMATOS = 'XML (export ETL), SQL/DDL/PL-SQL (.sql .pks .pkb .prc .vw…), Markdown, TXT, PDF, DOCX, XLSX, CSV, JSON, YAML e ZIP';
const ENTIDADES = ['QA Local', 'SESI', 'SENAI', 'IEL', 'CIERGS'];

// O destino dos arquivos é SEMPRE escolhido por quem envia: análise avulsa, projeto existente ou criar projeto.
// Nada vem pré-marcado (nem "último projeto usado"); só o endereço (?projeto= / ?avulsos=1) indica uma escolha já feita.
export async function render(view, _p, vivo) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  const [projetos, av] = await Promise.all([api('/projetos'), api('/avulsos').catch(() => ({ disponivel: false, motivo: '' }))]);
  if (!vivo()) return;
  const pre = projetos.find(p => p.id === +params.get('projeto'));
  const preModo = pre ? 'existente' : params.get('avulsos') && av.disponivel !== false ? 'avulso' : '';
  view.innerHTML = `<div class="card"><div class="card-head"><div><h2>Upload de artefatos</h2>
      <p class="card-sub">Envie os arquivos como estão. Não é necessário preencher formulário nem converter para Markdown.</p></div></div>
    <fieldset class="opcoes" id="destino" aria-label="Destino dos arquivos">
      <legend class="small muted">1. Destino dos arquivos — escolha uma opção (nenhuma é marcada automaticamente)</legend>
      <label class="opcao"><input type="radio" name="destino" value="avulso" ${preModo === 'avulso' ? 'checked' : ''} ${av.disponivel === false ? 'disabled' : ''}>
        <span><b>Análise avulsa</b><small>${av.disponivel === false ? 'indisponível neste ambiente' : 'sem projeto; só você vê estes arquivos'}</small></span></label>
      <label class="opcao"><input type="radio" name="destino" value="existente" ${preModo === 'existente' ? 'checked' : ''} ${projetos.length ? '' : 'disabled'}>
        <span><b>Projeto existente</b><small>${projetos.length ? 'você escolhe o projeto' : 'nenhum projeto cadastrado'}</small></span></label>
      <label class="opcao"><input type="radio" name="destino" value="novo"><span><b>Criar projeto</b><small>cria o projeto e envia para ele</small></span></label>
    </fieldset>
    <div id="d-avulso" class="callout callout-info" hidden><div>Os arquivos ficam nos seus <b>arquivos avulsos</b>, sem projeto. Não são associados a nenhum projeto existente nem misturados com arquivos de outras pessoas.</div></div>
    <div id="d-existente" class="form-grid" hidden><div class="field full"><label for="u-proj">Projeto *</label>
      <select id="u-proj"><option value="">Selecione o projeto…</option>${projetos.map(p => `<option value="${p.id}" ${pre && p.id === pre.id ? 'selected' : ''}>${esc(p.nome)}</option>`).join('')}</select></div></div>
    <div id="d-novo" class="form-grid" hidden>
      <div class="field"><label for="u-nome">Nome do projeto *</label><input type="text" id="u-nome" maxlength="200" placeholder="Ex.: SENAI - Carga de Matrículas"></div>
      <div class="field"><label for="u-ent">Entidade</label><select id="u-ent">${ENTIDADES.map(e => `<option>${e}</option>`).join('')}</select></div>
      <div class="field full"><button type="button" class="btn" id="u-criar">Criar projeto e usar como destino</button></div></div>
    <p class="small mt-10" id="destino-atual" aria-live="polite"></p>
    <div class="dropzone" id="drop" tabindex="0" role="button" aria-label="Selecionar arquivos" aria-disabled="true">
      <strong>2. Arraste arquivos aqui ou clique para selecionar</strong>
      <span class="muted small">${esc(FORMATOS)}. Arquivos ZIP são expandidos e cada item é identificado.</span>
      <input type="file" id="arquivos" multiple hidden>
    </div>
    <div class="callout callout-info mt-12"><div><b>Padrão de nomenclatura (proposta v0.1):</b> vale só para objetos <b>novos</b>.
      Para o QA concluir, envie junto um YAML de declaração de escopo (quais objetos são novos, função das tabelas e colunas, siglas).
      Sem ele, as regras de nomes registram "aplicabilidade indeterminada" em vez de divergência.
      <a href="${url('api/nomenclatura/modelo-declaracao')}" download="nomenclatura_qa_modelo.yaml">Baixar modelo da declaração</a></div></div>
    <div class="mt-14" id="resultado"></div></div>
    <div class="card" id="card-lista" hidden><div class="card-head"><div><h2 id="tit-lista">Arquivos do destino</h2></div><span id="acoes"></span></div><div id="lista"></div></div>`;

  // destino = { id (registro que recebe os arquivos), avulso, nome } — só existe depois de uma escolha completa
  let destino = null;
  const drop = view.querySelector('#drop');
  const input = view.querySelector('#arquivos');
  const modo = () => view.querySelector('[name=destino]:checked')?.value || '';
  const consulta = () => destino.avulso ? 'avulsos=1' : `projeto=${destino.id}`;
  const carregar = async () => {
    const card = view.querySelector('#card-lista');
    card.hidden = !destino;
    if (!destino) return;
    const arts = await api(`/projetos/${destino.id}/artefatos`);
    if (!vivo() || !destino) return;
    view.querySelector('#tit-lista').textContent = destino.avulso ? 'Meus arquivos avulsos' : `Arquivos do projeto ${destino.nome}`;
    view.querySelector('#lista').innerHTML = tabelaArtefatos(arts, carregar);
    view.querySelector('#acoes').innerHTML = arts.length ? `<a class="btn btn-sm" href="#/qa?${consulta()}&nova=1">Escolher arquivos e analisar →</a>` : '';
  };
  const definir = (d) => {
    destino = d;
    drop.setAttribute('aria-disabled', String(!d));
    drop.classList.toggle('desabilitada', !d);
    view.querySelector('#destino-atual').innerHTML = d ? `Destino: <b>${d.avulso ? 'Análise avulsa (sem projeto)' : 'Projeto ' + esc(d.nome)}</b>.`
      : '<span class="muted">Escolha o destino para liberar o envio.</span>';
    view.querySelector('#resultado').innerHTML = '';
    carregar();
  };
  const atualizar = async () => {
    const m = modo();
    view.querySelector('#d-avulso').hidden = m !== 'avulso';
    view.querySelector('#d-existente').hidden = m !== 'existente';
    view.querySelector('#d-novo').hidden = m !== 'novo';
    if (m === 'avulso') {
      try { const a = await api('/avulsos', { method: 'POST' }); if (vivo() && modo() === 'avulso') definir({ id: a.id, avulso: true, nome: 'Análise avulsa' }); }
      catch (e) { toast(e.message, 'err'); definir(null); }
    } else if (m === 'existente') {
      const p = projetos.find(x => x.id === +view.querySelector('#u-proj').value);
      definir(p ? { id: p.id, avulso: false, nome: p.nome } : null);
    } else definir(null);   // "criar projeto": o destino só existe depois de criado
  };
  view.querySelectorAll('[name=destino]').forEach(r => r.onchange = atualizar);
  view.querySelector('#u-proj').onchange = atualizar;
  view.querySelector('#u-criar').onclick = async (ev) => {
    const nome = view.querySelector('#u-nome').value.trim();
    if (nome.length < 3) { toast('Informe o nome do projeto (ao menos 3 caracteres).', 'err'); view.querySelector('#u-nome').focus(); return; }
    const b = ev.currentTarget; b.disabled = true;
    try {
      const p = await api('/projetos', { method: 'POST', body: { nome, entidade: view.querySelector('#u-ent').value } });
      if (!vivo()) return;
      projetos.unshift(p);
      toast('Projeto criado.', 'ok');
      definir({ id: p.id, avulso: false, nome: p.nome });
      view.querySelector('#d-novo').hidden = true;
    } catch (e) { toast(e.message, 'err'); }
    b.disabled = false;
  };
  await atualizar();

  const abrir = () => destino ? input.click() : toast('Escolha primeiro o destino: análise avulsa, projeto existente ou criar projeto.', 'err');
  drop.onclick = abrir;
  drop.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); abrir(); } };
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); if (destino) drop.classList.add('drag'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('drag'); }));
  drop.addEventListener('drop', e => enviar([...e.dataTransfer.files]));
  input.onchange = () => enviar([...input.files]);

  async function enviar(files) {
    if (!destino) return toast('Escolha primeiro o destino: análise avulsa, projeto existente ou criar projeto.', 'err');
    if (!files.length) return;
    const alvo = destino;
    const fd = new FormData();
    files.forEach(f => fd.append('arquivos', f, f.name));
    const res = view.querySelector('#resultado');
    res.innerHTML = `<div class="muted"><span class="spinner dark"></span> Enviando ${files.length} arquivo(s) e identificando formatos…</div>`;
    try {
      const r = await api(`/projetos/${alvo.id}/artefatos`, { method: 'POST', form: fd });
      const enviados = r.artefatos.filter(a => !a.pai_id);   // um ZIP leva junto os arquivos que contém
      res.innerHTML = `<div class="callout callout-ok"><div><b>${r.artefatos.length} artefato(s) registrados em ${alvo.avulso ? 'Análise avulsa (sem projeto)' : 'Projeto ' + esc(alvo.nome)}.</b>
        Tipos identificados: ${Object.entries(r.por_tipo).map(([k, v]) => `${esc(k)} (${v})`).join(', ')}.
        ${r.erros.length ? `<br><span class="txt-erro">Recusados: ${r.erros.map(e => esc(e.arquivo + ' — ' + e.erro)).join('; ')}</span>` : ''}
        <div class="small">A análise não é executada sozinha: você confere os arquivos e confirma.</div></div>
        <span class="spacer"></span>${enviados.length ? `<a class="btn btn-primary btn-sm" id="analisar-agora" href="#/qa?${consulta()}&nova=1&arquivos=${enviados.map(a => a.id).join(',')}">▶ Analisar estes ${enviados.length} arquivo(s)…</a>` : ''}</div>`;
      input.value = '';
      carregar();
    } catch (e) { res.innerHTML = `<div class="callout callout-err">${esc(e.message)}</div>`; }
  }
}
