// Tema claro/escuro (MVP 1.2). Script CLÁSSICO, carregado no <head> ANTES do CSS: define o tema antes da primeira pintura,
// para a página não piscar em branco no modo escuro. A preferência fica só no navegador (localStorage, chave "fdq.tema");
// sem preferência salva, vale o tema do sistema operacional. Nada vai ao servidor e nenhum documento exportado muda.
(function () {
  var CHAVE = 'fdq.tema', raiz = document.documentElement;
  var consulta = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function salvo() {
    try { var v = JSON.parse(localStorage.getItem(CHAVE)); return v === 'claro' || v === 'escuro' ? v : null; } catch (e) { return null; }
  }
  function doSistema() { return consulta && consulta.matches ? 'escuro' : 'claro'; }
  function aplicar(tema) {
    raiz.setAttribute('data-theme', tema === 'escuro' ? 'dark' : 'light');
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', tema === 'escuro' ? '#17365F' : '#2053A0');
  }
  var ouvintes = [];
  function avisar() { for (var i = 0; i < ouvintes.length; i++) { try { ouvintes[i](atual()); } catch (e) { /* ouvinte com erro não impede a troca */ } } }
  function atual() { return raiz.getAttribute('data-theme') === 'dark' ? 'escuro' : 'claro'; }
  aplicar(salvo() || doSistema());
  if (consulta) {
    var aoMudarSistema = function () { if (!salvo()) { aplicar(doSistema()); avisar(); } };   // só acompanha o sistema enquanto não houver escolha
    if (consulta.addEventListener) consulta.addEventListener('change', aoMudarSistema); else if (consulta.addListener) consulta.addListener(aoMudarSistema);
  }
  window.qaTema = {
    atual: atual,
    preferenciaSalva: salvo,
    alternar: function () {
      var novo = atual() === 'escuro' ? 'claro' : 'escuro';
      try { localStorage.setItem(CHAVE, JSON.stringify(novo)); } catch (e) { /* sem armazenamento: vale só nesta página */ }
      aplicar(novo); avisar();
      return novo;
    },
    aoMudar: function (f) { ouvintes.push(f); },
  };
})();
