'use strict';
/* Onde anda o autocarro? Mapa ao vivo dos autocarros de Braga. Site não oficial. */
(() => {
const $ = s => document.querySelector(s);
const MX = 83300, MY = 111200;                       // metros por grau, iguais aos do servidor
const CENTRO = [-8.4245, 41.5507], INCLINACAO = 58, RUMO = -18;
const MAPA_ESCURO = false;                           // o mapa é sempre claro; só os painéis seguem o tema do sistema
const calmo = matchMedia('(prefers-reduced-motion:reduce)'), pequeno = matchMedia('(max-width:760px)');
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const limpar = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const limitar = (x, a, b) => Math.min(Math.max(x, a), b);
const ler = (k, padrao) => { try { return JSON.parse(localStorage.getItem(k)) ?? padrao; } catch { return padrao; } };
const guardar = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* modo privado */ } };

let linhas = new Map(), paragens = new Map(), versao = null, desenho = null, desfasamento = 0;
let carros = new Map(), feed = 0, aoVivo = false, primeira = false;
let vista = {tipo:'inicio'}, dados = null, erroVista = '', sentido = 0, pedidoVista = 0;
let favoritas = ler('paragens', []).filter?.(x => typeof x === 'string') || [], eu = null, erroEu = '';
let proxima = null, proximaDados = null, proximaVista = -1e9;          // a paragem mais perto da pessoa
let mapa = null, pronto = false, em3d = ler('modo', '3d') !== '2d';
const agora = () => Date.now() / 1000 + desfasamento;

/* ------------------------------------------------------------ servidor */

class Falha extends Error {}
async function api(caminho) {
  let r, corpo;
  try { r = await fetch('api/' + caminho, {signal:AbortSignal.timeout?.(40000)}); }
  catch { throw new Falha('Sem ligação ao servidor. Vamos continuar a tentar.'); }
  try { corpo = await r.json(); } catch { corpo = null; }
  if (r.ok && corpo) {
    if (corpo.agora) desfasamento = corpo.agora - Date.now() / 1000;
    return corpo;
  }
  const f = new Falha(corpo?.erro || (r.status === 429 ? 'Demasiados pedidos seguidos. Espera um momento.' : `O servidor respondeu com o erro ${r.status}.`));
  f.codigo = r.status;
  throw f;
}
function avisar(texto) { const a = $('#aviso'); a.hidden = !texto; if (a.textContent !== texto) a.textContent = texto; }

async function carregarRede(v) {
  const r = await api('rede' + (v ? '?v=' + encodeURIComponent(v) : ''));
  linhas = new Map(r.linhas.map(([id, num, nome]) => [id, {id, num, nome, chave:limpar(num + ' ' + nome)}]));
  paragens = new Map(r.paragens.map(([id, nome, lat, lon, ls, ds]) => [id, {id, nome, lat, lon, linhas:ls, destinos:ds, chave:limpar(nome + ' ' + id)}]));
  versao = r.versao;
  fontes.paragens = colecao([...paragens.values()].map(p => ponto(p.lon, p.lat, {id:p.id, nome:p.nome})));
  porFonte('paragens');
}
async function carregarMalha() {
  try {
    const r = await api('malha?d=' + desenho);
    fontes.malha = colecao(r.linhas.map(l => linha(descodificar(l))));
    porFonte('malha');
  } catch { /* o mapa funciona sem ela; volta a tentar quando mudar */ }
}

let ocupado = false, temporizador = 0;
async function ciclo() {
  clearTimeout(temporizador);
  if (document.hidden) return;
  if (!ocupado) {
    ocupado = true;
    let espera = 10000;
    try {
      if (!versao) await carregarRede();
      const r = await api('veiculos');
      if (r.versao !== versao) await carregarRede(r.versao);
      if (r.desenho !== desenho) { const antes = desenho; desenho = r.desenho; carregarMalha(); if (antes !== null) abrir(true); }
      feed = r.feed; aoVivo = r.ao_vivo;
      receber(r.veiculos);
      avisar(aoVivo ? '' : 'A TUB não está a enviar dados ao vivo neste momento. As horas mostradas são as do horário.');
      if (!primeira) { primeira = true; abrir(); } else await atualizarVista();
      await verProxima();
    } catch (e) {
      if (!(e instanceof Falha)) console.error(e);
      avisar(e instanceof Falha ? e.message : 'Ocorreu um erro inesperado na página.');
      if (!versao) { espera = 4000; if ($('#conteudo .nota')) $('#conteudo').innerHTML = '<p class="nota">A tentar outra vez…</p>'; }
    }
    ocupado = false;
    mostrar();
    clearTimeout(temporizador);
    temporizador = setTimeout(ciclo, espera);
  }
}
document.addEventListener('visibilitychange', () => { if (!document.hidden) ciclo(); });

/* ----------------------------------------------------------- geometria */

function descodificar(s) {
  const p = []; let i = 0, la = 0, lo = 0;
  const n = () => { let v = 0, d = 0, b; do { b = s.charCodeAt(i++) - 63; v |= (b & 31) << d; d += 5; } while (b >= 32); return v & 1 ? ~(v >> 1) : v >> 1; };
  while (i < s.length) { la += n(); lo += n(); p.push([lo / 1e5, la / 1e5]); }
  return p;
}
const colecao = f => ({type:'FeatureCollection', features:f});
const ponto = (lon, lat, properties = {}) => ({type:'Feature', properties, geometry:{type:'Point', coordinates:[lon, lat]}});
const linha = coordinates => ({type:'Feature', properties:{}, geometry:{type:'LineString', coordinates}});

/* Um pedaço de rota em metros, com a distância acumulada. */
function traco(s) {
  const xs = [], ys = [], ds = [];
  for (const [lo, la] of descodificar(s)) {
    const x = lo * MX, y = la * MY, k = xs.length;
    const d = k ? Math.hypot(x - xs[k - 1], y - ys[k - 1]) : 0;
    if (k && !d) continue;
    xs.push(x); ys.push(y); ds.push(k ? ds[k - 1] + d : 0);
  }
  return {xs, ys, ds, fim:ds[ds.length - 1]};
}
function em(t, d) {
  d = limitar(d, 0, t.fim);
  let a = 0, b = t.ds.length - 1;
  while (b - a > 1) { const m = (a + b) >> 1; if (t.ds[m] <= d) a = m; else b = m; }
  const f = b > a ? (d - t.ds[a]) / (t.ds[b] - t.ds[a]) : 0;
  return [t.xs[a] + (t.xs[b] - t.xs[a]) * f, t.ys[a] + (t.ys[b] - t.ys[a]) * f];
}
/* O sítio do traço mais perto de (x, y) a menos de 700 m do alvo; em ruas repetidas ganha a passagem mais perto do alvo. */
function procurarNoTraco(t, x, y, alvo) {
  let melhor = null;
  for (let k = 0; k < t.xs.length - 1; k++) {
    if (t.ds[k + 1] < alvo - 700 || t.ds[k] > alvo + 700) continue;
    const ux = t.xs[k + 1] - t.xs[k], uy = t.ys[k + 1] - t.ys[k], c = t.ds[k + 1] - t.ds[k];
    const f = limitar(((x - t.xs[k]) * ux + (y - t.ys[k]) * uy) / (c * c), 0, 1);
    const longe = Math.hypot(t.xs[k] + ux * f - x, t.ys[k] + uy * f - y), p = t.ds[k] + c * f;
    if (Math.abs(p - alvo) > 700) continue;
    if (!melhor || longe < melhor.longe - 8 || (longe < melhor.longe + 8 && Math.abs(p - alvo) < Math.abs(melhor.p - alvo))) melhor = {longe, p};
  }
  return melhor;
}

