'use strict';
$('#s-form').addEventListener('submit', async e => {
  e.preventDefault();
  const b = e.target.querySelector('[type=submit]'), r = $('#s-resposta');
  b.disabled = true; r.hidden = true;
  try {
    await App.avisos.pedir('mensagem', {tipo:$('#s-tipo').value, nome:$('#s-nome').value, email:$('#s-email').value, mensagem:$('#s-texto').value, site:$('#s-site').value});
    r.textContent = 'Mensagem recebida. Obrigado!'; r.className = 'frase'; $('#s-texto').value = '';
  } catch (x) { r.textContent = x.message; r.className = 'frase erro'; }
  r.hidden = false; b.disabled = false;
});
