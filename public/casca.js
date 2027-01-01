'use strict';
/* O que faz disto uma app, igual em todas as páginas: barra de cima, menu, idioma, posição da pessoa e avisos. */
(() => {
  const MX = 83300, MY = 111200;
  const ler = (k, p) => { try { return JSON.parse(localStorage.getItem(k)) ?? p; } catch { return p; } };
  const guardar = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* modo privado */ } };
  const i = d => `<svg viewBox="0 0 24 24" aria-hidden="true">${d}</svg>`;
  const MENU = [
    ['./', 'Início', '<path d="M4 11 12 4l8 7v9h-5v-6H9v6H4z"/>'],
    ['caminho.html', 'Como chegar', '<path d="M12 3 21 12 12 21 3 12z"/><path d="M9 15v-3h6M13 9.500l2.500 2.500-2.500 2.500"/>'],
    ['proximo.html', 'Próximo autocarro', '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.500 2"/>'],
    ['rotas.html', 'Linhas', '<circle cx="6" cy="5" r="2.5"/><circle cx="18" cy="19" r="2.5"/><path d="M8.5 5H15a3.5 3.5 0 0 1 0 7H9a3.5 3.5 0 0 0 0 7h6.5"/>'],
    ['perto.html', 'Perto de mim', '<path d="M12 21s7-6.2 7-11.5a7 7 0 0 0-14 0C5 14.8 12 21 12 21z"/><circle cx="12" cy="9.5" r="2.5"/>'],
    ['avisos.html', 'Avisos', '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4"/>'],
    ['apoio.html', 'Apoio', '<path d="M4 5h16v11H10l-5 4v-4H4z"/>'],
    ['informacoes.html', 'Informações', '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 7v.5"/>'],
    null,
    ['estatisticas', 'Estatísticas', '<path d="M5 20v-7M12 20V4M19 20v-11"/>'],
    ['instalar.html', 'Instalar no telemóvel', '<path d="M12 3v11M8 10l4 4 4-4M5 20h14"/>', 'so-browser']
  ];
  const PT = '<svg class="bandeira" viewBox="0 0 30 20" aria-hidden="true"><path fill="#da291c" d="M0 0h30v20H0z"/><path fill="#046a38" d="M0 0h12v20H0z"/><circle cx="12" cy="10" r="4.2" fill="#ffe900"/><path fill="#fff" stroke="#da291c" stroke-width="1.2" d="M10 7.500h4v3a2 2 0 0 1-4 0z"/></svg>';
  const GB = '<svg class="bandeira" viewBox="0 0 30 20" aria-hidden="true"><path fill="#012169" d="M0 0h30v20H0z"/><path stroke="#fff" stroke-width="4" d="m0 0 30 20M30 0 0 20"/><path stroke="#c8102e" stroke-width="1.6" d="m0 0 30 20M30 0 0 20"/><path stroke="#fff" stroke-width="6.5" d="M15 0v20M0 10h30"/><path stroke="#c8102e" stroke-width="3.8" d="M15 0v20M0 10h30"/></svg>';
  const aqui = location.pathname.split('/').pop().replace('.html', '') || './';
  const grupo = {ranking:'estatisticas', atrasos:'estatisticas', trocos:'estatisticas', rever:'estatisticas', eventos:'estatisticas', index:'./'}[aqui] || aqui;

  const barra = document.createElement('div');
  barra.id = 'app-barra';
  barra.innerHTML = `<button id="app-menu-b" type="button" aria-label="Abrir o menu" aria-haspopup="dialog">${i('<path d="M4 7h16M4 12h16M4 17h16"/>')}</button>
    <a href="./" class="app-nome"><b>Autocarros de Braga</b><small>Site não oficial</small></a>
    <button id="app-idioma" type="button" aria-label="${Idioma.en ? 'Mudar para português' : 'Change to English'}" title="${Idioma.en ? 'Português' : 'English'}">${Idioma.en ? PT : GB}</button>`;
  const menu = document.createElement('dialog');
  menu.id = 'app-menu';
  menu.setAttribute('aria-label', 'Menu');
  menu.innerHTML = `<div class="app-menu-topo"><img src="icone-192.png" alt="" width="44" height="44"><b>Autocarros de Braga</b><button type="button" id="app-fechar" aria-label="Fechar o menu">${i('<path d="m6 6 12 12M18 6 6 18"/>')}</button></div>
    <nav aria-label="Menu">${MENU.map(m => m ? `<a href="${m[0]}" class="${m[3] || ''}"${m[0].replace('.html', '') === grupo ? ' aria-current="page"' : ''}>${i(m[2])}<span>${m[1]}</span></a>` : '<hr>').join('')}</nav>
    <p>Este site é independente e não tem ligação à TUB.</p>
    <p id="app-versao" hidden></p>`;
  document.body.prepend(barra);
  document.body.append(menu);
  const fechar = () => menu.close();
  barra.querySelector('#app-menu-b').addEventListener('click', () => menu.showModal());
  menu.querySelector('#app-fechar').addEventListener('click', fechar);
  menu.addEventListener('click', e => {
    if (e.target === menu) fechar();
    const a = e.target.closest('a');
    if (a && a.getAttribute('href') === './' && grupo === './') { e.preventDefault(); location.hash = ''; fechar(); }   // já se está no mapa
  });
  barra.querySelector('#app-idioma').addEventListener('click', () => Idioma.mudar());
  barra.querySelector('.app-nome').addEventListener('click', e => { if (grupo === './') { e.preventDefault(); location.hash = ''; } });

  /* ----------------------------------------------------------- versão */

  // O telemóvel reabre a app com a página que ficou em memória. Ao voltar, vê-se se há outra mais nova e recarrega-se.
  let minha = null;
  const caixaVersao = menu.querySelector('#app-versao'), aEscrever = () => menu.open || [...document.querySelectorAll('textarea, input[type=text], input[type=search], input[type=email], input:not([type])')].some(c => c.value.trim() && c.value !== c.defaultValue);
  async function verVersao(voltou) {
    navigator.serviceWorker?.getRegistration?.().then(r => r?.update()).catch(() => {});
    let v;
    try { const r = await fetch('api/versao', {cache:'no-store'}); if (!r.ok) return; v = (await r.json()).versao; } catch { return; }
    if (!v) return;
    minha ??= v;
    if (v !== minha && voltou && !aEscrever()) return location.reload();
    const d = new Date(minha * 1000), dois = x => String(x).padStart(2, '0');
    caixaVersao.hidden = false;
    caixaVersao.innerHTML = `<span>Versão de ${dois(d.getDate())}/${dois(d.getMonth() + 1)}/${d.getFullYear()}, às ${dois(d.getHours())}:${dois(d.getMinutes())}.</span> <span>${v === minha ? 'É a mais recente.' : 'Há uma versão mais nova.'}</span><br><button type="button" class="botao" id="app-atualizar">Atualizar agora</button>`;
    barra.classList.toggle('ha-nova', v !== minha);
  }
  caixaVersao.addEventListener('click', e => { if (e.target.closest('#app-atualizar')) location.reload(); });
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') verVersao(true); });
  setInterval(() => { if (document.visibilityState === 'visible') verVersao(false); }, 600000);
  verVersao(false);

  /* ---------------------------------------------------------- posição */

  const ouvintes = new Set();
  let vigia = null;
  const App = window.App = {posicao:null, erroPosicao:'', ler, guardar,
    metros:(a, b) => Math.hypot((a.lon - b.lon) * MX, (a.lat - b.lat) * MY),
    distancia:m => m < 1000 ? `${Math.round(m / 10) * 10} m` : `${(m / 1000).toFixed(1).replace('.', ',')} km`,
    emBraga:p => p.lat > 41.36 && p.lat < 41.75 && p.lon > -8.75 && p.lon < -8.1,
    aoMover(f) { ouvintes.add(f); if (App.posicao || App.erroPosicao) f(App.posicao); },
    /* Segue a pessoa enquanto a página estiver aberta. */
    localizar() {
      const dizer = () => ouvintes.forEach(f => f(App.posicao));
      if (!navigator.geolocation || !isSecureContext) { App.erroPosicao = 'O teu browser não permite saber a localização nesta página.'; return dizer(); }
      if (vigia !== null) { navigator.geolocation.clearWatch(vigia); vigia = null; }
      vigia = navigator.geolocation.watchPosition(p => {
        const nova = {lat:p.coords.latitude, lon:p.coords.longitude, precisao:p.coords.accuracy};
        guardar('localizar', true);
        App.erroPosicao = '';
        if (App.posicao && App.metros(App.posicao, nova) < 8) return;      // o GPS treme mesmo com a pessoa parada
        App.posicao = nova; dizer();
      }, e => {
        if (e.code === 1) { guardar('localizar', false); App.posicao = null; }
        if (App.posicao) return;
        App.erroPosicao = {1:'Não deste autorização para usar a localização. Podes mudar isso nas definições do browser.', 3:'A localização demorou demasiado. Tenta outra vez.'}[e.code] || 'Não foi possível saber onde estás.';
        dizer();
      }, {enableHighAccuracy:true, timeout:20000, maximumAge:15000});
    }};
  // Quem já autorizou uma vez não precisa de voltar a pedir.
  const lembrar = () => { if (ler('localizar', false)) App.localizar(); };
  if (navigator.permissions?.query) navigator.permissions.query({name:'geolocation'}).then(p => { if (p.state === 'granted') App.localizar(); else if (p.state === 'prompt') lembrar(); }, lembrar);
  else lembrar();

  /* ----------------------------------------------------------- avisos */

  const A = App.avisos = {dados:{ligado:false, perto:false, regras:[], ...ler('avisos', {})},
    suportado:'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window,
    async pedir(caminho, corpo) {
      let r;
      try { r = await fetch('api/' + caminho, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(corpo)}); } catch { throw Error('Sem ligação ao servidor.'); }
      const c = await r.json().catch(() => null);
      if (!r.ok || !c) throw Error(c?.erro || 'O servidor não respondeu como devia. Tenta outra vez.');
      return c;
    },
    async subscricao(criar) {
      const reg = await navigator.serviceWorker.register('sw.js');
      await navigator.serviceWorker.ready;
      const s = await reg.pushManager.getSubscription();
      if (s || !criar) return s;
      const r = await fetch('api/avisos/chave'), c = await r.json().catch(() => null);
      if (!r.ok || !c?.chave) throw Error('Os avisos ainda não estão disponíveis no servidor. Tenta mais tarde.');
      const b = atob(c.chave.replace(/-/g, '+').replace(/_/g, '/'));
      return reg.pushManager.subscribe({userVisibleOnly:true, applicationServerKey:Uint8Array.from(b, x => x.charCodeAt(0))});
    },
    async gravar() {
      guardar('avisos', A.dados);
      if (!A.dados.ligado) return;
      const s = await A.subscricao(true);
      await A.pedir('avisos/gravar', {endereco:s.endpoint, lingua:Idioma.en ? 'en' : 'pt', regras:A.dados.regras, perto:A.dados.perto ? await paragemPerto() : null});
    },
    async ligar() {
      if (await Notification.requestPermission() !== 'granted') throw Error('Não deste autorização para mostrar avisos. Podes mudar isso nas definições do telemóvel.');
      A.dados.ligado = true;
      try { await A.gravar(); } catch (e) { A.dados.ligado = false; guardar('avisos', A.dados); throw e; }
    },
    async desligar() {
      const s = await A.subscricao(false);
      if (s) { await A.pedir('avisos/apagar', {endereco:s.endpoint}); await s.unsubscribe(); }
      A.dados.ligado = false; guardar('avisos', A.dados);
    }};
  let rede = null, ultima = null, enviada = 0;
  /* O servidor só recebe o número da paragem, nunca a posição. */
  async function paragemPerto() {
    if (!App.posicao || !App.emBraga(App.posicao)) return null;
    rede ||= (await (await fetch('api/rede')).json()).paragens;
    let melhor = null, d = 1000;
    for (const [id, , lat, lon, , destinos] of rede) { const x = destinos.length ? App.metros(App.posicao, {lat, lon}) : Infinity; if (x < d) { d = x; melhor = id; } }
    return melhor;
  }
  async function acompanhar() {
    if (!A.suportado || !A.dados.ligado || !A.dados.perto || Notification.permission !== 'granted') return;
    try {
      const p = await paragemPerto();
      if (p === ultima && Date.now() - enviada < 600000) return;
      ultima = p; enviada = Date.now();
      await A.gravar();
    } catch { enviada = 0; }                              // tenta-se outra vez quando a pessoa se mexer
  }
  App.aoMover(p => { if (p) acompanhar(); });
  setInterval(() => { if (!document.hidden) acompanhar(); }, 60000);
})();
