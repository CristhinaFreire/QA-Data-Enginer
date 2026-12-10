// Gráficos da aplicação (MVP 1.2): SVG gerado aqui, sem biblioteca externa e sem CDN.
// Cores só pelos tokens de web/css/app.css (classes .gf-*). Todo texto dinâmico passa por esc().
// Dicas: cada ponto, barra ou fatia leva data-dica (componentes.ativarDicas mostra com mouse ou teclado).
// Nenhuma função calcula tendência, variação ou projeção: só desenha as quantidades recebidas.
import { esc } from './core.js?v=2deb5a918a';

const num = (v) => new Intl.NumberFormat('pt-BR').format(v);
const pct = (v, total) => total ? `${new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format((v / total) * 100)} %` : '';
const vazio = (txt = 'Sem dados.') => `<div class="gf-vazio estado-vazio">${esc(txt)}</div>`;
// lista vazia = a fonte não tem dados (indisponível); tudo zero = a fonte existe e não houve ocorrência no período
const semOcorrencia = (lista, valores) => !lista.length ? vazio('Sem dados: indicador indisponível neste período.') : valores.some(v => v > 0) ? '' : vazio('Nenhuma ocorrência no período.');

// Escala do eixo de quantidades: passos "redondos" (1, 2, 5 × 10ⁿ), sempre inteiros, começando em zero.
function escala(max) {
  const bruto = Math.max(1, max) / 4, pot = 10 ** Math.floor(Math.log10(bruto));
  const passo = Math.max(1, [1, 2, 5, 10].map(m => m * pot).find(p => p >= bruto));
  const topo = passo * Math.ceil(Math.max(1, max) / passo);
  return { topo, marcas: Array.from({ length: Math.round(topo / passo) + 1 }, (_, i) => i * passo) };
}
const moldura = (largura, altura) => ({ L: largura, ml: 40, mr: 14, mt: 12, mb: 30, w: largura - 54, h: altura - 42 });
const grade = (m, e) => e.marcas.map(v => { const y = m.mt + m.h - (v / e.topo) * m.h;
  return `<line class="gf-grade${v === 0 ? ' gf-base' : ''}" x1="${m.ml}" x2="${m.L - m.mr}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}"/><text class="gf-eixo" x="${m.ml - 7}" y="${(y + 4).toFixed(1)}" text-anchor="end">${num(v)}</text>`; }).join('');
const rotulosX = (rotulos, x, altura, largura) => { const passo = Math.max(1, Math.ceil(rotulos.length / Math.max(4, Math.floor(largura / 70))));
  return rotulos.map((r, i) => i % passo === 0 ? `<text class="gf-eixo" x="${x(i).toFixed(1)}" y="${altura - 9}" text-anchor="middle">${esc(r)}</text>` : '').join(''); };

/** Linhas: series = [{ nome, classe, valores: [n] }], rotulos = [texto] (eixo x, datas). */
export function linhas(rotulos, series, { altura = 220, largura = 480 } = {}) {
  const nada = semOcorrencia(rotulos, series.flatMap(s => s.valores));
  if (nada) return nada;
  const m = moldura(largura, altura), e = escala(Math.max(...series.flatMap(s => s.valores)));
  const x = (i) => m.ml + (rotulos.length === 1 ? m.w / 2 : (i * m.w) / (rotulos.length - 1));
  const y = (v) => m.mt + m.h - (v / e.topo) * m.h;
  const tracos = series.map(s => `<polyline class="gf-linha ${s.classe}" fill="none" points="${s.valores.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ')}"/>`
    + s.valores.map((v, i) => `<circle class="gf-ponto ${s.classe}" cx="${x(i).toFixed(1)}" cy="${y(v).toFixed(1)}" r="${rotulos.length > 45 ? 1.6 : 2.6}"/>`).join('')).join('');
  // alvo de cada data: uma faixa vertical inteira, com a dica de todas as séries naquele ponto
  const faixa = rotulos.length === 1 ? m.w : m.w / (rotulos.length - 1);
  const alvos = rotulos.map((r, i) => `<rect class="gf-alvo" x="${(x(i) - faixa / 2).toFixed(1)}" y="${m.mt}" width="${faixa.toFixed(1)}" height="${m.h}" data-dica="${esc(`${r}\n${series.map(s => `${s.nome}: ${num(s.valores[i])}`).join('\n')}`)}"/>`).join('');
  return `<svg class="gf" viewBox="0 0 ${largura} ${altura}" role="img" aria-label="${esc(series.map(s => s.nome).join(' e '))} por período, de ${esc(rotulos[0])} a ${esc(rotulos[rotulos.length - 1])}">${grade(m, e)}${rotulosX(rotulos, x, altura, largura)}${tracos}${alvos}</svg>
    ${series.length > 1 ? `<div class="gf-legenda">${series.map(s => `<span><i class="gf-cor ${s.classe}"></i>${esc(s.nome)}</span>`).join('')}</div>` : ''}`;
}

