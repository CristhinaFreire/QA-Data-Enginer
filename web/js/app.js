import { api, ativarCopiaDeCodigo, carregarSessao, esc, fecharModal, sessao, store } from './core.js?v=local2';
import { MARCA } from './marca.js?v=2deb5a918a';
import { ativarDicas } from './componentes.js?v=2deb5a918a';
import * as dashboard from './pages/dashboard.js?v=2deb5a918a';
import * as upload from './pages/upload.js?v=2deb5a918a';
import * as DW from './pages/dw.js?v=local2';
import * as ETL from './pages/etl.js?v=local2';
import * as qa from './pages/qa.js?v=2deb5a918a';
import * as documentacao from './pages/documentacao.js?v=2deb5a918a';
import * as governanca from './pages/governanca.js?v=2deb5a918a';
import * as descoberta from './pages/descoberta.js?v=2deb5a918a';
import * as historico from './pages/historico.js?v=2deb5a918a';
import * as configuracoes from './pages/configuracoes.js?v=2deb5a918a';
import * as buscaLocal from './pages/busca-local.js?v=local1';

const I = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const ICONES = {
  dashboard: I('<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'),
  projetos: I('<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'),
  importar: I('<path d="M4 4h7l2 2h7v4"/><path d="M4 4v14a2 2 0 0 0 2 2h6"/><path d="M18 13v8M14 17l4 4 4-4"/>'),
  upload: I('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>'),
  DW: I('<ellipse cx="12" cy="5.5" rx="8" ry="3"/><path d="M4 5.5v13c0 1.7 3.6 3 8 3s8-1.3 8-3v-13M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>'),
  ETL: I('<circle cx="5" cy="6" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="12" r="2.5"/><path d="M7.5 6h3a3 3 0 0 1 3 3v0a3 3 0 0 0 3 3M7.5 18h3a3 3 0 0 0 3-3v0a3 3 0 0 1 3-3"/>'),
  qa: I('<path d="M9 12l2 2 4-4"/><path d="M12 3l7 3v5c0 5-3.5 8.5-7 10-3.5-1.5-7-5-7-10V6z"/>'),
  'busca-local': I('<circle cx="11" cy="11" r="6"/><path d="m16 16 5 5"/>'),
  documentacao: I('<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M8 13h8M8 17h6"/>'),
  'como-funciona': I('<circle cx="12" cy="12" r="9"/><path d="M9.6 9.4a2.5 2.5 0 1 1 3.6 2.3c-.8.4-1.2 1-1.2 1.8M12 17h.01"/>'),
  padroes: I('<path d="M4 6h16M4 12h10M4 18h7"/><circle cx="18" cy="16" r="3"/><path d="M20.2 18.2L22 20"/>'),
  governanca: I('<path d="M12 3l8 4v2H4V7z"/><path d="M6 9v8M10 9v8M14 9v8M18 9v8M4 20h16"/>'),
  descoberta: I('<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/><circle cx="12" cy="12" r="3"/>'),
  historico: I('<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5M12 7v5l3 3"/>'),
  integracoes: I('<path d="M9 7V3M15 7V3"/><path d="M6 7h12v4a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>'),
  configuracoes: I('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>'),
};