/* ------------------------------------------------- movimento dos autocarros */

const PI2 = 2 * Math.PI;
const volta = a => a - PI2 * Math.round(a / PI2);          // ângulo entre -π e π
const alvoDe = c => limitar(c.d.pos + c.d.vel * limitar(agora() - c.d.hora, 0, 90), 0, c.t.fim);

function receber(lista) {
  const novos = new Map();
  for (const d of lista) {
    const c = carros.get(d.id) || {id:d.id, x:null, y:null, rumo:null, ox:0, oy:0};
    const mudou = !c.d || c.d.hora !== d.hora || c.d.rota !== d.rota || c.d.viagem !== d.viagem;
    c.d = d;
    if (mudou) {
      c.t = d.rota ? traco(d.rota) : null;
      if (c.t && !(c.t.fim > 0)) c.t = null;
      const x = c.x, y = c.y;
      if (c.t) {
        const alvo = alvoDe(c), s = x === null ? null : procurarNoTraco(c.t, x, y, alvo);
        c.p = s && s.longe <= 40 ? s.p : alvo;
        [c.x, c.y] = em(c.t, c.p);
      } else { c.x = d.lon * MX; c.y = d.lat * MY; c.rumo = null; }
      c.ox = c.oy = 0;
      if (x !== null && Math.hypot(x - c.x, y - c.y) <= 400) { c.ox = x - c.x; c.oy = y - c.y; }
      c.x += c.ox; c.y += c.oy;
    }
    novos.set(d.id, c);
  }
  for (const [id, c] of carros) if (!novos.has(id)) c.el?.remove();
  carros = novos;
  sujo = true;
}

function mover(c, dt, metade, salto) {
  let bx, by;
  if (c.t) {
    const alvo = alvoDe(c), falta = alvo - c.p;
    if (salto) c.p = alvo;
    else if (falta > 0) c.p = Math.min(alvo, c.p + limitar(c.d.vel + falta / 6, 0, 28) * dt);
    [bx, by] = em(c.t, c.p);
    const [x0, y0] = em(c.t, c.p - metade), [x1, y1] = em(c.t, c.p + metade);
    if (Math.hypot(x1 - x0, y1 - y0) > 1) {
      const r = Math.atan2(x1 - x0, y1 - y0);
      c.rumo = c.rumo === null || salto ? r : c.rumo + volta(r - c.rumo) * (1 - Math.exp(-dt / .35));
    }
  } else { bx = c.d.lon * MX; by = c.d.lat * MY; }
  const f = salto ? 0 : Math.exp(-dt / .27);               // some em cerca de 0,8 s
  c.ox *= f; c.oy *= f;
  c.x = bx + c.ox; c.y = by + c.oy;
}

const mpp = () => 78271.517 * Math.cos(41.55 * Math.PI / 180) / 2 ** mapa.getZoom();
function escalaBase() { const z = mapa.getZoom(); return Math.max(1.15, (z < 13 ? 20 : z < 15 ? 26 : 36) * mpp() / 12); }
const ehSeguido = c => !!App.seguir.dados && c.d.viagem === App.seguir.dados.v, oSeguido = () => [...carros.values()].find(ehSeguido);
function importa(c) {
  if (vista.tipo === 'linha') return c.d.linha === vista.id;
  if (vista.tipo === 'autocarro') return c.id === vista.id;
  if (vista.tipo === 'seguir') return ehSeguido(c);
  if (vista.tipo === 'paragem') return !dados?.passagens || dados.passagens.some(p => p.vivo && p.veiculo === c.id);
  return true;
}

let cena = [], antes = 0, sujo = true, arrumadas = 0;
function quadro(t) {
  requestAnimationFrame(quadro);
  const passo = t - antes;
  if (!pronto || document.hidden || passo < (calmo.matches && !sujo ? 1000 : 30)) return;
  antes = t; sujo = false;
  const salto = passo > 2000 || calmo.matches, dt = Math.min(passo / 1000, 2), base = escalaBase(), nova = [];
  for (const c of carros.values()) {
    const eleito = vista.tipo === 'autocarro' ? c.id === vista.id : vista.tipo === 'seguir' && ehSeguido(c);
    c.eleito = eleito; c.importa = importa(c);
    c.escala = base * (eleito ? 1.55 : c.importa ? 1 : .8);
    mover(c, dt, limitar(6 * c.escala, 6, 80), salto);
    c.lngLat = [c.x / MX, c.y / MY];
    if (c.t && c.rumo !== null) {
      const m = maplibregl.MercatorCoordinate.fromLngLat(c.lngLat);
      nova.push({x:m.x, y:m.y, rumo:c.rumo, escala:c.escala, apagado:c.importa ? 0 : .8});
    }
  }
  cena = nova;
  seguir(dt, t);
  mapa.triggerRepaint();
}

/* ------------------------------------------------------------ etiquetas */

const caixaEtiquetas = document.createElement('div');
caixaEtiquetas.id = 'etiquetas';
let premido = null;
caixaEtiquetas.addEventListener('pointerdown', e => { premido = [e.clientX, e.clientY]; });
caixaEtiquetas.addEventListener('click', e => {
  const b = e.target.closest('.etiqueta');
  if (!b) return;
  e.stopPropagation();
  if (e.detail && premido && Math.hypot(e.clientX - premido[0], e.clientY - premido[1]) > 6) return;   // foi arrastar o mapa
  ir('autocarro', b.dataset.id);
});

function textoEtiqueta(c) {
  if (!c.eleito || !dados?.paragens || dados.viagem !== c.d.viagem) return '';
  const p = dados.paragens.find(p => !p.passou && !p.saltada && p.hora !== null && p.hora > agora() - 20);
  if (!p) return '';
  const nome = paragens.get(p.id)?.nome || 'paragem', s = p.hora - agora();
  return s < 60 ? `a chegar a ${nome}` : `${nome} em ${Math.floor(s / 60)} min`;
}
function porEtiquetas() {
  if (!pronto) return;
  const {clientWidth:L, clientHeight:A} = mapa.getContainer(), m = mpp(), seno = Math.sin(mapa.getPitch() * Math.PI / 180);
  const arrumar = performance.now() - arrumadas > 400, visiveis = [];
  for (const c of carros.values()) {
    if (!c.lngLat) continue;
    if (!c.el) {
      const b = c.el = document.createElement('button');
      b.type = 'button'; b.dataset.id = c.id; b.tabIndex = -1;           // no teclado, chega-se aos autocarros pelo painel
      b.append(document.createElement('b'), document.createElement('i'));
      caixaEtiquetas.append(b);
    }
    const p = mapa.project(c.lngLat);
    c.ecra = p;
    const fora = p.x < -60 || p.y < -20 || p.x > L + 60 || p.y > A + 60;
    if (c.el.hidden !== fora) c.el.hidden = fora;
    if (fora) continue;
    const sobe = c.t ? 3.2 * c.escala / m * seno + 9 * (1 - seno) * (c.escala / m) * .3 + 7 : 12;
    if (arrumar || !c.largura) {
      const num = linhas.get(c.d.linha)?.num || '?', resto = textoEtiqueta(c), chave = num + '|' + resto;
      if (c.texto !== chave) {
        c.texto = chave;
        c.el.firstChild.textContent = num;
        c.el.querySelector('span')?.remove();
        if (resto) { const s = document.createElement('span'); s.textContent = resto; c.el.append(s); }
        c.el.setAttribute('aria-label', `Autocarro da linha ${num} para ${c.d.destino}`);
      }
      const classe = 'etiqueta' + (c.eleito ? ' eleita' : '') + (c.t ? '' : ' solta') + (agora() - c.d.hora > 120 ? ' velha' : '') + (c.importa === false ? ' apagada' : '') + (c.tapada ? ' tapada' : '');
      if (c.el.className !== classe) c.el.className = classe;
      c.largura = c.el.offsetWidth; c.altura = c.el.offsetHeight;
    }
    c.ex = p.x - c.largura / 2; c.ey = p.y - sobe - c.altura;
    c.el.style.transform = `translate(${c.ex.toFixed(1)}px,${c.ey.toFixed(1)}px)`;
    visiveis.push(c);
  }
  if (!arrumar) return;
  arrumadas = performance.now();
  const postas = [];
  visiveis.sort((a, b) => b.eleito - a.eleito || b.importa - a.importa || (a.id < b.id ? -1 : 1));
  for (const c of visiveis) {
    c.tapada = !c.eleito && postas.some(o => c.ex < o.ex + o.largura + 2 && o.ex < c.ex + c.largura + 2 && c.ey < o.ey + o.altura + 2 && o.ey < c.ey + c.altura + 2);
    if (!c.tapada) postas.push(c);
    c.el.classList.toggle('tapada', c.tapada);
  }
}

