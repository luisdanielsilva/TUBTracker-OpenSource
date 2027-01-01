'use strict';
/* Avisos: o que este telemóvel quer saber. A lista fica aqui e no servidor; quem manda é a daqui. */
const A = App.avisos, DIAS = {util:'Dias úteis', sabado:'Sábados', domingo:'Domingos e feriados'}, q = new URLSearchParams(location.search);
let linhas = new Map(), rede = null;
const iphone = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
const instalada = navigator.standalone || matchMedia('(display-mode: standalone)').matches;
function estado() {
  const negado = A.suportado && Notification.permission === 'denied', sim = A.suportado && A.dados.ligado && !negado;
  $('#a-estado').textContent = !A.suportado ? (iphone && !instalada ? 'No iPhone, os avisos só funcionam com a app instalada.' : 'Este browser não permite receber avisos.') : negado ? 'Os avisos estão bloqueados neste telemóvel.' : sim ? 'Os avisos estão ligados neste telemóvel.' : 'Liga os avisos para saberes quando o autocarro está a chegar.';
  $('#a-ajuda').hidden = sim || (A.suportado && !negado);
  $('#a-ajuda').innerHTML = !A.suportado ? (iphone ? '<a href="instalar.html">Ver como instalar</a>. Depois abre a app pelo ícone e volta aqui.' : 'Experimenta no Chrome, no Edge ou no Firefox.') : 'Abre as definições do telemóvel ou do browser e autoriza as notificações deste site.';
  $('#a-ligar').hidden = sim || !A.suportado || negado; $('#a-testar').hidden = $('#a-desligar').hidden = !sim;
  $('#a-perto').checked = A.dados.perto;
  const abertos = new Set([...document.querySelectorAll('#a-regras details[open]')].map(d => d.dataset.k));
  const cartao = (chave, num, nome, resumo, dentro, qual) => `<li><details data-k="${esc(chave)}"${abertos.has(chave) ? ' open' : ''}><summary class="item"><span class="num">${num}</span><span>${nome}<small>${resumo}</small></span><i class="seta" aria-hidden="true"></i></summary><div class="dentro">${dentro}<button type="button" class="botao apagar" data-apagar="${qual}">Apagar este aviso</button></div></details></li>`;
  const cartoes = A.dados.regras.map((r, i) => cartao(JSON.stringify(r), r.linha ? esc(linhas.get(r.linha) || '?') : '…', `<span translate="no">${esc(nomeParagem(r.paragem))}</span>`,
    `${r.linha ? '' : '<span>Qualquer linha</span> · '}<span>das ${esc(r.de)} às ${esc(r.ate)}</span>`,
    `<p><span>Dias:</span> ${r.dias.map(x => `<span>${DIAS[x]}</span>`).join(', ')}</p><p>Aviso ${r.antes} min antes de o autocarro chegar.</p><p><a href="./#paragem/${esc(encodeURIComponent(r.paragem))}">Ver os próximos autocarros nesta paragem</a></p>`, i));
  if (A.dados.perto) cartoes.unshift(cartao('perto', '◎', '<span>Perto de mim</span>', '<span>Qualquer linha</span> · <span>a qualquer hora</span>', '<p>Aviso 3 min antes, na paragem mais próxima que a app viu na última hora.</p>', 'perto'));
  $('#a-quantos').textContent = cartoes.length ? `(${cartoes.length})` : '';
  $('#a-parados').hidden = sim || !cartoes.length;
  $('#a-regras').innerHTML = cartoes.join('') || '<li><p class="nota">Ainda não tens avisos. Cria um em baixo.</p></li>';
}
/* O último aviso que chegou mesmo a este telemóvel: separa um problema nosso de um das definições. */
async function ultimo() {
  let u = null;
  try { u = await (await (await caches.open('avisos')).match('ultimo-aviso'))?.json(); } catch { /* browser sem esta memória */ }
  $('#a-ultimo').hidden = !u;
  if (!u) return;
  const d = new Date(u.hora), dois = x => String(x).padStart(2, '0');
  $('#a-ultimo').innerHTML = `<span>Último aviso recebido neste telemóvel: dia ${dois(d.getDate())}/${dois(d.getMonth() + 1)}, às ${dois(d.getHours())}:${dois(d.getMinutes())}.</span> <span translate="no">${esc(u.titulo)}</span><br>` + (u.erro ? `<span>O telemóvel não o conseguiu mostrar:</span> <span translate="no">${esc(u.erro)}</span>` : `<span>Se não o viste, o telemóvel está a escondê-lo. ${iphone ? 'Vê em Definições, Notificações, Autocarros, e confirma que não tens um modo de Concentração ligado.' : 'Vê as notificações desta app ou do browser nas definições do telemóvel, e confirma que o modo Não incomodar está desligado.'}</span>`);
}
setInterval(ultimo, 3000); ultimo();
const fazer = f => async (...a) => { try { avisar(); await f(...a); } catch (e) { avisar(e.message || 'Não foi possível guardar. Tenta outra vez.'); } estado(); };
function porParagens() {
  const l = $('#n-linha').value;
  $('#n-lista').innerHTML = rede.paragens.filter(p => p[5].length && (!l || p[4].includes(l))).map(([id, nome, , , , ds]) => `<option value="${esc(nome)} (${esc(id)})">${esc(ds.join(', '))}</option>`).join('');
}
function lerParagem() {
  const t = $('#n-paragem').value.trim(), l = $('#n-linha').value, id = (/\(([^()]+)\)$/.exec(t) || [, t])[1], serve = p => p[5].length && (!l || p[4].includes(l));
  const p = rede.paragens.find(p => p[0] === id);
  if (p) return serve(p) ? p[0] : null;
  const iguais = rede.paragens.filter(p => serve(p) && p[1].toLowerCase() === t.toLowerCase());
  return iguais.length === 1 ? iguais[0][0] : null;
}
$('#a-ligar').addEventListener('click', fazer(() => A.ligar()));
$('#a-desligar').addEventListener('click', fazer(() => A.desligar()));
$('#a-testar').addEventListener('click', fazer(async () => { await A.gravar(); const s = await A.subscricao(true), r = await A.pedir('avisos/experimentar', {endereco:s.endpoint}); avisar(r.enviado ? 'Aviso de teste enviado. Deve aparecer dentro de segundos.' : 'O serviço de avisos do telemóvel não aceitou o pedido. Desliga e volta a ligar os avisos.'); }));
$('#a-perto').addEventListener('change', fazer(async e => {
  A.dados.perto = e.target.checked;
  if (A.dados.perto && !App.posicao) App.localizar();     // quando a posição chegar, a casca envia a paragem
  if (A.dados.perto && !A.dados.ligado && A.suportado) await A.ligar(); else await A.gravar();
}));
$('#a-regras').addEventListener('click', fazer(async e => { const b = e.target.closest('[data-apagar]'); if (!b) return; if (b.dataset.apagar === 'perto') A.dados.perto = false; else A.dados.regras.splice(+b.dataset.apagar, 1); await A.gravar(); avisar('Aviso apagado.'); }));
$('#n-linha').addEventListener('change', () => { porParagens(); if (!lerParagem()) $('#n-paragem').value = ''; });
$('#a-nova').addEventListener('submit', async e => {
  e.preventDefault();
  const dias = [...document.querySelectorAll('[name=dia]:checked')].map(x => x.value), paragem = lerParagem();
  const erro = !paragem ? 'Escolhe uma paragem da lista. Há nomes repetidos, por isso conta o número.' : !dias.length ? 'Escolhe pelo menos um tipo de dia.' : A.dados.regras.length >= 20 ? 'Podes ter até 20 avisos.' : '';
  $('#n-erro').hidden = !erro; $('#n-erro').textContent = erro;
  if (erro) return;
  A.dados.regras.push({linha:$('#n-linha').value || null, paragem, de:$('#n-de').value, ate:$('#n-ate').value, dias, antes:+$('#n-antes').value});
  $('#n-paragem').value = '';
  await fazer(async () => { if (A.suportado && !A.dados.ligado) { App.guardar('avisos', A.dados); await A.ligar(); } else await A.gravar(); })();
});
tentar(async () => {
  rede = await api('rede'); paragens = new Map(rede.paragens.map(p => [p[0], p[1]])); linhas = new Map(rede.linhas.map(l => [l[0], l[1]]));
  $('#n-linha').insertAdjacentHTML('beforeend', rede.linhas.map(([id, num, nome]) => `<option value="${esc(id)}">${esc(num)} · ${esc(nome)}</option>`).join(''));
  if (linhas.has(q.get('linha'))) $('#n-linha').value = q.get('linha');
  if (paragens.has(q.get('paragem'))) $('#n-paragem').value = `${nomeParagem(q.get('paragem'))} (${q.get('paragem')})`;
  porParagens(); estado();
})();
estado();
