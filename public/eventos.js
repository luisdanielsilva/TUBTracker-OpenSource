'use strict';
/* Eventos excecionais: desvios e paragens longas de mais, dia a dia. */
const q = new URLSearchParams(location.search), tipos = new Set(['desvio', 'paragem']);
let dias = [], dia = null, dados = null, sitios = null, quantos = 20;
const hm = s => relogio(s).slice(0, 5), dura = e => Math.max(1, Math.round((e.fim - e.inicio) / 60));
function item(e) {
  const desvio = e.tipo === 'desvio', fim = dados.agora - e.fim < 300;
  return `<li><a class="item" href="./#paragem/${esc(encodeURIComponent(e.paragem))}"><i class="bola ${desvio ? 'posto' : 'paragem'}"></i><span><span>Linha ${esc(e.linha)} para ${esc(e.destino)}</span>` +
    `<small><span>${desvio ? 'Fora da rua prevista' : 'Parado'}</span> <span>durante ${dura(e)} min</span>, <span>${fim ? 'e pode ainda durar' : `até às ${hm(e.fim)}`}</span></small>` +
    `<small><span>perto de</span> <span translate="no">${esc(nomeParagem(e.paragem))}</span>${desvio ? ` · <span>a ${e.metros} m da rua prevista</span>` : e.normal >= 60 ? ` · <span>o costume ali é até ${Math.round(e.normal / 60)} min</span>` : ''}</small>` +
    `<small><span>Autocarro ${esc(e.veiculo)}</span>${e.habitual ? ` · <span>desvio repetido: mais ${e.repetido} viagens</span>` : ''}</small></span><time>${hm(e.inicio)}</time></a></li>`;
}
function desenhar() {
  const l = $('#e-linha').value, todos = dados.eventos.filter(e => !l || e.linha === l), vis = todos.filter(e => tipos.has(e.tipo) && (!e.habitual || $('#e-habituais').checked));
  const conta = t => todos.filter(e => e.tipo === t && !e.habitual).length, n = conta('desvio'), p = conta('paragem'), r = todos.filter(e => e.habitual).length;
  document.querySelectorAll('[data-tipo]').forEach(b => b.setAttribute('aria-pressed', tipos.has(b.dataset.tipo)));
  $('#e-dia').textContent = data(dia, {weekday:'long', day:'numeric', month:'long', year:'numeric'});
  $('#e-antes').disabled = dias.indexOf(dia) <= 0; $('#e-depois').disabled = dias.indexOf(dia) >= dias.length - 1;
  $('#e-frase').innerHTML = `<span>${n} ${n === 1 ? 'desvio fora do normal' : 'desvios fora do normal'}</span> · <span>${p} ${p === 1 ? 'paragem longa de mais' : 'paragens longas de mais'}</span>${r ? ` · <span>${r} ${r === 1 ? 'desvio repetido' : 'desvios repetidos'}</span>` : ''}`;
  $('#e-lista').innerHTML = vis.slice(0, quantos).map(item).join('') || '<li><p class="nota">Nenhum evento para esta escolha.</p></li>';
  $('#e-mais').hidden = vis.length <= quantos;
  sitios.por('sitios', vis.map(e => pontoEm(e.lon, e.lat, {tipo:e.tipo === 'desvio' ? 'posto' : 'paragem', nome:`${e.linha} · ${hm(e.inicio)}`, id:e.paragem, coroa:'', grande:true, ordem:e.tipo === 'desvio' ? 2 : 1})));
}
const abrir = tentar(async d => {
  const r = await api('atrasos/eventos', {dia:d});
  dia = d; dados = r; quantos = 20;
  history.replaceState(null, '', '?' + new URLSearchParams({dia}));
  const antes = $('#e-linha').value, ls = [...new Set(r.eventos.map(e => e.linha))].sort((a, b) => a.localeCompare(b, 'pt', {numeric:true}));
  $('#e-linha').innerHTML = '<option value="">Todas</option>' + ls.map(x => `<option>${esc(x)}</option>`).join('');
  $('#e-linha').value = ls.includes(antes) ? antes : '';
  $('#fechadas').hidden = !r.desvios.length;
  $('#e-fechadas').innerHTML = r.desvios.map(x => `<li><a class="item" href="./#paragem/${esc(encodeURIComponent(x.paragem))}"><i class="bola posto"></i><span><span translate="no">${esc(nomeParagem(x.paragem))} (${esc(x.paragem)})</span><small><span>${x.linhas.length > 1 ? 'Linhas' : 'Linha'} ${x.linhas.map(esc).join(', ')}</span></small></span><em>${x.metros} m</em></a></li>`).join('');
  desenhar();
});
document.querySelectorAll('[data-tipo]').forEach(b => b.addEventListener('click', () => { const t = b.dataset.tipo; tipos.has(t) ? tipos.delete(t) : tipos.add(t); desenhar(); }));
for (const id of ['#e-linha', '#e-habituais']) $(id).addEventListener('change', () => dados && desenhar());
$('#e-mais').addEventListener('click', () => { quantos += 30; desenhar(); });
$('#e-antes').addEventListener('click', () => abrir(dias[dias.indexOf(dia) - 1]));
$('#e-depois').addEventListener('click', () => abrir(dias[dias.indexOf(dia) + 1]));
tentar(async () => {
  const [rede, ds] = await Promise.all([api('rede'), api('atrasos/dias')]);
  paragens = new Map(rede.paragens.map(p => [p[0], p[1]])); dias = ds.dias.map(d => d.dia);
  if (!dias.length) throw Error('Ainda não há dados para mostrar.');
  sitios = criarSitios(p => { location.href = './#paragem/' + encodeURIComponent(p.id); });
  await abrir(dias.includes(q.get('dia')) ? q.get('dia') : dias[dias.length - 1]);
})();