/* ----------------------------------------------------------------- mapa */

const VAZIO = colecao([]);
const fontes = {malha:VAZIO, rota:VAZIO, paragens:VAZIO, 'paragens-rota':VAZIO, escolhida:VAZIO, gps:VAZIO, eu:VAZIO};
function porFonte(nome, valor) { if (valor) fontes[nome] = valor; mapa?.getSource(nome)?.setData(fontes[nome]); }

function margens() {
  mapa.setPadding(pequeno.matches ? {left:0, top:54, right:0, bottom:Math.round(innerHeight * .44)} : {left:394, top:54, right:0, bottom:0});
}
function camadas() {
  for (const [id, data] of Object.entries(fontes)) if (!mapa.getSource(id)) mapa.addSource(id, {type:'geojson', data});
  for (const {antes, ...c} of camadasNossas(MAPA_ESCURO)) if (!mapa.getLayer(c.id)) mapa.addLayer(c, antes);
  if (!mapa.getLayer('autocarros')) {
    try { mapa.addLayer(camadaAutocarros(() => cena, MAPA_ESCURO), 'nomes-paragens'); } catch (e) { console.error(e); }
  }
  pronto = true;
  ajustarCamadas();
}
function ajustarCamadas() {
  if (!pronto || !mapa.getLayer('malha')) return;
  const foco = vista.tipo === 'linha' || vista.tipo === 'autocarro' || vista.tipo === 'seguir';
  mapa.setPaintProperty('malha', 'line-opacity', foco ? .12 : .55);
  for (const l of ['paragens', 'nomes-paragens']) mapa.setLayoutProperty(l, 'visibility', foco ? 'none' : 'visible');
  mapa.setLayoutProperty('predios', 'visibility', em3d ? 'visible' : 'none');
}
function criarMapa() {
  const c = document.createElement('canvas');
  try {
    if (!(c.getContext('webgl2') || c.getContext('webgl'))) throw new Error('sem WebGL');
    mapa = new maplibregl.Map({
      container:'mapa', style:estiloMapa(MAPA_ESCURO), center:CENTRO, zoom:pequeno.matches ? 14.6 : 15.2, pitch:em3d ? INCLINACAO : 0, bearing:em3d ? RUMO : 0,
      maxBounds:[[-8.75, 41.36], [-8.1, 41.75]], minZoom:10, maxZoom:20, maxPitch:75, pixelRatio:Math.min(devicePixelRatio || 1, 2),
      canvasContextAttributes:{antialias:true}, attributionControl:false
    });
  } catch (e) {
    console.warn(e);
    mapa = null;
    $('#mapa').hidden = true;
    $('#sem-mapa').textContent = 'O teu browser não consegue mostrar o mapa. A pesquisa e as horas de chegada funcionam na mesma.';
    $('#sem-mapa').hidden = false;
    for (const b of ['#b-3d', '#b-norte']) $(b).hidden = true;
    return;
  }
  const credito = new maplibregl.AttributionControl({compact:true, customAttribution:'Percursos TUB e OSRM'});
  const porCredito = () => { if (mapa.hasControl(credito)) mapa.removeControl(credito); if (!pequeno.matches) mapa.addControl(credito, 'bottom-right'); };      // no telemóvel, os créditos são o texto #credito-mapa
  porCredito(); margens();
  pequeno.addEventListener('change', () => { porCredito(); margens(); });
  addEventListener('resize', margens);
  mapa.getCanvasContainer().append(caixaEtiquetas);
  mapa.on('style.load', camadas);
  mapa.on('render', porEtiquetas);
  mapa.on('rotate', () => { $('#b-norte svg').style.transform = `rotate(${-mapa.getBearing()}deg)`; });
  $('#b-norte svg').style.transform = `rotate(${-mapa.getBearing()}deg)`;
  mapa.on('click', tocar);
  mapa.on('mousemove', e => { if (!e.originalEvent.buttons) mapa.getCanvas().style.cursor = apanhar(e.point) ? 'pointer' : ''; });
  // A pessoa manda sempre na câmara.
  const mao = () => { pausa = performance.now() + 500; };
  for (const e of ['wheel', 'touchstart', 'touchmove', 'mousedown']) mapa.getCanvasContainer().addEventListener(e, mao, {passive:true, capture:true});
  mapa.getCanvasContainer().addEventListener('mousemove', e => { if (e.buttons) mao(); }, {passive:true, capture:true});
  mapa.on('dragstart', e => { if (e.originalEvent && camara) { camara.segue = false; $('#voltar').hidden = false; } });
  mapa.on('rotatestart', e => { if (e.originalEvent && camara) camara.roda = false; });
  requestAnimationFrame(quadro);
}

function apanhar(p) {
  let perto = null, d = 26;
  for (const c of carros.values()) {
    if (!c.ecra) continue;
    const x = Math.hypot(c.ecra.x - p.x, c.ecra.y - p.y);
    if (x < d) { d = x; perto = ['autocarro', c.id]; }
  }
  if (perto || !pronto) return perto;
  const ls = ['paragens', 'paragens-rota', 'escolhida'].filter(l => mapa.getLayer(l));
  d = 12.01;
  for (const f of mapa.queryRenderedFeatures([[p.x - 12, p.y - 12], [p.x + 12, p.y + 12]], {layers:ls})) {
    const q = mapa.project(f.geometry.coordinates), x = Math.hypot(q.x - p.x, q.y - p.y);
    if (x < d) { d = x; perto = ['paragem', f.properties.id]; }
  }
  return perto;
}
function tocar(e) { const a = apanhar(e.point); if (a) ir(...a); }

/* --------------------------------------------------------------- câmara */

