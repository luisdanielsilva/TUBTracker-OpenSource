'use strict';
/* Português por omissão, inglês à escolha. O site está escrito em português; em inglês, este ficheiro troca os textos à medida que
   aparecem na página. As traduções estão em en.js: nas chaves, # vale por um número. Nomes de ruas e de paragens ficam como estão. */
(() => {
  let guardada = null;
  try { guardada = localStorage.getItem('idioma'); } catch { /* modo privado */ }
  const en = guardada === 'en';
  const I = window.Idioma = {en, local:en ? 'en-GB' : 'pt-PT', t:x => x, faltam:new Set(),
    mudar() { try { localStorage.setItem('idioma', en ? 'pt' : 'en'); } catch { /* modo privado */ } location.reload(); }};
  if (!en) return;
  document.documentElement.lang = 'en';
  document.write('<script src="en.js"><\/script>');
  const NUM = /\d+(?:[.,:]\d+)*/g, ATRIBUTOS = ['placeholder', 'aria-label', 'title', 'label'];
  const numero = n => /^\d+,\d{1,2}$/.test(n) ? n.replace(',', '.') : n;
  const feitos = new WeakMap();
  I.t = bruto => {
    const s = bruto.replace(/\s+/g, ' ').trim();
    if (!/\p{L}/u.test(s)) return bruto.replace(/\d+,\d+/g, numero);
    const D = window.TEXTOS_EN, R = window.REGRAS_EN;
    if (!D) return bruto;
    const ns = s.match(NUM) || [], chave = s.replace(NUM, '#');
    let r = D[s] ?? D[chave];
    if (r !== undefined) { let i = 0; r = r.replace(/#(\d)?/g, (_, k) => numero(ns[k ? k - 1 : i++] ?? '')); }
    else if (s.includes(' · ')) r = s.split(' · ').map(p => p && I.t(p)).join(' · ');
    else for (const [re, por] of R) { const m = re.exec(s); if (m) { r = typeof por === 'function' ? por(m, I.t) : s.replace(re, por); break; } }
    for (const sep of [/(?<=[.!?:]) (?=[\p{Lu}\d«“])/u, /, (?=linhas? )/]) {        // frases compostas: traduz-se cada parte
      if (r !== undefined) break;
      const partes = s.split(sep);
      if (partes.length > 1) r = partes.map(p => p && I.t(p)).join(sep.source[0] === ',' ? ', ' : ' ');
    }
    if (r === undefined) for (const [a, b] of [['· ', ''], ['', ' ·'], [', ', ''], ['(', ')'], ['', ':'], ['', ',']]) {   // pontas soltas à volta de um número a cores
      if (s.length > a.length + b.length && s.startsWith(a) && s.endsWith(b)) { r = a + I.t(s.slice(a.length, s.length - b.length)) + b; break; }
    }
    if (r === undefined) { I.faltam.add(s); return bruto; }
    return bruto.match(/^\s*/)[0] + r + bruto.match(/\s*$/)[0];
  };
  const texto = n => {
    if (feitos.get(n) === n.data || n.parentNode?.closest?.('script,style,[translate=no]')) return;
    const r = I.t(n.data); feitos.set(n, r); if (r !== n.data) n.data = r;
  };
  const atributos = e => { for (const a of ATRIBUTOS) { const v = e.getAttribute(a); if (v && feitos.get(e)?.[a] !== v) { const r = I.t(v); feitos.set(e, {...feitos.get(e), [a]:r}); if (r !== v) e.setAttribute(a, r); } } };
  const tudo = raiz => {
    if (raiz.nodeType === 3) return texto(raiz);
    if (raiz.nodeType !== 1) return;
    const w = document.createTreeWalker(raiz, 5);
    for (let n = raiz; n; n = w.nextNode()) n.nodeType === 3 ? texto(n) : atributos(n);
  };
  new MutationObserver(ms => { for (const m of ms) m.type === 'childList' ? m.addedNodes.forEach(tudo) : m.type === 'characterData' ? texto(m.target) : atributos(m.target); })
    .observe(document.documentElement, {childList:true, subtree:true, characterData:true, attributes:true, attributeFilter:ATRIBUTOS});
})();
