'use strict';
/* De um sítio a outro. O telemóvel escolhe as paragens à volta da partida e do destino; o servidor encontra os autocarros. */
const EU = {tipo:'eu', nome:'A minha posição'}, lados = {de:null, para:null}, hm = s => relogio(s).slice(0, 5);
let sitios = null, resposta = null, escolhido = 0, espera = 0, pedido = 0;
const onde = s => s && (s.tipo === 'eu' ? App.posicao : s);
const minutos = s => Math.max(1, Math.round(s / 60)), tempo = s => { const m = minutos(s); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')}`; };
function estado(t) { $('#c-estado').textContent = t || ''; }
function mostrarLados() { for (const k of ['de', 'para']) $('#c-' + k).value = lados[k] ? Idioma.t(lados[k].nome) : ''; }
function escolher(k, s) {
  lados[k] = s; resposta = null; $('#c-lista').innerHTML = ''; estado();
  if (s?.tipo === 'eu' && !App.posicao) { App.localizar(); estado('A ver onde estás…'); }
  mostrarLados(); desenharMapa(); if (lados.de && lados.para) procurar();
}
function caminho(x, i) {
  const pe = [x.pernas[0].sai - x.partida, x.chegada - x.pernas.at(-1).chega], outroDia = diaLocal(x.partida) !== diaLocal(resposta.agora);
  const passos = [pe[0] >= 30 ? `<li class="pe"><span>A pé até</span> <b translate="no">${esc(nomeParagem(x.pernas[0].de))}</b> · ${tempo(pe[0])}</li>` : ''];
  x.pernas.forEach((p, k) => {
    const antes = x.pernas[k - 1], n = Sitios.num.get(p.linha);
    if (antes) passos.push(antes.para === p.de ? `<li class="pe"><span>Muda de autocarro em</span> <b translate="no">${esc(nomeParagem(p.de))}</b> · <span>${tempo(p.sai - antes.chega)} para mudar</span></li>` : `<li class="pe"><span>Vai a pé até</span> <b translate="no">${esc(nomeParagem(p.de))}</b> · <span>${tempo(p.sai - antes.chega)} para mudar</span></li>`);
    passos.push(`<li class="bus"><div><span class="num">${esc(n)}</span> <span>para ${esc(p.destino)}</span></div><p><time>${hm(p.sai)}</time> <b translate="no">${esc(nomeParagem(p.de))}</b> <small>${p.vivo ? `<span class="vivo">em tempo real</span>${Math.abs(p.sai - p.horario) >= 60 ? ` · <span>horário ${hm(p.horario)}</span>` : ''}` : '<span>pelo horário</span>'}</small></p><p><time>${hm(p.chega)}</time> <b translate="no">${esc(nomeParagem(p.para))}</b> <small><span>${p.paragens} ${p.paragens === 1 ? 'paragem' : 'paragens'}</span> · <span>${p.coroas.length > 1 ? `coroas ${p.coroas.map(esc).join(' e ')}` : `coroa ${esc(p.coroas[0] || '–')}`}</span></small></p>${App.seguir.botao({v:p.viagem, l:p.linha, num:n, d:p.destino, p:p.de, nome:nomeParagem(p.de), h:p.horario, sai:{p:p.para, nome:nomeParagem(p.para), h:p.chega}})}<p class="ligacoes"><a href="./#paragem/${esc(encodeURIComponent(p.de))}">Ver a paragem</a> <a href="avisos.html?${new URLSearchParams({linha:p.linha, paragem:p.de})}">Avisar-me</a></p></li>`);
  });
  if (pe[1] >= 30) passos.push(`<li class="pe"><span>A pé até ao destino</span> · ${tempo(pe[1])}</li>`);
  const m = x.pernas.length - 1;
  return `<li><details data-i="${i}"${i === escolhido ? ' open' : ''}><summary><span class="horas"><b>${hm(x.partida)} → ${hm(x.chegada)}</b><small>${outroDia ? `<span>${data(diaLocal(x.partida), {weekday:'long', day:'numeric', month:'long'})}</span> · ` : ''}<span>${m ? `${m} ${m === 1 ? 'mudança' : 'mudanças'}` : 'sem mudanças'}</span></small></span><span class="quais">${x.pernas.map(p => `<span class="num">${esc(Sitios.num.get(p.linha))}</span>`).join('<i>›</i>')}</span><em>${tempo((Math.floor(x.chegada / 60) - Math.floor(x.partida / 60)) * 60)}</em></summary><ol class="passos">${passos.join('')}</ol></details></li>`;
}
function desenhar() {
  const d = App.metros(onde(lados.de), onde(lados.para)), aPe = d / .9;
  const curto = d < 2000 ? `A pé são cerca de ${tempo(aPe)}.` : '';
  estado([resposta.caminhos.length ? '' : 'Não encontrámos autocarros para este caminho a esta hora.', curto].filter(Boolean).join(' '));
  $('#c-lista').innerHTML = resposta.caminhos.map(caminho).join('');
  desenharMapa(true);
}
function desenharMapa(enquadrar) {
  if (!sitios) return;
  const x = resposta?.caminhos[escolhido], pontos = [], linhas = [], reta = (a, b) => linhas.push({type:'Feature', properties:{coroa:'pe'}, geometry:{type:'LineString', coordinates:[a, b]}}), lug = id => { const p = Sitios.paragens.find(s => s.id === id); return [p.lon, p.lat]; };
  const de = onde(lados.de), para = onde(lados.para);
  if (x) {
    reta([de.lon, de.lat], lug(x.pernas[0].de));
    x.pernas.forEach((p, k) => {
      if (k && x.pernas[k - 1].para !== p.de) reta(lug(x.pernas[k - 1].para), lug(p.de));
      linhas.push({type:'Feature', properties:{coroa:k % 2 ? '2' : '1'}, geometry:{type:'LineString', coordinates:descodificar(p.tracado, 2).map(([la, lo]) => [lo / 1e5, la / 1e5])}});
      for (const [id, h] of [[p.de, p.sai], [p.para, p.chega]]) pontos.push(pontoEm(...lug(id), {tipo:'paragem', id, nome:`${nomeParagem(id)} ${hm(h)}`, coroa:'', grande:false, ordem:1}));
    });
    reta(lug(x.pernas.at(-1).para), [para.lon, para.lat]);
  }
  for (const [s, k] of [[de, 'agente'], [para, 'posto']]) if (s) pontos.push(pontoEm(s.lon, s.lat, {tipo:k, id:'', nome:k === 'posto' ? 'Destino' : 'Partida', coroa:'', grande:true, ordem:2}));
  sitios.por('percurso', linhas); sitios.por('sitios', pontos);
  if (enquadrar && pontos.length) sitios.enquadrar([...pontos.map(p => p.geometry.coordinates), ...linhas.flatMap(l => l.geometry.coordinates)]);
}
const procurar = tentar(async (calado = false) => {
  clearTimeout(espera);
  const de = onde(lados.de), para = onde(lados.para), meu = ++pedido;
  if (!lados.de || !lados.para) return estado('Escolhe a partida e o destino.');
  if (!de || !para) return estado(App.erroPosicao || 'A ver onde estás…');
  if (!App.emBraga(de) || !App.emBraga(para)) return estado('Estás longe de Braga. Escolhe outra partida.');
  if (App.metros(de, para) < 50) return estado('A partida e o destino são o mesmo sítio.');
  if (!calado) { estado('A procurar autocarros…'); $('#c-lista').innerHTML = ''; escolhido = 0; }
  const lista = s => s.tipo === 'paragem' ? `${s.id}:0` + Sitios.perto(s, 300, 1, 12).filter(x => x.s.id !== s.id).map(x => `,${x.s.id}:${Math.round(x.d)}`).join('') : Sitios.perto(s, 900, 3, 30).map(x => `${x.s.id}:${Math.round(x.d)}`).join(',');
  const agora = $('#c-quando').value === 'agora', q = {de:lista(de), para:lista(para)};
  if (!agora) { const t = new Date($('#c-data').value).getTime(); if (!t) return estado('Escolhe o dia e a hora.'); q.quando = Math.round(t / 1000); }
  let r;
  try { r = await api('caminho', q); } catch (e) { estado(); throw e; }
  if (meu !== pedido) return;
  resposta = r; if (!r.caminhos[escolhido]) escolhido = 0;
  desenhar();
  if (agora) espera = setTimeout(() => { if (document.visibilityState === 'visible') procurar(true); }, 60000);      // os tempos ao vivo mudam
});
$('#c-form').addEventListener('submit', e => { e.preventDefault(); procurar(); });
$('#c-trocar').addEventListener('click', () => { [lados.de, lados.para] = [lados.para, lados.de]; mostrarLados(); if (lados.de && lados.para) procurar(); });
$('#c-quando').addEventListener('change', e => {
  const hora = e.target.value === 'hora'; $('#c-data-c').hidden = !hora;
  if (hora && !$('#c-data').value) { const d = new Date(Date.now() + 3600000); d.setMinutes(0); $('#c-data').value = new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16); }
  if (lados.de && lados.para) procurar();
});
$('#c-data').addEventListener('change', () => { if (lados.de && lados.para) procurar(); });
$('#c-lista').addEventListener('click', e => { const d = e.target.closest('summary')?.parentElement; if (!d) return; escolhido = +d.dataset.i; document.querySelectorAll('#c-lista details').forEach(o => { if (o !== d) o.open = false; }); desenharMapa(true); });
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && resposta && $('#c-quando').value === 'agora') procurar(true); });
tentar(async () => {
  for (const k of ['de', 'para']) caixaDeSitios($('#c-' + k), s => escolher(k, s), () => [EU]);
  await Sitios.carregar();
  const q = new URLSearchParams(location.search), por = id => Sitios.paragens.find(s => s.id === id) || null;
  let proximoToque = 'para';
  sitios = criarSitios(() => {}, (lon, lat) => { const s = {tipo:'mapa', nome:'Ponto no mapa', lat, lon}; const k = !lados.de ? 'de' : !lados.para ? 'para' : proximoToque; escolher(k, s); proximoToque = k === 'para' ? 'de' : 'para'; });
  lados.para = por(q.get('para')); lados.de = por(q.get('de')) || EU;
  App.aoMover(() => { if (lados.de?.tipo !== 'eu' && lados.para?.tipo !== 'eu') return; if (!App.posicao) return estado(App.erroPosicao); if (!resposta && lados.de && lados.para) procurar(); else { if (/onde estás/.test($('#c-estado').textContent)) estado(); desenharMapa(); } });
  mostrarLados(); desenharMapa();
  if (lados.de === EU && !App.posicao) App.localizar();
  if (lados.para && onde(lados.de)) procurar();
})();