let camara = null, pausa = 0;
const graus = r => r * 180 / Math.PI;
function voar(o, ms = 1500) {
  if (!mapa) return;
  if (!em3d) { o.pitch = 0; o.bearing = 0; }
  if (calmo.matches) mapa.jumpTo(o); else mapa.flyTo({...o, duration:ms, essential:true});
}
function enquadrar(pontos, o = {}) {
  if (!mapa || !pontos.length) return;
  const b = new maplibregl.LngLatBounds();
  pontos.forEach(p => b.extend(p));
  mapa.fitBounds(b, {padding:pequeno.matches ? {top:70, bottom:40, left:40, right:76} : 80, maxZoom:17, bearing:mapa.getBearing(), pitch:em3d ? o.pitch ?? mapa.getPitch() : 0,
    duration:calmo.matches ? 0 : 1200, essential:true});
}
function montar() {                                         // entra no autocarro escolhido
  const c = carros.get(vista.id);
  if (!mapa || !c) return;
  $('#voltar').hidden = true;
  const centro = [c.x / MX, c.y / MY];
  voar({center:centro, zoom:Math.max(mapa.getZoom(), 17.4), pitch:64, bearing:c.rumo === null ? mapa.getBearing() : graus(c.rumo)});
  camara = {id:c.id, segue:true, roda:true, x:c.x, y:c.y, desde:performance.now() + (calmo.matches ? 0 : 1550), solta:true};
}
function seguir(dt, t) {
  if (!camara || !camara.segue || t < camara.desde || t < pausa) { if (camara) camara.solta = true; return; }
  const c = carros.get(camara.id);
  if (!c) return;
  if (camara.solta) { const m = mapa.getCenter(); camara.x = m.lng * MX; camara.y = m.lat * MY; camara.solta = false; }
  const k = calmo.matches ? 1 : 1 - Math.exp(-dt / .3), g = calmo.matches ? 1 : 1 - Math.exp(-dt / 1.6);
  camara.x += (c.x - camara.x) * k; camara.y += (c.y - camara.y) * k;
  const o = {center:[camara.x / MX, camara.y / MY]};
  if (camara.roda && em3d && c.rumo !== null) {
    const r = mapa.getBearing() * Math.PI / 180;
    o.bearing = graus(r + volta(c.rumo - r) * g);
  }
  mapa.jumpTo(o);
}

/* --------------------------------------------------------------- vistas */

const ir = (tipo, id) => { const h = tipo === 'inicio' ? '#' : `#${tipo}/${encodeURIComponent(id)}`; if (location.hash === h) abrir(); else location.hash = h; };
function lerEndereco() {
  if (location.hash === '#seguir') return {tipo:'seguir', id:'seguir'};
  const m = /^#(paragem|linha|autocarro)\/(.+)$/.exec(location.hash);
  if (!m) return {tipo:'inicio'};
  try { return {tipo:m[1], id:decodeURIComponent(m[2])}; } catch { return {tipo:'inicio'}; }
}
addEventListener('hashchange', () => { $('#caixa').value = ''; abrir(); });

/* refazer: a mesma vista outra vez, sem mexer na câmara (mudaram os percursos). */
async function abrir(refazer) {
  if (!primeira) return;
  refazer = refazer === true;
  if (!refazer) {
    vista = lerEndereco(); dados = null; sentido = 0; camara = null;
    $('#voltar').hidden = true;
    $('#conteudo').scrollTop = 0;
    folha(false);
    for (const f of ['rota', 'paragens-rota', 'escolhida', 'gps']) porFonte(f, VAZIO);
  }
  erroVista = '';
  sujo = true;
  ajustarCamadas();
  const p = vista.tipo === 'paragem' && paragens.get(vista.id);
  if (p && !refazer) {
    porFonte('escolhida', colecao([ponto(p.lon, p.lat, {id:p.id, nome:p.nome})]));
    voar({center:[p.lon, p.lat], zoom:Math.max(mapa?.getZoom() || 0, 16.5)}, 1200);
  }
  if (vista.tipo === 'autocarro' && !refazer) montar();
  mostrar();
  await atualizarVista(!refazer);
}

async function atualizarVista(nova = false) {
  const {tipo, id} = vista, meu = ++pedidoVista;
  if (tipo === 'inicio' || (tipo === 'linha' && dados && !nova && dados.desenho === desenho)) return;
  if (tipo === 'seguir') return verSeguido(nova, meu);
  const c = carros.get(id);
  if (tipo === 'autocarro' && !c) { mostrar(); return; }
  try {
    const r = await api(tipo === 'autocarro' ? 'viagem/' + encodeURIComponent(c.d.viagem) : `${tipo}/${encodeURIComponent(id)}`);
    if (meu !== pedidoVista || vista.id !== id || vista.tipo !== tipo) return;          // a pessoa já saiu daqui
    dados = r; erroVista = ''; dados.desenho = desenho;
    if (tipo === 'autocarro') {
      dados.viagem = c.d.viagem;
      desenharRota(r.tracado, r.paragens.map(p => p.id));
      porFonte('gps', colecao([ponto(c.d.lon, c.d.lat)]));
    } else if (tipo === 'linha') {
      sentido = Math.min(sentido, r.sentidos.length - 1);
      desenharSentido(nova);
    } else if (nova) {
      const p = paragens.get(id), v = r.passagens.find(x => x.vivo && carros.has(x.veiculo));
      if (p && v) { const k = carros.get(v.veiculo); enquadrar([[p.lon, p.lat], [k.x / MX, k.y / MY]]); }
    }
  } catch (e) {
    if (meu !== pedidoVista) return;
    if (!(e instanceof Falha)) console.error(e);
    erroVista = e.codigo === 404 ? {paragem:'Esta paragem não existe no horário atual.', linha:'Esta linha não existe no horário atual.'}[tipo] || 'Esta viagem não está no horário.'
      : e instanceof Falha ? e.message : 'Ocorreu um erro inesperado na página.';
  }
  sujo = true;
  mostrar();
}
/* O autocarro seguido: percurso, a paragem da pessoa e a câmara com os dois. */
let enquadrado = '';
async function verSeguido(nova, meu) {
  const S = App.seguir, g = S.dados;
  if (nova) enquadrado = '';
  if (g && (nova || !S.viagem)) await S.ver(true);
  if (meu !== pedidoVista || vista.tipo !== 'seguir') return;
  desenharSeguido(); sujo = true; mostrar();
}
function desenharSeguido() {
  const S = App.seguir, g = S.dados;
  dados = S.viagem && g ? {...S.viagem, viagem:g.v, desenho} : null;
  if (!g || !dados) { for (const f of ['rota', 'paragens-rota', 'escolhida', 'gps']) porFonte(f, VAZIO); return; }
  desenharRota(dados.tracado, dados.paragens.map(p => p.id));
  const a = S.alvo(), p = a && paragens.get(a.p), c = oSeguido();
  porFonte('escolhida', p ? colecao([ponto(p.lon, p.lat, {id:p.id, nome:p.nome})]) : VAZIO);
  const chave = `${g.v} ${a?.p} ${!!c}`;                     // volta a enquadrar só quando muda o que há para ver
  if (chave === enquadrado) return;
  enquadrado = chave;
  const ver = [p && [p.lon, p.lat], c && [c.x / MX, c.y / MY]].filter(Boolean);
  enquadrar(ver.length ? ver : fontes.rota.features[0].geometry.coordinates, {pitch:42});
}
document.addEventListener('seguir', () => { if (primeira && vista.tipo === 'seguir') { desenharSeguido(); sujo = true; } mostrar(); });
function desenharRota(codigo, ids) {
  porFonte('rota', colecao([linha(descodificar(codigo))]));
  porFonte('paragens-rota', colecao(ids.map(i => paragens.get(i)).filter(Boolean).map(p => ponto(p.lon, p.lat, {id:p.id, nome:p.nome}))));
}
function desenharSentido(enquadra) {
  const s = dados.sentidos[sentido];
  if (!s) return;
  desenharRota(s.tracado, s.paragens);
  if (enquadra) enquadrar(fontes.rota.features[0].geometry.coordinates, {pitch:42});
}

