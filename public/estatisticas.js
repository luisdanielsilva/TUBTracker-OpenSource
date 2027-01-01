'use strict';
/* Página /estatisticas: o resumo do último dia e a entrada para as outras páginas. */
(() => {
const cartoes = b => b.map(([a, t]) => `<div><b>${a}</b>${t}</div>`).join('');
/* Um cartão sem dados fica só com a descrição: a ligação continua a servir. */
const destaque = async (alvo, fazer) => { try { $(alvo).innerHTML = await fazer() || ''; } catch { $(alvo).textContent = ''; } };
tentar(async () => {
  const [rede, {agora, dias}] = await Promise.all([api('rede'), api('atrasos/dias')]);
  paragens = new Map(rede.paragens.map(p => [p[0], p[1]]));
  const dia = diaAcabado(dias, agora);
  if (!dia) { $('#e-resumo').innerHTML = ''; throw Error('Ainda não há dados para mostrar.'); }
  const quando = data(dia, {weekday:'long', day:'numeric', month:'long'});
  $('#e-dia').textContent = dia === diaLocal(agora) ? `Hoje até agora, ${quando}` : dia === diaLocal(agora - 86400) ? `Ontem, ${quando}` : maiuscula(quando);
  const [d, q] = await Promise.all([api('atrasos/dia', {dia}), api('atrasos/qualidade', {dia}).catch(() => null)]), g = d.geral, v = q?.geral;
  $('#e-tipo').hidden = !d.trocado; $('#e-tipo').textContent = horarioTrocado(d);
  $('#e-resumo').innerHTML = cartoes([[sinal(g.media), g.media < 0 ? 'em média (adiantado)' : 'de atraso médio'], [pct(g.pontuais), 'das passagens à hora'],
    v?.previstas ? [`${milhares(v.vistas)} de ${milhares(v.previstas)}`, 'viagens previstas foram vistas'] : [milhares(g.viagens), 'viagens vistas']]);
  await Promise.all([
    destaque('#e-ranking', async () => {
      const r = await api('atrasos/ranking', {periodo:'semana', dia, grupo:'linhas'}), x = r.lista[0];
      return x?.tipico > 120 && `<small>🥇 1.º lugar da semana</small>${QUEM.linhas(x)[0]} ${sinal(x.tipico)}`;
    }),
    destaque('#e-atrasos', () => {
      const h = d.horas.filter(x => x.n >= 200).sort((a, b) => b.media - a.media)[0];
      return h?.media > 0 && `<small>Pior hora do dia</small>Das ${h.id}h às ${(h.id + 1) % 24}h ${sinal(h.media)}`;
    }),
    destaque('#e-trocos', async () => {
      const x = (await api('atrasos/trocos', {dias:30})).trocos[0];
      return x?.total > 0 && `<small>Onde se perde mais</small>${QUEM.trocos(x)[0]} ${pintar(1e3, duracao(x.total) + ' por dia')}`;
    })]);
})();
})();
