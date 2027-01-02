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
  /* ---------------------------------------------- seguir um autocarro */

  /* Segue-se uma viagem até uma paragem. Fica só neste telemóvel: {v:viagem, l:linha, num, d:destino, p:paragem, nome, h:hora do horário}
     e, se já se souber, sai:{p, nome, h}, a paragem de saída. «dentro» diz que a pessoa já entrou. */
  const escapar = t => String(t ?? '').replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';');
  const HM = new Intl.DateTimeFormat('pt-PT', {hour:'2-digit', minute:'2-digit', hourCycle:'h23', timeZone:'Europe/Lisbon'}), hm = s => HM.format(new Date(s * 1000));
  const DIA = new Intl.DateTimeFormat(Idioma.local, {weekday:'long', day:'numeric', month:'long', timeZone:'Europe/Lisbon'});
  const faixa = document.createElement('div');
  faixa.id = 'app-seguir'; faixa.hidden = true; faixa.setAttribute('role', 'region'); faixa.setAttribute('aria-label', 'Autocarro que estás a seguir');
  document.body.append(faixa);
  let pedida = 0, emCurso = null, acerto = 0;
  const Sg = App.seguir = {dados:ler('seguir', null), viagem:null, perdida:false, seguinte:null, em:0,
    agora:() => Date.now() / 1000 + acerto,
    igual:x => !!Sg.dados && Sg.dados.v === x.v && Sg.dados.p === x.p && Math.abs(Sg.dados.h - x.h) < 120,
    botao(x) { const sim = Sg.igual(x); return `<button type="button" class="b-seguir" data-seguir="${escapar(JSON.stringify(x))}" aria-pressed="${sim}">${sim ? 'A seguir este' : 'Seguir'}</button>`; },
    comecar(x) { Sg.dados = x; Sg.viagem = Sg.seguinte = null; Sg.perdida = false; Sg.em = 0; gravarSeguido(); Sg.ver(true); },
    mudar(x) { if (Sg.dados) { Object.assign(Sg.dados, x); gravarSeguido(); } },
    parar() { Sg.dados = Sg.viagem = Sg.seguinte = null; gravarSeguido(); },
    /* A paragem que interessa agora: onde se entra ou, já lá dentro, onde se sai. */
    alvo() { const g = Sg.dados; return g.dentro ? g.sai || null : g; },
    /* {estado, hora, vivo, faltam, k}: espera (ainda sem GPS), vivo, passou, suprimida, saltada, perdida ou escolher (falta dizer onde sai) */
    situacao() {
      const a = Sg.alvo(), t = Sg.agora(), r = Sg.viagem;
      if (!a) return {estado:'escolher'};
      if (Sg.perdida) return {estado:'perdida', hora:a.h};
      if (!r) return {estado:t > a.h + 300 ? 'passou' : 'espera', hora:a.h};
      let k = -1;
      r.paragens.forEach((p, i) => { if (p.id === a.p && (k < 0 || Math.abs(p.horario - a.h) < Math.abs(r.paragens[k].horario - a.h))) k = i; });
      if (k < 0) return {estado:'perdida', hora:a.h};
      const p = r.paragens[k];
      if (Math.abs(p.horario - a.h) > 21600) return {estado:t > a.h + 300 ? 'passou' : 'espera', hora:a.h, k};      // a mesma viagem, mas noutro dia
      if (r.suprimida) return {estado:'suprimida', hora:a.h, k};
      if (!r.vivo) return {estado:t > a.h + 300 ? 'passou' : 'espera', hora:p.horario, k};
      if (p.passou || p.hora !== null && p.hora < t - 45) return {estado:'passou', hora:p.hora ?? p.horario, k, certo:true};
      if (p.saltada) return {estado:'saltada', hora:a.h, k};
      const prox = r.paragens.findIndex(x => !x.passou && !(x.hora !== null && x.hora < t - 45));
      return {estado:'vivo', hora:p.hora ?? p.horario, semHora:p.hora === null, atraso:p.hora === null ? null : p.hora - p.horario, faltam:Math.max(0, k - prox), k};
    },
    /* [o que acontece, pormenor, tempo] */
    textos() {
      const s = Sg.situacao(), g = Sg.dados, a = Sg.alvo(), falta = s.hora - Sg.agora(), onde = a ? `<span translate="no">${escapar(a.nome)}</span>` : '';
      const dia = s.hora && DIA.format(new Date(s.hora * 1000)) !== DIA.format(new Date(Sg.agora() * 1000)) ? ` · <span>${DIA.format(new Date(s.hora * 1000))}</span>` : '';
      if (s.estado === 'escolher') return ['Em que paragem sais?', 'Toca para escolher', ''];
      if (s.estado === 'perdida') return ['Esta viagem já não está no horário', onde, ''];
      if (s.estado === 'suprimida') return ['Esta viagem não se faz', onde, ''];
      if (s.estado === 'saltada') return ['Não vai parar nesta paragem', onde, ''];
      if (s.estado === 'passou') return [g.dentro ? 'Chegaste à tua paragem' : s.certo ? 'Já passou na tua paragem' : 'Já deve ter passado', onde, ''];
      if (s.estado === 'espera') return [`Previsto às ${hm(s.hora)}`, `<span>ainda sem GPS</span>${dia} · ${onde}`, hm(s.hora)];
      const min = Math.floor(falta / 60), m = s.atraso === null ? 0 : Math.round(s.atraso / 60);
      const longe = g.dentro ? s.faltam > 1 ? `Sais daqui a ${s.faltam} paragens` : 'Sais na próxima paragem' : s.faltam > 1 ? `Está a ${s.faltam} paragens da tua` : 'A tua é a próxima paragem';
      const desvio = Math.abs(m) > 2 ? ` · <span class="${m > 0 ? 'tarde' : 'cedo'}">${Math.abs(m)} min ${m > 0 ? 'atrasado' : 'adiantado'}</span>` : '';
      return [longe, onde + desvio, s.semHora ? hm(s.hora) : falta < 60 ? g.dentro ? 'Agora' : 'A chegar' : falta < 3600 ? `${min} min` : hm(s.hora)];
    },
    /* Vai buscar a viagem ao servidor. Várias chamadas ao mesmo tempo dão um só pedido. */
    ver(ja) {
      const g = Sg.dados;
      if (!g) return Promise.resolve();
      const t = Date.now(), cada = Math.abs(g.h - Sg.agora()) > 3600 && !Sg.viagem?.vivo ? 120000 : 19000;
      if (emCurso && emCurso.v === g.v) return emCurso.p;
      if (!ja && t - pedida < cada) return Promise.resolve();
      pedida = t;
      const p = (async () => {
        try {
          const r = await fetch('api/viagem/' + encodeURIComponent(g.v));
          if (Sg.dados !== g) return;
          if (r.status === 404) Sg.perdida = true;
          else if (r.ok) { const v = await r.json(); if (Sg.dados !== g) return; Sg.viagem = v; Sg.perdida = false; Sg.em = Date.now(); acerto = v.agora - Date.now() / 1000; }
          const s = Sg.situacao();
          if (!g.dentro && /passou|suprimida|saltada|perdida/.test(s.estado)) await procurarSeguinte(g); else Sg.seguinte = null;
        } catch { /* sem rede: fica o que já se sabia */ } finally { if (emCurso?.p === p) emCurso = null; }
        if (Sg.dados === g) { arrumar(); pintar(true); }
      })();
      emCurso = {v:g.v, p};
      return p;
    }};
  function gravarSeguido() { guardar('seguir', Sg.dados); pintar(true); }
  async function procurarSeguinte(g) {
    const r = await fetch('api/paragem/' + encodeURIComponent(g.p));
    if (!r.ok || Sg.dados !== g) return;
    const x = (await r.json()).passagens.find(x => x.linha === g.l && x.destino === g.d && x.viagem !== g.v && !x.suprimida && !x.desvio && x.hora > Sg.agora() + 30);
    Sg.seguinte = x ? {v:x.viagem, l:g.l, num:g.num, d:g.d, p:g.p, nome:g.nome, h:x.horario, hora:x.hora} : null;
  }
  /* Deixa de seguir sozinho: 20 minutos depois de passar, ou 5 depois de a pessoa chegar. */
  function arrumar() {
    const g = Sg.dados;
    if (!g) return;
    const fim = /passou|suprimida|perdida/.test(Sg.situacao().estado), t = Sg.agora();
    if (fim && !g.fim) Sg.mudar({fim:t}); else if (!fim && g.fim) Sg.mudar({fim:0});
    if (g.fim && t - g.fim > (g.dentro ? 300 : 1200) || t > g.h + 4 * 3600) Sg.parar();
  }
  let pintada = '';
  function pintar(avisar) {
    const g = Sg.dados, noMapa = grupo === './' && location.hash === '#seguir', ver = !!g && !noMapa;
    let h = '';
    if (g) {
      const [a, b, c] = Sg.textos(), n = Sg.seguinte, {hora, ...x} = n || {};
      h = `<a href="./#seguir" aria-label="Ver no mapa o autocarro que estás a seguir"><span class="num" translate="no">${escapar(g.num)}</span><span><b>${a}</b><small>${b}</small></span>${c && !n ? `<strong>${c}</strong>` : ''}</a>${n ? `<button type="button" class="b-seguir" data-seguir="${escapar(JSON.stringify(x))}">Seguir o das ${hm(hora)}</button>` : ''}<button type="button" class="x" data-seguir-parar aria-label="Deixar de seguir">${i('<path d="m6 6 12 12M18 6 6 18"/>')}</button>`;
    }
    if (h !== pintada) faixa.innerHTML = pintada = h;
    faixa.hidden = !ver;
    document.body.classList.toggle('com-seguir', ver);
    if (!avisar) return;
    document.querySelectorAll('.b-seguir[aria-pressed]').forEach(b => { const sim = Sg.igual(JSON.parse(b.dataset.seguir)); if (String(sim) !== b.getAttribute('aria-pressed')) { b.setAttribute('aria-pressed', sim); b.textContent = sim ? 'A seguir este' : 'Seguir'; } });
    document.dispatchEvent(new Event('seguir'));
  }
  document.addEventListener('click', e => {
    if (e.target.closest('[data-seguir-parar]')) return Sg.parar();
    const b = e.target.closest('[data-seguir]');
    if (!b) return;
    e.preventDefault();
    const x = JSON.parse(b.dataset.seguir);
    if (Sg.igual(x)) Sg.parar(); else Sg.comecar(x);
  });
  addEventListener('hashchange', () => pintar());
  addEventListener('storage', e => { if (e.key === 'seguir') { Sg.dados = ler('seguir', null); Sg.viagem = Sg.seguinte = null; pintar(true); Sg.ver(true); } });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) Sg.ver(true); });
  setInterval(() => { if (!document.hidden && Sg.dados) { arrumar(); pintar(); Sg.ver(); } }, 5000);
  arrumar(); pintar(); Sg.ver(true);

  App.aoMover(p => { if (p) acompanhar(); });
  setInterval(() => { if (!document.hidden) acompanhar(); }, 60000);
})();
