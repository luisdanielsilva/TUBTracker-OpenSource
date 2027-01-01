'use strict';
/* Escolher um sítio pelo nome: paragens, ruas e locais de Braga. Procura-se no telemóvel, sem pedir nada a ninguém. */
const limparTexto = t => t.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
const Sitios = {paragens:[], lugares:[], async carregar() {
  const [rede, l] = await Promise.all([api('rede'), fetch('lugares.json').then(r => r.json()).catch(() => ({lugares:[]}))]), num = new Map(rede.linhas.map(x => [x[0], x[1]]));
  paragens = new Map(rede.paragens.map(p => [p[0], p[1]]));
  Sitios.num = num;
  Sitios.paragens = rede.paragens.map(([id, nome, lat, lon, ls, ds]) => ({tipo:'paragem', id, nome, lat, lon, linhas:ls.map(x => num.get(x)), destinos:ds, chave:limparTexto(nome + ' ' + id)}));
  Sitios.lugares = l.lugares.map(([nome, tipo, zona, lat, lon]) => ({tipo:'lugar', nome, que:tipo, zona, lat, lon, chave:limparTexto(nome)}));
}, procurar(texto, quantos = 8) {
  const q = limparTexto(texto), ps = q.split(' ').filter(x => x && !/^(rua|r|de|da|do|das|dos|avenida|av)$/.test(x)), ver = ps.length ? ps : q.split(' ').filter(Boolean);
  if (q.length < 2) return [];
  const nota = s => (s.chave === q || s.id === q ? 0 : s.chave.startsWith(q) ? 1 : (' ' + s.chave).includes(' ' + ver[0]) ? 2 : 3) + (s.tipo === 'paragem' ? .3 : s.que === 'Rua' ? .2 : 0);
  return [...Sitios.paragens, ...Sitios.lugares].filter(s => ver.every(p => s.chave.includes(p))).map(s => [nota(s), s]).sort((a, b) => a[0] - b[0] || a[1].nome.length - b[1].nome.length).slice(0, quantos).map(x => x[1]);
}, perto(p, raio, min, max) {
  const l = Sitios.paragens.filter(s => s.destinos.length || raio > 0).map(s => ({s, d:App.metros(p, s)})).sort((a, b) => a.d - b.d);
  return l.slice(0, Math.min(max, Math.max(min, l.filter(x => x.d <= raio).length)));
}};
/* Caixa de texto com sugestões por baixo. aoEscolher(sítio); «extra» são escolhas fixas, como a posição da pessoa. */
function caixaDeSitios(caixa, aoEscolher, extra = () => []) {
  const lista = document.createElement('ul');
  let opcoes = [], marcada = -1;
  lista.className = 'sugestoes'; lista.id = caixa.id + '-s'; lista.hidden = true; lista.setAttribute('role', 'listbox');
  for (const [k, v] of Object.entries({role:'combobox', 'aria-autocomplete':'list', 'aria-controls':lista.id, 'aria-expanded':'false'})) caixa.setAttribute(k, v);
  caixa.after(lista);
  const fechar = () => { lista.hidden = true; marcada = -1; caixa.setAttribute('aria-expanded', 'false'); caixa.removeAttribute('aria-activedescendant'); };
  const pintar = () => {
    lista.innerHTML = opcoes.map((s, k) => `<li role="option" id="${lista.id}-${k}" data-k="${k}" aria-selected="${k === marcada}"><span${s.tipo === 'paragem' || s.tipo === 'lugar' ? ' translate="no"' : ''}>${esc(s.nome)}</span><small>${s.tipo === 'paragem' ? `<span>Paragem ${esc(s.id)}</span>${s.destinos.length ? ` · <span>para ${esc(s.destinos.join(', '))}</span>` : ''}` : s.tipo === 'lugar' ? `<span>${esc(s.que)}</span>${s.zona ? ` · <span translate="no">${esc(s.zona)}</span>` : ''}` : ''}</small></li>`).join('');
    lista.hidden = !opcoes.length; caixa.setAttribute('aria-expanded', String(!!opcoes.length));
    if (marcada >= 0) caixa.setAttribute('aria-activedescendant', `${lista.id}-${marcada}`); else caixa.removeAttribute('aria-activedescendant');
  };
  const escolher = k => { const s = opcoes[k]; if (!s) return; fechar(); aoEscolher(s); };
  const ver = () => { opcoes = [...(caixa.value.trim().length < 2 ? extra() : []), ...Sitios.procurar(caixa.value)]; marcada = -1; pintar(); };
  caixa.addEventListener('input', ver);
  caixa.addEventListener('focus', () => { caixa.select(); opcoes = extra(); marcada = -1; pintar(); });
  caixa.addEventListener('blur', () => setTimeout(fechar, 200));
  caixa.addEventListener('keydown', e => {
    if (e.key === 'Escape') return fechar();
    if (e.key === 'Enter' && !lista.hidden) { e.preventDefault(); return escolher(Math.max(0, marcada)); }
    if (e.key !== 'ArrowDown' && e.key !== 'ArrowUp' || !opcoes.length) return;
    e.preventDefault(); marcada = (marcada + (e.key === 'ArrowDown' ? 1 : marcada < 0 ? 0 : -1) + opcoes.length) % opcoes.length; pintar();
  });
  lista.addEventListener('pointerdown', e => e.preventDefault());
  lista.addEventListener('click', e => { const l = e.target.closest('[data-k]'); if (l) escolher(+l.dataset.k); });
}
