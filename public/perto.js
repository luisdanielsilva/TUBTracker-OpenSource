'use strict';
/* Perto de mim: paragens, postos de venda e agentes, por ordem de distância. */
const QUANTOS = {paragem:8, posto:6, agente:8};
const ligados = new Set(App.ler('perto-tipos', ['paragem', 'posto', 'agente'])), todos = {paragem:[], posto:[], agente:[]};
let sitios = null, pronta = false, enquadrado = false, mostrar = {...QUANTOS};
const caminho = s => `https://www.google.com/maps/dir/?api=1&travelmode=walking&destination=${s.lat},${s.lon}`;
function item(s, tipo) {
  const d = s.d === undefined ? '' : `<em>${App.distancia(s.d)}</em>`, bola = `<i class="bola ${tipo}"></i>`;
  if (tipo === 'paragem') return `<li><a class="item" href="./#paragem/${esc(encodeURIComponent(s.id))}">${bola}<span><span translate="no">${esc(s.nome)}</span><small>${esc((s.linhas.length > 1 ? 'Linhas ' : 'Linha ') + s.linhas.slice(0, 9).join(', ') + (s.linhas.length > 9 ? '…' : ''))}</small></span>${d}</a></li>`;
  return `<li><a class="item" href="${caminho(s)}" target="_blank" rel="noopener">${bola}<span><span translate="no">${esc(s.nome)}</span>${s.morada ? `<small translate="no">${esc(s.morada)}</small>` : ''}${(s.horas || []).map(h => `<small>${esc(h)}</small>`).join('')}<small>Ver o caminho a pé</small></span>${d}</a></li>`;
}
function desenhar() {
  if (!pronta) return;
  const eu = App.posicao, longe = eu && !App.emBraga(eu), ponto = eu && !longe ? eu : null;
  $('#p-usar').hidden = !!eu;
  $('#p-estado').textContent = longe ? 'Estás longe de Braga. Mostramos tudo sem distâncias.' : eu ? 'Por ordem de distância, em linha reta. Atualiza-se quando andas.' : App.erroPosicao || 'Usa a tua posição para veres o que está mais perto.';
  const noMapa = [];
  for (const [tipo, l] of Object.entries(todos)) {
    document.querySelector(`[data-tipo=${tipo}]`).setAttribute('aria-pressed', ligados.has(tipo));
    document.querySelector(`[data-lista=${tipo}]`).hidden = !ligados.has(tipo) || (tipo === 'paragem' && !ponto);
    if (ponto) { for (const s of l) s.d = App.metros(ponto, s); l.sort((a, b) => a.d - b.d); } else for (const s of l) delete s.d;
    $('#p-' + tipo).innerHTML = l.slice(0, mostrar[tipo]).map(s => item(s, tipo)).join('') + (l.length > mostrar[tipo] ? `<li><button type="button" class="botao" data-mais="${tipo}">Ver mais</button></li>` : '');
    if (ligados.has(tipo)) l.forEach((s, k) => noMapa.push(pontoEm(s.lon, s.lat, {tipo, id:s.id || '', k, nome:s.nome, coroa:'', grande:tipo !== 'paragem', ordem:tipo === 'paragem' ? 0 : tipo === 'agente' ? 1 : 2, url:tipo === 'paragem' ? './#paragem/' + encodeURIComponent(s.id) : ''})));
  }
  sitios.por('sitios', noMapa);
  sitios.por('eu', ponto ? [pontoEm(ponto.lon, ponto.lat)] : []);
  if (ponto && !enquadrado) { enquadrado = true; sitios.enquadrar([[ponto.lon, ponto.lat], ...Object.entries(todos).filter(([t]) => ligados.has(t)).flatMap(([, l]) => l.slice(0, 2)).filter(s => s.d < 1500).map(s => [s.lon, s.lat])]); }
}
document.querySelectorAll('[data-tipo]').forEach(b => b.addEventListener('click', () => { const t = b.dataset.tipo; ligados.has(t) ? ligados.delete(t) : ligados.add(t); App.guardar('perto-tipos', [...ligados]); desenhar(); }));
$('main').addEventListener('click', e => { const b = e.target.closest('[data-mais]'); if (b) { mostrar[b.dataset.mais] += 15; desenhar(); } });
$('#p-usar').addEventListener('click', () => { $('#p-estado').textContent = 'A ver onde estás…'; App.localizar(); });
tentar(async () => {
  const [rede, locais] = await Promise.all([api('rede'), fetch('locais.json').then(r => r.json())]), num = new Map(rede.linhas.map(l => [l[0], l[1]]));
  todos.paragem = rede.paragens.map(([id, nome, lat, lon, ls]) => ({id, nome, lat, lon, linhas:ls.map(l => num.get(l))}));
  todos.posto = locais.postos; todos.agente = locais.agentes.map(([nome, lat, lon]) => ({nome, lat, lon}));
  sitios = criarSitios(p => { if (p.url) location.href = p.url; else { const s = todos[p.tipo][p.k]; if (s) window.open(caminho(s), '_blank', 'noopener'); } });
  pronta = true;
  App.aoMover(desenhar); desenhar();
})();
