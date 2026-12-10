import { api, esc, modal, rotulo, toast } from '../core.js?v=2deb5a918a';

// Formulário único de regra, usado pelo Catálogo de Regras (Padrões e Regras).
// Cadastro novo: sempre como proposta (situação pendente), desligada do diagnóstico, depois de conferir duplicidade.
// Edição: mesma rota de sempre; mudar o conteúdo gera nova versão e a regra volta a pendente.

let META = null;
export async function meta() { META = META || await api('/regras/meta'); return META; }

const corpoDe = (m) => {
  const v = (n) => m.querySelector(`[name=${n}]`)?.value.trim();
  let verificacao;
  try { verificacao = JSON.parse(v('verificacao')); } catch { throw new Error('JSON de verificação inválido.'); }
  return { v, body: { titulo: v('titulo'), categoria: v('categoria'), severidade: v('severidade'), descricao: v('descricao'), justificativa: v('justificativa'),
    evidencias: v('evidencias'), exemplo_conforme: v('exemplo_conforme'), exemplo_nao_conforme: v('exemplo_nao_conforme'), verificacao } };
};

// Mostra as regras parecidas antes de cadastrar. Devolve true se a pessoa confirmar que quer cadastrar mesmo assim.
export function confirmarCorrespondencias(c) {
  return new Promise((ok) => {
    const identica = c.bloqueia_cadastro;
    modal({
      titulo: identica ? 'Já existe regra equivalente no catálogo' : 'Há regras parecidas no catálogo', largura: 760, aoFechar: () => ok(false),
      corpo: `<div class="callout ${identica ? 'callout-err' : 'callout-warn'}"><div>${identica
        ? 'O cadastro não será feito: use a regra existente. Se o critério precisa mudar, edite a regra existente.'
        : 'Confira se alguma delas já cobre o que você quer cadastrar. Cadastrar em duplicidade gera dois critérios para o mesmo assunto.'}</div></div>
        <div class="tbl-wrap"><table class="tbl"><thead><tr><th>Regra existente</th><th>Por que parece a mesma</th></tr></thead><tbody>
        ${c.itens.map(x => `<tr><td><a href="#/padroes/regra/${x.id}" target="_blank" rel="noopener"><span class="mono">${esc(x.codigo)}</span></a><div>${esc(x.titulo)}</div></td>
          <td>${esc(x.motivos.join('; '))}</td></tr>`).join('')}</tbody></table></div>`,
      acoes: identica ? [{ texto: 'Fechar', onClick: () => ok(false) }]
        : [{ texto: 'Cancelar', onClick: () => ok(false) }, { texto: 'Cadastrar mesmo assim, como proposta', classe: 'btn-primary', onClick: () => ok(true) }],
    });
  });
}

