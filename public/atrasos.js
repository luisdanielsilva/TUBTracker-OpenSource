'use strict';
/* Página /atrasos: horário oficial contra a hora real de passagem. */
(() => {
const $ = s => document.querySelector(s);
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const limpar = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const POUCO = 20;                                        // com menos passagens, a média fica marcada como pouco segura
let paragens = new Map(), nomes = new Map(), dias = [], diaAtual = null, dadosDia = null, grupo = 'linhas', ordem = ['n', -1], media = null, pedido = {dia:0, media:0, viagens:0};

async function api(caminho, q) {
  let r;
  try { r = await fetch('api/' + caminho + (q ? '?' + new URLSearchParams(q) : '')); } catch { throw Error('Sem ligação ao servidor.'); }
  const c = await r.json().catch(() => null);
  if (!r.ok || !c) throw Error(r.status === 404 ? 'Ainda não há dados para mostrar.' : c?.erro || `O servidor respondeu com o erro ${r.status}.`);
  return c;
}
function avisar(t) { $('#aviso').hidden = !t; $('#aviso').textContent = t || ''; }
const tentar = f => async (...a) => { try { avisar(); await f(...a); } catch (e) { avisar(e.message); } };

const min1 = s => (Math.abs(s) / 60).toFixed(1).replace('.', ',');
const sinal = s => s === null ? '–' : (Math.abs(s) < 3 ? '' : s > 0 ? '+' : '−') + min1(s) + ' min';
const falado = s => Math.abs(s) < 30 ? 'à hora certa' : `${min1(s)} min ${s > 0 ? 'atrasado' : 'adiantado'}`;
const pct = x => x === null ? '–' : Math.round(x * 100) + '%';
const HORA = new Intl.DateTimeFormat('pt-PT', {hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'});
const relogio = s => HORA.format(new Date(s * 1000));
const data = (d, o = {day:'numeric', month:'short'}) => new Intl.DateTimeFormat('pt-PT', {...o, timeZone:'UTC'}).format(new Date(d + 'T12:00:00Z'));
const nomeParagem = id => paragens.get(id)?.nome || 'Paragem ' + id;
const passagens = n => `${n.toLocaleString('pt-PT')} ${n === 1 ? 'passagem' : 'passagens'}`;

/* ------------------------------------------------------------- gráficos */

function dica(e, texto) {
  const d = $('#dica');
  d.hidden = !texto;
  if (!texto) return;
  d.textContent = texto;
  const r = e.type === 'focus' ? e.target.getBoundingClientRect() : {left:e.clientX, top:e.clientY, width:0};
  d.style.left = Math.max(6, Math.min(r.left + r.width / 2 - d.offsetWidth / 2, innerWidth - d.offsetWidth - 6)) + 'px';
  d.style.top = Math.max(6, r.top - d.offsetHeight - 12) + 'px';
}
function escala(valores) {                                // em minutos, sempre com o zero
  const a = Math.min(0, ...valores), b = Math.max(1, ...valores), passo = [1, 2, 5, 10, 20, 30, 60].find(p => (b - a) / p <= 5) || 60;
  return {a:Math.floor(a / passo) * passo, b:Math.ceil(b / passo) * passo, passo};
}
/* dados: [{id, n, media, rotulo, nome}]; tipo: barras ou linha. Tem sempre a mesma informação em tabela. */
function grafico(alvo, titulo, dados, tipo, tocar, escolhida) {
  const f = $(alvo), aberta = f.querySelector('details')?.open;
  if (!dados.length) { f.innerHTML = `<figcaption>${esc(titulo)}</figcaption><p class="nota">Sem dados para esta escolha.</p>`; return; }
  const L = 480, A = 210, esq = 34, cima = 10, baixo = 26, {a, b, passo} = escala(dados.map(d => d.media / 60));
  const y = v => cima + (b - v) / (b - a) * (A - cima - baixo), larg = (L - esq) / dados.length, x = i => esq + larg * (i + .5), w = Math.min(24, larg - 2);
  let s = '';
  for (let v = a; v <= b; v += passo) s += `<line class="${v ? 'grelha' : 'zero'}" x1="${esq}" x2="${L}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 7}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const salto = Math.ceil(dados.length / (tipo === 'barras' ? 12 : 6));
  dados.forEach((d, i) => { if (i % salto === 0) s += `<text x="${x(i)}" y="${A - 6}" text-anchor="middle">${esc(d.rotulo)}</text>`; });
  if (tipo === 'linha' && dados.length > 1) s += `<polyline class="traco" points="${dados.map((d, i) => x(i) + ',' + y(d.media / 60)).join(' ')}"/>`;
  dados.forEach((d, i) => {
    const v = d.media / 60, h = Math.abs(y(v) - y(0)), r = Math.min(4, h, w / 2), X = x(i) - w / 2, texto = `${d.nome}: ${falado(d.media)} em média, ${passagens(d.n)}`;
    s += `<rect class="alvo" x="${x(i) - larg / 2}" y="${cima}" width="${larg}" height="${A - cima - baixo}" data-i="${i}" tabindex="0" role="${tocar ? 'button' : 'img'}" aria-label="${esc(texto)}"/>`;
    const k = v < 0 ? 1 : -1;                             // só a ponta da barra é redonda
    s += tipo === 'barras' ? `<path class="barra${d.n < POUCO ? ' fraca' : ''}${d.id === escolhida ? ' escolhida' : ''}" pointer-events="none" d="M${X} ${y(0)}v${k * (h - r)}q0 ${k * r} ${r} ${k * r}h${w - 2 * r}q${r} 0 ${r} ${-k * r}v${-k * (h - r)}z"/>`
      : dados.length < 40 ? `<circle class="marca" pointer-events="none" cx="${x(i)}" cy="${y(v)}" r="4.5"/>` : '';
  });
  f.innerHTML = `<figcaption>${esc(titulo)}</figcaption><svg viewBox="0 0 ${L} ${A}" role="group" aria-label="${esc(titulo)}">${s}</svg>
    <details${aberta ? ' open' : ''}><summary>Ver em tabela</summary>${tabela(['', 'Atraso médio', 'À hora', 'Passagens'], dados.map(d => [esc(d.nome), sinal(d.media), pct(d.pontuais), d.n.toLocaleString('pt-PT')]))}</details>`;
  f.querySelectorAll('.alvo').forEach(e => {
    const d = dados[e.dataset.i], ver = ev => dica(ev, e.getAttribute('aria-label') + (d.n < POUCO ? ' (poucas, ainda pouco seguro)' : ''));
    e.addEventListener('pointermove', ver); e.addEventListener('focus', ver);
    for (const n of ['pointerleave', 'blur']) e.addEventListener(n, ev => dica(ev));
    if (tocar) { e.addEventListener('click', () => tocar(d)); e.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); tocar(d); } }); }
  });
}
const tabela = (cab, linhas) => `<div class="rolar"><table><thead><tr>${cab.map(c => `<th scope="col">${c}</th>`).join('')}</tr></thead><tbody>${linhas.map(l => `<tr>${l.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
const comHoras = hs => hs.map(h => ({...h, rotulo:h.id, nome:`Das ${h.id}h às ${(h.id + 1) % 24}h`}));

/* ------------------------------------------------------ atraso habitual */

function paragemEscolhida() {
  const t = $('#m-paragem').value.trim();
  if (!t) return '';
  const m = /·\s*(\S+)$/.exec(t);
  return m && paragens.has(m[1]) ? m[1] : paragens.has(t) ? t : null;
}
const verMedia = tentar(async () => {
  const linha = $('#m-linha').value, paragem = paragemEscolhida(), tipo = $('#m-tipo').value, meu = ++pedido.media;
  if (paragem === null) { $('#m-frase').textContent = 'Escolhe uma paragem da lista.'; return; }
  const r = await api('atrasos/media', {linha, paragem, tipo, dias:$('#m-dias').value});
  if (meu !== pedido.media) return;
  media = r;
  const q = new URLSearchParams(Object.entries({linha, paragem, hora:$('#m-hora').value, tipo}).filter(x => x[1]));
  history.replaceState(null, '', q.size ? '?' + q : location.pathname);
  mostrarMedia();
});
function mostrarMedia() {
  if (!media) return;
  const linha = $('#m-linha').value, paragem = paragemEscolhida(), hora = $('#m-hora').value, c = hora === '' ? media.geral : media.horas.find(h => h.id === +hora);
  const quem = linha ? `A linha <b>${esc(linha)}</b>` : 'Um autocarro', onde = paragem ? ` em <b>${esc(nomeParagem(paragem))}</b>` : '', quando = hora === '' ? '' : ` das ${+hora}h às ${(+hora + 1) % 24}h`;
  $('#m-frase').innerHTML = c?.n ? `${quem} passa${onde}${quando}, em média, <b>${falado(c.media)}</b>. À hora em ${pct(c.pontuais)} das vezes (${passagens(c.n)}).${c.n < POUCO ? ' Ainda são poucas para ter certeza.' : ''}`
    : `Ainda não há passagens registadas${onde}${quando} para esta escolha.`;
  grafico('#g-horas', 'Atraso médio por hora do dia (minutos)', comHoras(media.horas), 'barras', d => { $('#m-hora').value = +$('#m-hora').value === d.id && $('#m-hora').value !== '' ? '' : d.id; verMedia(); }, hora === '' ? null : +hora);
  grafico('#g-dias', 'Atraso médio por dia (minutos)', media.dias.map(d => ({...d, rotulo:data(d.id), nome:data(d.id, {weekday:'short', day:'numeric', month:'short'})})), 'linha', d => abrirDia(d.id));
  $('#m-linhas').innerHTML = paragem && !linha && media.linhas.length > 1 ? '<h3>Linhas nesta paragem</h3>' + tabela(['Linha', 'Atraso médio', 'À hora', 'Passagens'],
    media.linhas.sort((a, b) => b.n - a.n).map(l => [`<button type="button" data-linha="${esc(l.id)}">${esc(l.id)}</button>`, sinal(l.media), pct(l.pontuais), l.n.toLocaleString('pt-PT')])) : '';
}

/* --------------------------------------------------------------- um dia */

const abrirDia = tentar(async dia => {
  const meu = ++pedido.dia, r = await api('atrasos/dia', {dia});
  if (meu !== pedido.dia) return;
  diaAtual = dia; dadosDia = r; pedido.viagens++;
  $('#d-dia').value = dia; $('#d-viagens').innerHTML = '';
  mostrarDia();
});
function mostrarDia() {
  const k = dias.findIndex(d => d.dia === diaAtual), g = dadosDia.geral;
  $('#d-antes').disabled = k < 1 && !dias.some(d => d.dia < diaAtual); $('#d-depois').disabled = !dias.some(d => d.dia > diaAtual);
  $('#d-resumo').innerHTML = g.n ? [[sinal(g.media), 'atraso médio'], [pct(g.pontuais), 'das passagens à hora'], [g.viagens.toLocaleString('pt-PT'), 'viagens'], [g.n.toLocaleString('pt-PT'), 'passagens em paragens']].map(([a, b]) => `<div><b>${a}</b>${b}</div>`).join('')
    : '<p class="nota">Não há registos neste dia.</p>';
  grafico('#g-dia', `Atraso médio por hora, ${data(diaAtual, {weekday:'long', day:'numeric', month:'long'})} (minutos)`, comHoras(dadosDia.horas), 'barras');
  mostrarTabela();
}
const NOME = {linhas:id => ['Linha ' + id, nomes.get(id) || ''], paragens:id => [nomeParagem(id), id], veiculos:id => ['Autocarro ' + id, '']};
function mostrarTabela() {
  const f = limpar($('#d-filtro').value.trim()), [campo, sentido] = ordem, valor = r => campo === 'id' ? r.id : r[campo];
  document.querySelectorAll('[data-grupo]').forEach(b => b.setAttribute('aria-pressed', b.dataset.grupo === grupo));
  const linhas = dadosDia[grupo].filter(r => !f || limpar(NOME[grupo](r.id).join(' ')).includes(f))
    .sort((a, b) => sentido * (campo === 'id' ? NOME[grupo](a.id)[0].localeCompare(NOME[grupo](b.id)[0], 'pt', {numeric:true}) : valor(a) - valor(b)) || b.n - a.n);
  const cab = [['id', {linhas:'Linha', paragens:'Paragem', veiculos:'Autocarro'}[grupo]], ['media', 'Atraso médio'], ['pontuais', 'À hora'], ['viagens', 'Viagens'], ['n', 'Passagens']];
  $('#d-tabela').innerHTML = `<table><thead><tr>${cab.map(([c, t]) => `<th scope="col"${c === campo ? ` aria-sort="${sentido > 0 ? 'ascending' : 'descending'}"` : ''}><button type="button" data-ordem="${c}">${t}${c === campo ? (sentido > 0 ? ' ↑' : ' ↓') : ''}</button></th>`).join('')}</tr></thead><tbody>${
    linhas.slice(0, 200).map(r => { const [a, b] = NOME[grupo](r.id); return `<tr><td><button type="button" data-abrir="${esc(r.id)}">${esc(a)}</button>${b ? ` <small>${esc(b)}</small>` : ''}</td><td>${sinal(r.media)}</td><td>${pct(r.pontuais)}</td><td>${r.viagens}</td><td>${r.n}</td></tr>`; }).join('')}</tbody></table>`
    + (linhas.length > 200 ? `<p class="nota">A mostrar 200 de ${linhas.length}. Usa o filtro para ver as outras.</p>` : linhas.length ? '' : '<p class="nota">Nada encontrado.</p>');
}
const verViagens = tentar(async (coluna, id) => {
  const meu = ++pedido.viagens, r = await api('atrasos/viagens', {dia:diaAtual, [coluna]:id});
  if (meu !== pedido.viagens) return;
  $('#d-viagens').innerHTML = `<h3 tabindex="-1">${esc(NOME[coluna === 'linha' ? 'linhas' : 'veiculos'](id)[0])}, ${esc(data(diaAtual, {day:'numeric', month:'long'}))}: ${r.viagens.length} viagens</h3>` + r.viagens.map(v => {
    const p = v.paragens[0];
    return `<details><summary>${p ? relogio(p[1]).slice(0, 5) : ''} · ${coluna === 'linha' ? '' : 'linha ' + esc(v.linha) + ' '}para ${esc(v.destino)} · autocarro ${esc(v.veiculo)} · ${v.n ? sinal(v.media) : 'sem média'}</summary>${
      tabela(['Paragem', 'Horário', 'Passou', 'Diferença'], v.paragens.map(([id, a, b, k]) => [esc(nomeParagem(id)), relogio(a).slice(0, 5), relogio(b), sinal(b - a) + (k ? '' : ' *')]))}</details>`;
  }).join('') + '<p class="nota">* Primeira paragem: é a hora a que o autocarro foi visto lá, não a que saiu. Não entra nas médias.</p>';
  $('#d-viagens h3').focus();
});

/* ---------------------------------------------------------------- arranque */

for (const i of ['#m-linha', '#m-paragem', '#m-hora', '#m-tipo', '#m-dias']) $(i).addEventListener('change', verMedia);
$('#f-media').addEventListener('submit', e => { e.preventDefault(); verMedia(); });
$('#m-linhas').addEventListener('click', e => { const b = e.target.closest('[data-linha]'); if (b) { $('#m-linha').value = b.dataset.linha; verMedia(); } });
$('#d-dia').addEventListener('change', e => { if (e.target.value) abrirDia(e.target.value); });
$('#d-antes').addEventListener('click', () => { const d = dias.filter(d => d.dia < diaAtual).pop(); if (d) abrirDia(d.dia); });
$('#d-depois').addEventListener('click', () => { const d = dias.find(d => d.dia > diaAtual); if (d) abrirDia(d.dia); });
$('#d-filtro').addEventListener('input', () => { if (dadosDia) mostrarTabela(); });
document.querySelector('.separadores').addEventListener('click', e => { const b = e.target.closest('[data-grupo]'); if (b && dadosDia) { grupo = b.dataset.grupo; $('#d-filtro').value = ''; mostrarTabela(); } });
$('#d-tabela').addEventListener('click', e => {
  const o = e.target.closest('[data-ordem]'), a = e.target.closest('[data-abrir]');
  if (o) { const c = o.dataset.ordem; ordem = [c, ordem[0] === c ? -ordem[1] : c === 'id' ? 1 : -1]; mostrarTabela(); $(`[data-ordem=${c}]`).focus(); }
  if (a && grupo !== 'paragens') verViagens(grupo === 'linhas' ? 'linha' : 'veiculo', a.dataset.abrir);
  if (a && grupo === 'paragens') { $('#m-paragem').value = `${nomeParagem(a.dataset.abrir)} · ${a.dataset.abrir}`; $('#m-linha').value = ''; verMedia(); $('#t-media').scrollIntoView(); }
});

tentar(async () => {
  const [rede, ds] = await Promise.all([api('rede'), api('atrasos/dias')]);
  paragens = new Map(rede.paragens.map(p => [p[0], {nome:p[1]}]));
  for (const [, num, nome] of rede.linhas) if (!nomes.has(num)) nomes.set(num, nome);
  dias = ds.dias;
  $('#m-linha').insertAdjacentHTML('beforeend', [...nomes].map(([n, t]) => `<option value="${esc(n)}">${esc(n)} · ${esc(t)}</option>`).join(''));
  $('#l-paragens').innerHTML = rede.paragens.map(p => `<option value="${esc(p[1])} · ${esc(p[0])}">${esc(p[5].join(', '))}</option>`).join('');
  $('#m-hora').insertAdjacentHTML('beforeend', Array.from({length:24}, (_, k) => (k + 5) % 24).map(h => `<option value="${h}">${h}h às ${(h + 1) % 24}h</option>`).join(''));
  const q = new URLSearchParams(location.search);
  for (const k of ['linha', 'hora', 'tipo']) if ([...$('#m-' + k).options].some(o => o.value === q.get(k))) $('#m-' + k).value = q.get(k);
  if (paragens.has(q.get('paragem'))) $('#m-paragem').value = `${nomeParagem(q.get('paragem'))} · ${q.get('paragem')}`;
  if (!dias.length) { avisar('Ainda não há dados para mostrar.'); return; }
  $('#d-dia').min = dias[0].dia; $('#d-dia').max = dias[dias.length - 1].dia;
  await Promise.all([verMedia(), abrirDia(dias[dias.length - 1].dia)]);
})();
})();