/** Barras verticais: itens = [{ rotulo, valor }] (um item por período). */
export function barrasV(itens, { classe = 'gf-a', altura = 220, largura = 480, titulo = 'Quantidade por período' } = {}) {
  const nada = semOcorrencia(itens, itens.map(i => i.valor));
  if (nada) return nada;
  const m = moldura(largura, altura), e = escala(Math.max(...itens.map(i => i.valor))), larg = m.w / itens.length;
  const x = (i) => m.ml + i * larg + larg / 2;
  const barras = itens.map((it, i) => { const bh = (it.valor / e.topo) * m.h;
    return `<rect class="gf-barra ${classe}" x="${(m.ml + i * larg + larg * 0.18).toFixed(1)}" y="${(m.mt + m.h - bh).toFixed(1)}" width="${(larg * 0.64).toFixed(1)}" height="${bh.toFixed(1)}" rx="2"/>`
      + `<rect class="gf-alvo" x="${(m.ml + i * larg).toFixed(1)}" y="${m.mt}" width="${larg.toFixed(1)}" height="${m.h}" data-dica="${esc(`${it.rotulo}: ${num(it.valor)}`)}"/>`; }).join('');
  return `<svg class="gf" viewBox="0 0 ${largura} ${altura}" role="img" aria-label="${esc(titulo)}, de ${esc(itens[0].rotulo)} a ${esc(itens[itens.length - 1].rotulo)}">${grade(m, e)}${rotulosX(itens.map(i => i.rotulo), x, altura, largura)}${barras}</svg>`;
}

/** Barras horizontais: itens = [{ rotulo, valor, classe?, dica? }]. percentual: mostra a parte de cada item no total.
 *  mostrarZeros: desenha as categorias mesmo com tudo em zero (situações fixas); senão, informa que não houve ocorrência. */
export function barrasH(itens, { classe = 'gf-a', percentual = false, mostrarZeros = false } = {}) {
  if (!itens.length) return vazio('Sem dados: indicador indisponível neste período.');
  const total = itens.reduce((t, i) => t + i.valor, 0);
  if (!total && !mostrarZeros) return vazio('Nenhuma ocorrência no período.');
  const max = Math.max(1, ...itens.map(i => i.valor));
  return `<div class="gf-bh${percentual ? ' gf-bh-pct' : ''}" role="list">${itens.map(it => `<div class="gf-bh-linha" role="listitem"${it.dica ? ` data-dica="${esc(it.dica)}" tabindex="0"` : ''}><span class="gf-bh-rot">${esc(it.rotulo)}</span>
    <span class="gf-bh-trilho"><span class="gf-bh-barra ${it.classe || classe}" style="width:${((it.valor / max) * 100).toFixed(1)}%"></span></span><span class="gf-bh-val">${num(it.valor)}</span>${percentual ? `<span class="gf-bh-p">${esc(pct(it.valor, total))}</span>` : ''}</div>`).join('')}</div>`;
}

/** Rosca: itens = [{ rotulo, valor, classe }]. No centro, o total (ou valorCentro, já formatado) e o rótulo `centro`.
 *  A legenda é estruturada: cor, categoria, quantidade e percentual; rotuloTotal acrescenta a linha do total. */
export function rosca(itens, { centro = '', valorCentro = '', rotuloTotal = '' } = {}) {
  const total = itens.reduce((t, i) => t + i.valor, 0);
  if (!total) return vazio(itens.length ? 'Nenhuma ocorrência.' : 'Sem dados: indicador indisponível.');
  const R = 54, C = 2 * Math.PI * R;
  let acumulado = 0;
  const arcos = itens.filter(i => i.valor > 0).map(i => { const parte = (i.valor / total) * C;
    const a = `<circle class="gf-arco ${i.classe}" cx="70" cy="70" r="${R}" fill="none" stroke-width="17" stroke-dasharray="${parte.toFixed(2)} ${(C - parte).toFixed(2)}" stroke-dashoffset="${(-acumulado).toFixed(2)}" transform="rotate(-90 70 70)" data-dica="${esc(`${i.rotulo}: ${num(i.valor)} (${pct(i.valor, total)})`)}"/>`;
    acumulado += parte; return a; }).join('');
  return `<div class="gf-rosca"><svg viewBox="0 0 140 140" role="img" aria-label="Distribuição: ${esc(itens.map(i => `${i.rotulo} ${num(i.valor)}`).join(', '))}"><circle class="gf-trilho" cx="70" cy="70" r="${R}" fill="none" stroke-width="17"/>${arcos}
      <text class="gf-centro" x="70" y="${centro ? 70 : 77}" text-anchor="middle">${esc(valorCentro || num(total))}</text>${centro ? `<text class="gf-eixo" x="70" y="87" text-anchor="middle">${esc(centro)}</text>` : ''}</svg>
    <ul class="gf-legenda-v">${itens.map(i => `<li><i class="gf-cor ${i.classe}"></i><span class="gf-leg-r">${esc(i.rotulo)}</span><b class="gf-leg-q">${num(i.valor)}</b><span class="gf-leg-p">${esc(pct(i.valor, total))}</span></li>`).join('')}
      ${rotuloTotal ? `<li class="gf-leg-total"><i></i><span class="gf-leg-r">${esc(rotuloTotal)}</span><b class="gf-leg-q">${num(total)}</b><span class="gf-leg-p">${esc(pct(total, total))}</span></li>` : ''}</ul></div>`;
}
