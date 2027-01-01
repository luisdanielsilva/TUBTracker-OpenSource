'use strict';
/* Abre as instruções do telemóvel em uso. No Android, oferece também o botão do próprio browser. */
(() => {
  const $ = s => document.querySelector(s);
  const ua = navigator.userAgent;
  const iphone = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);   // o iPad diz que é um Mac
  const android = /Android/.test(ua);
  const dizer = t => { $('#i-estado').textContent = t; $('#i-estado').hidden = false; $('#i-instalar').hidden = true; };
  if (iphone) $('#android').open = false;
  if (android) $('#iphone').open = false;
  if (navigator.standalone || matchMedia('(display-mode: standalone)').matches) {
    dizer('Já estás a usar a app instalada.');
    return;
  }
  let pedido = null;
  addEventListener('beforeinstallprompt', e => { e.preventDefault(); pedido = e; $('#i-instalar').hidden = false; });
  addEventListener('appinstalled', () => dizer('Instalada. Procura o ícone “Autocarros” no telemóvel.'));
  $('#i-instalar').addEventListener('click', () => {
    if (!pedido) return;
    pedido.prompt();                                     // cada pedido só serve uma vez
    pedido = null;
    $('#i-instalar').hidden = true;
  });
})();
