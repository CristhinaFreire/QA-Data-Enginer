// Explicações sobre inteligência artificial e integrações, exibidas em Configurações (antes na tela Início).
// Só desenham o que vem de GET /api/configuracoes; nada aqui testa conexões nem altera configuração.
import { badge, esc } from './core.js?v=2deb5a918a';
import { ICO, chipTipo } from './componentes.js?v=2deb5a918a';

export function estadoIA(cfg) {
  const ia = cfg.ia;
  if (ia.provedor === 'none') return { dot: '', titulo: 'IA desativada', badge: badge('nao_verificado', 'desativada'),
    texto: 'Nenhum provedor configurado (LLM_PROVIDER=none). Toda a análise é feita pelo motor determinístico.' };
  if (!ia.disponivel) return { dot: 'warn', titulo: 'IA configurada, mas não habilitada', badge: badge('recomendacao', 'configurada, não habilitada'),
    texto: `Provedor ${ia.provedor} definido, porém bloqueado: ${ia.motivo}` };
  return { dot: 'ok', titulo: 'IA habilitada por configuração', badge: badge('ok', 'habilitada (configuração)'),
    texto: `Provedor ${ia.provedor}, modelo ${ia.modelo}, com chave e autorização definidas. A plataforma não testa a conectividade com o serviço: o uso efetivo aparece no log do agente Contexto de cada análise.` };
}

export function secaoIA(cfg) {
  const est = cfg ? estadoIA(cfg) : null;
  return `<div class="split">
    <div class="split-col det">${chipTipo('det')}<h3>Motor determinístico</h3>
      <p class="small muted m-0">Código Python, parsers, heurísticas e regras estruturadas. Não depende de modelo de linguagem.</p>
      <ul>
        <li>Identificação de formatos e extração (Ingestão).</li>
        <li>Parsers de SQL/DDL/PL-SQL e de exports ODI (DW e ETL).</li>
        <li>Heurísticas de leitura documental (Contexto).</li>
        <li>Verificações diagnósticas e motor de regras (QA).</li>
        <li>Documento Word por modelo e diagramas (Documentador).</li>
        <li>Consolidação das pendências (Revisor).</li>
      </ul></div>
    <div class="split-col ia"><span class="chip chip-ia">IA complementar</span><h3>Inteligência artificial (opcional)</h3>
      <p class="small muted m-0">Usada apenas pelo agente Contexto para complementar a interpretação de documentos, quando habilitada e autorizada.</p>
      <ul>
        <li>Ajuda a entender descrições, identificar lacunas e organizar informações de contexto, orientada pela skill <code>qa_local-oracle-odi</code>.</li>
        <li>Itens vindos da IA aparecem marcados e nunca geram conformidade técnica.</li>
        <li>Não executa os outros agentes, não aprova regras e não acessa bancos Oracle nem repositórios ODI.</li>
        <li>Não substitui a revisão humana.</li>
      </ul></div>
  </div>
  <div class="ia-state" role="status">
    <span class="dot ${est ? est.dot : ''}"></span>
    <div><b>${est ? esc(est.titulo) : 'Situação da IA indisponível'}</b>
      <div class="small muted">${est ? esc(est.texto) : 'Não foi possível ler /api/configuracoes.'}</div>
      ${cfg ? `<div class="small muted mt-4">Skill de interpretação: <code>${esc(cfg.ia.skill_documental.nome)}</code> ${cfg.ia.skill_documental.encontrada ? 'encontrada' : 'não encontrada'}.
        Estados possíveis: desativada, configurada mas não habilitada, habilitada por configuração. A plataforma não declara "operacional" porque não verifica a conexão.</div>` : ''}
    </div>
  </div>
  <div class="quote">A inteligência artificial complementa a interpretação documental, mas não substitui as verificações técnicas determinísticas nem a aprovação humana dos padrões.</div>`;
}

export function secaoIntegracoes(cfg) {
  const card = (t, estado, txt) => `<div class="integ-card"><h3>${t}</h3><div>${estado}</div><p>${txt}</p></div>`;
  if (!cfg) return '<div class="callout callout-warn"><div>Não foi possível ler a configuração (/api/configuracoes).</div></div>';
  const ia = estadoIA(cfg);
  return `<div class="integ">
    ${card(`${ICO.oracle} Consulta ao banco Oracle`, badge('nao_verificado', 'fora do escopo (temporário)'),
      'Nenhuma conexão com bancos Oracle. A consulta aos ambientes foi retirada do escopo até existir autenticação institucional (conta de serviço). A Análise de artefatos DW e o Agente Oracle usam só os scripts SQL/DDL enviados.')}
    ${card(`${ICO.odi} ODI`, badge('ok', 'leitura de exports XML'),
      'Exports do ODI enviados por upload são interpretados. Não há conexão com o repositório ODI nem disparo de cargas.')}
    ${card(`${ICO.contexto} Inteligência artificial`, ia.badge, esc(ia.texto))}
    ${card(`${ICO.documentador} Documento Word`, cfg.documentacao.modelo_encontrado ? badge('ok', 'modelo encontrado') : badge('erro', 'modelo não encontrado'),
      'Gerado localmente sobre o modelo timbrado da Equipe, sem serviço externo.')}
  </div>`;
}
