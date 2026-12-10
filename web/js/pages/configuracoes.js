import { RAIZ, api, badge, esc, url } from '../core.js?v=local2';
import { secaoIA } from '../explicacoes.js?v=2deb5a918a';

// MVP 1.2: duas páginas administrativas dentro de Configurações (#/configuracoes/acessos e #/configuracoes/dashboard).
// Os atalhos só aparecem para o Administrador; o servidor recusa as rotas a qualquer outro perfil.
function atalhosAdministrativos() {
  if (sessao.controle !== 'ligado' || !pode('administrar')) return '';
  const atalho = (href, titulo, texto, ativo) => ativo
    ? `<a class="kpi kpi-atalho" href="${href}"><div class="kpi-label">Administração</div><div class="kpi-value kpi-titulo">${titulo}</div><div class="kpi-foot">${texto}</div></a>`
    : `<div class="kpi kpi-atalho"><div class="kpi-label">Administração</div><div class="kpi-value kpi-titulo">${titulo}</div><div class="kpi-foot">Indisponível: exige a autorização individual em vigor.</div></div>`;
  return `<section class="section mt-0" aria-labelledby="t-adm"><div class="section-head"><div><h2 id="t-adm">Administração da plataforma</h2>
      <p>Exclusivo do perfil Administrador.</p></div></div>
    <div class="grid grid-2">${atalho('#/configuracoes/acessos', 'Gestão de Acessos', 'Quem é elegível, quem está autorizado, perfis, permissões, revogação e histórico.', pode('gestao_de_acessos'))}
      ${atalho('#/configuracoes/dashboard', 'Dashboard Administrativo', 'Adoção, utilização, governança e saúde da aplicação, em indicadores agregados.', pode('painel_administrativo'))}</div></section>`;
}

export async function render(view, _p, vivo) {
  const c = await api('/configuracoes');
  if (!vivo()) return;
  const linha = (k, v) => `<tr><td class="muted col-chave">${esc(k)}</td><td>${v}</td></tr>`;
  view.innerHTML = `
    <div class="callout callout-info"><div>As configurações são lidas de variáveis de ambiente ou do arquivo <code>.env</code> na raiz do projeto (veja <code>.env.example</code>). Alterações exigem reiniciar a aplicação. Credenciais nunca são exibidas.</div></div>
    <details class="secao-recolhivel card-recolhivel" id="sec-ia">
      <summary><span>Inteligência artificial e processamento técnico</span><span class="sum-sub">o que é determinístico e onde a IA pode atuar</span></summary>
      <div class="secao-corpo">${secaoIA(c)}</div>
    </details>
    <h2 class="titulo-bloco">Parâmetros da instalação</h2>
    <div class="grid grid-2">
      <div class="card"><h2>Aplicação</h2><table class="tbl mt-8">
        ${linha('Nome', esc(c.aplicacao.nome))}${linha('Versão', esc(c.aplicacao.versao))}${linha('Ambiente', esc(c.aplicacao.ambiente))}${linha('Usuário padrão', esc(c.aplicacao.usuario_padrao))}
      </table></div>
      <div class="card"><h2>Persistência</h2><table class="tbl mt-8">
        ${linha('Banco', `${badge('media', c.persistencia.tipo)} <span class="mono small">${esc(c.persistencia.url)}</span>`)}${linha('Armazenamento de originais', `<span class="mono small">${esc(c.persistencia.armazenamento)}</span>`)}
        ${linha('Migração', 'Trocar <code>DATABASE_URL</code> para <code>postgresql+psycopg://…</code> e <code>STORAGE_DIR</code> para um volume do servidor')}
      </table></div>
      <div class="card"><h2>Inteligência artificial</h2><table class="tbl mt-8">
        ${linha('Provedor', esc(c.ia.provedor))}${linha('Modelo', esc(c.ia.modelo))}
        ${linha('Situação', c.ia.disponivel ? badge('ok', 'habilitada') : badge('nao_verificado', 'desabilitada'))}${linha('Detalhe', esc(c.ia.motivo))}
        ${linha('Autorizado p/ dados corporativos', c.ia.autorizado_dados_corporativos ? badge('recomendacao', 'sim') : badge('ok', 'não'))}
        ${linha('Skill de interpretação documental', `<code>${esc(c.ia.skill_documental.nome)}</code> ${c.ia.skill_documental.encontrada ? badge('ok', 'encontrada') : badge('nao_verificado', 'não encontrada')}<div class="mono small muted">${esc(c.ia.skill_documental.caminho)}</div>`)}
        ${linha('Uso', esc(c.ia.uso))}
      </table></div>
      <div class="card"><h2>Documentação técnica</h2><table class="tbl mt-8">
        ${linha('Padrão', esc(c.documentacao.padrao))}${linha('Equipe na capa', esc(c.documentacao.equipe))}
        ${linha('Modelo Word (timbrado)', `${c.documentacao.modelo_encontrado ? badge('ok', 'encontrado') : badge('erro', 'não encontrado')}<div class="mono small muted">${esc(c.documentacao.modelo_word)}</div>`)}
        ${linha('Trocar modelo', 'Defina <code>DOCX_MODELO</code> no <code>.env</code> com qualquer .docx da Equipe; o corpo é substituído e cabeçalho, rodapé e estilos são mantidos.')}
      </table></div>
      <div class="card"><h2>Conexões externas</h2><table class="tbl mt-8">
        ${linha('Situação', badge('ok', 'desabilitadas'))}${linha('Detalhe', 'A aplicação analisa somente artefatos locais; não abre conexões com bancos ou serviços externos.')}
      </table></div>
      <div class="card"><h2>Limites de ingestão</h2><table class="tbl mt-8">
        ${linha('Upload por arquivo', c.limites.upload_mb + ' MB')}${linha('Itens por ZIP', c.limites.zip_itens)}${linha('Conteúdo descompactado', c.limites.zip_descompactado_mb + ' MB')}${linha('Texto extraído armazenado', c.limites.texto_extraido_kb + ' KB')}
      </table></div>
      <div class="card"><h2>Salvaguardas de segurança</h2><ul class="lista-compacta mt-8">${c.seguranca.map(s => `<li class="mb-5">${esc(s)}</li>`).join('')}</ul></div>
    </div>
    ${RAIZ === '/' ? `<div class="card"><h2>Documentação da API</h2><p class="card-sub">OpenAPI gerado automaticamente pelo FastAPI.</p><div class="row mt-8"><a class="btn" href="${url('docs')}" target="_blank">Swagger UI</a><a class="btn" href="${url('redoc')}" target="_blank">ReDoc</a></div></div>` : ''}`;
}