const ROTAS = [
  // Menu pela jornada operacional; ids e rotas são os mesmos da 0.5.0 (nenhuma tela removida).
  { grupo: 'Trabalho' },
  { id: 'dashboard', t: 'Início', m: dashboard },
  { id: 'upload', t: 'Enviar arquivos', m: upload },
  { id: 'busca-local', t: 'Busca local', m: buscaLocal, oculto: true },
  { grupo: 'Resultados da análise' },
  { id: 'qa', t: 'Quality Assurance', m: qa },
  { id: 'documentacao', t: 'Documentação Técnica', m: documentacao, oculto: true },
  { id: 'DW', t: 'Análise de artefatos DW', m: DW, oculto: true },
  { id: 'ETL', t: 'Análise de ETL', m: ETL, oculto: true },
  { id: 'historico', t: 'Histórico de Análises', m: historico },
  // Área única "Padrões e Regras": três seções integradas (as rotas #/padroes e #/descoberta são as de sempre).
  { grupo: 'Padrões e Regras', oculto: true },
  { id: 'governanca', t: 'Visão Geral', m: governanca, oculto: true },
  { id: 'padroes', t: 'Catálogo de Regras', m: { render: governanca.renderCatalogo }, oculto: true },
  { id: 'descoberta', t: 'Descoberta de Padrões', m: descoberta, oculto: true },
  { id: 'como-funciona', t: 'Como funciona', m: { render: governanca.renderComoFunciona }, oculto: true },
  { grupo: 'Sistema', oculto: true },
  { id: 'configuracoes', t: 'Configurações locais', m: configuracoes, oculto: true },
];

function montarMenu() {
  const principais = ROTAS.filter(r => !r.oculto);
  const avancados = ROTAS.filter(r => r.oculto && r.id);
  const link = (r) => `<a class="menu-item" href="#/${r.id}" data-rota="${r.id}">${ICONES[r.id]}<span>${esc(r.t)}</span></a>`;
  document.getElementById('menu').innerHTML = principais.map(r => r.grupo
    ? `<div class="menu-group">${esc(r.grupo)}</div>`
    : link(r)).join('')
    + `<div class="menu-group menu-group-advanced">Recursos avançados</div>${avancados.map(link).join('')}`;
  document.querySelectorAll('#menu svg').forEach(s => s.setAttribute('aria-hidden', 'true'));
}

// Menu lateral compartilhado por todas as páginas. Só apresentação: não decide o que cada perfil pode ver ou fazer.
//   a partir de 1200 px   aberto por padrão; a escolha de recolher ou abrir fica lembrada neste navegador
//   de 768 a 1199 px      começa recolhido; pode ser aberto (o conteúdo se reorganiza pela largura que sobra)
//   abaixo de 768 px      fica sobre o conteúdo; abre pelo botão do cabeçalho; fecha ao escolher uma página, clicar fora ou Esc
const CELULAR = matchMedia('(max-width: 767.98px)');
const LARGO = matchMedia('(min-width: 1200px)');
const menuLateral = (() => {
  const el = (id) => document.getElementById(id);
  let shell, side, btnRecolher, btnAbrir, fundo, main, dica;
  const aberto = () => shell.classList.contains('menu-aberto');
  const recolhido = () => !CELULAR.matches && shell.classList.contains('menu-recolhido');
  const esconderDica = () => { dica.hidden = true; };
  const rotular = () => {
    const txt = CELULAR.matches ? 'Fechar menu' : (recolhido() ? 'Expandir menu' : 'Recolher menu');
    btnRecolher.querySelector('span').textContent = txt;
    btnRecolher.setAttribute('aria-expanded', String(CELULAR.matches ? aberto() : !recolhido()));
    btnAbrir.setAttribute('aria-expanded', String(aberto()));
  };
  const fechar = (devolverFoco = true) => {
    if (!aberto()) return;
    shell.classList.remove('menu-aberto');
    fundo.hidden = true;
    main.inert = false;
    rotular();
    if (devolverFoco) btnAbrir.focus({ preventScroll: true });
  };
  const abrir = () => {
    shell.classList.add('menu-aberto');
    fundo.hidden = false;
    main.inert = true;                       // o conteúdo atrás do menu não recebe foco nem clique enquanto ele está aberto
    rotular();
    (side.querySelector('.menu-item.active') || btnRecolher).focus({ preventScroll: true });
  };
  const padrao = () => {                     // ao carregar e ao cruzar um limite de largura
    fechar(false);
    esconderDica();
    shell.classList.toggle('menu-recolhido', !CELULAR.matches && (LARGO.matches ? store.get('menu_recolhido', false) === true : true));
    rotular();
  };
  const mostrarDica = (alvo) => {
    if (!recolhido() || !alvo) return esconderDica();
    const r = alvo.getBoundingClientRect();
    dica.textContent = alvo.textContent.trim();
    dica.hidden = false;
    dica.style.left = `${Math.round(side.getBoundingClientRect().right + 8)}px`;
    dica.style.top = `${Math.round(r.top + r.height / 2 - dica.offsetHeight / 2)}px`;
  };
  return {
    fechar,
    iniciar() {
      [shell, side, btnRecolher, btnAbrir, fundo, dica] = ['shell', 'sidebar', 'menu-recolher', 'menu-toggle', 'menu-fundo', 'menu-dica'].map(el);
      main = shell.querySelector('.main');
      padrao();
      CELULAR.addEventListener('change', padrao);
      LARGO.addEventListener('change', padrao);
      btnAbrir.onclick = () => (aberto() ? fechar() : abrir());
      fundo.onclick = () => fechar();
      btnRecolher.onclick = () => {
        if (CELULAR.matches) return fechar();
        const novo = !recolhido();
        shell.classList.toggle('menu-recolhido', novo);
        if (LARGO.matches) store.set('menu_recolhido', novo);
        rotular();
        esconderDica();
      };
      document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && aberto()) { ev.preventDefault(); fechar(); } });
      // no celular, escolher uma página (mesmo a que já está aberta) fecha o menu e leva o foco ao conteúdo
      side.addEventListener('click', (ev) => {
        if (!ev.target.closest('.menu-item') || !aberto()) return;
        fechar(false);
        document.getElementById('view').focus({ preventScroll: true });
      });
      const alvoDica = (ev) => ev.target.closest && ev.target.closest('.menu-item, .side-collapse');
      side.addEventListener('mouseover', (ev) => mostrarDica(alvoDica(ev)));
      side.addEventListener('focusin', (ev) => mostrarDica(alvoDica(ev)));
      side.addEventListener('mouseleave', esconderDica);
      side.addEventListener('focusout', esconderDica);
      document.getElementById('menu').addEventListener('scroll', esconderDica, { passive: true });
    },
  };
})();

