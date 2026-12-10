import { abas, api, badge, baixarTexto, baixarWord, esc, fmtData, markdown, modal, ORDEM_CLASS, origemDe, rotulo, seletorEscopo, tabela, tecnologiaDe, toast, url, vazio } from '../core.js?v=2deb5a918a';
import { kpi, pipelineExecucao } from '../componentes.js?v=2deb5a918a';
import { secaoDaAnalise } from './qualidade.js?v=2deb5a918a';

export async function render(view, _p, vivo) {
  const params = new URLSearchParams(location.hash.split('?')[1] || '');
  // Seleção numa única faixa (projeto, análise, modo e botão), para os achados aparecerem na primeira tela. Mesmos campos e ids.
  view.innerHTML = `<div class="card qa-barra"><div class="qa-barra-tit"><h2>Quality Assurance</h2>
      <p class="card-sub" title="Verificações técnicas objetivas + regras do catálogo. Regras não aprovadas nunca são apresentadas como padrão oficial.">Verificações técnicas objetivas + regras do catálogo.</p></div>
      <div class="qa-barra-sel"><div id="sel"></div><select id="sel-an" aria-label="Execução"></select>
        <button class="btn btn-primary" id="rodar">▶ Nova análise…</button></div></div>
    <div id="conteudo"></div>`;
  let escopo = null;
  const selAn = view.querySelector('#sel-an');
  // análise avulsa aparece pelo NOME dado por quem executou; o número da execução continua visível (rastreabilidade)
  const opcao = (a) => `<option value="${a.id}">${a.avulsa ? `${esc(a.titulo)} · execução #${a.id}` : `Execução #${a.id}`} · ${a.artefatos_qtd ?? '—'} arquivo(s) · ${rotulo(a.modo)} · ${fmtData(a.iniciado_em)}</option>`;
  const carregarAnalise = async (id) => {
    const c = view.querySelector('#conteudo');
    if (!id) { c.innerHTML = `<div class="card">${vazio('Nenhuma execução neste escopo', 'Use "Nova análise…" para escolher os arquivos e executar.')}</div>`; return; }
    c.innerHTML = '<span class="spinner dark"></span>';
    const [a, achados] = await Promise.all([api(`/analises/${id}`), api(`/analises/${id}/achados`)]);
    if (!vivo()) return;
    renderAnalise(c, a, achados);
  };
  await seletorEscopo(view.querySelector('#sel'), async (e) => {
    escopo = e;
    const c = view.querySelector('#conteudo');
    if (!e) {
      selAn.innerHTML = '<option value="">(escolha o escopo)</option>';
      c.innerHTML = `<div class="card">${vazio('Escolha o escopo', 'Selecione <b>Arquivos avulsos (sem projeto)</b> ou um <b>projeto</b> para ver as execuções ou iniciar uma nova análise. Nada é selecionado automaticamente.')}</div>`;
      return;
    }
    if (!e.id) {
      selAn.innerHTML = '<option value="">(sem execuções)</option>';
      c.innerHTML = `<div class="card">${e.disponivel === false ? `<div class="callout callout-warn"><div>${esc(e.motivo || 'Análise avulsa indisponível neste ambiente.')}</div></div>`
        : vazio('Você ainda não tem arquivos avulsos', 'Envie arquivos escolhendo o destino <b>Análise avulsa</b>. Eles ficam separados dos projetos e dos arquivos de outras pessoas.', '<a class="btn btn-primary" href="#/upload">Enviar arquivos</a>')}</div>`;
      return;
    }
    const lista = await api(`/analises?projeto_id=${e.id}&limite=50`);
    if (!vivo()) return;
    selAn.innerHTML = lista.length ? lista.map(opcao).join('') : '<option value="">(sem execuções)</option>';
    const pedida = +params.get('analise');
    if (pedida && lista.find(a => a.id === pedida)) selAn.value = pedida;
    params.delete('analise');
    await carregarAnalise(+selAn.value || 0);
    if (params.get('nova')) {   // veio do envio ou da página do projeto: abre a escolha de arquivos (nada é executado sem confirmar)
      const pre = (params.get('arquivos') || '').split(',').map(Number).filter(Boolean);
      params.delete('nova'); params.delete('arquivos');
      novaAnalise(pre);
    }
  });
  selAn.onchange = () => carregarAnalise(+selAn.value);
  view.querySelector('#rodar').onclick = () => {
    if (!escopo) return toast('Escolha primeiro o escopo: arquivos avulsos ou um projeto.', 'err');
    if (!escopo.id) return toast('Não há arquivos avulsos. Envie arquivos com o destino "Análise avulsa".', 'err');
    novaAnalise([]);
  };

  // Escolha explícita dos arquivos e resumo do escopo ANTES de executar. Só os arquivos marcados chegam aos agentes.
  async function novaAnalise(preMarcados) {
    let arts, modIa, metaRegras;
    try {
      [arts, modIa, metaRegras] = await Promise.all([api(`/projetos/${escopo.id}/artefatos`), api('/integracoes').then(l => l.find(m => m.modulo === 'ia')).catch(() => null),
        api('/regras/meta').catch(() => null)]);
    } catch (e) { return toast(e.message, 'err'); }
    const schemas = metaRegras?.nomenclatura?.schemas_do_padrao || [];
    const tecnico = (a) => /sql|ddl|ETL|zip|xml/i.test(a.tipo || '');
    const iaUsavel = !!modIa && modIa.modo !== 'desabilitado';
    if (!vivo()) return;
    const topo = arts.filter(a => !a.pai_id);
    if (!topo.length) return toast('Não há arquivos neste escopo. Envie arquivos antes de analisar.', 'err');
    const filhos = (id) => arts.filter(a => a.pai_id === id);
    const onde = escopo.tipo === 'avulsos' ? 'Análise avulsa (arquivos sem projeto)' : `Projeto ${escopo.nome}`;
    const linha = (a) => {
      const f = filhos(a.id);
      return `<tr><td><input type="checkbox" data-art="${a.id}" ${preMarcados.includes(a.id) ? 'checked' : ''} aria-label="Analisar ${esc(a.nome)}"></td>
        <td><b class="quebra">${esc(a.nome)}</b>${a.substituido_por ? ' <span class="badge b-nao_verificado" title="Existe uma versão mais nova deste arquivo no mesmo escopo">versão anterior</span>' : ''}${a.arquivo_disponivel === false ? ' <span class="badge b-nao_verificado" title="O arquivo original não está mais no armazenamento. A análise usa os objetos já extraídos, guardados no banco; o arquivo não pode ser baixado nem reprocessado.">original indisponível</span>' : ''}
          ${f.length ? `<div class="muted small">contém ${f.length} arquivo(s): ${esc(f.slice(0, 5).map(x => x.nome).join(', '))}${f.length > 5 ? '…' : ''}</div>` : ''}</td>
        <td>${esc(a.tipo)}</td><td>${esc(tecnologiaDe(a.tipo))}</td><td>${esc(origemDe(a.origem?.fonte, a.origem?.versao))}</td><td class="nowrap">${fmtData(a.criado_em)}</td>
        <td>${tecnico(a) ? `<select class="inline-select" data-decl="${a.id}" aria-label="Objetos de ${esc(a.nome)}: novos ou já existentes"><option value="">Não declarado</option><option value="novo">Novos</option><option value="existente">Já existiam (alteração)</option></select>` : '<span class="muted small">—</span>'}</td></tr>`;
    };
    const m = modal({ titulo: 'Nova análise — escolha os arquivos', largura: 960, corpo: `
      ${escopo.tipo === 'avulsos' ? `<div class="form-grid" id="na-ident">
        <div class="field"><label for="na-nome">Nome da análise *</label><input type="text" id="na-nome" maxlength="120" autocomplete="off" placeholder="Ex.: Validação das Views de Matrículas">
          <div class="hint">Identifica a análise como um todo no histórico, nos resultados e no documento gerado.</div></div>
        <div class="field"><label for="na-descricao">Descrição <span class="muted">(opcional)</span></label><textarea id="na-descricao" rows="2" maxlength="1000" placeholder="O que está sendo analisado e por quê"></textarea></div></div>` : ''}
      <p class="small"><b>Escopo:</b> ${esc(onde)}. Só os arquivos marcados são enviados aos agentes, e a execução registra exatamente quais foram usados.</p>
      <div class="row mb-8"><button type="button" class="btn btn-sm" data-marcar="atuais">Marcar versões atuais</button>
        <button type="button" class="btn btn-sm" data-marcar="nenhum">Desmarcar todos</button><span class="spacer"></span>
        <label class="small muted" for="na-modo">Modo</label>
        <select id="na-modo"><option value="diagnostico">Diagnóstico</option><option value="conformidade">Conformidade (só regras ativas no QA)</option></select></div>
      <div class="tbl-wrap" style="max-height:44vh;overflow:auto"><table class="tbl" id="na-arquivos"><thead><tr><th><span class="sr-only">Analisar</span></th><th>Arquivo</th><th>Tipo</th><th>Tecnologia</th><th>Origem</th><th>Enviado em</th><th title="Declaração de quem executa: os objetos deste arquivo são novos ou já existiam?">Objetos do arquivo</th></tr></thead>
        <tbody>${topo.map(linha).join('')}</tbody></table></div>
      <details class="secao-recolhivel mt-10" id="na-escopo-dev"><summary><span>Escopo do desenvolvimento</span><span class="sum-sub">opcional · objetos novos ou já existentes · usado pelas regras de nomenclatura</span></summary><div class="secao-corpo">
        <p class="small">O Padrão de Nomenclatura vale <b>só para objetos novos</b>. A aplicação não presume que um arquivo importado traz objetos novos: quem executa declara, na coluna <b>Objetos do arquivo</b>.
          Sem declaração, as regras de nomes registram <b>aplicabilidade indeterminada</b> (nem conformidade, nem não conformidade). A declaração vale só para esta execução e fica registrada com o seu nome.</p>
        <div class="form-grid">
          <div class="field"><label for="na-schema">Schema dos objetos, quando o DDL não informa</label><select id="na-schema"><option value="">Não informar</option>${schemas.map(s => `<option>${esc(s)}</option>`).join('')}</select>
            <div class="hint">O padrão vale para os schemas do documento. Objeto sem schema fica indeterminado.</div></div>
          <div class="field"><label for="na-existentes">Exceções: objetos que já existiam, em arquivo marcado como "Novos"</label><textarea id="na-existentes" class="mono" rows="2" placeholder="Um nome por linha. Ex.: DIM_SITUACAO"></textarea></div>
          <div class="field"><label for="na-novos">Exceções: objetos novos, em arquivo marcado como "Já existiam"</label><textarea id="na-novos" class="mono" rows="2" placeholder="Um nome por linha. Ex.: MATRICULA_CURSO_VW"></textarea></div>
        </div>
        <p class="muted small">Para declarar coluna a coluna, ou a data de corte dos objetos do ETL, envie o arquivo de declaração (<a href="${url('api/nomenclatura/modelo-declaracao')}" download="nomenclatura_qa_modelo.yaml">modelo</a>) junto com os demais.</p></div></details>
      <details class="secao-recolhivel mt-10"><summary><span>Opções</span><span class="sum-sub">padrão: sem simulação e sem IA</span></summary><div class="secao-corpo">
        <label class="check-label"><input type="checkbox" id="na-simular"> Simular propostas de nomenclatura <span class="muted small">(só no diagnóstico; resultado rotulado como simulação, sem nota)</span></label>
        <label class="check-label"><input type="checkbox" id="na-ia" ${iaUsavel ? '' : 'disabled'}> Usar IA <span class="muted small">(${iaUsavel ? `interpretação e análise contextual das regras; recebe só os arquivos selecionados${modIa.modo === 'simulado' ? ' · provedor SIMULADO, sem modelo de IA' : ''}` : 'IA desabilitada neste ambiente: os critérios contextuais ficam registrados como não avaliados'})</span></label></div></details>
      <div class="callout callout-info mt-10"><div id="na-resumo" aria-live="polite"></div></div>`,
      acoes: [{ texto: 'Cancelar' }, { texto: 'Executar análise', classe: 'btn-primary', onClick: async (el) => {
        const nome = (el.querySelector('#na-nome')?.value || '').trim().replace(/\s+/g, ' ');
        if (escopo.tipo === 'avulsos' && !nome) { toast('Informe o nome da análise. Ele identifica a análise no histórico e nos resultados.', 'err'); el.querySelector('#na-nome').focus(); return false; }
        const ids = [...el.querySelectorAll('[data-art]:checked')].map(x => +x.dataset.art);
        if (!ids.length) { toast('Marque ao menos um arquivo.', 'err'); return false; }
        const corpo = { modo: el.querySelector('#na-modo').value, artefato_ids: ids, simular_propostas: el.querySelector('#na-simular').checked };
        const linhas = (id) => el.querySelector(id).value.split(/[\n,;]+/).map(x => x.trim()).filter(Boolean);
        const arquivos = Object.fromEntries([...el.querySelectorAll('[data-decl]')].filter(s => s.value && ids.includes(+s.dataset.decl)).map(s => [s.dataset.decl, s.value]));
        const decl = { arquivos, schema_padrao: el.querySelector('#na-schema').value, objetos_existentes: linhas('#na-existentes'), objetos_novos: linhas('#na-novos') };
        if (Object.keys(arquivos).length || decl.schema_padrao || decl.objetos_existentes.length || decl.objetos_novos.length) corpo.declaracao_escopo = decl;
        if (escopo.tipo === 'avulsos') { corpo.nome = nome; corpo.descricao = (el.querySelector('#na-descricao').value || '').trim(); }
        const a = el.querySelector('#na-ia').checked
          ? await api(`/projetos/${escopo.id}/analises-enriquecidas`, { method: 'POST', body: { ...corpo, ia: true } })
          : await api(`/projetos/${escopo.id}/analises`, { method: 'POST', body: corpo });
        toast(`${a.avulsa ? `"${a.titulo}" (execução #${a.id})` : `Execução #${a.id}`} concluída: ${a.artefatos_qtd} arquivo(s) analisado(s).`, 'ok');
        selAn.insertAdjacentHTML('afterbegin', opcao(a));
        [...selAn.options].forEach(o => { if (!o.value) o.remove(); });
        selAn.value = a.id;
        carregarAnalise(a.id);
      } }] });
    const resumo = () => {
      const sel = topo.filter(a => m.el.querySelector(`[data-art="${a.id}"]`).checked);
      const tipos = Object.entries(sel.reduce((o, a) => (o[a.tipo] = (o[a.tipo] || 0) + 1, o), {})).map(([k, v]) => `${k} (${v})`).join(', ');
      const dentro = sel.reduce((n, a) => n + filhos(a.id).length, 0);
      const declarados = sel.filter(a => m.el.querySelector(`[data-decl="${a.id}"]`)?.value).length, tecnicos = sel.filter(tecnico).length;
      m.el.querySelector('#na-resumo').innerHTML = sel.length
        ? `<b>Resumo do escopo:</b> ${sel.length} arquivo(s) selecionado(s)${dentro ? ` (+ ${dentro} dentro de pacote ZIP)` : ''} de ${topo.length} · ${esc(tipos)} · ${esc(onde)} · modo ${esc(rotulo(m.el.querySelector('#na-modo').value).toLowerCase())}.
          ${tecnicos ? `<br><span id="na-resumo-decl">${declarados ? `<b>Objetos declarados</b> (novos ou já existentes) em ${declarados} de ${tecnicos} arquivo(s) técnico(s).` : '<b>Objetos não declarados:</b> as regras de nomenclatura ficarão com aplicabilidade indeterminada.'}</span>` : ''}`
        : '<b>Nenhum arquivo selecionado.</b> Marque os arquivos que devem ser analisados.';
    };
    m.el.querySelectorAll('[data-art]').forEach(x => x.onchange = resumo);
    m.el.querySelectorAll('[data-decl]').forEach(x => x.onchange = resumo);
    m.el.querySelector('#na-modo').onchange = resumo;
    m.el.querySelectorAll('[data-marcar]').forEach(b => b.onclick = () => {
      topo.forEach(a => { m.el.querySelector(`[data-art="${a.id}"]`).checked = b.dataset.marcar === 'atuais' && !a.substituido_por; });
      resumo();
    });
    resumo();
  }
}

// Arquivos efetivamente analisados na execução, com os apontamentos de cada um. Clique no arquivo = filtra os resultados.
function blocoEscopo(a, achados) {
  const arts = a.artefatos_analisados;
  if (!arts) return `<div class="callout callout-info"><div><b>Escopo: projeto inteiro</b>${a.artefatos_qtd != null ? ` (${a.artefatos_qtd} arquivo(s))` : ''}. Execução anterior ao registro de escopo: usou todos os arquivos que existiam no projeto naquela data, e a lista não foi gravada.</div></div>`;
  const n = (id, ks) => achados.filter(x => x.artefato_id === id && ks.includes(x.classificacao)).length;
  const gerais = achados.filter(x => !x.artefato_id).length;
  const decl = a.resumo?.escopo?.declaracao;
  const declDe = Object.fromEntries((decl?.arquivos || []).map(x => [x.artefato_id, x.situacao]));
  const declarado = (x) => { const s = declDe[x.artefato_id] || declDe[x.pai_id]; return s === 'novo' ? badge('ok', 'Novos') : s === 'existente' ? badge('fin', 'Já existiam') : '<span class="muted small">não declarado</span>'; };
  return `<details class="secao-recolhivel" id="escopo-exec" ${arts.length <= 12 ? 'open' : ''}><summary><span>Arquivos analisados nesta execução (${arts.length})</span>
      <span class="sum-sub">${a.escopo_tipo === 'selecao' ? 'selecionados por quem executou' : 'projeto inteiro'} · clique no arquivo para ver só os apontamentos dele</span></summary>
    <div class="secao-corpo">${tabela([
      { t: 'Arquivo', r: x => `${x.pai_id ? '<span class="muted" title="Dentro de um ZIP">↳ </span>' : ''}<button type="button" class="link-btn" data-filtro-art="${x.artefato_id}" title="${esc(x.nome)}">${esc(x.nome)}</button>${x.existe ? '' : ' <span class="badge b-nao_verificado" title="O arquivo foi excluído depois desta execução; o registro permanece">excluído depois</span>'}<div class="small" title="Declaração de quem executou: os objetos deste arquivo são novos ou já existiam">objetos: ${declarado(x)}</div>` },
      { t: 'Tipo', r: x => esc(x.tipo) }, { t: 'Tecnologia', r: x => esc(tecnologiaDe(x.tipo)) }, { t: 'Origem e versão', r: x => esc(origemDe(x.fonte, x.versao)) },
      { t: 'Enviado em', cls: 'nowrap', r: x => fmtData(x.enviado_em) },
      { t: 'Erros / não conf.', cls: 'right', r: x => n(x.artefato_id, ['erro_comprovado', 'nao_conforme']) },
      { t: 'Recomendações', cls: 'right', r: x => n(x.artefato_id, ['recomendacao']) },
      { t: 'Não verificados', cls: 'right', r: x => n(x.artefato_id, ['nao_verificado']) },
    ], arts)}
    <p class="small" id="escopo-declarado">${decl ? `<b>Escopo do desenvolvimento declarado</b> por ${esc(decl.declarado_por)} em ${fmtData(decl.declarado_em)}${decl.schema_padrao ? ` · schema ${esc(decl.schema_padrao)}` : ''}${decl.objetos_existentes.length ? ` · já existiam: ${esc(decl.objetos_existentes.join(', '))}` : ''}${decl.objetos_novos.length ? ` · novos: ${esc(decl.objetos_novos.join(', '))}` : ''}. Vale só para esta execução.`
      : '<b>Escopo do desenvolvimento não declarado</b> nesta execução: a aplicação não presume que os objetos são novos.'}</p>
    <p class="muted small">${gerais} resultado(s) geral(is) da execução não pertencem a um arquivo específico (por exemplo, "regra avaliada sem violações").</p></div></details>`;
}

const ORIGEM_TXT = { documental: 'Análise documental', diagnostico: 'Verificação técnica', regra: 'Regra do catálogo' };

function renderAnalise(c, a, achados) {
  const r = a.resumo || {};
  const doc = r.documental;
  const ia = r.ia || {};
  const temTec = !!r.tem_tecnico;
  const regras = a.regras_utilizadas || [];
  const tec = achados.filter(x => x.origem !== 'documental');
  const n = (lista, k) => lista.filter(x => x.classificacao === k).length;
  const naoVerif = achados.filter(x => x.classificacao === 'nao_verificado');
  const recs = achados.filter(x => x.classificacao === 'recomendacao');
  const verifsPend = (r.verificacoes || []).filter(v => v.situacao !== 'aplicada');
  const eContextual = (x) => x.criterio?.tipo === 'analise_contextual';
  const regrasPend = regras.filter(x => x.situacao === 'nao_verificavel' && !eContextual(x));
  const cr = doc?.completude_resumo;
  const cx = r.contextual && r.contextual.situacao !== 'sem_regras' ? r.contextual : null;
  const inconclusivas = regras.filter(x => x.estados?.indeterminado).length;
  c.innerHTML = `
    <div class="card"><div class="card-head"><div><h2 id="qa-titulo">${a.avulsa ? esc(a.titulo) : `Execução #${a.id}`} ${badge(a.modo)} ${badge(a.status)}</h2>
      ${a.avulsa && a.descricao ? `<p class="card-sub" id="qa-descricao">${esc(a.descricao)}</p>` : ''}
      <p class="card-sub" id="qa-ident"><b>${a.avulsa ? 'Análise avulsa (sem projeto)' : 'Projeto: ' + esc(a.projeto)}</b>${a.avulsa ? ` · Execução #${a.id}` : ''} · ${fmtData(a.iniciado_em)} · responsável: ${esc(a.solicitado_por || '—')} · ${a.artefatos_qtd ?? '—'} arquivo(s) analisado(s) · artefatos técnicos: SQL/DDL ${r.artefatos_tecnicos?.sql ? 'sim' : 'não'}, XML de ETL ${r.artefatos_tecnicos?.ETL ? 'sim' : 'não'}</p></div></div>
      ${blocoEscopo(a, achados)}
      ${inconclusivas ? `<div class="callout callout-warn" id="aviso-escopo"><div><b>${inconclusivas} regra(s) de nomenclatura ficaram inconclusivas.</b> O Padrão de Nomenclatura vale só para objetos novos, e a aplicação não presume que um objeto importado é novo.
        Para um resultado conclusivo, use <b>Nova análise…</b> e declare, na coluna "Objetos do arquivo", quais arquivos trazem objetos novos${a.resumo?.escopo?.declaracao ? ' (confira também o schema e as exceções declaradas)' : ' e, se o DDL não informar, o schema'}.</div></div>` : ''}
      ${cx ? (cx.situacao === 'executada'
        ? `<div class="callout callout-info" id="aviso-contextual"><div><b>Análise contextual das regras${cx.simulado ? ' (provedor SIMULADO)' : ''}:</b> ${cx.resumo.avaliadas} de ${cx.resumo.disponibilizadas} critério(s) avaliado(s), ${cx.resumo.itens} risco(s) potencial(is) ou recomendação(ões) — não são não conformidades.
            <button type="button" class="link-btn" data-ir="contextual">ver análise contextual</button></div></div>`
        : `<div class="callout callout-warn" id="aviso-contextual"><div><b>${cx.resumo.disponibilizadas} critério(s) contextual(is) NÃO avaliado(s).</b> ${esc(cx.motivo)} Isso não significa conformidade.
            <button type="button" class="link-btn" data-ir="contextual">ver critérios</button></div></div>`) : ''}
      ${r.enriquecimento ? calloutEnriquecida(r.enriquecimento) : ''}
      ${doc && !ia.utilizada && r.enriquecimento?.ia?.utilizada ? `<div class="callout callout-info"><div>A interpretação documental dos agentes seguiu só heurísticas determinísticas; a IA (${esc(r.enriquecimento.ia.provedor)}) foi usada na camada de enriquecimento — veja "Fontes e evidências".</div></div>` : ''}
      ${doc && !ia.utilizada && !r.enriquecimento?.ia?.utilizada ? `<div class="callout callout-warn"><div><b>IA desabilitada nesta análise.</b> A interpretação documental foi feita apenas por heurísticas determinísticas; nenhuma chamada externa foi realizada.
        Motivo: ${esc((ia.erro || ia.motivo || '—').replace(/\.$/, ''))}. Skill <code>${esc(ia.skill?.nome || 'qa_local-DW-ETL')}</code>: ${ia.skill?.encontrada ? 'encontrada (será usada quando a IA for autorizada)' : 'não encontrada'}.</div></div>` : ''}
      ${doc && ia.utilizada ? `<div class="callout callout-info">Interpretação documental complementada por IA (${esc(ia.provedor)}), orientada pela skill ${esc(ia.skill?.nome)}. Itens da IA são marcados e não geram conformidade técnica.</div>` : ''}
      ${!temTec ? `<div class="callout callout-info"><div><b>Projeto sem SQL/DDL e sem XML de ETL.</b> Foi executada a análise documental. O QA técnico não foi executado: nenhuma carga foi reprovada e nenhuma conformidade técnica foi declarada. As verificações que dependem de artefatos estão em "Não verificadas".</div></div>` : ''}
      <div class="grid grid-4">
        ${tile('Análise documental', doc ? `${cr.presentes}/${cr.total}` : '—', doc ? `itens documentados · ${doc.objetos.length} objetos citados · ${doc.regras.length} regras` : 'nenhum documento textual', 'documental')}
        ${tile('QA técnico', temTec ? `${n(tec, 'erro_comprovado')}` : '—', temTec ? `erro(s) comprovado(s) · ${n(tec, 'nao_conforme')} não conforme(s) · ${n(tec, 'conforme')} conforme(s)` : 'não executável: sem SQL/XML', 'tecnico')}
        ${tile('Não verificadas', naoVerif.length + verifsPend.length + regrasPend.length, `${naoVerif.length} achado(s) · ${verifsPend.length} verificação(ões) e ${regrasPend.length} regra(s) aguardando artefatos`, 'nao_verificadas')}
        ${tile('Recomendações', recs.length, `${recs.filter(x => x.origem === 'documental').length} documentais · ${recs.filter(x => x.origem !== 'documental').length} técnicas`, 'recomendacoes')}
      </div>
      <div id="qa-qualidade" class="qa-qualidade"></div>
      <div class="mt-12">${a.nota_conformidade !== null && a.nota_conformidade !== undefined
        ? `<div class="callout callout-ok"><div>Nota de conformidade institucional: <b style="font-size:18px">${a.nota_conformidade}%</b><br><span class="small">${r.base_nota ? `${r.base_nota.conformes} de ${r.base_nota.avaliados} avaliações conformes em ${r.base_nota.regras} regra(s) aprovada(s). Verificações diagnósticas e documentais não entram na nota.` : 'Somente regras aprovadas.'}</span></div></div>`
        : `<div class="muted small"><b>Sem nota de conformidade.</b> ${esc(a.motivo_sem_nota)}</div>`}</div>
    </div>
    <div class="card"><div class="card-head"><div><h2>Resultados</h2><p class="card-sub">Filtros aplicados só na tela; não alteram os achados gravados.</p></div>
      <div class="filters" role="search">
        <label class="sr-only" for="f-class">Classificação</label>
        <select id="f-class"><option value="">Todas as classificações</option>${ORDEM_CLASS.filter(k => achados.some(x => x.classificacao === k)).map(k => `<option value="${k}">${esc(rotulo(k))} (${achados.filter(x => x.classificacao === k).length})</option>`).join('')}</select>
        <label class="sr-only" for="f-origem">Origem</label>
        <select id="f-origem"><option value="">Todas as origens</option>${Object.keys(ORIGEM_TXT).filter(o => achados.some(x => x.origem === o)).map(o => `<option value="${o}">${esc(ORIGEM_TXT[o])} (${achados.filter(x => x.origem === o).length})</option>`).join('')}</select>
        <label class="sr-only" for="f-art">Arquivo</label>
        <select id="f-art"><option value="">Todos os arquivos</option>${(a.artefatos_analisados || []).filter(x => achados.some(y => y.artefato_id === x.artefato_id)).map(x => `<option value="${x.artefato_id}">${esc(x.nome)} (${achados.filter(y => y.artefato_id === x.artefato_id).length})</option>`).join('')}${achados.some(x => !x.artefato_id) ? `<option value="geral">Resultados gerais da execução (${achados.filter(x => !x.artefato_id).length})</option>` : ''}</select>
        <label class="sr-only" for="f-busca">Texto</label>
        <input type="search" id="f-busca" placeholder="Objeto, código ou texto">
        <span class="small muted" id="f-total" aria-live="polite"></span>
      </div></div>
      <div id="abas"></div></div>
    <div class="card"><h2>Pendências consolidadas pelo Revisor</h2><div class="mt-10" id="pend"></div></div>
    <div class="card"><h2>Execução dos agentes</h2><p class="card-sub">Orquestrador central · execução sequencial · log registrado nesta análise</p>
      <div class="mt-12">${pipelineExecucao(a.log_agentes)}</div></div>`;
  // Qualidade e Conformidade logo depois dos quatro cards de resumo e ANTES da lista de arquivos e dos apontamentos
  { const q = c.querySelector('#qa-qualidade'), arqs = c.querySelector('#escopo-exec'); if (q && arqs) arqs.before(q); }
  secaoDaAnalise(c.querySelector('#qa-qualidade'), a);    // Qualidade e Conformidade DESTA execução (lida do servidor; nada é recalculado aqui)
  const busca = () => c.querySelector('#f-busca').value.toLowerCase();
  const fClass = () => c.querySelector('#f-class').value;
  const fOrigem = () => c.querySelector('#f-origem').value;
  const fArt = () => c.querySelector('#f-art').value;
  const filtrar = (lista) => {
    const b = busca(), k = fClass(), o = fOrigem(), fa = fArt();
    return lista.filter(x => (!k || x.classificacao === k) && (!o || x.origem === o) && (!fa || String(x.artefato_id || 'geral') === fa)
      && (!b || [x.objeto, x.codigo, x.titulo, x.evidencia, x.artefato].join(' ').toLowerCase().includes(b)));
  };
  const atualizarTotal = () => {
    const ativo = busca() || fClass() || fOrigem() || fArt();
    c.querySelector('#f-total').textContent = ativo ? `${filtrar(achados).length} de ${achados.length} achado(s) com os filtros` : `${achados.length} achado(s)`;
  };
  let ativa = temTec ? 'tecnico' : (doc ? 'documental' : 'tecnico');
  const desenhar = () => abas(c.querySelector('#abas'), [
    { id: 'documental', t: 'Análise documental', n: doc ? doc.objetos.length : 0, render: () => abaDocumental(doc, achados) },
    { id: 'tecnico', t: 'QA técnico', n: tec.filter(x => ['erro_comprovado', 'nao_conforme', 'conforme'].includes(x.classificacao)).length,
      render: () => abaTecnica(temTec, filtrar(tec.filter(x => ['erro_comprovado', 'nao_conforme', 'conforme'].includes(x.classificacao))), r, regras) },
    { id: 'nao_verificadas', t: 'Não verificadas', n: naoVerif.length + verifsPend.length + regrasPend.length, render: () => abaNaoVerificadas(filtrar(naoVerif), verifsPend, regrasPend) },
    { id: 'recomendacoes', t: 'Recomendações', n: recs.length, render: () => ['documental', 'diagnostico', 'regra'].map(o => {
      const l = filtrar(recs.filter(x => x.origem === o));
      return l.length ? `<h3>${ORIGEM_TXT[o]} (${l.length})</h3>${cards(l)}` : '';
    }).join('') || '<div class="muted">Nenhuma recomendação.</div>' },
    ...(cx ? [{ id: 'contextual', t: 'Análise contextual', n: cx.itens.length, render: () => abaContextual(cx) }] : []),
    { id: 'documentacao', t: 'Documentação gerada', render: (body) => { abaDocumentacao(body, a); } },
    ...(r.enriquecimento ? [{ id: 'integrado', t: 'Fontes e evidências', n: r.enriquecimento.pendencias_humanas.length,
      render: (body) => abaIntegrada(body, a, r.enriquecimento) }] : []),
  ], ativa);
  const refiltrar = () => { ativa = c.querySelector('.tab.active')?.dataset.tab || ativa; desenhar(); atualizarTotal(); };
  c.querySelector('#f-busca').oninput = refiltrar;
  c.querySelector('#f-class').onchange = refiltrar;
  c.querySelector('#f-origem').onchange = refiltrar;
  c.querySelector('#f-art').onchange = refiltrar;
  c.querySelectorAll('[data-filtro-art]').forEach(b => b.onclick = () => {
    const sel = c.querySelector('#f-art');
    if (![...sel.options].some(o => o.value === b.dataset.filtroArt)) return toast('Nenhum apontamento para este arquivo nesta execução.');
    sel.value = b.dataset.filtroArt; refiltrar(); c.querySelector('#abas').scrollIntoView({ behavior: 'smooth' });
  });
  atualizarTotal();
  c.querySelectorAll('[data-ir]').forEach(el => el.onclick = () => { ativa = el.dataset.ir; desenhar(); c.querySelector('#abas').scrollIntoView({ behavior: 'smooth' }); });
  desenhar();
  c.querySelector('#pend').innerHTML = tabela([{ t: 'Prioridade', r: p => badge(p.prioridade === 'alta' ? 'erro' : p.prioridade, p.prioridade) }, { t: 'Tipo', r: p => esc(p.tipo.replace(/_/g, ' ')) }, { t: 'Descrição', k: 'descricao' }], a.pendencias || [], { vazioTxt: 'Sem pendências.' });
}

// ------------------------------------------------------------------ análise enriquecida (0.7.0)
const SIT_FONTE = { utilizada: ['Utilizada', 'ok'], indisponivel: ['Indisponível', 'erro'], nao_solicitada: ['Não solicitada', 'nao_verificado'], sem_dados: ['Sem dados', 'nao_verificado'], nao_aplicavel: ['Não aplicável', 'nao_verificado'] };
const CLASS_ORA = { verificado: ['Verificado', 'ok'], divergencia: ['Divergência', 'erro'], hipotese: ['Hipótese', 'recomendacao'],
  nao_verificado: ['Não verificado', 'nao_verificado'], informativo: ['Informativo', 'media'] };
const TIPO_IA = { fato: ['Fato', 'ok'], inferencia: ['Inferência', 'media'], hipotese: ['Hipótese', 'recomendacao'] };
const sel = (mapa, k) => { const [t, c] = mapa[k] || [k, 'nao_verificado']; return badge(c, t); };

function calloutEnriquecida(e) {
  const usadas = e.fontes.filter(f => f.situacao === 'utilizada').map(f => f.nome);
  const indisp = e.fontes.filter(f => f.situacao === 'indisponivel');
  return `<div class="callout ${e.simulado ? 'callout-warn' : 'callout-info'}"><div><b>Análise enriquecida.</b> Fontes utilizadas: ${esc(usadas.join(', '))}.
    ${indisp.length ? `Indisponíveis: ${esc(indisp.map(f => f.nome).join(', '))} (a análise seguiu sem elas).` : ''}
    ${e.simulado ? '<b>Usa fontes SIMULADAS (dados sintéticos).</b>' : ''} ${e.pendencias_humanas.length} pendência(s) de validação humana —
    <button type="button" class="link-btn" data-ir="integrado">ver fontes e evidências</button>.</div></div>`;
}

function abaIntegrada(body, a, e) {
  const o = e.DW, ia = e.ia;
  let filtroOra = '';
  const desenharOra = () => {
    const lista = (o?.resultados || []).filter(x => !filtroOra || x.classificacao === filtroOra);
    body.querySelector('#ora-lista').innerHTML = tabela([
      { t: '#', r: x => `<span class="mono small">${esc(x.id)}</span>` },
      { t: 'Classificação', r: x => sel(CLASS_ORA, x.classificacao) },
      { t: 'Objeto', r: x => `<b class="mono quebra">${esc([x.esquema, x.objeto].filter(Boolean).join('.'))}</b><div class="muted small">${esc(x.tipo_documentado || '')} · ${esc(x.verificacao || '')}</div>` },
      { t: 'Evidência', r: x => `<span class="small">${esc(x.evidencia)}</span>${(x.origens || []).length ? `<div class="muted small">documentado em: ${esc(x.origens.map(y => y.artefato).filter(Boolean).slice(0, 3).join(', '))}</div>` : ''}` },
      { t: 'Consulta', r: x => `<span class="small">${esc(x.ambiente)}</span><div class="muted small">${fmtData(x.consultado_em)}</div>` },
    ], lista, { vazioTxt: 'Nenhum resultado com este filtro.' });
  };
  const contOra = o ? Object.entries(o.contagem || {}).map(([k, n]) => `${sel(CLASS_ORA, k)} <span class="muted small">${n}</span>`).join(' ') : '';
  body.innerHTML = `
    <div class="row mb-10"><span class="muted small">Relatório que separa documentação, origem externa, diretório externo, validações determinísticas, IA e pendências${o ? ' (e o registro histórico do DW)' : ''}.</span>
      <span class="spacer"></span><button class="btn btn-sm" id="baixar-integrado">Baixar relatório integrado (.md)</button></div>
    <h3>Fontes utilizadas</h3>
    ${tabela([{ t: 'Fonte', r: f => `<b>${esc(f.nome)}</b>${f.modo === 'simulado' ? ' <span class="badge b-simulacao">simulado</span>' : ''}` },
      { t: 'Situação', r: f => sel(SIT_FONTE, f.situacao) }, { t: 'Detalhe', r: f => `<span class="small">${esc(f.detalhe || '')}</span>` }], e.fontes)}
    ${o ? `<h3>Metadados DW — registro histórico <span class="muted small">· ${esc(o.ambiente)} · esquemas ${esc(o.esquemas.join(', '))} · ${o.consultas} consulta(s)</span></h3>
      <div class="callout callout-info"><div>Evidências gravadas quando a consulta DW fazia parte da plataforma. A integração está fora do escopo atual; nenhuma consulta nova é feita.</div></div>
      <div class="badges mb-10">${contOra}</div>
      <div class="toolbar"><select id="ora-f" aria-label="Filtrar classificação DW"><option value="">Todas as classificações</option>${Object.keys(o.contagem || {}).map(k => `<option value="${k}">${esc((CLASS_ORA[k] || [k])[0])}</option>`).join('')}</select></div>
      <div id="ora-lista" class="lista-imp"></div>
      <p class="muted small">Divergência = fato obtido do dicionário de dados que contradiz a documentação; não é não conformidade do QA e requer validação humana.</p>`
      : ''}
    <h3>Interpretações da IA ${ia ? `<span class="muted small">· ${esc(ia.provedor)}${ia.modelo ? ` · ${esc(ia.modelo)}` : ''} · ${esc(ia.modo)}</span>` : ''}</h3>
    ${!ia ? '<div class="muted small">IA não solicitada.</div>' : !ia.utilizada ? `<div class="callout callout-warn"><div>IA não utilizada: ${esc(ia.motivo || '')}</div></div>`
      : ['fato', 'inferencia', 'hipotese'].map(t => { const l = ia.itens.filter(i => i.tipo === t); return l.length ? `<h4>${sel(TIPO_IA, t)} ${l.length}</h4><ul class="lista-ia">${l.map(i => `<li>${esc(i.texto)}
          <div class="muted small">evidências: ${esc(i.evidencias.join(', ') || 'nenhuma')} · ${esc(i.categoria.replace(/_/g, ' '))}${i.validacao.status !== 'aceito' ? ` · <span class="txt-rec">${esc(i.validacao.status)}: ${esc(i.validacao.motivos.join('; '))}</span>` : ''}</div></li>`).join('')}</ul>` : ''; }).join('')}
    <h3>Pendências de validação humana (${e.pendencias_humanas.length})</h3>
    ${e.pendencias_humanas.length ? `<ul class="lista-compacta">${e.pendencias_humanas.map(p => `<li><span class="badge b-media">${esc(p.origem)}</span> ${sel({ ...CLASS_ORA, ...TIPO_IA }, p.classificacao)} ${esc(p.texto)}</li>`).join('')}</ul>` : '<div class="muted small">Nenhuma.</div>'}
    ${[...e.limitacoes, ...(ia?.limitacoes || [])].length ? `<h3>Limitações</h3><ul class="lista-compacta">${[...e.limitacoes, ...(ia?.limitacoes || [])].map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`;
  if (o) { desenharOra(); body.querySelector('#ora-f').onchange = (ev) => { filtroOra = ev.target.value; desenharOra(); }; }
  body.querySelector('#baixar-integrado').onclick = async () => {
    try { baixarTexto(`relatorio_integrado_analise_${a.id}.md`, await api(`/analises/${a.id}/relatorio-integrado`, { raw: true }), 'text/markdown'); }
    catch (err) { toast(err.message, 'err'); }
  };
}

// ------------------------------------------------------------------ análise contextual das regras (métodos Contextual com IA e Híbrida)
// Riscos potenciais e recomendações: nunca não conformidade. Critério não avaliado aparece com o motivo; ausência de apontamento
// não é apresentada como conformidade.
const SIT_CTX = { avaliada: ['Avaliada', 'ok'], nao_avaliada: ['Não avaliada', 'nao_verificado'], nao_aplicavel: ['Não aplicável a esta análise', 'nao_verificado'] };
const APRES = { risco_potencial: 'Risco potencial', recomendacao: 'Recomendação' };

function abaContextual(cx) {
  const executada = cx.situacao === 'executada';
  const item = (i) => `<div class="finding recomendacao" data-item-ctx="${esc(i.id)}"><div class="finding-head">${badge('recomendacao', APRES[i.apresentacao] || i.apresentacao)} ${sel(TIPO_IA, i.tipo)}
      <span class="finding-title">${esc(i.texto)}</span><span class="spacer"></span><span class="mono small muted">${esc(i.regra)} v${esc(i.regra_versao)}</span> ${badge('fin', i.metodo === 'hibrida' ? 'Híbrida' : 'Contextual com IA')}</div>
    <div class="finding-body"><div><b>Regra:</b> <a href="#/padroes/regra/${esc(i.regra_id)}">${esc(i.regra)}</a> · <b>Avaliado por:</b> IA, com os arquivos do ${esc(i.agente_nome)}${i.arquivo ? ` · <b>Arquivo:</b> ${esc(i.arquivo)}` : ''}</div>
      ${i.trecho ? `<div class="evid">${esc(i.trecho)}</div>` : '<div class="muted small">Sem trecho localizado no arquivo: tratado como hipótese.</div>'}
      ${i.impacto ? `<div><b>Impacto potencial:</b> ${esc(i.impacto)}</div>` : ''}
      ${i.falta_confirmar ? `<div><b>O que falta para confirmar:</b> ${esc(i.falta_confirmar)}</div>` : ''}
      ${i.validacao.status !== 'aceito' ? `<div class="muted small"><span class="txt-rec">${esc(i.validacao.status)}:</span> ${esc(i.validacao.motivos.join('; '))}</div>` : ''}</div></div>`;
  return `<div id="ctx-analise" data-situacao="${esc(cx.situacao)}">
    <div class="callout callout-info"><div>${esc(cx.aviso)}${cx.simulado ? ' <b>Provedor SIMULADO: respostas controladas, sem modelo de IA.</b>' : ''}</div></div>
    ${executada ? '' : `<div class="callout callout-warn"><div><b>Critérios contextuais não avaliados nesta execução.</b> ${esc(cx.motivo)}</div></div>`}
    <h3>Riscos potenciais e recomendações (${cx.itens.length})</h3>
    ${cx.itens.length ? cx.itens.map(item).join('') : `<div class="muted">${executada ? 'Nenhum apontamento. Isso não confirma conformidade: indica só que a IA não encontrou indícios nos arquivos analisados.' : 'Nenhum: os critérios não foram avaliados.'}</div>`}
    <h3>Critérios contextuais desta execução (${cx.regras.length})</h3>
    <p class="muted small">Regras aprovadas dos métodos Contextual com IA e Híbrida, com a versão disponibilizada, a especialidade que recebeu a regra e o resultado.</p>
    ${tabela([{ t: 'Regra', r: x => `<a href="#/padroes/regra/${esc(x.id)}">${esc(x.codigo)}</a> <span class="muted small">v${esc(x.versao)}</span><div class="small">${esc(x.titulo)}</div>` },
      { t: 'Método', r: x => esc(x.metodo_rotulo) },
      { t: 'Especialidade', r: x => `<span class="small">${x.agentes.map(g => esc(g.nome)).join(', ')}</span>` },
      { t: 'Situação', r: x => `${sel(SIT_CTX, x.situacao)}<div class="muted small">${x.resultado === 'indicios' ? `${x.itens.length} apontamento(s)` : x.resultado === 'sem_indicio' ? 'sem indício — não confirma conformidade' : ''}</div>` },
      { t: 'Motivo / observação', r: x => `<span class="small">${esc(x.motivo || '')}</span>${x.resultado_do_validador ? `<div class="muted small">Validador (inalterado pela IA): ${esc(x.resultado_do_validador.avaliados ?? 0)} avaliado(s), ${esc(x.resultado_do_validador.violacoes ?? 0)} violação(ões)</div>` : ''}` }], cx.regras)}
    ${(cx.descartados || []).length ? `<h3>Itens descartados pela validação (${cx.descartados.length})</h3><ul class="lista-compacta">${cx.descartados.map(d => `<li>${esc(d.motivo)} <span class="muted small">${esc(d.texto)}</span></li>`).join('')}</ul>` : ''}
    ${(cx.limitacoes || []).length ? `<h3>Limitações</h3><ul class="lista-compacta">${cx.limitacoes.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}</div>`;
}

const tile = (t, v, f, aba) => kpi({ rotulo: t, valor: v, detalhe: f, botao: true, classe: 'kpi-sm', attrs: `data-ir="${aba}"` });

function abaDocumental(doc, achados) {
  if (!doc) return vazio('Análise documental não executada', 'Nenhum documento textual (MD, TXT, PDF, DOCX, XLSX) foi enviado para este projeto.');
  const lista = (l) => l.length ? `<ul class="lista-compacta mt-6">${l.slice(0, 30).map(x => `<li>${esc(x.texto)} <span class="muted small">${esc(x.fonte || '')}</span>${x.fonte_interpretacao === 'ia' ? ' ' + badge('info', 'IA') : ''}</li>`).join('')}</ul>` : '<div class="muted small">Não descrito.</div>';
  const lacunas = achados.filter(x => x.origem === 'documental' && x.codigo.startsWith('DOC-COMP'));
  const incons = achados.filter(x => x.origem === 'documental' && x.codigo.startsWith('DOC-CONS'));
  const carga = doc.carga;
  return `
    <div class="callout callout-info">Resultado da leitura dos documentos: descreve o que o projeto <b>&nbsp;afirma</b>, não o que foi implementado.</div>
    <h3>Objetivo</h3><p>${esc(doc.objetivo || 'Objetivo não identificado.')}</p>
    <div class="grid grid-2">
      <div><h3>Sistemas de origem e destino</h3>${tabela([{ t: 'Sistema', k: 'nome' }, { t: 'Papel', r: x => x.papeis.map(p => badge(p === 'origem' ? 'media' : p === 'destino' ? 'ok' : 'info', p)).join(' ') }, { t: 'Fonte', r: x => `<span class="mono small">${esc(x.fonte)}</span>` }], doc.sistemas, { vazioTxt: 'Nenhum sistema identificado.' })}</div>
      <div><h3>Carga</h3><table class="tbl"><tr><td class="muted">Estratégia</td><td>${carga.incremental ? 'incremental ' : ''}${carga.total ? 'total' : ''}${!carga.incremental && !carga.total ? '<span class="muted">não informada</span>' : ''}</td></tr>
        <tr><td class="muted">Periodicidade</td><td>${esc(carga.periodicidade.join(', ')) || '<span class="muted">não informada</span>'}</td></tr>
        <tr><td class="muted">Documentos</td><td>${esc(doc.documentos.join(', '))}</td></tr></table></div>
    </div>
    <h3>Tabelas, views, mappings e demais objetos citados (${doc.objetos.length})</h3>
    ${tabela([{ t: 'Objeto', r: o => `<b class="mono">${esc(o.nome)}</b>${o.fonte_interpretacao === 'ia' ? ' ' + badge('info', 'IA') : ''}` }, { t: 'Tipo inferido', r: o => esc(o.tipo.replace(/_/g, ' ').toLowerCase()) },
      { t: 'Papel', r: o => esc(o.papeis.join(', ') || '—') }, { t: 'Inferido por', r: o => esc(o.confianca) }, { t: 'Fonte', r: o => `<span class="mono small">${esc((o.fontes || []).slice(0, 2).join(', '))}</span>` }], doc.objetos, { vazioTxt: 'Nenhum objeto identificado.' })}
    <h3>Regras de negócio e requisitos (${doc.regras.length + doc.requisitos.length})</h3>
    ${tabela([{ t: 'ID', r: x => `<b>${esc(x.id)}</b>` }, { t: 'Descrição', k: 'texto' }, { t: 'Fonte', r: x => `<span class="mono small">${esc(x.fonte || '')}</span>` }], [...doc.regras, ...doc.requisitos], { vazioTxt: 'Nenhuma regra ou requisito identificado.' })}
    <div class="grid grid-2">
      <div><h3>Transformações</h3>${lista(doc.transformacoes)}</div>
      <div><h3>Fluxo e dependências</h3>${lista([...doc.fluxo, ...doc.dependencias])}</div>
    </div>
    ${doc.arestas.length ? `<h3>Linhagem descrita</h3>${tabela([{ t: 'Origem', k: 'origem' }, { t: '', r: () => '→' }, { t: 'Destino', k: 'destino' }, { t: 'Via', k: 'via' }], doc.arestas)}` : ''}
    <h3>Completude documental — ${doc.completude_resumo.presentes} de ${doc.completude_resumo.total} itens</h3>
    <p class="muted small">Indicador de completude do documento; não é nota de conformidade técnica.</p>
    ${tabela([{ t: 'Item', k: 'item' }, { t: 'Importância', r: x => badge(x.importancia) }, { t: 'Situação', r: x => x.presente ? badge('ok', 'presente') : badge('recomendacao', 'ausente') }], doc.completude)}
    <h3>Inconsistências documentais (${incons.length})</h3>${incons.length ? cards(incons) : '<div class="muted small">Nenhuma inconsistência identificada.</div>'}
    <h3>Informações ausentes (${lacunas.length})</h3>${lacunas.length ? cards(lacunas) : '<div class="muted small">Todos os itens de completude foram encontrados.</div>'}`;
}

function abaTecnica(temTec, lista, r, regras) {
  const pre = temTec ? '' : `<div class="callout callout-info"><div>Nenhum SQL/DDL nem XML de ETL no projeto: não há QA técnico a exibir. Envie scripts ou o export ETL para validar a implementação.</div></div>`;
  return `${pre}${lista.length ? cards(lista) : (temTec ? '<div class="muted">Nenhum erro, não conformidade ou conformidade registrada.</div>' : '')}
    <h3>Verificações técnicas</h3>
    ${tabela([{ t: 'Código', k: 'codigo' }, { t: 'Verificação', k: 'titulo' }, { t: 'Itens verificados', k: 'itens_verificados', cls: 'right' }, { t: 'Ocorrências', k: 'ocorrencias', cls: 'right' },
      { t: 'Situação', r: v => v.situacao === 'aplicada' ? badge('ok', 'executada') : badge('nao_verificado', 'não executada') }, { t: 'Requer', r: v => `<span class="small">${esc(v.requer || '')}</span>` }], r.verificacoes || [])}
    <h3>Regras do catálogo (versão registrada nesta execução)</h3>
    ${tabela([{ t: 'Código', r: x => `<a href="#/padroes?regra=${x.id}">${esc(x.codigo)}</a>` }, { t: 'Título', k: 'titulo' }, { t: 'Versão', r: x => `v${x.versao}` },
      { t: 'Status', r: x => `${badge(x.status)} ${x.status === 'aprovada' && !x.simulacao ? badge('oficial', 'oficial') : badge('naooficial', 'não oficial')}${x.simulacao ? ` ${badge('simulacao', 'simulação')}` : ''}` },
      { t: 'Avaliados', k: 'avaliados', cls: 'right' }, { t: 'Violações', k: 'violacoes', cls: 'right' },
      { t: 'Situação', r: x => (x.criterio?.tipo === 'analise_contextual' ? badge('fin', 'contextual: ver Análise contextual') : x.situacao === 'nao_verificavel' ? (x.estados?.indeterminado ? badge('nao_verificado', 'inconclusiva') : badge('nao_verificado', 'aguarda artefato')) : x.situacao === 'nao_aplicavel' ? badge('nao_verificado', 'não aplicável') : badge('ok', 'avaliada'))
          + (x.estados ? `<div class="muted small">${Object.entries(x.estados).map(([k, v]) => `${esc(k)}: ${v}`).join(' · ')}</div>` : '') }], regras, { vazioTxt: 'Nenhuma regra aplicada (no modo conformidade somente regras aprovadas e ativas são usadas).' })}
    ${r.regras_nao_utilizadas ? `<details class="secao-recolhivel mt-12" id="regras-fora"><summary><span>Regras do catálogo NÃO utilizadas nesta execução (${r.regras_nao_utilizadas.total})</span>
        <span class="sum-sub">${Object.entries(r.regras_nao_utilizadas.por_motivo).map(([k, v]) => `${v} ${esc((r.regras_nao_utilizadas.itens.find(i => i.motivo === k) || {}).motivo_texto || k)}`).join(' · ')}</span></summary>
      <div class="secao-corpo">${tabela([{ t: 'Código', r: x => `<a href="#/padroes?regra=${x.id}">${esc(x.codigo)}</a>` }, { t: 'Título', k: 'titulo' }, { t: 'Versão', r: x => `v${x.versao}` },
        { t: 'Motivo', r: x => esc(x.motivo_texto) }], r.regras_nao_utilizadas.itens, { vazioTxt: 'Todas as regras do catálogo foram utilizadas.' })}</div></details>` : ''}`;
}

function abaNaoVerificadas(lista, verifs, regras) {
  return `<div class="callout callout-info">Itens que não puderam ser verificados por falta de informação. Não representam erro nem conformidade.</div>
    ${['documental', 'diagnostico', 'regra'].map(o => { const l = lista.filter(x => x.origem === o); return l.length ? `<h3>${ORIGEM_TXT[o]} (${l.length})</h3>${cards(l)}` : ''; }).join('')}
    <h3>Verificações técnicas não executadas (${verifs.length})</h3>
    ${tabela([{ t: 'Código', k: 'codigo' }, { t: 'Verificação', k: 'titulo' }, { t: 'Requer', r: v => `<b>${esc(v.requer)}</b>` }], verifs, { vazioTxt: 'Todas as verificações técnicas foram executadas.' })}
    <h3>Regras do catálogo aguardando artefatos (${regras.length})</h3>
    ${tabela([{ t: 'Código', k: 'codigo' }, { t: 'Título', k: 'titulo' }, { t: 'Status', r: x => badge(x.status) }, { t: 'Requer', r: x => `<b>${esc(x.requer)}</b>` }], regras, { vazioTxt: 'Todas as regras aplicáveis foram avaliadas.' })}`;
}

async function abaDocumentacao(body, a) {
  const id = a.id;
  body.innerHTML = '<span class="spinner dark"></span>';
  const md = await api(`/analises/${id}/documentacao`, { raw: true });
  const w = a.documento_word || { disponivel: true };
  body.innerHTML = `${w.disponivel ? '' : `<div class="callout callout-warn" id="word-indisponivel"><div><b>Documento Word não disponível nesta execução.</b> ${esc(w.motivo || '')}</div></div>`}
    <div class="row mb-10"><button class="btn btn-sm btn-primary" id="baixar-docx" ${w.disponivel ? '' : 'disabled title="Documento Word não disponível: veja o motivo acima"'}>⭳ Word (padrão QA Local)</button><button class="btn btn-sm" id="baixar-md">⭳ .md</button><a class="btn btn-sm" href="#/documentacao?${a.avulsa ? 'avulsos=1' : 'projeto=' + a.projeto_id}&analise=${id}">Abrir em Documentação Técnica</a></div><div class="md">${markdown(md)}</div>`;
  body.querySelector('#baixar-md').onclick = () => baixarTexto(`documentacao_analise_${id}.md`, md, 'text/markdown');
  body.querySelector('#baixar-docx').onclick = () => baixarWord(id);
}

function cards(lista) {
  if (!lista.length) return '<div class="muted" style="padding:10px">Nenhum achado nesta classificação.</div>';
  return lista.slice(0, 400).map(x => `<div class="finding ${x.classificacao}">
    <div class="finding-head">${badge(x.classificacao)} ${badge(x.severidade)}
      <span class="finding-title">${esc(x.titulo)}</span><span class="spacer"></span>
      <span class="mono small muted">${esc(x.codigo)}${x.regra_versao ? ' v' + x.regra_versao : ''}</span>
      ${x.origem === 'regra' ? (x.oficial ? badge('oficial', 'Padrão oficial') : badge('naooficial', `Regra ${rotulo(x.regra_status).toLowerCase()} — não oficial`)) : badge('info', ORIGEM_TXT[x.origem] || 'Verificação técnica')}
    </div>
    <div class="finding-body">
      <div><b>Objeto:</b> ${esc(x.objeto || '—')}${x.artefato ? ` · <b>Artefato:</b> ${esc(x.artefato)}${x.linha ? `, linha ${x.linha}` : ''}` : ''}</div>
      ${x.origem_jira ? origemJira(x.origem_jira) : ''}
      ${x.origem_sharepoint ? origemSharePoint(x.origem_sharepoint) : ''}
      ${x.evidencia ? `<div class="evid">${esc(x.evidencia)}</div>` : ''}
      ${x.justificativa ? `<div><b>Justificativa:</b> ${esc(x.justificativa)}</div>` : ''}
      ${x.recomendacao ? `<div><b>Recomendação:</b> ${esc(x.recomendacao)}</div>` : ''}
    </div></div>`).join('') + (lista.length > 400 ? `<div class="muted">… ${lista.length - 400} achados adicionais (use o filtro).</div>` : '');
}

// v0.8.0 (evolução Projetos): projeto origem externa (vínculo) → pasta → arquivo (versão, finalidade) → artefato → achado
const FIN = { contexto: 'Contexto', qa_tecnico: 'QA técnico', documentacao: 'Documentação' };
function origemSharePoint(o) {
  const arq = o.arquivo_url && /^https:\/\//.test(o.arquivo_url) ? `<a href="${esc(o.arquivo_url)}" target="_blank" rel="noopener">${esc(o.arquivo)}</a>` : esc(o.arquivo);
  return `<div class="small"><b>Origem diretório externo:</b> ${o.projeto_jira_id ? `projeto origem externa ${esc(o.projeto_jira_chave || '')} <span class="muted">(id ${esc(o.projeto_jira_id)})</span> → ` : ''}pasta ${esc(o.pasta || '—')}
    → arquivo ${arq} <span class="muted">· v${esc(o.versao)}</span>${(o.finalidades || []).length ? ` · finalidade: ${o.finalidades.map(f => esc(FIN[f] || f)).join(', ')}` : ''}${o.simulado ? ' <span class="badge b-simulacao">simulado</span>' : ''}</div>`;
}

// v0.8.0: rastreabilidade projeto origem externa → issue → artefato → achado
function origemJira(j) {
  const issue = j.issue_url && j.issue_chave ? `<a href="${esc(j.issue_url)}" target="_blank" rel="noopener">${esc(j.issue_chave)}</a>` : esc(j.issue_chave || '—');
  return `<div class="small"><b>Origem origem externa:</b> projeto ${esc(j.projeto_jira_chave || '—')}${j.projeto_jira_id ? ` <span class="muted">(id ${esc(j.projeto_jira_id)})</span>` : ''}
    → issue ${issue}${j.versao_externa ? ` <span class="muted">· versão ${esc(j.versao_externa)}</span>` : ''}${j.simulado ? ' <span class="badge b-simulacao">simulado</span>' : ''}</div>`;
}