export async function formulario(r, aoSalvar) {
  await meta();
  const tipos = META.tipos_verificacao;
  const verif = r?.verificacao || tipos.nomenclatura.exemplo;
  const avisos = [];
  const proposta = r?.edicao?.modo === 'revisao_proposta';
  if (r?.situacao === 'aprovada' && !proposta) avisos.push('Esta regra tem aprovação declarada. Alterar o conteúdo cria a versão ' + esc(r.versao + 1) + ' e a regra <b>volta a pendente</b>; a aprovação anterior fica no histórico.');
  if (proposta) avisos.push('Esta regra está <b>em uso</b> (roda no diagnóstico ou tem versão aprovada). A alteração entra como <b>proposta</b>: o critério em execução <b>não muda</b> até a proposta ser aprovada na ficha da regra.');
  const { el } = modal({
    titulo: r ? (proposta ? `Propor alteração de ${r.codigo}` : `Editar ${r.codigo}`) : 'Nova regra (entra como proposta, pendente de aprovação)', largura: 900,
    corpo: `${avisos.map(a => `<div class="callout callout-warn"><div>${a}</div></div>`).join('')}
      ${r ? '' : '<div class="callout callout-info"><div>A regra nova entra no catálogo como <b>pendente</b> e <b>desligada do diagnóstico</b>. Antes de gravar, o catálogo é conferido para evitar duplicidade.</div></div>'}
      <div class="form-grid">
      <div class="field"><label>Código *</label><input type="text" name="codigo" value="${esc(r?.codigo || '')}" ${r ? 'disabled' : ''} placeholder="ORA-NOM-010"></div>
      <div class="field"><label>Categoria *</label><select name="categoria">${META.categorias.map(c => `<option value="${c}" ${r?.categoria === c ? 'selected' : ''}>${rotulo(c)}</option>`).join('')}</select></div>
      <div class="field"><label>Severidade</label><select name="severidade">${META.severidades.map(c => `<option value="${c}" ${(r?.severidade || 'media') === c ? 'selected' : ''}>${rotulo(c)}</option>`).join('')}</select></div>
      <div class="field full"><label>Título *</label><input type="text" name="titulo" value="${esc(r?.titulo || '')}"></div>
      <div class="field full"><label>Descrição</label><textarea name="descricao">${esc(r?.descricao || '')}</textarea></div>
      <div class="field full"><label>Justificativa técnica</label><textarea name="justificativa">${esc(r?.justificativa || '')}</textarea></div>
      <div class="field full"><label>Evidências e fonte</label><textarea name="evidencias" placeholder="Documento e seção de origem, ocorrências observadas, incidentes…">${esc(r?.evidencias || '')}</textarea></div>
      <div class="field"><label>Exemplo conforme</label><textarea name="exemplo_conforme" class="mono">${esc(r?.exemplo_conforme || '')}</textarea></div>
      <div class="field"><label>Exemplo não conforme</label><textarea name="exemplo_nao_conforme" class="mono">${esc(r?.exemplo_nao_conforme || '')}</textarea></div>
      <div class="field"><label>Tipo de verificação automática</label><select name="tipo_verif">${Object.keys(tipos).map(k => `<option value="${esc(k)}" ${verif.tipo === k ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select>
        <div class="hint" id="hint-verif"></div></div>
      <div class="field"><label>Parâmetros da verificação (JSON)</label><textarea name="verificacao" class="code">${esc(JSON.stringify(verif, null, 2))}</textarea>
        <div class="hint"><b>Método de verificação:</b> um tipo com validador é <b>determinístico</b>; o tipo <code>analise_contextual</code> é <b>contextual com IA</b> (só riscos potenciais);
          acrescentar <code>"orientacao_ia": "..."</code> a um tipo com validador torna a regra <b>híbrida</b> (o validador decide; a IA complementa).<br>
          Novas regras não exigem alteração de código, desde que usem um dos tipos disponíveis.
          <b>É este critério que o QA executa:</b> ao mudar o título, a descrição ou os exemplos, confira se o critério diz a mesma coisa.
          Exemplos escritos em SQL (um comando <code>CREATE</code> por linha) viram casos de teste da validação técnica.</div></div>
      <div class="field full"><details class="secao-recolhivel" id="teste-criterio"><summary><span>Testar critério</span><span class="sum-sub">opcional · nada é gravado</span></summary>
        <div class="secao-corpo"><p class="muted small">Veja como o critério se comporta antes de registrar: a aplicação confere os parâmetros, roda os exemplos acima (quando forem SQL) e, se você colar um trecho, mostra o que seria apontado nele. Não é etapa obrigatória.</p>
          <textarea name="amostra" class="code" rows="4" placeholder="Opcional: cole um SQL de amostra, por exemplo&#10;CREATE VIEW MATRICULA_CURSO_VW AS SELECT 1 X FROM DUAL;&#10;CREATE VIEW VW_MATRICULA_CURSO AS SELECT 1 X FROM DUAL;"></textarea>
          <div class="row mt-6"><button type="button" class="btn btn-sm" id="btn-testar-criterio">Testar critério</button></div>
          <div id="resultado-teste" class="mt-10" aria-live="polite"></div></div></details></div>
      ${r ? '<div class="field full"><label>Motivo da alteração *</label><input type="text" name="motivo" placeholder="Registrado no histórico da regra"></div>' : ''}
    </div>`,
    acoes: [{ texto: 'Cancelar' }, {
      texto: r ? (proposta ? 'Registrar proposta de alteração' : 'Salvar nova versão') : 'Conferir duplicidade e cadastrar', classe: 'btn-primary', onClick: async (m) => {
        const { v, body } = corpoDe(m);
        if (r) {
          if (!v('motivo')) throw new Error('Informe o motivo da alteração.');
          if (proposta) {
            const rv = await api(`/governanca/regras/${r.id}/revisoes`, { method: 'POST', body: { ...body, motivo: v('motivo') } });
            toast(`${rv.codigo}: proposta de alteração registrada sobre a versão ${rv.versao_base}. O critério em execução não mudou.`, 'ok');
            (rv.avisos || []).forEach(a => toast(a, 'err'));   // exemplo que contradiz o critério informado
            aoSalvar(r.id, 'divergencias');
            return;
          }
          const res = await api(`/regras/${r.id}`, { method: 'PUT', body: { ...body, motivo: v('motivo'), versao_base: r.versao } });
          toast(`Regra ${res.codigo} salva (versão ${res.versao}).`, 'ok');
          aoSalvar(res.id);
          return;
        }
        body.codigo = v('codigo');
        if (!body.codigo || !body.titulo) throw new Error('Informe código e título.');
        const q = new URLSearchParams({ codigo: body.codigo, titulo: body.titulo, verificacao: JSON.stringify(body.verificacao) });
        const c = await api('/governanca/correspondencias?' + q);
        if (c.total) {
          // o formulário fecha para dar lugar à conferência; nada foi gravado até aqui
          setTimeout(async () => {
            if (!await confirmarCorrespondencias(c)) return;
            try {
              const res = await api('/governanca/propostas', { method: 'POST', body: { ...body, ciente_correspondencias: true } });
              toast(`Regra ${res.codigo} cadastrada como proposta (pendente, desligada do diagnóstico).`, 'ok');
              (res.avisos || []).forEach(a => toast(a, 'err'));
              aoSalvar(res.id);
            } catch (e) { toast(e.message, 'err'); }
          });
          return;
        }
        const res = await api('/governanca/propostas', { method: 'POST', body });
        toast(`Regra ${res.codigo} cadastrada como proposta (pendente, desligada do diagnóstico).`, 'ok');
        (res.avisos || []).forEach(a => toast(a, 'err'));
        aoSalvar(res.id);
      },
    }],
  });
  const sel = el.querySelector('[name=tipo_verif]');
  const hint = () => {
    const t = tipos[sel.value];
    el.querySelector('#hint-verif').innerHTML = `${esc(t.descricao)}<br>${Object.entries(t.parametros).map(([k, d]) => `<code>${esc(k)}</code>: ${esc(d)}`).join('<br>')}`;
  };
  sel.onchange = () => { el.querySelector('[name=verificacao]').value = JSON.stringify(tipos[sel.value].exemplo, null, 2); hint(); };
  el.querySelector('#btn-testar-criterio').onclick = async (ev) => {
    const alvo = el.querySelector('#resultado-teste'), b = ev.currentTarget;
    let body;
    try { body = corpoDe(el).body; } catch (e) { alvo.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; return; }
    b.disabled = true; alvo.innerHTML = '<span class="spinner dark"></span>';
    try {
      const res = await api('/governanca/teste-criterio', { method: 'POST', body: { codigo: r?.codigo || '', categoria: body.categoria, verificacao: body.verificacao,
        exemplo_conforme: body.exemplo_conforme || '', exemplo_nao_conforme: body.exemplo_nao_conforme || '', amostra: el.querySelector('[name=amostra]').value } });
      const ok = (x) => x ? '<span class="badge b-ok">Passou</span>' : '<span class="badge b-erro">Falhou</span>';
      const linhas = (l, f) => l.length ? `<ul class="lista-compacta">${l.map(f).join('')}</ul>` : '';
      alvo.innerHTML = `
        <div class="callout ${res.categoria === 'ativa' ? 'callout-ok' : res.categoria === 'contextual' ? 'callout-info' : res.categoria === 'falha_verificacao' ? 'callout-err' : 'callout-warn'}"><div><b>${res.categoria === 'ativa' ? 'O critério está coerente: seria ativado no QA ao ser aprovado.'
          : res.categoria === 'contextual' ? 'Critério contextual: ao ser aprovado, fica disponível para a análise contextual (IA). Não há validador a testar; a amostra não é avaliada aqui.'
          : res.categoria === 'falha_verificacao' ? 'O critério seria aprovado, mas NÃO entraria no QA.' : 'A aplicação ainda não comprova este validador (pendência do desenvolvimento).'}</b>${res.motivo ? ' ' + esc(res.motivo) : ''}</div></div>
        <b class="small">Parâmetros</b>${linhas(res.parametros, p => `<li>${ok(p.ok)} ${esc(p.verificacao)} <span class="muted small">${esc(p.detalhe)}</span></li>`)}
        ${res.exemplos.length ? `<b class="small">Exemplos da regra</b>${linhas(res.exemplos, x => `<li>${ok(x.aprovado)} ${esc(x.nome)}</li>`)}` : '<p class="muted small">Nenhum exemplo em SQL para conferir (não é obrigatório).</p>'}
        ${res.amostra ? `<b class="small">Amostra: ${res.amostra.avaliados} objeto(s) avaliado(s), ${res.amostra.violacoes.length} apontamento(s)</b>
          ${linhas(res.amostra.violacoes, x => `<li><span class="badge b-nao_conforme">seria apontado</span> ${esc(x.evidencia || x.objeto)}</li>`)}
          ${res.amostra.observacao ? `<p class="muted small">${esc(res.amostra.observacao)}</p>` : ''}` : ''}
        ${res.limitacao ? `<p class="muted small"><b>Limitação conhecida:</b> ${esc(res.limitacao)}</p>` : ''}`;
    } catch (e) { alvo.innerHTML = `<div class="callout callout-err"><div>${esc(e.message)}</div></div>`; }
    b.disabled = false;
  };
  hint();
}
