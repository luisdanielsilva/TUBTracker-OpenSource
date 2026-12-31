'use strict';
/* Página /trocos: onde os autocarros perdem tempo, num mapa plano. */
(() => {
const $ = s => document.querySelector(s);
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const CORES_PERDA = ['#8c98ab', '#df8b7c', '#d4604f', '#ad2320', '#650d12'], LIMITES = [15, 45, 90, 180], POUCAS = 20;
const classe = s => LIMITES.filter(l => s >= l).length;
const num = (x, c = 1) => x.toFixed(c).replace('.', ',');
const tempo = s => s < 60 ? `${Math.round(s)} s` : `${num(s / 60)} min`;
const kmh = (m, s) => num(m / s * 3.6, 0) + ' km/h';
const linhasTexto = l => `${l.length === 1 ? 'linha' : 'linhas'} ${l.slice(0, 12).map(esc).join(', ')}${l.length > 12 ? ` e mais ${l.length - 12}` : ''}`;
let mapa = null, dados = null, paragens = new Map(), escolhido = null, pedido = 0, enquadrado = false;
const nome = id => paragens.get(id) || 'Paragem ' + id;

async function api(caminho, q) {
  let r;
  try { r = await fetch('api/' + caminho + (q ? '?' + new URLSearchParams(q) : '')); } catch { throw Error('Sem ligação ao servidor.'); }
  const c = await r.json().catch(() => null);
  if (!r.ok || !c) throw Error(r.status === 404 ? 'Ainda não há dados para mostrar.' : c?.erro || `O servidor respondeu com o erro ${r.status}.`);
  return c;
}
function avisar(t) { $('#aviso').hidden = !t; $('#aviso').textContent = t || ''; }
const tentar = f => async (...a) => { try { avisar(); await f(...a); } catch (e) { avisar(e.message); } };
function descodificar(s) {
  const p = []; let i = 0, la = 0, lo = 0;
  const n = () => { let v = 0, d = 0, b; do { b = s.charCodeAt(i++) - 63; v |= (b & 31) << d; d += 5; } while (b >= 32); return v & 1 ? ~(v >> 1) : v >> 1; };
  while (i < s.length) { la += n(); lo += n(); p.push([lo / 1e5, la / 1e5]); }
  return p;
}
const colecao = features => ({type:'FeatureCollection', features});
const desenho = (x, k) => ({type:'Feature', id:k, properties:{k, classe:classe(x.perda), total:Math.max(x.total, 0), ordem:x.perda}, geometry:{type:'LineString', coordinates:x.pontos ||= descodificar(x.desenho)}});

const carregar = tentar(async () => {
  const meu = ++pedido, r = await api('atrasos/trocos', {horas:$('#t-horas').value, tipo:$('#t-tipo').value, dias:$('#t-dias').value});
  if (meu !== pedido) return;
  const antes = escolhido && dados?.trocos[escolhido.k];
  dados = r;
  const k = antes ? r.trocos.findIndex(x => x.de === antes.de && x.para === antes.para) : -1;
  mostrar(); escolher(k < 0 ? null : k, false);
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
    mapa = new maplibregl.Map({container:'mapa-trocos', style:estiloPlano(), center:[-8.4265, 41.5503], zoom:13.4, maxBounds:[[-8.75, 41.36], [-8.1, 41.75]], minZoom:10, maxZoom:19,
      pitch:0, maxPitch:0, dragRotate:false, pitchWithRotate:false, touchPitch:false, cooperativeGestures:true, attributionControl:{compact:true, customAttribution:'Percursos TUB e OSRM'},
      locale:{'CooperativeGesturesHandler.WindowsHelpText':'Usa Ctrl + roda para aproximar o mapa', 'CooperativeGesturesHandler.MacHelpText':'Usa ⌘ + roda para aproximar o mapa', 'CooperativeGesturesHandler.MobileHelpText':'Usa dois dedos para mover o mapa'}});
  } catch {
    mapa = null;
    $('#mapa-trocos').innerHTML = '<p class="nota" style="padding:16px;color:#1f2c47">O teu browser não consegue mostrar o mapa. A lista em baixo tem a mesma informação.</p>';
    return;
  }
  mapa.touchZoomRotate.disableRotation();
  mapa.addControl(new maplibregl.NavigationControl({showCompass:false}), 'top-right');
  mapa.on('load', () => { porNoMapa(); if (escolhido) escolher(escolhido.k, false); });
  const perto = p => mapa.getLayer('trocos') ? mapa.queryRenderedFeatures([[p.x - 8, p.y - 8], [p.x + 8, p.y + 8]], {layers:['trocos']}).sort((a, b) => b.properties.ordem - a.properties.ordem)[0] : null;
  mapa.on('click', e => { const f = perto(e.point); escolher(f ? f.properties.k : null, false); });
  mapa.on('mousemove', e => { mapa.getCanvas().style.cursor = perto(e.point) ? 'pointer' : ''; });
}

$('#t-cada').innerHTML = Array.from({length:24}, (_, k) => (k + 5) % 24).map(h => `<option value="${h}-${(h + 1) % 24}">${h}h às ${(h + 1) % 24}h</option>`).join('');
for (const i of ['#t-horas', '#t-tipo', '#t-dias']) $(i).addEventListener('change', carregar);
$('#filtros').addEventListener('submit', e => e.preventDefault());
$('#t-dez').addEventListener('click', e => { const b = e.target.closest('[data-k]'); if (b) { escolher(+b.dataset.k); $('#t-mapa').scrollIntoView(); } });
tentar(async () => {
  const rede = await api('rede');
  paragens = new Map(rede.paragens.map(p => [p[0], p[1]]));
  criarMapa();
  await carregar();
})();
})();
