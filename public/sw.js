'use strict';
/* Só trata dos avisos. Não guarda páginas: o site é sempre a versão mais recente. */
addEventListener('install', () => skipWaiting());
addEventListener('activate', e => e.waitUntil(clients.claim()));
addEventListener('push', e => e.waitUntil((async () => {
  let avisos = [];
  try {
    const s = await registration.pushManager.getSubscription();
    const r = await fetch('api/avisos/pendentes', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({endereco:s.endpoint})});
    avisos = (await r.json()).avisos || [];
  } catch { /* sem rede: mostra-se o aviso simples */ }
  // O telemóvel exige que cada aviso recebido mostre alguma coisa.
  if (!avisos.length) avisos = [{titulo:'Autocarro a chegar · Bus arriving', texto:'Abre a app para ver · Open the app for details', etiqueta:'geral', url:'./'}];
  await Promise.all(avisos.map(a => registration.showNotification(a.titulo, {body:a.texto, tag:a.etiqueta, renotify:true, icon:'icone-192.png', badge:'icone-aviso-96.png', data:{url:a.url}})));
})()));
addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || './', registration.scope).href;
  e.waitUntil((async () => {
    for (const c of await clients.matchAll({type:'window', includeUncontrolled:true})) if ('navigate' in c) { try { await c.navigate(url); return await c.focus(); } catch { /* abre-se outra */ } }
    return clients.openWindow(url);
  })());
});
