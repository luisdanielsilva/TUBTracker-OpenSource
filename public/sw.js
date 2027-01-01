'use strict';
const PROGRAMA = 3;             // sobe a cada alteração deste ficheiro, para se saber qual corre no telemóvel
/* Só trata dos avisos. Não guarda páginas: o site é sempre a versão mais recente. */
addEventListener('install', () => skipWaiting());
addEventListener('activate', e => e.waitUntil(clients.claim()));
addEventListener('push', e => e.waitUntil((async () => {
  let avisos = [], s = null;
  try {
    s = await registration.pushManager.getSubscription();
    const r = await fetch('api/avisos/pendentes', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({endereco:s.endpoint})});
    avisos = (await r.json()).avisos || [];
  } catch { /* sem rede: mostra-se o aviso simples */ }
  // O telemóvel exige que cada aviso recebido mostre alguma coisa.
  if (!avisos.length) avisos = [{titulo:'Autocarro a chegar · Bus arriving', texto:'Abre a app para ver · Open the app for details', etiqueta:'geral', url:'./'}];
  let erro = '';
  for (const a of avisos) {
    try { await registration.showNotification(a.titulo, {body:a.texto, icon:'icone-192.png', badge:'icone-aviso-96.png', data:{url:a.url}}); }
    catch (e) { erro = String(e); await registration.showNotification(a.titulo, {body:a.texto, data:{url:a.url}}).then(() => { erro = ''; }, () => {}); }
  }
  // Sem etiqueta de propósito: no iPhone, um aviso com a mesma etiqueta troca o anterior em silêncio.
  // Fica escrito neste telemóvel, para a página Avisos poder dizer o que aconteceu ao último.
  try { await (await caches.open('avisos')).put('ultimo-aviso', new Response(JSON.stringify({hora:Date.now(), titulo:avisos[0].titulo, erro}))); } catch { /* só serve para diagnóstico */ }
  try {
    const visiveis = (await registration.getNotifications()).length, aberta = (await clients.matchAll({type:'window'})).some(c => c.visibilityState === 'visible');
    await fetch('api/avisos/mostrado', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({endereco:s.endpoint, erro, visiveis, aberta, programa:PROGRAMA, autorizacao:Notification.permission})});
  } catch { /* idem */ }
})()));
addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || './', registration.scope).href;
  e.waitUntil((async () => {
    for (const c of await clients.matchAll({type:'window', includeUncontrolled:true})) if ('navigate' in c) { try { await c.navigate(url); return await c.focus(); } catch { /* abre-se outra */ } }
    return clients.openWindow(url);
  })());
});
