'use strict';
/* Página /trocos: onde os autocarros perdem tempo, num mapa plano. */
(() => {
const CORES_PERDA = ['#8c98ab', '#df8b7c', '#d4604f', '#ad2320', '#650d12'], LIMITES = [15, 45, 90, 180], POUCAS = 20;
const classe = s => LIMITES.filter(l => s >= l).length;
const num = (x, c = 1) => x.toFixed(c).replace('.', ',');
const tempo = s => s < 60 ? `${Math.round(s)} s` : `${num(s / 60)} min`;
const kmh = (m, s) => num(m / s * 3.6, 0) + ' km/h';
const linhasTexto = l => `${l.length === 1 ? 'linha' : 'linhas'} ${l.slice(0, 12).map(esc).join(', ')}${l.length > 12 ? ` e mais ${l.length - 12}` : ''}`;
let mapa = null, dados = null, escolhido = null, pedido = 0, enquadrado = false, zona = null, lapis = null;
const nome = nomeParagem;

const desenho = (x, k) => ({type:'Feature', id:k, properties:{k, classe:classe(x.perda), total:Math.max(x.total, 0), ordem:x.perda}, geometry:{type:'LineString', coordinates:x.pontos ||= descodificar(x.desenho, 2).map(([la, lo]) => [lo / 1e5, la / 1e5])}});

const carregar = tentar(async () => {
  const meu = ++pedido, r = await api('atrasos/trocos', {horas:$('#t-horas').value, tipo:$('#t-tipo').value, dias:$('#t-dias').value});
  if (meu !== pedido) return;
  const antes = escolhido && dados?.trocos[escolhido.k];
  dados = r;
  const k = antes ? r.trocos.findIndex(x => x.de === antes.de && x.para === antes.para) : -1;
  mostrar(); escolher(k < 0 ? null : k, false);
  await verZona();
});
function mostrar() {
  const l = dados.trocos, maus = l.filter(x => x.perda >= LIMITES[0] && x.total > 0), soma = maus.reduce((s, x) => s + x.total, 0), dez = maus.slice(0, 10), p = dez[0];
  $('#t-frase').innerHTML = !l.length ? 'Ainda não há medições suficientes para esta escolha.' : !p ? 'Nesta escolha, não há troços onde se perca muito tempo.'
    : `Onde se perde mais: <b>${esc(nome(p.de))} → ${esc(nome(p.para))}</b>, com ${tempo(p.perda)} a mais por autocarro.`
      + (maus.length > 20 ? ` Dez troços valem ${Math.round(dez.reduce((s, x) => s + x.total, 0) / soma * 100)}% do tempo perdido.` : '');
  $('#t-dez').innerHTML = dez.map((x, k) => `<li><span class="lugar">${k + 1}</span><span><button type="button" data-k="${l.indexOf(x)}">${esc(nome(x.de))} → ${esc(nome(x.para))}</button><small>${tempo(x.tempo)} para ${x.metros} m (${kmh(x.metros, x.tempo)}) · ${x.linhas.length === 1 ? '1 linha' : x.linhas.length + ' linhas'} · ${x.n} passagens${x.n < POUCAS ? ', ainda poucas' : ''}</small></span>
    <span class="eixo" aria-hidden="true"><i style="background:${CORES_PERDA[classe(x.perda)]};width:${(x.total / p.total * 100).toFixed(1)}%"></i></span><b>${x.total >= 60 ? num(x.total / 60) + ' h' : num(x.total, 0) + ' min'}</b></li>`).join('') || '<li class="nota">Sem dados para esta escolha.</li>';
  const noite = l.filter(x => x.noite).length;
  $('#t-nota').textContent = l.length ? `À direita, o tempo perdido por dia, somando todos os autocarros vistos${dados.dias === 1 ? ' (1 dia com registos)' : ` (média de ${dados.dias} dias)`}. Perder tempo é demorar mais do que à noite, das 21h às 7h, no mesmo troço. `
    + (noite < l.length ? `Em ${l.length - noite} de ${l.length} troços ainda não há noites suficientes, e comparamos com a velocidade média dos autocarros. ` : '')
    + `Nos terminais e no centro, parte do tempo pode ser de autocarros à espera da hora de sair.${dados.poucos ? ` ${dados.poucos} troços com muito poucas passagens não aparecem.` : ''}` : '';
  porNoMapa();
}
function escolher(k, mover = true) {
  const x = k === null ? null : dados.trocos[k];
  escolhido = x && {k};
  $('#t-ficha').hidden = !x;
  if (x) $('#t-ficha').innerHTML = `<h3>${esc(nome(x.de))} → ${esc(nome(x.para))}</h3>
    <p><b>${tempo(x.tempo)}</b> em média para ${x.metros} m, a ${kmh(x.metros, x.tempo)}. ${x.noite ? 'À noite demora' : 'À velocidade média da rede demoraria'} ${tempo(x.normal)}.</p>
    <p>${x.perda > 0 ? `Cada autocarro perde <span class="tarde">${tempo(x.perda)}</span>` : 'Aqui não se perde tempo'}. ${x.n} passagens${x.n < POUCAS ? ', ainda poucas para ter certeza' : ''}. Passam aqui: ${linhasTexto(x.linhas)}.</p>`;
  if (!mapa?.getSource('escolhido')) return;
  mapa.getSource('escolhido').setData(colecao(x ? [desenho(x, k)] : []));
  if (x && mover) {
    const c = desenho(x, k).geometry.coordinates, b = new maplibregl.LngLatBounds();
    c.forEach(p => b.extend(p));
    mapa.fitBounds(b, {padding:90, maxZoom:16.5, duration:matchMedia('(prefers-reduced-motion:reduce)').matches ? 0 : 700});
  }
}
function porNoMapa() {
  if (!dados || !mapa?.getSource('trocos')) return;
  mapa.getSource('trocos').setData(colecao(dados.trocos.map(desenho)));
  if (!enquadrado && dados.trocos.length) {
    enquadrado = true;
    const b = new maplibregl.LngLatBounds();
    dados.trocos.filter(x => x.perda >= LIMITES[0]).slice(0, 25).forEach(x => x.pontos.forEach(p => b.extend(p)));
    if (!b.isEmpty()) mapa.fitBounds(b, {padding:40, maxZoom:15.5, duration:0});
  }
}
function criarMapa() {
  try {
    mapa = mapaPlano('mapa-trocos', estiloPlano());
  } catch {
    mapa = null;
    $('#mapa-trocos').innerHTML = '<p class="nota" style="padding:16px;color:#1f2c47">O teu browser não consegue mostrar o mapa. A lista em baixo tem a mesma informação.</p>';
    return;
  }
  mapa.on('load', () => { porNoMapa(); if (zona) verZona(); if (escolhido) escolher(escolhido.k, false); });
  const perto = p => mapa.getLayer('trocos') ? mapa.queryRenderedFeatures([[p.x - 8, p.y - 8], [p.x + 8, p.y + 8]], {layers:['trocos']}).sort((a, b) => b.properties.ordem - a.properties.ordem)[0] : null;
  mapa.on('click', e => { if (lapis) return; const f = perto(e.point); escolher(f ? f.properties.k : null, false); });
  mapa.on('mousemove', e => { mapa.getCanvas().style.cursor = lapis ? 'crosshair' : perto(e.point) ? 'pointer' : ''; });
}

/* ------------------------------------------------------- zona desenhada */

/* zona: [[lat, lon]] em inteiros (graus x 100000), sem repetir o primeiro ponto. */
function codificar(pontos) {
  let s = '', a = [0, 0];
  for (const p of pontos) { p.forEach((x, k) => { let v = x - a[k]; v = v < 0 ? ~(v << 1) : v << 1; while (v >= 32) { s += String.fromCharCode((32 | (v & 31)) + 63); v >>>= 5; } s += String.fromCharCode(v + 63); }); a = p; }
  return s;
}
const verZona = tentar(async (ir = false) => {
  $('#zona').hidden = $('#z-apagar').hidden = !zona;
  const anel = zona ? [...zona, zona[0]].map(([la, lo]) => [lo / 1e5, la / 1e5]) : null, q = new URLSearchParams(zona ? {area:codificar(zona)} : {});
  history.replaceState(null, '', zona ? '?' + q : location.pathname);
  mapa?.getSource('zona')?.setData(colecao(anel ? [{type:'Feature', properties:{}, geometry:{type:'Polygon', coordinates:[anel]}}] : []));
  if (!zona) return;
  const minha = zona, r = await api('atrasos/zona', {area:codificar(zona), horas:$('#t-horas').value, tipo:$('#t-tipo').value, dias:$('#t-dias').value}), g = r.geral;
  if (minha !== zona) return;
  $('#z-frase').innerHTML = !g.medicoes ? 'Não há medições nesta zona para esta escolha. Experimenta uma zona maior, que apanhe ruas com autocarros.'
    : `Nesta zona os autocarros andam, em média, a <b>${num(g.kmh)} km/h</b>${g.n ? ` e passam nas paragens <b>${falado(g.media)}</b>` : ''}.${g.medicoes < 100 ? ' Ainda são poucas medições para ter certeza.' : ''}`;
  $('#z-resumo').innerHTML = !g.medicoes ? '' : [[num(g.kmh) + ' km/h', 'de velocidade média, com as paragens'], [duracao(r.perdido), 'perdidos por dia, por todos os autocarros'], [g.n ? sinal(g.media) : '–', 'de atraso médio nas paragens da zona'], [g.n ? pct(g.pontuais) : '–', 'das passagens à hora']].map(([a, b]) => `<div><b>${a}</b>${b}</div>`).join('');
  const hs = r.horas.filter(x => x.medicoes >= 5), maximo = Math.max(20, ...hs.map(x => x.kmh));
  $('#z-horas').innerHTML = hs.map(x => `<li><span>${x.id}h às ${(x.id + 1) % 24}h</span><span class="eixo" aria-hidden="true"><i${x.medicoes < POUCAS ? ' class="fraca"' : ''} style="width:${(x.kmh / maximo * 100).toFixed(1)}%"></i></span><b>${num(x.kmh)} km/h</b><b>${x.n ? sinal(x.media) : '–'}</b></li>`).join('') || '<li class="nota">Sem dados para esta escolha.</li>';
  $('#z-tpiores').hidden = !r.piores.length;
  $('#z-piores').innerHTML = r.piores.map(x => `<li><span>${esc(nome(x.de))} → ${esc(nome(x.para))}<small>${tempo(x.tempo)} para ${x.metros} m (${kmh(x.metros, x.tempo)})</small></span><span></span><b><span class="tarde">${duracao(x.total)}</span></b></li>`).join('');
  $('#z-nota').textContent = g.medicoes ? `${r.trocos === 1 ? '1 troço' : r.trocos + ' troços'} e ${r.paragens === 1 ? '1 paragem' : r.paragens + ' paragens'} na zona, ${milhares(g.medicoes)} medições. Um troço conta se pelo menos metade dele estiver dentro da zona. É a velocidade dos autocarros, não a dos carros. Linhas: ${r.linhas.join(', ')}.` : '';
  if (ir) { $('#zona').scrollIntoView(); $('#t-zona').focus({preventScroll:true}); }
});
const carregarFicheiro = src => new Promise((sim, nao) => { const s = document.createElement('script'); s.src = src; s.onload = sim; s.onerror = () => { s.remove(); nao(Error('Não foi possível carregar a ferramenta de desenho. Tenta outra vez.')); }; document.head.append(s); });
function largarLapis() {
  lapis?.stop(); lapis = null;
  $('#z-ajuda').hidden = true;
  for (const b of document.querySelectorAll('[data-desenhar]')) b.setAttribute('aria-pressed', false);
}
const desenharZona = tentar(async modo => {
  largarLapis();
  if (!mapa?.getSource('zona')) { avisar('O mapa ainda não está pronto.'); return; }
  if (!window.terraDrawMaplibreGlAdapter) { await carregarFicheiro('vendor/terra-draw.js'); await carregarFicheiro('vendor/terra-draw-maplibre.js'); }
  const T = window.terraDraw, cores = {fillColor:'#1c6fe8', fillOpacity:.12, outlineColor:'#1c6fe8', outlineWidth:3, closingPointColor:'#d00a16', closingPointWidth:8, closingPointOutlineColor:'#14213a', closingPointOutlineWidth:2};
  zona = null; verZona(); escolher(null);
  const d = new T.TerraDraw({adapter:new terraDrawMaplibreGlAdapter.TerraDrawMapLibreGLAdapter({map:mapa}),
    modes:[modo === 'rectangle' ? new T.TerraDrawRectangleMode({styles:cores}) : new T.TerraDrawPolygonMode({styles:cores, pointerDistance:30})]});
  d.start(); d.setMode(modo); lapis = d;
  document.querySelector(`[data-desenhar=${modo}]`).setAttribute('aria-pressed', true);
  $('#z-ajuda').hidden = false;
  $('#z-ajuda').textContent = modo === 'rectangle' ? 'Toca num canto da zona e depois no canto oposto.' : 'Toca em cada canto da zona. Para acabar, toca outra vez no primeiro ou no último ponto.';
  d.on('finish', id => {
    const f = d.getSnapshot().find(x => x.id === id);
    setTimeout(() => {                                   // deixa passar o clique que acabou o desenho
      largarLapis();
      if (!f) return;
      zona = f.geometry.coordinates[0].slice(0, -1).slice(0, 100).map(([lo, la]) => [Math.round(la * 1e5), Math.round(lo * 1e5)]);
      verZona(true);
    }, 0);
  });
});

$('#t-cada').innerHTML = Array.from({length:24}, (_, k) => (k + 5) % 24).map(h => `<option value="${h}-${(h + 1) % 24}">${h}h às ${(h + 1) % 24}h</option>`).join('');
for (const i of ['#t-horas', '#t-tipo', '#t-dias']) $(i).addEventListener('change', carregar);
for (const b of document.querySelectorAll('[data-desenhar]')) b.addEventListener('click', () => lapis && b.getAttribute('aria-pressed') === 'true' ? largarLapis() : desenharZona(b.dataset.desenhar));
$('#z-apagar').addEventListener('click', () => { largarLapis(); zona = null; verZona(); });
$('#filtros').addEventListener('submit', e => e.preventDefault());
$('#t-dez').addEventListener('click', e => { const b = e.target.closest('[data-k]'); if (b) { escolher(+b.dataset.k); $('#t-mapa').scrollIntoView(); } });
tentar(async () => {
  const rede = await api('rede');
  paragens = new Map(rede.paragens.map(p => [p[0], p[1]]));
  const q = new URLSearchParams(location.search), area = q.get('area') ? descodificar(q.get('area'), 2) : [];      // antes de carregar(), que muda o endereço
  if (area.length >= 3 && area.flat().every(Number.isFinite)) zona = area;
  criarMapa();
  await carregar();
  const k = q.get('de') ? dados?.trocos.findIndex(x => x.de === q.get('de') && x.para === q.get('para')) : -1;
  if (k >= 0) { enquadrado = true; escolher(k); } else if (q.get('de')) avisar('Esse troço não tem medições suficientes nos últimos 30 dias.');
})();
})();
