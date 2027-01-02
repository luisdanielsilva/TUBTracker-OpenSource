'use strict';
/* O próximo autocarro: na paragem mais perto, que muda quando a pessoa anda, ou numa escolhida. */
let fixa = null, atual = null, dados = null, pronta = false, vez = 0;
const hm = s => relogio(s).slice(0, 5), agora = () => dados.agora + (Date.now() - dados.em) / 1000;
const falta = (x, g) => { const s = x.hora - agora(); return !x.vivo ? hm(x.hora) : s < 60 ? 'A chegar' : s < 3600 ? `${Math.floor(s / 60)}${g ? '' : ' min'}` : hm(x.hora); };
const nota = x => x.desvio ? 'não tem passado nesta paragem' : x.suprimida ? 'Não passa' : x.vivo ? `<span class="vivo">em tempo real</span>` : 'só horário, ainda sem GPS';
const seguir = x => App.seguir.botao({v:x.viagem, l:x.linha, num:Sitios.num.get(x.linha), d:x.destino, p:atual.id, nome:atual.nome, h:x.horario});
const passa = x => x.hora > agora() - 30 && !x.desvio && !x.suprimida;
function desenhar() {
  if (!pronta) return;
  const eu = App.posicao, perto = eu && App.emBraga(eu);
  $('#x-eu').hidden = !fixa && !!perto;
  if (!atual) { $('#x-paragem').innerHTML = `<p class="nota">${eu && !perto ? 'Estás longe de Braga. Escolhe uma paragem.' : esc(App.erroPosicao) || 'Usa a tua posição ou escolhe uma paragem.'}</p>`; return; }
  let h = `<h2 translate="no">${esc(atual.nome)}</h2><p class="nota"><span>Paragem ${esc(atual.id)}</span>${eu && perto ? ` · <span>${fixa ? 'a' : 'a mais perto de ti, a'} ${App.distancia(App.metros(eu, atual))}</span>` : ''}</p>`;
  if (!dados) h += '<p class="nota">A ver os próximos autocarros…</p>';
  else {
    const todos = dados.passagens.filter(x => x.hora > agora() - 30), l = todos.filter(passa), a = l[0], num = x => `<span class="num">${esc(Sitios.num.get(x.linha))}</span>`;
    if (dados.desvio) h += `<p class="erro">${dados.desvio.todas ? 'Os autocarros não estão a passar nesta paragem' : 'Há linhas que não estão a passar nesta paragem'}</p>`;
    if (a) {
      const s = a.hora - agora(), min = a.vivo && s >= 60 && s < 3600;
      h += `<div class="grande"><div>${num(a)}<span>para ${esc(a.destino)}</span></div><strong>${falta(a, true)}${min ? ' <small>min</small>' : ''}</strong><p>${nota(a)}${a.vivo ? ` · <span>horário ${hm(a.horario)}</span>` : ''}</p>${seguir(a)}</div>`;
      if (l.length > 1) h += `<h3>A seguir</h3><ul class="lista">${l.slice(1, 9).map(x => `<li class="com-botao"><div class="item">${num(x)}<span><span>para ${esc(x.destino)}</span><small>${nota(x)}</small></span><time>${falta(x)}</time></div>${seguir(x)}</li>`).join('')}</ul>`;
    } else if (!dados.desvio?.todas) h += '<p class="frase">Não há autocarros nos próximos 90 minutos.</p>';
    if (!dados.ao_vivo) h += '<p class="nota">Os dados ao vivo da TUB não estão disponíveis. Estas horas são só as do horário.</p>';
  }
  h += `<p class="ligacoes"><a href="avisos.html?paragem=${esc(encodeURIComponent(atual.id))}">Avisar-me nesta paragem</a> <a href="caminho.html?de=${esc(encodeURIComponent(atual.id))}">Como chegar a partir daqui</a> <a href="./#paragem/${esc(encodeURIComponent(atual.id))}">Ver no mapa</a></p>`;
  if (h !== desenhar.antes) $('#x-paragem').innerHTML = desenhar.antes = h;
  const o = Sitios.perto(perto && !fixa ? eu : atual, 700, 3, 8).filter(x => x.s.id !== atual.id && x.s.destinos.length).slice(0, 6);
  $('#x-outras-c').hidden = !o.length;
  const ho = o.map(({s, d}) => `<li><button type="button" class="item" data-id="${esc(s.id)}"><i class="bola paragem"></i><span><span translate="no">${esc(s.nome)}</span><small>${s.destinos.length ? `<span>para ${esc(s.destinos.join(', '))}</span>` : ''}</small></span><em>${App.distancia(d)}</em></button></li>`).join('');
  if (ho !== desenhar.outras) $('#x-outras').innerHTML = desenhar.outras = ho;
}
const pedir = tentar(async () => {
  if (!atual) return;
  const id = atual.id, minha = ++vez, r = await api('paragem/' + encodeURIComponent(id));
  if (minha !== vez || atual.id !== id) return;
  dados = {...r, em:Date.now()}; desenhar();
});
function mudar(s) { if (s?.id === atual?.id) return desenhar(); atual = s; dados = null; desenhar(); pedir(); }
function aqui() {
  if (!pronta || fixa) return desenhar();
  const p = App.posicao;
  if (!p || !App.emBraga(p)) return desenhar();
  const l = Sitios.perto(p, 0, 15, 15).filter(x => x.s.destinos.length), m = l[0];
  // Entre duas paragens à mesma distância, não anda sempre a trocar.
  if (m && !(atual && App.metros(p, atual) < m.d + 15)) mudar(m.s); else desenhar();
}
function fixar(s) { fixa = s; $('#x-q').value = ''; history.replaceState(null, '', '?' + new URLSearchParams({paragem:s.id})); mudar(s); scrollTo({top:0}); }
$('#x-eu').addEventListener('click', () => { fixa = null; atual = null; dados = null; history.replaceState(null, '', location.pathname); if (!App.posicao) App.localizar(); aqui(); });
$('#x-outras').addEventListener('click', e => { const b = e.target.closest('[data-id]'); if (b) fixar(Sitios.paragens.find(s => s.id === b.dataset.id)); });
tentar(async () => {
  caixaDeSitios($('#x-q'), s => fixar(s.tipo === 'paragem' ? s : Sitios.perto(s, 0, 15, 15).find(x => x.s.destinos.length).s));
  await Sitios.carregar(); pronta = true;
  const id = new URLSearchParams(location.search).get('paragem'), s = Sitios.paragens.find(x => x.id === id);
  App.aoMover(aqui);
  if (s) fixar(s); else { if (!App.posicao) App.localizar(); aqui(); }
  setInterval(() => { if (document.visibilityState === 'visible') pedir(); }, 20000);
  setInterval(() => { if (dados && document.visibilityState === 'visible') desenhar(); }, 5000);
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') pedir(); });
})();
