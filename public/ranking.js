'use strict';
/* Página /ranking: quem anda mais atrasado, por dia, semana ou mês. */
(() => {
const MEDALHAS = ['🥇', '🥈', '🥉'], GRUPOS = Object.keys(QUEM), PERIODOS = ['dia', 'semana', 'mes'];
let dias = [], periodo = 'semana', grupo = 'linhas', dia = null, ultimo = null, todos = false, r = null, pedido = 0;

const ver = tentar(async () => {
  const meu = ++pedido, x = await api('atrasos/ranking', {periodo, dia, grupo});
  if (meu !== pedido) return;
  r = x;
  history.replaceState(null, '', '?' + new URLSearchParams({periodo, grupo, dia}));
  mostrar();
});
const unidade = x => grupo === 'paragens' ? `${milhares(x.viagens)} passagens` : `${milhares(x.viagens)} viagens`;
const valor = x => grupo === 'trocos' ? pintar(1e3, duracao(x.total) + ' por dia') : sinal(x.tipico);
function pormenor(x) {
  if (grupo === 'trocos') return `cada autocarro perde ${min1(x.perda)} min em ${x.metros} m · ${milhares(x.n)} passagens`;
  const t = [`mais de 5 min de atraso em ${pct(x.tarde)} das ${unidade(x)}`];
  if (r.dias > 1) t.push(`${x.dias_tarde} de ${x.dias} ${x.dias === 1 ? 'dia' : 'dias'} com atraso`);
  if (x.previstas) t.push(`${x.vistas} de ${x.previstas} viagens vistas${poucoVista(x) ? ', <b>poucos dados</b>' : ''}`);
  if (x.linhas) t.push(`${x.linhas.length === 1 ? 'linha' : 'linhas'} ${x.linhas.slice(0, 5).map(esc).join(', ')}${x.linhas.length > 5 ? ' e outras' : ''}`, `${sinal(x.face)} face ao habitual nessas linhas`);
  return t.join(' · ');
}
const nome = x => { const [t, para] = QUEM[grupo](x, r); return para ? `<a href="${esc(para)}">${t}</a>` : `<b class="nome">${t}</b>`; };
function mostrar() {
  for (const b of document.querySelectorAll('[data-periodo]')) b.setAttribute('aria-pressed', b.dataset.periodo === periodo);
  for (const b of document.querySelectorAll('[data-ranking]')) b.setAttribute('aria-pressed', b.dataset.ranking === grupo);
  $('#r-periodo').textContent = maiuscula(periodoTexto(r));
  $('#r-antes').disabled = !dias.some(d => d.dia < r.inicio); $('#r-depois').disabled = !dias.some(d => d.dia > r.fim);
  const l = r.lista, trocos = grupo === 'trocos', maus = trocos ? l : l.filter(x => x.tipico > 120), podio = maus.slice(0, 3), resto = l.slice(podio.length), medida = x => trocos ? x.total : x.tipico;
  $('#r-podio').hidden = !podio.length;
  $('#r-podio').innerHTML = podio.map((x, k) => `<li class="l${k + 1}"><span class="medalha" aria-hidden="true">${MEDALHAS[k]}</span><span class="quem">${nome(x)}</span><b class="valor">${valor(x)}</b><small>${pormenor(x)}</small></li>`).join('');
  $('#r-frase').innerHTML = !l.length ? `Ainda não há vencedores: ${trocos ? 'nenhum troço tem' : 'ninguém tem'} ${r.minimo} ${trocos || grupo === 'paragens' ? 'passagens' : 'viagens'} neste período.`
    : !podio.length ? 'Neste período ninguém andou habitualmente atrasado.'
    : trocos ? `Somando todos os autocarros, perdem-se aqui <b>${valor(podio[0])}</b>.` : `Em metade das ${grupo === 'paragens' ? 'passagens' : 'viagens'} do 1.º lugar, o atraso ${grupo === 'paragens' ? '' : 'médio '}foi de ${pintar(podio[0].tipico, min1(podio[0].tipico) + ' min')} ou mais.`;
  const maximo = Math.max(trocos ? 1 : 300, ...l.map(x => Math.abs(medida(x)))), n = 10 - podio.length;
  $('#r-lista').innerHTML = (todos ? resto.slice(0, 200) : resto.slice(0, n)).map((x, k) => `<li><span class="lugar">${podio.length + k + 1}</span><span>${nome(x)}<small>${pormenor(x)}</small></span>
    <span class="eixo" aria-hidden="true"><i class="${medida(x) >= 0 ? 'perde' : 'ganha'}" style="width:${(Math.abs(medida(x)) / maximo * 100).toFixed(1)}%"></i></span><b>${trocos ? pintar(1e3, duracao(x.total)) : valor(x)}</b></li>`).join('');
  $('#r-todos').hidden = resto.length <= n; $('#r-todos').textContent = todos ? 'Ver só os 10 primeiros' : `Ver ${l.length > 203 ? 'os 200 primeiros' : `todos (${l.length})`}`;
  $('#r-nota').textContent = (trocos ? 'Ordenado pelo tempo perdido por dia, somando todos os autocarros que lá passam. Perder tempo é demorar mais do que à noite no mesmo troço ou, sem noites suficientes, do que à velocidade média da rede.'
      : `Ordenado pelo atraso típico: o do meio, com as ${grupo === 'paragens' ? 'passagens' : 'viagens'} postas por ordem, para um só atraso muito grande não decidir o lugar.`)
    + ` Há registos de ${r.dias === 1 ? '1 dia' : r.dias + ' dias'} neste período. Só entra quem tem pelo menos ${r.minimo} ${trocos || grupo === 'paragens' ? 'passagens' : 'viagens'}${r.fora ? ` (${milhares(r.fora)} de fora)` : ''}.`
    + (grupo === 'linhas' || grupo === 'veiculos' ? ' Só contam viagens vistas em pelo menos metade do percurso.' : '')
    + (grupo === 'veiculos' ? ' Um autocarro que só faz linhas difíceis fica mais acima, por isso mostramos também a diferença para o habitual nas linhas que fez.' : '')
    + (grupo === 'paragens' ? ' A meio do percurso, parte do atraso pode vir do próprio horário, que não conta com as distâncias.' : '');
  const bons = trocos ? [] : [...l].sort((a, b) => b.pontuais - a.pontuais || b.viagens - a.viagens).slice(0, 3);
  $('#pontuais').hidden = l.length < 6;                  // com menos, seriam os mesmos do pódio
  $('#r-pontuais').innerHTML = bons.map((x, k) => `<li><span class="lugar">${k + 1}</span><span>${nome(x)}<small>${unidade(x)}</small></span><span class="eixo" aria-hidden="true"><i class="ganha" style="width:${Math.round(x.pontuais * 100)}%"></i></span><b><span class="cedo">${pct(x.pontuais)}</span></b></li>`).join('');
  if (trocos) $('#pontuais').hidden = true;
}
$('#ranking').addEventListener('click', e => {
  const b = e.target.closest('button');
  if (!b || !r) return;
  if (b.id === 'r-todos') { todos = !todos; mostrar(); return; }
  if (b.dataset.periodo) { periodo = b.dataset.periodo; dia = r.fim < ultimo ? r.fim : ultimo; }
  if (b.dataset.ranking) grupo = b.dataset.ranking;
  if (b.id === 'r-antes') dia = dias.filter(d => d.dia < r.inicio).pop().dia;
  if (b.id === 'r-depois') dia = dias.find(d => d.dia > r.fim).dia;
  todos = false; ver();
});
tentar(async () => {
  const [rede, ds] = await Promise.all([api('rede'), api('atrasos/dias')]), q = new URLSearchParams(location.search);
  paragens = new Map(rede.paragens.map(p => [p[0], p[1]]));
  dias = ds.dias;
  if (!dias.length) throw Error('Ainda não há dados para mostrar.');
  ultimo = diaAcabado(dias, ds.agora);
  if (PERIODOS.includes(q.get('periodo'))) periodo = q.get('periodo');
  if (GRUPOS.includes(q.get('grupo'))) grupo = q.get('grupo');
  dia = dias.some(d => d.dia === q.get('dia')) ? q.get('dia') : ultimo;
  await ver();
})();
})();
