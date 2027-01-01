'use strict';
/* O que as páginas de estatísticas têm em comum. Carrega-se antes do ficheiro de cada página. */
const $ = s => document.querySelector(s);
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
let paragens = new Map();                                // número da paragem -> nome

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
/* Vermelho quando está atrasado ou perde tempo, verde quando está adiantado ou ganha tempo. */
const cor = s => Math.abs(s) < 3 ? '' : s > 0 ? 'tarde' : 'cedo';
const pintar = (s, t) => cor(s) ? `<span class="${cor(s)}">${t}</span>` : t;
const sinal = s => s === null ? '–' : pintar(s, (Math.abs(s) < 3 ? '' : s > 0 ? '+' : '−') + min1(s) + ' min');
const falado = s => Math.abs(s) < 30 ? 'à hora certa' : pintar(s, simples(s));
const simples = s => Math.abs(s) < 30 ? 'à hora certa' : `${min1(s)} min ${s > 0 ? 'atrasado' : 'adiantado'}`;
const maiuscula = t => t[0].toUpperCase() + t.slice(1);
const pct = x => x === null ? '–' : Math.round(x * 100) + '%';
const HORA = new Intl.DateTimeFormat(Idioma.local, {hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'});
const relogio = s => HORA.format(new Date(s * 1000));
const data = (d, o = {day:'numeric', month:'short'}) => new Intl.DateTimeFormat(Idioma.local, {...o, timeZone:'UTC'}).format(new Date(d + 'T12:00:00Z'));
const nomeParagem = id => paragens.get(id) || 'Paragem ' + id;
const passagens = n => `${n.toLocaleString(Idioma.local)} ${n === 1 ? 'passagem' : 'passagens'}`;
const milhares = n => n.toLocaleString(Idioma.local);
/* De madrugada, o dia que começa ainda está quase vazio: serve o anterior. */
const diaCheio = dias => (dias.findLast(d => d.n >= 1000) || dias[dias.length - 1])?.dia;
const diaLocal = s => new Intl.DateTimeFormat('sv-SE', {timeZone:'Europe/Lisbon'}).format(new Date(s * 1000));
/* O último dia já acabado: um vencedor ou um resumo a meio do dia ainda mudava. Sem nenhum, serve o que houver. */
const diaAcabado = (dias, agora) => dias.findLast(d => d.n >= 1000 && d.dia < diaLocal(agora))?.dia || diaCheio(dias);
/* Com menos de metade das viagens vistas, as médias da linha dizem pouco. */
const poucoVista = x => x.previstas > 0 && x.vistas < x.previstas / 2;
const TIPO_DIA = {'dia útil':'de dia útil', 'sábado':'de sábado', 'domingo/feriado':'de domingo'};
const horarioTrocado = d => d.trocado ? `Neste dia a TUB circulou com o horário ${TIPO_DIA[d.tipo]}, e é assim que conta nas médias.` : '';
function periodoTexto(r) {
  const longa = {day:'numeric', month:'long', year:'numeric'};
  return r.periodo === 'dia' ? data(r.inicio, {weekday:'long', ...longa}) : r.periodo === 'mes' ? maiuscula(data(r.inicio, {month:'long', year:'numeric'}))
    : `${data(r.inicio, r.inicio.slice(0, 4) === r.fim.slice(0, 4) ? {day:'numeric', month:'long'} : longa)} a ${data(r.fim, longa)}`;
}
/* Quem está num lugar do ranking: nome e, se houver, a ligação para o detalhe. */
const QUEM = {
  linhas: x => [`Linha ${esc(x.id)} para ${esc(x.destino)}`, `atrasos?${new URLSearchParams({linha:x.id, sentido:x.sentido})}#onde`],
  veiculos: (x, r) => [`Autocarro ${esc(x.id)}`, r.periodo === 'dia' ? `atrasos?${new URLSearchParams({dia:r.inicio, veiculo:x.id})}#dia` : ''],
  paragens: x => [esc(nomeParagem(x.id)), `atrasos?${new URLSearchParams({paragem:x.id})}`],
  trocos: x => [`${esc(nomeParagem(x.de))} → ${esc(nomeParagem(x.para))}`, `trocos?${new URLSearchParams({de:x.de, para:x.para})}`]};
const duracao = m => m >= 60 ? `${(m / 60).toFixed(1).replace('.', ',')} h` : `${Math.round(m)} min`;

/* ---------------------------------------------------------- mapas planos */

const colecao = features => ({type:'FeatureCollection', features});
/* Polilinha codificada com n colunas de inteiros, cada linha a contar da anterior. */
function descodificar(s, n) {
  const saida = [], a = Array(n).fill(0); let i = 0;
  while (i < s.length) {
    for (let k = 0; k < n; k++) { let v = 0, d = 0, b; do { b = s.charCodeAt(i++) - 63; v |= (b & 31) << d; d += 5; } while (b >= 32); a[k] += v & 1 ? ~(v >> 1) : v >> 1; }
    saida.push([...a]);
  }
  return saida;
}
function mapaPlano(alvo, estilo) {
  const m = new maplibregl.Map({container:alvo, style:estilo, center:[-8.4265, 41.5503], zoom:13.4, maxBounds:[[-8.75, 41.36], [-8.1, 41.75]], minZoom:10, maxZoom:19,
    pitch:0, maxPitch:0, dragRotate:false, pitchWithRotate:false, touchPitch:false, cooperativeGestures:true, attributionControl:{compact:true, customAttribution:'Percursos TUB e OSRM'},
    locale:{'CooperativeGesturesHandler.WindowsHelpText':'Usa Ctrl + roda para aproximar o mapa', 'CooperativeGesturesHandler.MacHelpText':'Usa ⌘ + roda para aproximar o mapa', 'CooperativeGesturesHandler.MobileHelpText':'Usa dois dedos para mover o mapa'}});
  m.touchZoomRotate.disableRotation();
  m.addControl(new maplibregl.NavigationControl({showCompass:false}), 'top-right');
  return m;
}
