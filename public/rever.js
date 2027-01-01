'use strict';
/* Página /rever: todos os autocarros de um dia a andar no mapa, com a cor do atraso. */
(() => {
const INTERVALO = 50;                                    // ms entre desenhos: chega para parecer contínuo e poupa a bateria
let mapa = null, pronto = false, dias = [], dia = null, viagens = [], agora = 0, fim = 1, aAndar = false, antes = 0, desenhado = 0, eleito = null, pedido = 0;
const relogio = s => `${String(Math.floor(s / 3600) % 24).padStart(2, '0')}:${String(Math.floor(s / 60) % 60).padStart(2, '0')}`;
const classe = a => a === null ? 5 : a < -120 ? 0 : a <= 120 ? 1 : a <= 300 ? 2 : a <= 600 ? 3 : 4;

/* O último elemento de l com tempo <= t, procurando a partir de onde ficou da última vez. */
function ate(l, t, k) {
  if (k >= l.length || l[k][0] > t) k = 0;
  while (k + 1 < l.length && l[k + 1][0] <= t) k++;
  return l[k][0] <= t ? k : -1;
}
function posicoes(t) {
  const saida = [];
  for (const v of viagens) {
    if (t < v.de || t > v.ate) continue;
    const p = v.pedacos.find(p => p[0][0] <= t && t <= p[p.length - 1][0]);
    if (!p) continue;
    const k = p.k = Math.max(0, ate(p, t, p.k || 0)), a = p[k], b = p[Math.min(k + 1, p.length - 1)], f = b[0] > a[0] ? (t - a[0]) / (b[0] - a[0]) : 0;
    const j = v.atrasos.length ? ate(v.atrasos, t, v.j || 0) : -1;
    v.j = Math.max(0, j);
    saida.push({v, lon:(a[2] + (b[2] - a[2]) * f) / 1e5, lat:(a[1] + (b[1] - a[1]) * f) / 1e5, atraso:j < 0 ? null : v.atrasos[j][1]});
  }
  return saida;
}
function desenhar() {
  const l = posicoes(agora), com = l.filter(x => x.atraso !== null);
  $('#v-hora').textContent = relogio(agora); $('#v-tempo').value = agora; $('#v-tempo').setAttribute('aria-valuetext', relogio(agora));
  const media = com.length ? com.reduce((s, x) => s + x.atraso, 0) / com.length : null, maus = com.filter(x => x.atraso > 300).length;
  $('#v-frase').innerHTML = !l.length ? 'Nenhum autocarro visto a esta hora.' : `${l.length} ${l.length === 1 ? 'autocarro' : 'autocarros'}` + (media === null ? '.' : `, em média ${falado(media)}. ${maus} com mais de 5 min de atraso.`);
  if (pronto) mapa.getSource('autocarros').setData(colecao(l.map(x => ({type:'Feature', properties:{c:classe(x.atraso), linha:x.v.linha, n:x.v.n, eleito:x.v.n === eleito}, geometry:{type:'Point', coordinates:[x.lon, x.lat]}}))));
  ficha(l);
}
function ficha(l) {
  const v = eleito === null ? null : viagens[eleito], x = v && l.find(x => x.v === v), f = $('#t-ficha');
  f.hidden = !v;
  const html = v ? `<h3>Linha ${esc(v.linha)} para ${esc(v.destino)}</h3><p>Autocarro ${esc(v.veiculo)}, visto das ${relogio(v.de)} às ${relogio(v.ate)}. ${!x ? 'A esta hora não está a fazer esta viagem.' : x.atraso === null ? 'Ainda sem atraso medido.' : `Agora: ${falado(x.atraso)}.`}</p>` : '';
  if (f.dataset.html !== html) { f.dataset.html = html; f.innerHTML = html; }
}
function quadro(t) {
  if (!aAndar) return;
  agora = Math.min(fim, agora + Math.min(t - antes, 250) / 1000 * +$('#v-vel').value); antes = t;
  if (t - desenhado >= INTERVALO) { desenhado = t; desenhar(); }
  if (agora >= fim) { parar(); desenhar(); return; }
  requestAnimationFrame(quadro);
}
function parar() { aAndar = false; $('#v-play').textContent = 'Ver'; }
function andar() {
  if (!viagens.length) return;
  if (agora >= fim) agora = +$('#v-tempo').min;
  aAndar = true; antes = performance.now(); $('#v-play').textContent = 'Parar';
  requestAnimationFrame(quadro);
}
const abrir = tentar(async (d, hora) => {
  const meu = ++pedido;
  parar(); $('#v-frase').textContent = 'A carregar o dia…';
  const [r, resumo] = await Promise.all([api('atrasos/filme', {dia:d}), api('atrasos/dia', {dia:d})]);
  if (meu !== pedido) return;
  dia = d; eleito = null;
  viagens = r.viagens.map((v, n) => { const pedacos = v.pedacos.map(p => descodificar(p, 3)); return {...v, n, pedacos, atrasos:descodificar(v.atrasos, 2), de:pedacos[0][0][0], ate:pedacos[pedacos.length - 1].at(-1)[0]}; });
  $('#v-dia').textContent = maiuscula(data(d, {weekday:'long', day:'numeric', month:'long', year:'numeric'}));
  $('#v-antes').disabled = !dias.some(x => x.dia < d); $('#v-depois').disabled = !dias.some(x => x.dia > d);
  $('#v-tipo').hidden = !resumo.trocado; $('#v-tipo').textContent = horarioTrocado(resumo);
  history.replaceState(null, '', '?' + new URLSearchParams({dia:d}));
  if (!viagens.length) { $('#v-frase').textContent = 'Não há registos neste dia.'; return; }
  const inicio = viagens.reduce((m, v) => Math.min(m, v.de), Infinity); fim = viagens.reduce((m, v) => Math.max(m, v.ate), 0);
  $('#v-tempo').min = inicio; $('#v-tempo').max = fim;
  agora = Math.min(Math.max(hora ?? 7 * 3600, inicio), fim);
  desenhar();
});
function criarMapa() {
  try { mapa = mapaPlano('mapa-trocos', estiloFilme()); } catch {
    mapa = null;
    $('#mapa-trocos').innerHTML = '<p class="nota" style="padding:16px;color:#1f2c47">O teu browser não consegue mostrar o mapa.</p>';
    return;
  }
  mapa.on('load', () => { pronto = true; if (viagens.length) desenhar(); });
  const perto = p => pronto ? mapa.queryRenderedFeatures([[p.x - 10, p.y - 10], [p.x + 10, p.y + 10]], {layers:['autocarros']})[0] : null;
  mapa.on('click', e => { const f = perto(e.point); eleito = f ? f.properties.n : null; if (viagens.length) desenhar(); });
  mapa.on('mousemove', e => { mapa.getCanvas().style.cursor = perto(e.point) ? 'pointer' : ''; });
}
$('#v-play').addEventListener('click', () => aAndar ? parar() : andar());
$('#v-tempo').addEventListener('input', e => { agora = +e.target.value; if (viagens.length) desenhar(); });
$('#v-antes').addEventListener('click', () => abrir(dias.filter(x => x.dia < dia).pop().dia, agora));
$('#v-depois').addEventListener('click', () => abrir(dias.find(x => x.dia > dia).dia, agora));
document.addEventListener('visibilitychange', () => { if (document.hidden && aAndar) parar(); });
tentar(async () => {
  criarMapa();
  const ds = await api('atrasos/dias'), q = new URLSearchParams(location.search).get('dia');
  dias = ds.dias;
  if (!dias.length) throw Error('Ainda não há dados para mostrar.');
  await abrir(dias.some(x => x.dia === q) ? q : diaAcabado(dias, ds.agora));
})();
})();