let renderSeq = 0;
async function navegar() {
  fecharModal(); // um modal aberto não deve sobreviver à troca de tela
  const [caminho] = location.hash.replace(/^#\/?/, '').split('?');
  const partes = caminho.split('/').filter(Boolean);
  const rota = ROTAS.find(r => r.id === partes[0]) || ROTAS[1];
  // a página ativa continua identificada nas subpáginas e telas de detalhe (o primeiro trecho do endereço decide)
  document.querySelectorAll('.menu-item').forEach(a => {
    const ativa = a.dataset.rota === (rota.menu || rota.id);
    a.classList.toggle('active', ativa);
    if (ativa) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  document.getElementById('page-title').textContent = rota.t;
  document.getElementById('crumb').textContent = ROTAS.slice(0, ROTAS.indexOf(rota)).reverse().find(r => r.grupo)?.grupo || '';
  menuLateral.fechar(false);
  const view = document.getElementById('view');
  const seq = ++renderSeq;
  view.innerHTML = '<div class="muted"><span class="spinner dark"></span> Carregando…</div>';
  try {
    await rota.m.render(view, partes.slice(1), () => seq === renderSeq);
  } catch (e) {
    if (seq === renderSeq) view.innerHTML = `<div class="callout callout-err"><b>Falha ao carregar a página.</b>&nbsp;${esc(e.message)}</div>`;
    console.error(e);
  }
  view.focus({ preventScroll: true });
}

async function saude() {
  const el = document.getElementById('health');
  try {
    const s = await api('/saude');
    // Com a API respondendo, o selo sai da barra superior; versão e banco ficam discretos no rodapé do menu.
    el.textContent = `API ${s.versao} · ${s.banco}`;
    el.className = 'pill ok';
    el.hidden = true;
    document.getElementById('sidebar-foot').innerHTML = `<span class="foot-dot ok" aria-hidden="true"></span><div class="foot-txt"><div>${esc(s.app)}</div><div class="foot-tech" title="Estado da API">v${esc(s.versao)} · API ok · ${esc(s.banco)}</div></div>`;
    document.getElementById('sidebar-foot').title = `v${s.versao} · API ok · ${s.banco}`;
  } catch {
    el.textContent = 'API indisponível';
    el.className = 'pill err';
    el.hidden = false;
    document.getElementById('sidebar-foot').innerHTML = '<span class="foot-dot err" aria-hidden="true"></span><div class="foot-txt">API indisponível</div>';
    document.getElementById('sidebar-foot').title = 'API indisponível';
  }
}

function aplicarMarca() {
  const slot = document.querySelector('.brand-logo-slot');
  if (!slot || !MARCA.logo) return;
  const img = document.createElement('img');
  img.src = MARCA.logo; img.alt = MARCA.alt; img.style.height = `${MARCA.alturaPx}px`;
  img.onerror = () => img.remove(); // arquivo ausente: o cabeçalho continua só com o nome
  slot.appendChild(img);
}

// Tema claro/escuro (MVP 1.2): a escolha e a aplicação ficam em tema.js (window.qaTema), carregado antes do CSS. Aqui só o
// botão do cabeçalho: lua no tema claro (leva ao escuro), sol no escuro (leva ao claro). Vale para todos os perfis.
function ativarTema() {
  const b = document.getElementById('tema-toggle'), tema = window.qaTema;
  if (!b || !tema) { if (b) b.hidden = true; return; }
  const rotular = (atual) => {
    const txt = atual === 'escuro' ? 'Ativar modo claro' : 'Ativar modo escuro';
    b.title = txt; b.setAttribute('aria-label', txt); b.setAttribute('aria-pressed', String(atual === 'escuro'));
  };
  rotular(tema.atual());
  tema.aoMudar(rotular);
  b.onclick = () => tema.alternar();
}

function identificarUsuario() {
  const u = document.getElementById('usuario');
  if (sessao.controle !== 'ligado') {  // sem controle de acesso: nome digitado, como sempre foi
    u.value = store.get('usuario', '');
    u.onchange = () => store.set('usuario', u.value.trim());
    return;
  }
  document.getElementById('usuario-box').hidden = true;
  const el = document.getElementById('usuario-auth');
  el.innerHTML = `<span class="user-auth-nome">${esc(sessao.nome || sessao.email || sessao.login)}</span>`
    + `<span class="user-auth-email">${esc(sessao.email || sessao.login)}</span><span class="pill">${esc(sessao.perfil_rotulo)}</span>`
    + (sessao.diretorio === 'simulado' ? '<span class="pill err" title="Contas fictícias: ambiente de desenvolvimento">diretório simulado</span>' : '');
  el.title = `Conta do Windows: ${sessao.login} · identidade conferida pelo servidor`;
  el.hidden = false;
  store.set('usuario', sessao.nome || sessao.email || '');  // só preenche campos de texto como "Responsável"
}

async function init() {
  aplicarMarca();
  menuLateral.iniciar();
  ativarCopiaDeCodigo();   // botão "Copiar código" em todo bloco de código ou evidência, em qualquer tela
  try { await carregarSessao(); } catch (e) {
    document.getElementById('view').innerHTML = `<div class="card"><h2>Acesso não disponível</h2><p>${esc(e.message)}</p></div>`;
    return;
  }
  montarMenu();
  identificarUsuario();
  ativarTema();
  ativarDicas();           // dicas (data-dica) de indicadores e gráficos, em qualquer tela
  // Menus "Mais ações" (details.dropdown): fecham ao clicar fora, como um menu comum.
  document.addEventListener('click', (ev) => document.querySelectorAll('details.dropdown[open]').forEach(d => { if (!d.contains(ev.target)) d.open = false; }));
  window.addEventListener('hashchange', navegar);
  if (!location.hash) location.hash = '#/dashboard';
  saude();
  navegar();
}
init();