/* --------------------------------------------------------------- textos */

const HORA = new Intl.DateTimeFormat(Idioma.local, {hour:'2-digit', minute:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'});
const relogio = s => HORA.format(new Date(s * 1000));
const plural = (n, um, muitos) => `${n} ${n === 1 ? um : muitos}`;
const autocarros = n => plural(n, 'autocarro', 'autocarros');
/* Devolve HTML: vermelho quando vai atrasado, verde quando vai adiantado. */
function atrasoTexto(a) { return Math.abs(a) <= 120 ? 'à hora' : `<span class="${a > 0 ? 'tarde' : 'cedo'}">${Math.round(Math.abs(a) / 60)} min ${a > 0 ? 'atrasado' : 'adiantado'}</span>`; }
/* O atraso habitual, pelas passagens registadas nos últimos 60 dias. É um costume, não uma previsão ao vivo. */
const costuma = h => `costuma passar ${atrasoTexto(h.atraso)}${h.a_esta_hora ? ' a esta hora' : ''}`;
function haQuanto(s) { s = Math.max(0, Math.round(s)); return s < 90 ? `${s} s` : `${Math.round(s / 60)} min`; }
const distancia = m => m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1).replace('.', ',')} km`;
const num = (id, g = '') => `<span class="num${g}">${esc(linhas.get(id)?.num || '?')}</span>`;
const ligacao = (tipo, id) => `href="#${tipo}/${esc(encodeURIComponent(id))}" data-k="${tipo}-${esc(id)}"`;

function itemParagem(p, extra = '') {
  const ls = p.linhas.map(l => linhas.get(l)?.num).filter(Boolean), para = p.destinos.length ? `para ${p.destinos.join(', ')}` : 'só chegadas';
  return `<li><a class="item" ${ligacao('paragem', p.id)}><span class="ponto"></span><span>${esc(p.nome)}<small>${esc(para)}</small><small>${esc((ls.length > 1 ? 'Linhas ' : 'Linha ') + ls.slice(0, 9).join(', ') + (ls.length > 9 ? '…' : ''))}</small></span>${extra && `<em>${esc(extra)}</em>`}</a></li>`;
}
function itemLinha(l, n) { return `<li><a class="item" ${ligacao('linha', l.id)}>${num(l.id)}<span>${esc(l.nome)}</span>${n ? `<em>${autocarros(n)}</em>` : ''}</a></li>`; }
const lista = (itens, classe = 'lista') => `<ul class="${classe}">${itens.join('')}</ul>`;

function porLinha() { const n = new Map(); for (const c of carros.values()) n.set(c.d.linha, (n.get(c.d.linha) || 0) + 1); return n; }

function vistaInicio() {
  const n = porLinha(), ativas = [...linhas.values()].filter(l => n.has(l.id)), paradas = [...linhas.values()].filter(l => !n.has(l.id));
  const fav = favoritas.map(i => paragens.get(i)).filter(Boolean);
  let h = '<nav class="atalhos" aria-label="Atalhos"><a href="caminho.html">Como chegar</a><a href="proximo.html">Próximo autocarro</a></nav>' + cartaoProxima() + `<p class="circular${aoVivo && carros.size ? '' : ' parado'}"><b>${carros.size}</b> ${carros.size === 1 ? 'autocarro' : 'autocarros'} a circular</p>`;
  h += '<h3>As tuas paragens</h3>' + (fav.length ? lista(fav.map(p => itemParagem(p))) : '<p class="nota">Abre uma paragem e toca em «Guardar» para a teres sempre aqui.</p>');
  if (eu) {
    h += '<h3>Perto de ti</h3>';
    const perto = [...paragens.values()].map(p => [Math.hypot((p.lon - eu.lon) * MX, (p.lat - eu.lat) * MY), p]).sort((a, b) => a[0] - b[0]).slice(1, 6);
    h += perto[0]?.[0] > 20000 ? '<p class="nota">Estás longe de Braga: não há paragens por perto.</p>' : lista(perto.map(([d, p]) => itemParagem(p, distancia(d))));
    h += '<p class="nota"><a href="perto.html">Ver também postos de venda e agentes</a></p>';
  }
  if (ativas.length) h += '<h3>Linhas com autocarros agora</h3>' + lista(ativas.map(l => itemLinha(l, n.get(l.id))));
  if (paradas.length) h += `<details data-k="paradas"><summary>Linhas sem autocarros agora (${paradas.length})</summary>${lista(paradas.map(l => itemLinha(l)))}</details>`;
  return h;
}

/* A paragem mais perto, sempre à vista no início: muda sozinha quando a pessoa anda. */
function maisPerto() {
  let melhor = null, d = 5000;
  if (eu) for (const p of paragens.values()) { const x = p.destinos.length ? Math.hypot((p.lon - eu.lon) * MX, (p.lat - eu.lat) * MY) : Infinity; if (x < d) { d = x; melhor = p; } }
  return melhor && {p:melhor, d};
}
async function verProxima() {
  const m = maisPerto();
  if (m?.p.id !== proxima) { proxima = m?.p.id || null; proximaDados = null; proximaVista = -1e9; }
  if (!proxima || vista.tipo !== 'inicio' || performance.now() - proximaVista < 20000) return;
  proximaVista = performance.now();
  const id = proxima;
  try { const r = await api('paragem/' + encodeURIComponent(id)); if (id === proxima) { proximaDados = r; mostrar(); } } catch { if (id === proxima) proximaVista = -1e9; }
}
function cartaoProxima() {
  if (!eu) return `<section class="proxima"><h3>A paragem mais próxima de ti</h3>${erroEu ? `<p>${esc(erroEu)}</p>` : '<p>Usa a tua posição para veres logo os próximos autocarros.</p>'}<button type="button" class="botao" data-acao="perto" data-k="perto">Usar a minha posição</button></section>`;
  const m = maisPerto();
  if (!m) return '<section class="proxima"><h3>A paragem mais próxima de ti</h3><p>Estás longe de Braga: não há paragens por perto.</p></section>';
  const ps = m.p.id === proxima && proximaDados ? proximaDados.passagens.filter(x => x.hora > agora() - 30).slice(0, 3) : null;
  return `<section class="proxima"><h3>A paragem mais próxima de ti</h3><a class="item" ${ligacao('paragem', m.p.id)}><span><b translate="no">${esc(m.p.nome)}</b><small>${esc(m.p.destinos.length ? `para ${m.p.destinos.join(', ')}` : '')}</small></span><em>${distancia(m.d)}</em></a>${ps ? notaDesvio(proximaDados.desvio) + lista(ps.length ? ps.map(x => linhaChegada(x, m.p.id)) : ['<li class="vazio">Não há autocarros nos próximos 90 minutos.</li>'], 'letreiro') : '<p>A ver os próximos autocarros…</p>'}</section>`;
}

/* Quando o GPS mostra que os autocarros deixaram de passar aqui (obras, ruas cortadas). */
function notaDesvio(d) {
  if (!d) return '';
  const l = d.linhas.map(esc).join(', '), perto = d.perto.map(([id, m, ls]) => `<a ${ligacao('paragem', id)}><span translate="no">${esc(paragens.get(id)?.nome || id)}</span></a> (${distancia(m)}, <span>${ls.length > 1 ? 'linhas' : 'linha'} ${ls.map(esc).join(', ')}</span>)`).join(', ');
  return `<div class="desvio" role="note"><b>${d.todas ? 'Os autocarros não estão a passar nesta paragem' : 'Há linhas que não estão a passar nesta paragem'}</b><p>${d.todas ? '' : `<span>${d.linhas.length > 1 ? 'linhas' : 'linha'} ${l}</span>. `}<span>Pelo GPS dos últimos dias, fazem um desvio a cerca de ${distancia(d.metros)} daqui. Confirma com a TUB.</span></p>${perto ? `<p><span>Onde ainda passam, aqui perto:</span> ${perto}</p>` : ''}</div>`;
}
function linhaChegada(p, paragem) {
  const falta = p.hora - agora(), previsto = relogio(p.horario);
  let tempo, nota, classe = '';
  if (p.suprimida) { tempo = 'Não passa'; nota = `estava previsto às ${previsto}`; classe = ' nao'; }
  else if (p.desvio) { tempo = 'Desvio'; nota = 'não tem passado nesta paragem'; classe = ' nao'; }
  else if (!p.vivo) { tempo = relogio(p.hora); nota = 'só horário, ainda sem GPS' + (p.habitual ? `</small><small>${costuma(p.habitual)}` : ''); classe = ' horario'; }
  else { tempo = falta < 60 ? 'A chegar' : falta < 3600 ? `${Math.floor(falta / 60)} min` : relogio(p.hora); nota = `em tempo real, ${atrasoTexto(p.hora - p.horario)}`; }
  const carro = p.vivo && p.veiculo && carros.has(p.veiculo);
  const seguir = p.suprimida || p.desvio ? '' : App.seguir.botao({v:p.viagem, l:p.linha, num:linhas.get(p.linha)?.num || '?', d:p.destino, p:paragem, nome:paragens.get(paragem)?.nome || paragem, h:p.horario});
  return `<li${seguir ? ' class="com-botao"' : ''}><a class="item${classe}" href="#${carro ? 'autocarro/' + esc(encodeURIComponent(p.veiculo)) : 'linha/' + esc(encodeURIComponent(p.linha))}" data-k="v-${esc(p.viagem)}-${p.horario}">${num(p.linha)}<span>${esc(p.destino)}<small>${nota}</small></span><span class="falta">${tempo}</span></a>${seguir}</li>`;
}
function vistaParagem() {
  const p = paragens.get(vista.id);
  if (!p) return '<p class="nota">Esta paragem não existe no horário atual.</p>';
  const tem = favoritas.includes(p.id);
  let h = `<div class="topo"><div><h2>${esc(p.nome)}</h2><p>Paragem ${esc(p.id)}${p.destinos.length ? ' · para ' + esc(p.destinos.join(', ')) : ''}</p></div>
    <button type="button" class="botao" data-acao="guardar" data-k="guardar" aria-pressed="${tem}">${tem ? 'Guardada' : 'Guardar'}</button></div>
    <p class="ligacoes"><a href="avisos.html?paragem=${esc(encodeURIComponent(p.id))}">Avisar-me nesta paragem</a></p>`;
  if (!dados) return h + `<p class="nota">${esc(erroVista || 'A ver os próximos autocarros…')}</p>`;
  const ps = dados.passagens.filter(x => x.hora > agora() - 30), hab = dados.habitual;
  h += notaDesvio(dados.desvio);
  if (hab) h += `<p class="estado">${hab.a_esta_hora ? 'A esta hora, os' : 'Os'} autocarros costumam passar aqui <b>${atrasoTexto(hab.atraso).replace('atrasado', 'atrasados').replace('adiantado', 'adiantados')}</b></p>`;
  h += lista(ps.length ? ps.map(x => linhaChegada(x, p.id)) : [`<li class="vazio">${p.destinos.length ? 'Não há autocarros nos próximos 90 minutos.' : 'Aqui os autocarros só terminam a viagem. Ninguém entra nesta paragem.'}</li>`], 'letreiro');
  if (!dados.ao_vivo) h += '<p class="nota">Os dados ao vivo da TUB não estão disponíveis. Estas horas são só as do horário.</p>';
  if (erroVista) h += `<p class="nota">${esc(erroVista)}</p>`;
  return h;
}

function vistaLinha() {
  const l = linhas.get(vista.id);
  if (!l) return '<p class="nota">Esta linha não existe no horário atual.</p>';
  const n = porLinha().get(l.id) || 0;
  let h = `<div class="topo">${num(l.id, ' g')}<div><h2>${esc(l.nome)}</h2></div></div>
    <p class="circular${n ? '' : ' parado'} estado">${n ? `${autocarros(n)} na estrada agora` : 'Sem autocarros na estrada agora'}</p>`;
  h += `<p class="ligacoes"><a href="rotas.html?linha=${esc(encodeURIComponent(l.id))}">Horários e tarifas</a></p>`;
  if (!dados) return h + `<p class="nota">${esc(erroVista || 'A carregar o percurso…')}</p>`;
  const at = dados.atraso_hoje;
  if (at?.n >= 10) h += `<p class="nota">Hoje, em média: <b>${atrasoTexto(at.media).replace('atrasado', 'de atraso').replace('adiantado', 'de avanço')}</b></p>`;
  const botao = (s, i) => `<button type="button" class="botao" data-acao="sentido" data-i="${i}" data-k="sentido-${i}" aria-pressed="${i === sentido}">Para ${esc(s.destino)} <small>${s.inicio ? `desde ${esc(paragens.get(s.inicio)?.nome || s.inicio)} ` : ''}· ${s.hoje ? plural(s.hoje, 'viagem hoje', 'viagens hoje') : 'hoje não há'}</small></button>`;
  const bs = dados.sentidos.map(botao);
  h += `<div class="sentidos">${bs.slice(0, 2).join('')}</div>`;
  if (bs.length > 2) h += `<details data-k="sentidos"${sentido > 1 ? ' open' : ''}><summary>Outros destinos (${bs.length - 2})</summary><div class="sentidos">${bs.slice(2).join('')}</div></details>`;
  const s = dados.sentidos[sentido];
  if (s?.outros?.length) h += `<p class="nota">Algumas viagens neste sentido têm outro destino: ${s.outros.map(([d, n]) => `${esc(d)} (${n ? plural(n, 'viagem hoje', 'viagens hoje') : 'hoje não há'})`).join(', ')}.</p>`;
  if (s) h += '<h3>Paragens</h3>' + lista(s.paragens.map((i, k) => `<li><a class="item" href="#paragem/${esc(encodeURIComponent(i))}" data-k="p-${k}-${esc(i)}"><span class="ponto"></span><span>${esc(paragens.get(i)?.nome || i)}</span></a></li>`), 'percurso');
  return h;
}

function estadoCarro(c) { return ` · último GPS há ${haQuanto(agora() - c.d.hora)}`; }
function vistaAutocarro() {
  const c = carros.get(vista.id);
  if (!c) return '<h2>Autocarro sem sinal</h2><p class="nota">Este autocarro não está a enviar a posição. Pode ter acabado a viagem. Se voltar a aparecer, mostramo-lo aqui.</p>';
  let h = `<div class="topo"><a ${ligacao('linha', c.d.linha)} aria-label="Ver a linha ${esc(linhas.get(c.d.linha)?.num)}" style="text-decoration:none">${num(c.d.linha, ' g')}</a><div><h2>${esc(c.d.destino)}</h2><p>Autocarro ${esc(c.id)}</p></div></div>
    <p class="estado"><b>${c.d.atraso === null || !aoVivo ? 'Sem previsão de atraso' : atrasoTexto(c.d.atraso)}</b><span id="ha-gps"></span></p>`;
  if (!c.t) h += '<p class="nota">Está fora do percurso previsto, por isso mostramos só o ponto do GPS.</p>';
  if (!dados?.paragens) return h + `<p class="nota">${esc(erroVista || 'A carregar as paragens…')}</p>`;
  const ps = dados.paragens.map((p, k) => ({...p, k})).filter(p => !p.passou && (p.hora === null || p.hora > agora() - 30));
  if (dados.evento) h += `<div class="desvio" role="note"><b>${dados.evento.tipo === 'desvio' ? 'Fora da rua prevista' : 'Parado há mais tempo do que o costume'}</b><p><span>desde as ${relogio(dados.evento.inicio)}</span>${dados.evento.repetido ? ' · <span>desvio repetido nos últimos dias</span>' : ''}</p></div>`;
  if (!dados.vivo) h += '<p class="nota">Sem previsões ao vivo: estas horas são só as do horário.</p>';
  h += '<h3>Próximas paragens</h3>' + (ps.length ? lista(ps.map(p => {
    const falta = p.hora - agora();
    const tempo = p.saltada || dados.suprimida ? 'Não passa' : p.hora === null ? relogio(p.horario) : falta < 60 ? 'A chegar' : falta < 3600 ? `${Math.floor(falta / 60)} min` : relogio(p.hora);
    return `<li class="${p.saltada || dados.suprimida ? 'nao' : p.hora === null ? 'horario' : ''}"><a class="item" href="#paragem/${esc(encodeURIComponent(p.id))}" data-k="p-${p.k}"><span class="ponto"></span><span>${esc(paragens.get(p.id)?.nome || p.id)}${p.hora !== null && !p.saltada && !dados.suprimida ? `<small>horário ${relogio(p.horario)}, ${atrasoTexto(p.hora - p.horario)}</small>` : ''}${p.desvio && !p.passou ? '<small>Desvio: não tem passado aqui</small>' : ''}</span><time>${tempo}</time></a></li>`;
  }), 'percurso') : '<p class="nota">Já passou por todas as paragens.</p>');
  if (erroVista) h += `<p class="nota">${esc(erroVista)}</p>`;
  return h;
}

function vistaSeguir() {
  const S = App.seguir, g = S.dados;
  if (!g) return '<h2>Seguir um autocarro</h2><p class="nota">Não estás a seguir nenhum autocarro. Abre uma paragem e toca em «Seguir» ao lado do autocarro que queres apanhar.</p><p class="ligacoes"><a href="proximo.html">Próximo autocarro</a></p>';
  const [a, b, t] = S.textos(), s = S.situacao(), c = oSeguido(), n = S.seguinte, {hora, ...seg} = n || {};
  let h = `<div class="topo">${num(g.l, ' g')}<div><h2>${esc(g.d)}</h2><p>${c ? `Autocarro ${esc(c.id)}` : 'Ainda não aparece no mapa'}</p></div></div>
    <div class="seguido"><div><b>${a}</b><small>${b}</small></div>${t ? `<strong>${t}</strong>` : ''}</div>`;
  if (n) h += `<p><button type="button" class="botao principal" data-seguir="${esc(JSON.stringify(seg))}">Seguir o das ${relogio(hora)}</button></p>`;
  h += `<p class="botoes-seguir"><button type="button" class="botao" data-acao="entrei" data-k="entrei" aria-pressed="${!!g.dentro}">Já entrei</button>${c ? `<a class="botao" ${ligacao('autocarro', c.id)}>Ver de perto</a>` : ''}<button type="button" class="botao" data-seguir-parar>Deixar de seguir</button></p>`;
  if (!dados?.paragens) return h + (S.perdida ? '' : '<p class="nota">A carregar as paragens…</p>');
  if (s.k === undefined && s.estado !== 'escolher') return h;
  const alvo = S.alvo(), mesmoDia = Math.abs(dados.paragens[s.k ?? 0].horario - (alvo?.h ?? dados.paragens[0].horario)) < 21600;
  const ps = dados.paragens.map((p, k) => ({...p, k})).filter(p => !mesmoDia || !p.passou && (p.hora === null || p.hora > agora() - 30));
  if (!ps.length) return h;
  h += '<h3>Próximas paragens</h3>' + (g.dentro ? '<p class="nota">Toca em «Saio aqui» na paragem onde vais sair.</p>' : '');
  return h + lista(ps.map(p => {
    const falta = p.hora - agora(), meu = p.k === s.k;
    const tempo = p.saltada ? 'Não passa' : !mesmoDia || p.hora === null ? relogio(p.horario) : falta < 60 ? 'A chegar' : falta < 3600 ? `${Math.floor(falta / 60)} min` : relogio(p.hora);
    return `<li class="com-botao${meu ? ' minha' : ''}${p.saltada ? ' nao' : p.hora === null ? ' horario' : ''}"><a class="item" href="#paragem/${esc(encodeURIComponent(p.id))}"><span class="ponto"></span><span><span translate="no">${esc(paragens.get(p.id)?.nome || p.id)}</span>${meu ? `<small><b>${g.dentro ? 'Sais aqui' : 'A tua paragem'}</b></small>` : ''}</span><time>${tempo}</time></a>${g.dentro && !meu && !p.saltada ? `<button type="button" class="b-seguir" data-acao="saio" data-i="${p.k}">Saio aqui</button>` : ''}</li>`;
  }), 'percurso');
}

function resultados(texto) {
  const ps = limpar(texto).split(/\s+/).filter(Boolean), q = ps.join(' '), serve = x => ps.every(p => x.chave.includes(p));
  const ls = [...linhas.values()].filter(serve).sort((a, b) => (limpar(b.num) === q) - (limpar(a.num) === q) || (limpar(b.num).startsWith(q)) - (limpar(a.num).startsWith(q)));
  const ss = [...paragens.values()].filter(serve).sort((a, b) => (b.id === q) - (a.id === q) || b.chave.startsWith(q) - a.chave.startsWith(q) || a.nome.localeCompare(b.nome, 'pt'));
  if (!ls.length && !ss.length) return `<p class="nota">Nada encontrado para «${esc(texto.trim())}». Experimenta só parte do nome da paragem ou o número da linha.</p>`;
  const n = porLinha(), numero = /^\d/.test(q);
  const hl = ls.length ? '<h3>Linhas</h3>' + lista(ls.slice(0, numero ? 12 : 6).map(l => itemLinha(l, n.get(l.id)))) : '';
  const hs = ss.length ? '<h3>Paragens</h3>' + lista(ss.slice(0, 40).map(p => itemParagem(p, p.id))) + (ss.length > 40 ? `<p class="nota">Há mais ${ss.length - 40}. Escreve mais um pouco para afinar.</p>` : '') : '';
  return numero ? hl + hs : hs + hl;
}

/* --------------------------------------------------------------- painel */

let ultimoHtml = '', dedo = false, porMostrar = false;
function mostrar() {
  if (!primeira) return;
  if (dedo) { porMostrar = true; return; }                  // não trocar a lista debaixo do dedo
  porMostrar = false;
  const texto = $('#caixa').value, caixa = $('#conteudo');
  let h = texto.trim() ? resultados(texto) : (vista.tipo === 'inicio' ? '' : '<a class="volta" href="#" data-k="volta">Início</a>') +
    {inicio:vistaInicio, paragem:vistaParagem, linha:vistaLinha, autocarro:vistaAutocarro, seguir:vistaSeguir}[vista.tipo]();
  if (h !== ultimoHtml) {
    ultimoHtml = h;
    const foco = caixa.contains(document.activeElement) ? document.activeElement.closest('[data-k]')?.dataset.k : null;
    const abertos = new Map([...caixa.querySelectorAll('details[data-k]')].map(d => [d.dataset.k, d.open])), topo = caixa.scrollTop;
    caixa.innerHTML = h;
    for (const d of caixa.querySelectorAll('details[data-k]')) if (abertos.has(d.dataset.k)) d.open = abertos.get(d.dataset.k) || d.open;
    if (foco) { const e = caixa.querySelector(`[data-k="${CSS.escape(foco)}"]`); (e?.tagName === 'DETAILS' ? e.firstElementChild : e)?.focus({preventScroll:true}); }
    caixa.scrollTop = topo;
  }
  const c = vista.tipo === 'autocarro' && carros.get(vista.id), g = $('#ha-gps');
  if (c && g) g.textContent = estadoCarro(c);
  const t = {inicio:'', paragem:paragens.get(vista.id)?.nome, linha:linhas.get(vista.id) && 'Linha ' + linhas.get(vista.id).num, autocarro:c && 'Linha ' + linhas.get(c.d.linha)?.num}[vista.tipo];
  document.title = (t ? t + ' · ' : '') + Idioma.t('Onde anda o autocarro? Braga ao vivo');
}
addEventListener('pointerdown', e => { dedo = $('#conteudo').contains(e.target); }, true);
for (const e of ['pointerup', 'pointercancel']) addEventListener(e, () => { setTimeout(() => { dedo = false; if (porMostrar) mostrar(); }, 60); }, true);

$('#conteudo').addEventListener('click', e => {
  const b = e.target.closest('[data-acao]');
  if (!b) {
    const a = e.target.closest('a[href^="#"]');
    if (a && $('#caixa').value) { $('#caixa').value = ''; if (a.getAttribute('href') === location.hash) { e.preventDefault(); abrir(); } }
    return;
  }
  if (b.dataset.acao === 'perto') perto();
  if (b.dataset.acao === 'entrei') App.seguir.mudar({dentro:!App.seguir.dados?.dentro, fim:0});
  if (b.dataset.acao === 'saio') { const p = dados?.paragens?.[+b.dataset.i]; if (p) App.seguir.mudar({sai:{p:p.id, nome:paragens.get(p.id)?.nome || p.id, h:p.horario}, fim:0}); }
  if (b.dataset.acao === 'guardar') {
    favoritas = favoritas.includes(vista.id) ? favoritas.filter(i => i !== vista.id) : [...favoritas, vista.id];
    guardar('paragens', favoritas);
  }
  if (b.dataset.acao === 'sentido') { sentido = +b.dataset.i; desenharSentido(true); }
  mostrar();
});

/* pesquisa */
$('#caixa').addEventListener('input', () => { $('#conteudo').scrollTop = 0; mostrar(); });
$('#caixa').addEventListener('focus', () => { if (pequeno.matches) folha(true); });
$('#procura').addEventListener('submit', e => {
  e.preventDefault();
  if (!$('#caixa').value.trim()) return;
  mostrar();
  const a = $('#conteudo a.item');
  if (a) { $('#caixa').blur(); a.click(); }
});
addEventListener('keydown', e => {
  if ($('#info').open) return;
  if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && document.activeElement !== $('#caixa')) { e.preventDefault(); $('#caixa').focus(); }
  if (e.key === 'Escape') { $('#caixa').value = ''; $('#caixa').blur(); if (vista.tipo === 'inicio') { folha(false); mostrar(); } else ir('inicio'); }
});

/* folha de baixo, no telemóvel */
function folha(abre) { $('#painel').classList.toggle('aberto', abre); $('#pega').setAttribute('aria-expanded', abre); }
let arrasto = null;
$('#pega').addEventListener('pointerdown', e => { arrasto = {y:e.clientY, mexeu:false}; $('#pega').setPointerCapture(e.pointerId); });
$('#pega').addEventListener('pointermove', e => {
  if (!arrasto || arrasto.mexeu || Math.abs(e.clientY - arrasto.y) < 24) return;
  arrasto.mexeu = true; folha(e.clientY < arrasto.y);
});
$('#pega').addEventListener('click', () => { if (!arrasto?.mexeu) folha(!$('#painel').classList.contains('aberto')); arrasto = null; });

/* ---------------------------------------------------------------- barra */

let irParaMim = false;
function perto() {
  irParaMim = true;
  $('#caixa').value = '';
  if (vista.tipo !== 'inicio') ir('inicio');
  App.localizar();
  if (App.posicao) mexeu(App.posicao);
}
/* Chega aqui sempre que a pessoa se mexe. A câmara só vai atrás quando se carregou no botão. */
function mexeu(p) {
  eu = p; erroEu = App.erroPosicao;
  porFonte('eu', p ? colecao([ponto(p.lon, p.lat)]) : VAZIO);
  if (p && irParaMim && App.emBraga(p)) voar({center:[p.lon, p.lat], zoom:16.5});
  if (p) irParaMim = false;
  if (!primeira) return;
  mostrar(); verProxima();
}
function botao3d() { $('#b-3d').textContent = em3d ? '2D' : '3D'; }
$('#b-perto').addEventListener('click', perto);
$('#b-3d').addEventListener('click', () => {
  em3d = !em3d; guardar('modo', em3d ? '3d' : '2d'); botao3d(); ajustarCamadas();
  if (camara?.segue) montar();
  else mapa?.easeTo({pitch:em3d ? INCLINACAO : 0, bearing:em3d ? RUMO : 0, duration:calmo.matches ? 0 : 700, essential:true});
});
$('#b-norte').addEventListener('click', () => {
  if (camara) { camara.roda = false; camara.desde = performance.now() + 550; }
  mapa?.easeTo({bearing:0, duration:calmo.matches ? 0 : 500, essential:true});
});
$('#b-info').addEventListener('click', () => $('#info').showModal());
$('#info').addEventListener('click', e => { if (e.target === $('#info')) $('#info').close(); });
$('#voltar').addEventListener('click', montar);

function segundo() {
  $('#relogio').textContent = relogio(agora());
  $('#gps-tub').textContent = !primeira ? 'GPS da TUB' : aoVivo ? `GPS da TUB às ${relogio(feed)}` : 'GPS da TUB indisponível';
  if (!document.hidden) mostrar();
}

botao3d();
criarMapa();
App.aoMover(mexeu);
segundo();
setInterval(segundo, 1000);
ciclo();
})();
