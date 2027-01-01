'use strict';
/* O mapa plano das páginas «Linhas» e «Perto de mim». Sem WebGL, as listas têm a mesma informação. */
const pontoEm = (lon, lat, p = {}) => ({type:'Feature', properties:p, geometry:{type:'Point', coordinates:[lon, lat]}});
function criarSitios(aoTocar, aoTocarVazio) {
  let mapa = null, pronto = false, porEnquadrar = null;
  const dados = {percurso:[], sitios:[], eu:[]}, por = f => mapa.getSource(f)?.setData({type:'FeatureCollection', features:dados[f]});
  try { mapa = mapaPlano('mapa-sitios', estiloSitios()); } catch {
    $('#mapa-sitios').innerHTML = '<p class="nota" style="padding:16px;color:#1f2c47">O teu browser não consegue mostrar o mapa. A lista em baixo tem a mesma informação.</p>';
    return {por() {}, enquadrar() {}};
  }
  const enquadrar = pontos => {
    if (!pronto) { porEnquadrar = pontos; return; }
    const b = new maplibregl.LngLatBounds(); pontos.forEach(p => b.extend(p));
    if (!b.isEmpty()) mapa.fitBounds(b, {padding:36, maxZoom:16, duration:0});
  };
  mapa.on('load', () => { pronto = true; Object.keys(dados).forEach(por); if (porEnquadrar) enquadrar(porEnquadrar); });
  const perto = p => pronto ? mapa.queryRenderedFeatures([[p.x - 10, p.y - 10], [p.x + 10, p.y + 10]], {layers:['sitios']})[0] : null;
  mapa.on('click', e => { const f = perto(e.point); if (f) aoTocar(f.properties); else aoTocarVazio?.(e.lngLat.lng, e.lngLat.lat); });
  mapa.on('mousemove', e => { mapa.getCanvas().style.cursor = perto(e.point) ? 'pointer' : ''; });
  return {por(f, lista) { dados[f] = lista; if (pronto) por(f); }, enquadrar};
}
