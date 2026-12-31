'use strict';
/* Página /atrasos: horário oficial contra a hora real de passagem. */
(() => {
const $ = s => document.querySelector(s);
const esc = t => String(t ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
const limpar = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const POUCO = 20;                                        // com menos passagens, a média fica marcada como pouco segura
let paragens = new Map(), nomes = new Map(), dias = [], diaAtual = null, dadosDia = null, grupo = 'linhas', ordem = ['n', -1], media = null, pedido = {dia:0, media:0, viagens:0, perfil:0, ranking:0}, viagemPerfil = null, qualidade = null;
let rk = {periodo:'semana', grupo:'linhas', dia:null, todos:false, r:null};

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
const HORA = new Intl.DateTimeFormat('pt-PT', {hour:'2-digit', minute:'2-digit', second:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'});
const relogio = s => HORA.format(new Date(s * 1000));
const data = (d, o = {day:'numeric', month:'short'}) => new Intl.DateTimeFormat('pt-PT', {...o, timeZone:'UTC'}).format(new Date(d + 'T12:00:00Z'));
const nomeParagem = id => paragens.get(id)?.nome || 'Paragem ' + id;
const passagens = n => `${n.toLocaleString('pt-PT')} ${n === 1 ? 'passagem' : 'passagens'}`;

/* ------------------------------------------------------------- gráficos */

function dica(e, texto) {                                // texto já em HTML seguro
  const d = $('#dica');
  d.hidden = !texto;
  if (!texto) return;
  d.innerHTML = texto;
  const r = e.type === 'focus' ? e.target.getBoundingClientRect() : {left:e.clientX, top:e.clientY, width:0};
  d.style.left = Math.max(6, Math.min(r.left + r.width / 2 - d.offsetWidth / 2, innerWidth - d.offsetWidth - 6)) + 'px';
  d.style.top = Math.max(6, r.top - d.offsetHeight - 12) + 'px';
}
function escala(valores) {                                // em minutos, sempre com o zero
  const a = Math.min(0, ...valores), b = Math.max(1, ...valores), passo = [1, 2, 5, 10, 20, 30, 60].find(p => (b - a) / p <= 5) || 60;
  return {a:Math.floor(a / passo) * passo, b:Math.ceil(b / passo) * passo, passo};
}
/* dados: [{id, n, media, rotulo, nome}]; tipo: barras ou linha. Tem sempre a mesma informação em tabela. */
function grafico(alvo, titulo, dados, tipo, tocar, escolhida, semPontuais) {
  const f = $(alvo), aberta = f.querySelector('details')?.open;
  if (!dados.length) { f.innerHTML = `<figcaption>${esc(titulo)}</figcaption><p class="nota">Sem dados para esta escolha.</p>`; return; }
  const L = 480, A = 210, esq = 34, cima = 10, baixo = 26, {a, b, passo} = escala(dados.map(d => d.media / 60));
  const y = v => cima + (b - v) / (b - a) * (A - cima - baixo), larg = (L - esq) / dados.length, x = i => esq + larg * (i + .5), w = Math.min(24, larg - 2);
  let s = '';
  for (let v = a; v <= b; v += passo) s += `<line class="${v ? 'grelha' : 'zero'}" x1="${esq}" x2="${L}" y1="${y(v)}" y2="${y(v)}"/><text x="${esq - 7}" y="${y(v) + 4}" text-anchor="end">${v}</text>`;
  const salto = Math.ceil(dados.length / (tipo === 'barras' ? 12 : 6));
  dados.forEach((d, i) => { if (i % salto === 0) s += `<text x="${x(i)}" y="${A - 6}" text-anchor="middle">${esc(d.rotulo)}</text>`; });
  if (tipo === 'linha' && dados.length > 1) s += `<defs><linearGradient id="c${alvo.slice(1)}" gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="${y(0) - 1}" y2="${y(0) + 1}"><stop offset=".5" stop-color="var(--perde)"/><stop offset=".5" stop-color="var(--ganha)"/></linearGradient></defs><polyline class="traco" style="stroke:url(#c${alvo.slice(1)})" points="${dados.map((d, i) => x(i) + ',' + y(d.media / 60)).join(' ')}"/>`;
  dados.forEach((d, i) => {
    const v = d.media / 60, h = Math.abs(y(v) - y(0)), r = Math.min(4, h, w / 2), X = x(i) - w / 2, texto = `${d.nome}: ${simples(d.media)} em média, ${passagens(d.n)}`;
    s += `<rect class="alvo" x="${x(i) - larg / 2}" y="${cima}" width="${larg}" height="${A - cima - baixo}" data-i="${i}" tabindex="0" role="${tocar ? 'button' : 'img'}" aria-label="${esc(texto)}"/>`;
    const k = v < 0 ? 1 : -1;                             // só a ponta da barra é redonda
    s += tipo === 'barras' ? `<path class="barra ${cor(d.media)}${d.n < POUCO ? ' fraca' : ''}${d.id === escolhida ? ' escolhida' : ''}" pointer-events="none" d="M${X} ${y(0)}v${k * (h - r)}q0 ${k * r} ${r} ${k * r}h${w - 2 * r}q${r} 0 ${r} ${-k * r}v${-k * (h - r)}z"/>`
      : dados.length < 40 ? `<circle class="marca ${cor(d.media)}" pointer-events="none" cx="${x(i)}" cy="${y(v)}" r="4.5"/>` : '';
  });
  f.innerHTML = `<figcaption>${esc(titulo)}</figcaption><p class="legenda"><span class="perde">Atrasado</span><span class="ganha">Adiantado</span></p><svg viewBox="0 0 ${L} ${A}" role="group" aria-label="${esc(titulo)}">${s}</svg>
    <details${aberta ? ' open' : ''}><summary>Ver em tabela</summary>${tabela(['', 'Atraso médio', ...(semPontuais ? [] : ['À hora']), 'Passagens'], dados.map(d => [esc(d.nome), sinal(d.media), ...(semPontuais ? [] : [pct(d.pontuais)]), d.n.toLocaleString('pt-PT')]))}</details>`;
  f.querySelectorAll('.alvo').forEach(e => {
    const d = dados[e.dataset.i], ver = ev => dica(ev, `${esc(d.nome)}: ${falado(d.media)} em média, ${passagens(d.n)}` + (d.n < POUCO ? ' (poucas, ainda pouco seguro)' : ''));
    e.addEventListener('pointermove', ver); e.addEventListener('focus', ver);
    for (const n of ['pointerleave', 'blur']) e.addEventListener(n, ev => dica(ev));
    if (tocar) { e.addEventListener('click', () => tocar(d)); e.addEventListener('keydown', ev => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); tocar(d); } }); }
  });
}
const tabela = (cab, linhas) => `<div class="rolar"><table><thead><tr>${cab.map(c => `<th scope="col">${c}</th>`).join('')}</tr></thead><tbody>${linhas.map(l => `<tr>${l.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
const comHoras = hs => hs.map(h => ({...h, rotulo:h.id, nome:`Das ${h.id}h às ${(h.id + 1) % 24}h`}));

/* ------------------------------------------------------ atraso habitual */

function paragemEscolhida() {
  const t = $('#m-paragem').value.trim();
  if (!t) return '';
  const m = /·\s*(\S+)$/.exec(t);
  return m && paragens.has(m[1]) ? m[1] : paragens.has(t) ? t : null;
}
const verMedia = tentar(async () => {
  const linha = $('#m-linha').value, paragem = paragemEscolhida(), tipo = $('#m-tipo').value, meu = ++pedido.media;
  if (paragem === null) { $('#m-frase').textContent = 'Escolhe uma paragem da lista.'; return; }
  const r = await api('atrasos/media', {linha, paragem, tipo, dias:$('#m-dias').value});
  if (meu !== pedido.media) return;
  media = r;
  const q = new URLSearchParams(Object.entries({linha, paragem, hora:$('#m-hora').value, tipo}).filter(x => x[1]));
  history.replaceState(null, '', q.size ? '?' + q : location.pathname);
  mostrarMedia();
});
function mostrarMedia() {
  if (!media) return;
  const linha = $('#m-linha').value, paragem = paragemEscolhida(), hora = $('#m-hora').value, c = hora === '' ? media.geral : media.horas.find(h => h.id === +hora);
  const quem = linha ? `os autocarros da linha <b>${esc(linha)}</b>` : 'os autocarros', onde = paragem ? `Na paragem <b>${esc(nomeParagem(paragem))}</b>` : '', quando = hora === '' ? '' : `das ${+hora}h às ${(+hora + 1) % 24}h`;
  const inicio = [onde, quando].filter(Boolean).join(', '), frase = inicio ? `${inicio}, ${quem}` : quem, m = c?.media, qual = paragem ? '' : ' para essa paragem';
  const dif = Math.abs(m) < 30 ? `<b>à hora prevista</b>${qual}` : `<b>${pintar(m, `${min1(m)} min ${m > 0 ? 'depois' : 'antes'}`)}</b> da hora prevista${qual}`;
  const contas = c?.n === 1 ? 'Só há uma passagem registada.' : `Das ${c?.n.toLocaleString('pt-PT')} passagens ${paragem ? 'registadas' : 'por paragens'}, ${pct(c?.pontuais ?? null)} foram à hora (até 2 min de diferença).`;
  $('#m-frase').innerHTML = c?.n ? `${maiuscula(frase)} passam${paragem ? '' : ' em cada paragem'}, em média, ${dif}. ${contas}${c.n > 1 && c.n < POUCO ? ' Ainda são poucas para ter certeza.' : ''}`
    : 'Ainda não há passagens registadas para esta escolha.';
  grafico('#g-horas', 'Atraso médio por hora do dia (minutos)', comHoras(media.horas), 'barras', d => { $('#m-hora').value = +$('#m-hora').value === d.id && $('#m-hora').value !== '' ? '' : d.id; verMedia(); }, hora === '' ? null : +hora);
  grafico('#g-dias', 'Atraso médio por dia (minutos)', media.dias.map(d => ({...d, rotulo:data(d.id), nome:data(d.id, {weekday:'short', day:'numeric', month:'short'})})), 'linha', d => abrirDia(d.id));
  $('#m-linhas').innerHTML = paragem && !linha && media.linhas.length > 1 ? '<h3>Linhas nesta paragem</h3>' + tabela(['Linha', 'Atraso médio', 'À hora', 'Passagens'],
    media.linhas.sort((a, b) => b.n - a.n).map(l => [`<button type="button" data-linha="${esc(l.id)}">${esc(l.id)}</button>`, sinal(l.media), pct(l.pontuais), l.n.toLocaleString('pt-PT')])) : '';
}

/* ----------------------------------------- onde se perde e se ganha tempo */

const verPerfil = tentar(async () => {
  const linha = $('#o-linha').value, meu = ++pedido.perfil, v = viagemPerfil;
  if (!linha) return;
  const r = await api('atrasos/perfil', {linha, sentido:$('#o-sentido').value, base:$('#o-base').value, ...(v ? {dia:v.dia, viagem:v.viagem}
    : {hora:$('#o-hora').value, tipo:$('#o-tipo').value, dias:$('#o-dias').value, dia:$('#o-dia').value})});
  if (meu !== pedido.perfil) return;
  $('#o-sentido').innerHTML = r.sentidos.map(d => `<option value="${esc(d.id)}"${d.id === r.sentido ? ' selected' : ''}>Para ${esc(d.destino)}, desde ${esc(nomeParagem(d.inicio))}</option>`).join('');
  $('#o-viagem').hidden = !v;
  if (v) $('#o-viagem').innerHTML = `A ver só a viagem das ${esc(v.hora)} de ${esc(data(v.dia, {day:'numeric', month:'long'}))}. <button type="button" class="botao" id="o-todas">Ver todas as viagens</button>`;
  const ps = r.paragens.map((p, k) => ({...p, k})), ts = ps.filter(p => p.delta !== null), entre = p => `<b>${esc(nomeParagem(ps[p.k - 1].id))}</b> e <b>${esc(nomeParagem(p.id))}</b>`;
  const com = ps.filter(p => p.atraso !== null), pior = [...ts].sort((a, b) => b.delta - a.delta)[0], melhor = [...ts].sort((a, b) => a.delta - b.delta)[0];
  let f = r.viagens ? `${v ? 'Esta viagem' : r.viagens === 1 ? 'Uma viagem' : `Em média de ${r.inteiras} viagens`}: ` : 'Ainda não há viagens registadas para esta escolha.';
  if (com.length) f += `${falado(com[0].atraso)} no início e ${falado(com[com.length - 1].atraso)} no fim.`;
  if (pior?.delta >= 10) f += ` Perde mais entre ${entre(pior)} (${sinal(pior.delta)}).`;
  if (melhor?.delta <= -10) f += ` Ganha mais entre ${entre(melhor)} (${sinal(melhor.delta)}).`;
  if (!v && r.viagens && r.viagens < 10) f += ' Ainda são poucas viagens para ter certeza.';
  if (!v && r.viagens > r.inteiras) f += ` Os troços contam também com ${r.viagens - r.inteiras === 1 ? 'uma viagem mais curta' : `${r.viagens - r.inteiras} viagens mais curtas`}.`;
  $('#o-frase').innerHTML = f;
  grafico('#g-perfil', 'Atraso ao longo do percurso (minutos). A subir perde tempo, a descer ganha', com.map(p => ({id:p.id, media:p.atraso, n:p.n, pontuais:null, rotulo:p.k + 1, nome:`${p.k + 1}. ${nomeParagem(p.id)}`})), 'linha', null, null, true);
  const maximo = Math.max(60, ...ts.map(p => Math.abs(p.delta)));
  $('#o-trocos').innerHTML = ts.map(p => {
    const c = Math.abs(p.delta) / maximo * 50, metros = p.metros - ps[p.k - 1].metros, texto = `${metros} m em ${min1(p.real)} min, esperado ${min1(p.previsto)} min, ${passagens(p.n_delta)}`;
    return `<li title="${esc(texto)}"><span>${esc(nomeParagem(ps[p.k - 1].id))} → ${esc(nomeParagem(p.id))}<small>${esc(texto)}</small></span>
      <span class="eixo" aria-hidden="true"><i class="${p.delta >= 0 ? 'perde' : 'ganha'}${!v && p.n_delta < 5 ? ' fraca' : ''}" style="width:${c.toFixed(1)}%"></i></span><b>${sinal(p.delta)}</b></li>`;
  }).join('') || '<li class="nota">Sem dados para esta escolha.</li>';
  $('#o-nota').textContent = ($('#o-base').value === 'calmas' && r.base !== 'calmas' ? 'Ainda não há viagens suficientes à noite para comparar. Por agora mostramos o horário repartido pela distância. ' : '')
    + (r.base === 'calmas' ? 'Compara com o tempo que esta linha leva mesmo à noite, com pouco trânsito.'
      : r.base === 'horario' ? (r.iguais && r.viagens ? 'Atenção: neste horário a TUB dá o mesmo tempo a todos os troços, curtos ou compridos. Por isso, um troço comprido parece sempre perder tempo.' : 'Compara com as horas do horário oficial em cada paragem.')
      : 'O horário da TUB dá o mesmo tempo a todos os troços, curtos ou compridos. Aqui repartimos o tempo total da viagem pelos metros de cada troço, para a comparação ser justa.')
    + ' Nas médias só entram viagens vistas em pelo menos 80% do percurso. O primeiro troço não entra, porque o autocarro espera pela hora de sair. Numa só viagem, cada troço pode falhar por meio minuto ou mais.';
});

/* ------------------------------------------------------ os mais atrasados */

const verRanking = tentar(async () => {
  const meu = ++pedido.ranking, r = await api('atrasos/ranking', {periodo:rk.periodo, dia:rk.dia, grupo:rk.grupo});
  if (meu !== pedido.ranking) return;
  rk.r = r; $('#ranking').hidden = false;
  mostrarRanking();
});
function mostrarRanking() {
  const r = rk.r, linhas = rk.grupo === 'linhas', l = r.lista, um = r.periodo === 'dia', longa = {day:'numeric', month:'long', year:'numeric'};
  for (const b of document.querySelectorAll('[data-periodo]')) b.setAttribute('aria-pressed', b.dataset.periodo === rk.periodo);
  for (const b of document.querySelectorAll('[data-ranking]')) b.setAttribute('aria-pressed', b.dataset.ranking === rk.grupo);
  $('#r-periodo').textContent = um ? data(r.inicio, {weekday:'long', ...longa}) : r.periodo === 'mes' ? maiuscula(data(r.inicio, {month:'long', year:'numeric'})) : `${data(r.inicio, r.inicio.slice(0, 4) === r.fim.slice(0, 4) ? {day:'numeric', month:'long'} : longa)} a ${data(r.fim, longa)}`;
  $('#r-antes').disabled = !dias.some(d => d.dia < r.inicio); $('#r-depois').disabled = !dias.some(d => d.dia > r.fim);
  const nome = x => linhas ? `Linha ${esc(x.id)} para ${esc(x.destino)}` : `Autocarro ${esc(x.id)}`, p = l[0];
  $('#r-frase').innerHTML = !p ? 'Ainda não há viagens suficientes neste período.' : p.tipico <= 120 ? 'Neste período ninguém andou habitualmente atrasado.'
    : `${linhas ? 'A mais atrasada' : 'O mais atrasado'}: <b>${nome(p)}</b>. Em metade das viagens, o atraso médio foi de ${pintar(p.tipico, min1(p.tipico) + ' min')} ou mais.`;
  const maximo = Math.max(300, ...l.map(x => Math.abs(x.tipico)));
  $('#r-lista').innerHTML = (rk.todos ? l : l.slice(0, 10)).map((x, k) => {
    const abre = linhas || um, t = [`mais de 5 min de atraso em ${pct(x.tarde)} das ${x.viagens} viagens`];
    if (!um && r.dias > 1) t.push(`${x.dias_tarde} de ${x.dias} ${x.dias === 1 ? 'dia' : 'dias'} com atraso`);
    if (x.previstas) t.push(`${x.vistas} de ${x.previstas} viagens vistas${poucoVista(x) ? ', <b>poucos dados</b>' : ''}`);
    if (!linhas) t.push(`${x.linhas.length === 1 ? 'linha' : 'linhas'} ${x.linhas.slice(0, 5).map(esc).join(', ')}${x.linhas.length > 5 ? ' e outras' : ''}`, `${sinal(x.face)} face ao habitual nessas linhas`);
    return `<li><span class="lugar">${k + 1}</span><span>${abre ? `<button type="button" data-k="${k}">${nome(x)}</button>` : `<b class="nome">${nome(x)}</b>`}<small>${t.join(' · ')}</small></span>
      <span class="eixo" aria-hidden="true"><i class="${x.tipico >= 0 ? 'perde' : 'ganha'}" style="width:${(Math.abs(x.tipico) / maximo * 100).toFixed(1)}%"></i></span><b>${sinal(x.tipico)}</b></li>`;
  }).join('');
  $('#r-todos').hidden = l.length <= 10; $('#r-todos').textContent = rk.todos ? 'Ver só os 10 primeiros' : `Ver todos (${l.length})`;
  $('#r-nota').textContent = `Ordenado pelo atraso típico: o do meio, com as viagens postas por ordem, para uma só viagem muito má não decidir o lugar. ${r.viagens.toLocaleString('pt-PT')} viagens em ${r.dias === 1 ? '1 dia' : r.dias + ' dias'} com registos.`
    + ` Só entram viagens vistas em pelo menos metade do percurso e ${linhas ? 'linhas' : 'autocarros'} com ${r.minimo} viagens ou mais${r.fora ? ` (${r.fora} de fora)` : ''}.`
    + (linhas ? '' : ' Um autocarro que só faz linhas difíceis fica mais acima, por isso mostramos também a diferença para o habitual nas linhas que fez.');
}

/* --------------------------------------------------------------- um dia */

/* De madrugada, o dia que começa ainda está quase vazio: abre o anterior. */
const diaCheio = () => (dias.findLast(d => d.n >= 1000) || dias[dias.length - 1])?.dia;
const abrirDia = tentar(async dia => {
  const meu = ++pedido.dia, r = await api('atrasos/dia', {dia});
  if (meu !== pedido.dia) return;
  diaAtual = dia; dadosDia = r; pedido.viagens++;
  $('#d-dia').value = dia; $('#d-viagens').innerHTML = ''; qualidade = null; $('#d-qualidade').hidden = true;
  mostrarDia();
  const q = await api('atrasos/qualidade', {dia}).catch(() => null);
  if (meu !== pedido.dia || !q) return;
  qualidade = q;
  mostrarQualidade(); mostrarTabela();
});
/* Com menos de metade das viagens vistas, as médias da linha dizem pouco. */
const poucoVista = x => x.previstas > 0 && x.vistas < x.previstas / 2;
function mostrarQualidade() {
  const q = qualidade, g = q.geral, parte = (a, b) => b ? pct(a / b) : '–';
  $('#d-qualidade').hidden = !g.previstas;
  $('#q-resumo').innerHTML = [[parte(g.vistas, g.previstas), `das viagens previstas foram vistas (${g.vistas} de ${g.previstas})`], [parte(g.completas, g.vistas), 'das vistas foram seguidas em pelo menos 80% do percurso'],
    [pct(g.exatas), 'das horas de passagem são exatas']].map(([a, b]) => `<div><b>${a}</b>${b}</div>`).join('');
  $('#q-linhas').innerHTML = tabela(['Linha', 'Previstas', 'Vistas', 'Completas', 'Horas exatas'], [...q.linhas].filter(x => x.previstas).sort((a, b) => a.vistas / a.previstas - b.vistas / b.previstas || b.previstas - a.previstas)
    .map(x => [`Linha ${esc(x.id)}${poucoVista(x) ? ' <small>poucos dados</small>' : ''}`, x.previstas, `${x.vistas} (${parte(x.vistas, x.previstas)})`, x.completas, pct(x.exatas)]));
  $('#q-nota').textContent = `Conta as viagens com partida a partir das ${relogio(q.desde).slice(0, 5)}, quando começou o registo do dia. Uma viagem que não foi vista pode ter sido feita por um autocarro que não transmite a posição: não quer dizer que tenha falhado. `
    + 'Uma hora é exata quando há duas posições do autocarro com 2 minutos ou menos entre elas; as outras não entram nas médias.' + (q.sem_viagem ? ` Neste dia, ${q.sem_viagem} autocarros andaram também sem viagem atribuída.` : '');
}
function mostrarDia() {
  const k = dias.findIndex(d => d.dia === diaAtual), g = dadosDia.geral;
  $('#d-antes').disabled = k < 1 && !dias.some(d => d.dia < diaAtual); $('#d-depois').disabled = !dias.some(d => d.dia > diaAtual);
  $('#d-resumo').innerHTML = g.n ? [[sinal(g.media), 'atraso médio'], [pct(g.pontuais), 'das passagens à hora'], [g.viagens.toLocaleString('pt-PT'), 'viagens'], [g.n.toLocaleString('pt-PT'), 'passagens em paragens']].map(([a, b]) => `<div><b>${a}</b>${b}</div>`).join('')
    : '<p class="nota">Não há registos neste dia.</p>';
  grafico('#g-dia', `Atraso médio por hora, ${data(diaAtual, {weekday:'long', day:'numeric', month:'long'})} (minutos)`, comHoras(dadosDia.horas), 'barras');
  mostrarTabela();
}
const NOME = {linhas:id => ['Linha ' + id, nomes.get(id) || ''], paragens:id => [nomeParagem(id), id], veiculos:id => ['Autocarro ' + id, '']};
function mostrarTabela() {
  const f = limpar($('#d-filtro').value.trim()), [campo, sentido] = ordem, valor = r => campo === 'id' ? r.id : r[campo];
  document.querySelectorAll('[data-grupo]').forEach(b => b.setAttribute('aria-pressed', b.dataset.grupo === grupo));
  const linhas = dadosDia[grupo].filter(r => !f || limpar(NOME[grupo](r.id).join(' ')).includes(f))
    .sort((a, b) => sentido * (campo === 'id' ? NOME[grupo](a.id)[0].localeCompare(NOME[grupo](b.id)[0], 'pt', {numeric:true}) : valor(a) - valor(b)) || b.n - a.n);
  const cab = [['id', {linhas:'Linha', paragens:'Paragem', veiculos:'Autocarro'}[grupo]], ['media', 'Atraso médio'], ['pontuais', 'À hora'], ['viagens', 'Viagens'], ['n', 'Passagens']];
  $('#d-tabela').innerHTML = `<table><thead><tr>${cab.map(([c, t]) => `<th scope="col"${c === campo ? ` aria-sort="${sentido > 0 ? 'ascending' : 'descending'}"` : ''}><button type="button" data-ordem="${c}">${t}${c === campo ? (sentido > 0 ? ' ↑' : ' ↓') : ''}</button></th>`).join('')}</tr></thead><tbody>${
    linhas.slice(0, 200).map(r => { const [a, b] = NOME[grupo](r.id), q = grupo === 'linhas' && qualidade?.linhas.find(x => x.id === r.id); return `<tr><td><button type="button" data-abrir="${esc(r.id)}">${esc(a)}</button>${b ? ` <small>${esc(b)}</small>` : ''}</td><td>${sinal(r.media)}</td><td>${pct(r.pontuais)}</td><td>${r.viagens}${q?.previstas ? ` <small>de ${q.previstas}</small>` : ''}</td><td>${r.n}</td></tr>`; }).join('')}</tbody></table>`
    + (linhas.length > 200 ? `<p class="nota">A mostrar 200 de ${linhas.length}. Usa o filtro para ver as outras.</p>` : linhas.length ? '' : '<p class="nota">Nada encontrado.</p>');
}
const verViagens = tentar(async (coluna, id) => {
  const meu = ++pedido.viagens, r = await api('atrasos/viagens', {dia:diaAtual, [coluna]:id});
  if (meu !== pedido.viagens) return;
  $('#d-viagens').innerHTML = `<h3 tabindex="-1">${esc(NOME[coluna === 'linha' ? 'linhas' : 'veiculos'](id)[0])}, ${esc(data(diaAtual, {day:'numeric', month:'long'}))}: ${r.viagens.length} viagens</h3>` + r.viagens.map(v => {
    const p = v.paragens[0];
    return `<details><summary>${p ? relogio(p[1]).slice(0, 5) : ''} · ${coluna === 'linha' ? '' : 'linha ' + esc(v.linha) + ' '}para ${esc(v.destino)} · autocarro ${esc(v.veiculo)} · ${v.n ? sinal(v.media) : 'sem média'}</summary><button type="button" class="botao" data-viagem="${esc(v.viagem)}" data-linha="${esc(v.linha)}" data-hora="${p ? relogio(p[1]).slice(0, 5) : ''}">Ver onde perdeu tempo</button>${
      tabela(['Paragem', 'Horário', 'Passou', 'Diferença'], v.paragens.map(([id, a, b, k, boa = 1]) => [esc(nomeParagem(id)), relogio(a).slice(0, 5), (boa ? '' : '≈ ') + relogio(b), sinal(b - a) + (k ? '' : ' *')]))}</details>`;
  }).join('') + '<p class="nota">* Primeira paragem: é a hora a que o autocarro foi visto lá, não a que saiu. Não entra nas médias.<br>≈ Hora pouco certa, por falta de sinal. Também não entra.</p>';
  $('#d-viagens h3').focus();
});

/* ---------------------------------------------------------------- arranque */

for (const i of ['#m-linha', '#m-paragem', '#m-hora', '#m-tipo', '#m-dias']) $(i).addEventListener('change', verMedia);
$('#f-media').addEventListener('submit', e => { e.preventDefault(); verMedia(); });
for (const i of ['#o-hora', '#o-tipo', '#o-dias', '#o-dia', '#o-sentido']) $(i).addEventListener('change', () => { viagemPerfil = null; verPerfil(); });
$('#o-linha').addEventListener('change', () => { viagemPerfil = null; $('#o-sentido').innerHTML = ''; verPerfil(); });
$('#o-base').addEventListener('change', verPerfil);
$('#f-onde').addEventListener('submit', e => e.preventDefault());
$('#o-viagem').addEventListener('click', e => { if (e.target.closest('#o-todas')) { viagemPerfil = null; verPerfil(); } });
$('#d-viagens').addEventListener('click', e => {
  const b = e.target.closest('[data-viagem]');
  if (!b) return;
  viagemPerfil = {dia:diaAtual, viagem:b.dataset.viagem, hora:b.dataset.hora};
  $('#o-linha').value = b.dataset.linha; $('#o-sentido').innerHTML = ''; verPerfil(); $('#onde').scrollIntoView();
});
$('#m-linhas').addEventListener('click', e => { const b = e.target.closest('[data-linha]'); if (b) { $('#m-linha').value = b.dataset.linha; verMedia(); } });
$('#ranking').addEventListener('click', async e => {
  const b = e.target.closest('button'), r = rk.r, ultimo = diaCheio();
  if (!b || !r) return;
  if (b.id === 'r-todos') { rk.todos = !rk.todos; mostrarRanking(); return; }
  if (b.dataset.k) {
    const x = r.lista[b.dataset.k];
    if (rk.grupo === 'veiculos') { await abrirDia(r.inicio); verViagens('veiculo', x.id); return; }
    viagemPerfil = null; $('#o-linha').value = x.id; $('#o-sentido').innerHTML = `<option value="${esc(x.sentido)}" selected></option>`;
    verPerfil(); $('#onde').scrollIntoView(); return;
  }
  if (b.dataset.periodo) { rk.periodo = b.dataset.periodo; rk.dia = r.fim < ultimo ? r.fim : ultimo; }
  if (b.dataset.ranking) rk.grupo = b.dataset.ranking;
  if (b.id === 'r-antes') rk.dia = dias.filter(d => d.dia < r.inicio).pop().dia;
  if (b.id === 'r-depois') rk.dia = dias.find(d => d.dia > r.fim).dia;
  rk.todos = false; verRanking();
});
$('#d-dia').addEventListener('change', e => { if (e.target.value) abrirDia(e.target.value); });
$('#d-antes').addEventListener('click', () => { const d = dias.filter(d => d.dia < diaAtual).pop(); if (d) abrirDia(d.dia); });
$('#d-depois').addEventListener('click', () => { const d = dias.find(d => d.dia > diaAtual); if (d) abrirDia(d.dia); });
$('#d-filtro').addEventListener('input', () => { if (dadosDia) mostrarTabela(); });
document.querySelector('[aria-labelledby=t-dia]').addEventListener('click', e => { const b = e.target.closest('[data-grupo]'); if (b && dadosDia) { grupo = b.dataset.grupo; $('#d-filtro').value = ''; mostrarTabela(); } });
$('#d-tabela').addEventListener('click', e => {
  const o = e.target.closest('[data-ordem]'), a = e.target.closest('[data-abrir]');
  if (o) { const c = o.dataset.ordem; ordem = [c, ordem[0] === c ? -ordem[1] : c === 'id' ? 1 : -1]; mostrarTabela(); $(`[data-ordem=${c}]`).focus(); }
  if (a && grupo !== 'paragens') verViagens(grupo === 'linhas' ? 'linha' : 'veiculo', a.dataset.abrir);
  if (a && grupo === 'paragens') { $('#m-paragem').value = `${nomeParagem(a.dataset.abrir)} · ${a.dataset.abrir}`; $('#m-linha').value = ''; verMedia(); $('#t-media').scrollIntoView(); }
});

tentar(async () => {
  const [rede, ds] = await Promise.all([api('rede'), api('atrasos/dias')]);
  paragens = new Map(rede.paragens.map(p => [p[0], {nome:p[1]}]));
  for (const [, num, nome] of rede.linhas) if (!nomes.has(num)) nomes.set(num, nome);
  dias = ds.dias;
  $('#m-linha').insertAdjacentHTML('beforeend', [...nomes].map(([n, t]) => `<option value="${esc(n)}">${esc(n)} · ${esc(t)}</option>`).join(''));
  $('#o-linha').innerHTML = $('#m-linha').innerHTML.replace(/<option value="">.*?<\/option>/, '');
  $('#l-paragens').innerHTML = rede.paragens.map(p => `<option value="${esc(p[1])} · ${esc(p[0])}">${esc(p[5].join(', '))}</option>`).join('');
  $('#m-hora').insertAdjacentHTML('beforeend', Array.from({length:24}, (_, k) => (k + 5) % 24).map(h => `<option value="${h}">${h}h às ${(h + 1) % 24}h</option>`).join(''));
  $('#o-hora').insertAdjacentHTML('beforeend', [...$('#m-hora').options].slice(1).map(o => `<option value="${o.value}">das ${o.text}</option>`).join(''));
  const q = new URLSearchParams(location.search);
  for (const k of ['linha', 'hora', 'tipo']) if ([...$('#m-' + k).options].some(o => o.value === q.get(k))) $('#m-' + k).value = q.get(k);
  if ($('#m-linha').value) $('#o-linha').value = $('#m-linha').value; else if (nomes.has('2')) $('#o-linha').value = '2';
  if (paragens.has(q.get('paragem'))) $('#m-paragem').value = `${nomeParagem(q.get('paragem'))} · ${q.get('paragem')}`;
  if (!dias.length) { avisar('Ainda não há dados para mostrar.'); return; }
  $('#d-dia').min = dias[0].dia; $('#d-dia').max = dias[dias.length - 1].dia;
  $('#o-dia').min = dias[0].dia; $('#o-dia').max = dias[dias.length - 1].dia;
  rk.dia = diaCheio();
  await Promise.all([verMedia(), verRanking(), verPerfil(), abrirDia(diaCheio())]);
})();
})();
