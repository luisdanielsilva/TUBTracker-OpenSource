'use strict';
/* Linhas: lista com filtros e, para cada uma, percurso, paragens com coroa e horário nos dois sentidos. */
const limpa = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
const q = new URLSearchParams(location.search), qual = q.get('linha');
const euros = p => new Intl.NumberFormat(Idioma.local, {style:'currency', currency:'EUR'}).format(p);
const hm = m => `${String(Math.floor(m / 60) % 24).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
const selo = c => c ? `<span class="coroa c${esc(c)}" title="Coroa ${esc(c)}">${esc(c)}</span>` : '';
let rede = null, hoje = null, filtro = ['agora', 'hoje'].includes(q.get('ver')) ? q.get('ver') : 'todas';

/* -------------------------------------------------------------- lista */
function listar() {
  const t = limpa($('#q').value).split(/\s+/).filter(Boolean), nomes = new Map();
  for (const [, nome, , , ls] of rede.paragens) for (const l of ls) nomes.set(l, (nomes.get(l) || '') + ' ' + nome);
  const ls = rede.linhas.filter(([id, num, nome]) => {
    const h = hoje.linhas[id], chave = limpa(num + ' ' + nome + (t.join('').length > 2 ? nomes.get(id) || '' : ''));
    return (filtro === 'todas' || (filtro === 'agora' ? h.agora : h.viagens)) && t.every(x => /^\d+$/.test(x) ? num.startsWith(x) : chave.includes(x));
  });
  $('#conta').textContent = ls.length === 1 ? '1 linha' : ls.length ? `${ls.length} linhas` : filtro === 'agora' ? 'Nenhuma linha a circular agora com esta pesquisa.' : 'Nenhuma linha encontrada.';
  $('#linhas').innerHTML = ls.map(([id, num, nome]) => {
    const h = hoje.linhas[id];
    return `<li><a class="item" href="rotas.html?linha=${esc(encodeURIComponent(id))}"><span class="num" translate="no">${esc(num)}</span><span><span translate="no">${esc(nome)}</span><small>${h.viagens ? `${h.viagens} ${h.viagens === 1 ? 'viagem hoje' : 'viagens hoje'}` : 'Hoje não há viagens'}</small></span>${h.agora ? `<em>${h.agora} a circular</em>` : ''}<span>${h.coroas.map(selo).join(' ')}</span></a></li>`;
  }).join('');
}
async function lista() {
  [rede, hoje] = await Promise.all([api('rede'), api('hoje')]);
  const marcar = () => document.querySelectorAll('[data-filtro]').forEach(b => b.setAttribute('aria-pressed', b.dataset.filtro === filtro));
  document.querySelectorAll('[data-filtro]').forEach(b => b.addEventListener('click', () => { filtro = b.dataset.filtro; history.replaceState(null, '', filtro === 'todas' ? 'rotas.html' : '?ver=' + filtro); marcar(); listar(); }));
  $('#q').addEventListener('input', listar);
  marcar(); listar();
  setInterval(async () => { if (!document.hidden) try { hoje = await api('hoje'); listar(); } catch { /* fica a lista que havia */ } }, 60000);
}

/* ---------------------------------------------------------- uma linha */
let d = null, sentido = 0, viagem = 0, sitios = null;
const S = () => d.sentidos[sentido];
const minutoAgora = () => { const [h, m] = new Intl.DateTimeFormat('pt-PT', {hour:'2-digit', minute:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'}).format(new Date()).split(':'); return +h * 60 + +m; };
const ehHoje = () => d.dia === d.hoje;
/* Os horários contam-se desde o meio-dia menos 12 horas, para baterem certo nos dias em que a hora muda. */
const inicioDia = dia => { const m = Date.parse(dia + 'T12:00:00Z') / 1000, h = +new Intl.DateTimeFormat('en-GB', {hour:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'}).format(new Date(m * 1000)); return m - (h - 12) * 3600 - 43200; };
const passouViagem = v => ehHoje() && v[3][v[3].length - 1] < minutoAgora();
function proximaViagem() { const k = ehHoje() ? S().viagens.findIndex(v => v[3][0] >= minutoAgora()) : 0; return k < 0 ? Math.max(0, S().viagens.length - 1) : k; }

function desenharLinha(mapaTambem) {
  const s = S(), v = s.viagens[viagem], coroas = [...new Set(d.sentidos.flatMap(x => x.pedacos.map(p => p[0])))].filter(Boolean).sort();
  $('#l-sentidos').innerHTML = d.sentidos.map((x, i) => `<button type="button" class="botao" data-i="${i}" aria-pressed="${i === sentido}">Para ${esc(x.destino)} <small>desde ${esc(nomeParagem(x.inicio))} · ${x.viagens.length} ${x.viagens.length === 1 ? 'viagem' : 'viagens'}</small></button>`).join('');
  $('#l-legenda').innerHTML = coroas.map(c => `<span>${selo(c)} Coroa ${esc(c)}</span>`).join('');
  $('#l-partida').innerHTML = s.viagens.map((x, k) => `<option value="${k}"${k === viagem ? ' selected' : ''}>${hm(x[3][0])} → ${esc(x[2])}</option>`).join('') || '<option>Sem viagens neste dia</option>';
  $('#l-partida').disabled = !v; $('#v-antes').disabled = !(viagem > 0); $('#v-depois').disabled = !(viagem < s.viagens.length - 1);
  const ps = s.padroes[v ? v[1] : 0], nas = ps.map(p => d.coroas[p]), n = new Set(nas.filter(Boolean)).size, p1 = d.precos['1'], p2 = d.precos['2'];
  $('#l-tarifa').innerHTML = (n > 1 ? 'Esta viagem passa pelas duas coroas.' : 'Esta viagem fica toda na mesma coroa.') + (p1 && p2 ? ` <span>Bilhete a bordo: ${euros(p1)} numa coroa${n > 1 ? `, ${euros(p2)} se mudares de coroa` : ''}.</span>` : '') + ' <a href="https://tub.pt/tarifario/" target="_blank" rel="noopener">Confirmar preços na TUB</a>';
  $('#l-paragens').innerHTML = ps.map((p, k) => {
    const c = d.coroas[p], antes = k && d.coroas[ps[k - 1]], m = v && v[3][k];
    const seguir = v && k < ps.length - 1 && !d.desvios?.[p] && (d.dia > d.hoje || ehHoje() && m >= minutoAgora()) ? App.seguir.botao({v:v[0], l:qual, num:d.linha[1], d:v[2], p, nome:nomeParagem(p), h:inicioDia(d.dia) + m * 60}) : '';
    return (k && c !== antes ? `<li class="muda c${esc(c)}">Muda para a coroa ${esc(c)}</li>` : '') +
      `<li class="c${esc(c)}${v && ehHoje() && m < minutoAgora() ? ' passou' : ''}${seguir ? ' com-botao' : ''}"><a class="item" href="./#paragem/${esc(encodeURIComponent(p))}"><span class="ponto"></span><span><span translate="no">${k + 1}. ${esc(nomeParagem(p))}</span>${d.desvios?.[p] ? '<small class="desviada">Desvio: não tem passado aqui</small>' : ''}</span>${selo(c)}<time>${v ? hm(m) : '–'}</time></a>${seguir}</li>`;
  }).join('');
  $('#l-horario').innerHTML = d.sentidos.map((x, i) => {
    const horas = new Map();
    x.viagens.forEach((y, k) => { const h = Math.floor(y[3][0] / 60); if (!horas.has(h)) horas.set(h, []); horas.get(h).push([y, k]); });
    const curtas = x.viagens.some(y => y[2] !== x.destino);
    return `<div><h3>Para ${esc(x.destino)}</h3>${horas.size ? `<div class="horario-grelha">${[...horas].map(([h, l]) => `<b>${String(h % 24).padStart(2, '0')}</b><div>${l.map(([y, k]) => `<button type="button" data-s="${i}" data-v="${k}" class="${passouViagem(y) ? 'ja' : ''}" aria-label="Partida às ${hm(y[3][0])}" aria-pressed="${i === sentido && k === viagem}">${String(y[3][0] % 60).padStart(2, '0')}${y[2] !== x.destino ? '*' : ''}</button>`).join('')}</div>`).join('')}</div>` : '<p class="nota">Sem viagens neste dia.</p>'}${curtas ? '<p class="nota">* Viagem com outro destino. Toca para veres qual.</p>' : ''}</div>`;
  }).join('');
  if (!mapaTambem) return;
  const linhas = s.pedacos.map(([c, t]) => ({type:'Feature', properties:{coroa:c}, geometry:{type:'LineString', coordinates:descodificar(t, 2).map(([la, lo]) => [lo / 1e5, la / 1e5])}}));
  const pos = new Map(rede.paragens.map(p => [p[0], p]));
  sitios.por('percurso', linhas);
  sitios.por('sitios', ps.filter(p => pos.has(p)).map((p, k) => pontoEm(pos.get(p)[3], pos.get(p)[2], {id:p, nome:pos.get(p)[1], coroa:d.coroas[p], tipo:'', ordem:k, grande:false})));
  sitios.enquadrar(linhas.flatMap(l => l.geometry.coordinates));
}
const verDia = tentar(async dia => {
  const antes = d && S()?.destino;
  d = await api('horarios/' + encodeURIComponent(qual), dia ? {dia} : null);
  const k = d.sentidos.findIndex(s => s.destino === antes); sentido = k < 0 ? 0 : k; viagem = proximaViagem();
  $('#l-dia').value = d.dia; if (d.valido_ate) $('#l-dia').max = d.valido_ate;
  const t = data(d.dia, {weekday:'long', day:'numeric', month:'long'});
  $('#l-tipo').innerHTML = `<span>${esc(t)}</span>: <span>horário de ${esc(d.tipo)}</span>`;
  desenharLinha(true);
});
async function linha() {
  $('#lista-linhas').hidden = true; $('#uma-linha').hidden = false; $('.cimo h1').hidden = true;
  rede = await api('rede'); paragens = new Map(rede.paragens.map(p => [p[0], p[1]]));
  const l = rede.linhas.find(x => x[0] === qual);
  if (!l) { $('#uma-linha').hidden = true; throw Error('Esta linha não existe no horário atual.'); }
  $('#l-num').textContent = l[1]; $('#l-nome').textContent = l[2].replace(/ - /g, ' ↔ ');
  document.title = `${Idioma.t('Linha')} ${l[1]} · ${Idioma.t('Autocarros de Braga')}`;
  $('#l-vivo').href = './#linha/' + encodeURIComponent(qual); $('#l-avisar').href = 'avisos.html?linha=' + encodeURIComponent(qual);
  sitios = criarSitios(p => { location.href = './#paragem/' + encodeURIComponent(p.id); });
  const escolher = (s, v) => { const mudou = s !== sentido || S().viagens[v]?.[1] !== S().viagens[viagem]?.[1]; sentido = s; viagem = v; desenharLinha(mudou); };
  $('#l-sentidos').addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) { sentido = +b.dataset.i; viagem = proximaViagem(); desenharLinha(true); } });
  $('#l-horario').addEventListener('click', e => { const b = e.target.closest('[data-v]'); if (b) { escolher(+b.dataset.s, +b.dataset.v); $('#t-par').scrollIntoView({block:'start'}); } });
  $('#l-partida').addEventListener('change', e => escolher(sentido, +e.target.value));
  $('#v-antes').addEventListener('click', () => escolher(sentido, viagem - 1)); $('#v-depois').addEventListener('click', () => escolher(sentido, viagem + 1));
  $('#l-dia').addEventListener('change', e => { if (e.target.value) verDia(e.target.value); });
  document.querySelectorAll('[data-dia]').forEach(b => b.addEventListener('click', () => { const x = new Date(d.hoje + 'T12:00:00Z'); x.setUTCDate(x.getUTCDate() + +b.dataset.dia); verDia(x.toISOString().slice(0, 10)); }));
  await verDia();
}
tentar(qual ? linha : lista)();
