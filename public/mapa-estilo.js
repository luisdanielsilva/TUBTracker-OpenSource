'use strict';
/* Desenho do mapa: dados do OpenStreetMap no esquema OpenMapTiles. Vêm da cópia guardada no nosso servidor (mapa/local.js);
   se ela não existir, diretamente do OpenFreeMap. */
function fonteMapa() {
  if (typeof MAPA_LOCAL === 'undefined') return {fonte:{type:'vector', url:'https://tiles.openfreemap.org/planet'}, letras:'https://tiles.openfreemap.org/fonts/{fontstack}/{range}.pbf'};
  const l = MAPA_LOCAL, base = new URL('mapa/', location.href).href;
  return {fonte:{type:'vector', tiles:[`${base}${l.versao}/{z}/{x}/{y}.pbf`], minzoom:l.min, maxzoom:l.max, bounds:l.zona, attribution:l.creditos}, letras:base + 'letras/{fontstack}/{range}.pbf'};
}
const CORES = {
  claro: {fundo:'#eceff3', urbano:'#e6eaef', verde:'#d3e3cf', mata:'#c5d9c1', agua:'#a9c9e2', rua:'#ffffff', borda:'#d3d9e2', grande:'#ffffff', caminho:'#dde2e9',
    ferro:'#bcc4d0', predio:'#dfe3ea', predioAlto:'#cfd6e1', texto:'#4a5770', halo:'#f5f7fa', lugar:'#1f2c47', malha:'#8ea6cf',
    leito:'#ffffff', percurso:'#0b5394', paragem:'#ffffff', aro:'#0b5394', luz:.38},
  escuro: {fundo:'#121926', urbano:'#151d2c', verde:'#16291f', mata:'#152419', agua:'#0b2138', rua:'#2a3448', borda:'#0e1420', grande:'#36425a', caminho:'#222b3c',
    ferro:'#39445a', predio:'#263147', predioAlto:'#33405a', texto:'#94a3bf', halo:'#121926', lugar:'#d5deee', malha:'#3f5b8f',
    leito:'#0b111c', percurso:'#6d9dff', paragem:'#121926', aro:'#8db6ff', luz:.25}
};
function estiloMapa(escuro) {
  const c = CORES[escuro ? 'escuro' : 'claro'], om = 'openmaptiles', {fonte, letras} = fonteMapa();
  const z = (...p) => ['interpolate', ['exponential', 1.6], ['zoom'], ...p];
  const classe = (...x) => ['match', ['get', 'class'], x, true, false];
  const nome = ['coalesce', ['get', 'name:pt'], ['get', 'name']];
  const chao = ['!=', ['get', 'brunnel'], 'tunnel'];
  const via = (id, cl, larg, cor, extra = {}) => ({id, type:'line', source:om, 'source-layer':'transportation', filter:['all', chao, classe(...cl)],
    layout:{'line-cap':'round', 'line-join':'round'}, paint:{'line-color':cor, 'line-width':z(...larg)}, ...extra});
  const aumentar = (l, a) => l.map((x, i) => i % 2 ? x + a : x);
  const P = [10, .3, 14, 1.6, 16, 6, 18, 20, 20, 60], S = [12, .4, 14, 2.6, 16, 9, 18, 26, 20, 80], G = [9, .6, 12, 1.6, 14, 4, 16, 11, 18, 30, 20, 90];
  const menores = ['minor', 'service', 'busway', 'bus_guideway'], medias = ['secondary', 'tertiary'], grandes = ['motorway', 'trunk', 'primary'];
  return {
    version:8,
    sources:{[om]:fonte},
    glyphs:letras,
    light:{anchor:'map', position:[1.4, 220, 38], color:'#ffffff', intensity:c.luz},
    layers:[
      {id:'fundo', type:'background', paint:{'background-color':c.fundo}},
      {id:'urbano', type:'fill', source:om, 'source-layer':'landuse', filter:classe('residential', 'commercial', 'retail', 'industrial', 'suburb'), paint:{'fill-color':c.urbano}},
      {id:'verde', type:'fill', source:om, 'source-layer':'landcover', filter:classe('grass', 'farmland'), paint:{'fill-color':c.verde, 'fill-opacity':.55}},
      {id:'mata', type:'fill', source:om, 'source-layer':'landcover', filter:classe('wood'), paint:{'fill-color':c.mata, 'fill-opacity':.7}},
      {id:'parque', type:'fill', source:om, 'source-layer':'landuse', filter:classe('pitch', 'cemetery', 'stadium', 'playground'), paint:{'fill-color':c.verde}},
      {id:'agua', type:'fill', source:om, 'source-layer':'water', filter:chao, paint:{'fill-color':c.agua}},
      {id:'rio', type:'line', source:om, 'source-layer':'waterway', filter:chao, paint:{'line-color':c.agua, 'line-width':z(11, .6, 16, 3, 19, 10)}},
      via('caminhos', ['path', 'track'], [14, .4, 16, 1.4, 18, 4], c.caminho, {minzoom:14}),
      via('menores-borda', menores, aumentar(P, 1.4), c.borda, {minzoom:13}),
      via('medias-borda', medias, aumentar(S, 1.6), c.borda, {minzoom:12}),
      via('grandes-borda', grandes, aumentar(G, 2), c.borda),
      via('menores', menores, P, c.rua, {minzoom:12}),
      via('medias', medias, S, c.rua),
      via('grandes', grandes, G, c.grande),
      {id:'ferrovia', type:'line', source:om, 'source-layer':'transportation', filter:['all', chao, classe('rail')], paint:{'line-color':c.ferro, 'line-width':z(11, .6, 15, 1.6, 18, 4), 'line-dasharray':[4, 2]}},
      {id:'nomes-ruas', type:'symbol', source:om, 'source-layer':'transportation_name', minzoom:14.5, filter:['!', classe('path', 'track', 'service')],
        layout:{'symbol-placement':'line', 'text-field':nome, 'text-font':['Noto Sans Regular'], 'text-size':z(14, 10.5, 18, 14), 'symbol-spacing':320},
        paint:{'text-color':c.texto, 'text-halo-color':c.halo, 'text-halo-width':1.3}},
      {id:'predios', type:'fill-extrusion', source:om, 'source-layer':'building', minzoom:14, filter:['!=', ['get', 'hide_3d'], true],
        paint:{'fill-extrusion-color':['interpolate', ['linear'], ['coalesce', ['get', 'render_height'], 6], 4, c.predio, 40, c.predioAlto],
          'fill-extrusion-height':['interpolate', ['linear'], ['zoom'], 14, 0, 15, ['coalesce', ['get', 'render_height'], 6]],
          'fill-extrusion-base':['interpolate', ['linear'], ['zoom'], 14, 0, 15, ['coalesce', ['get', 'render_min_height'], 0]],
          'fill-extrusion-vertical-gradient':true, 'fill-extrusion-opacity':escuro ? .9 : .92}},
      {id:'lugares', type:'symbol', source:om, 'source-layer':'place', minzoom:10, filter:classe('city', 'town', 'village', 'suburb', 'quarter', 'neighbourhood', 'hamlet'),
        layout:{'text-field':nome, 'text-font':['match', ['get', 'class'], ['city', 'town'], ['literal', ['Noto Sans Bold']], ['literal', ['Noto Sans Regular']]],
          'text-size':['match', ['get', 'class'], ['city'], 19, ['town'], 16, 12.5], 'text-max-width':7, 'text-letter-spacing':.03,
          'symbol-sort-key':['coalesce', ['get', 'rank'], 20]},
        paint:{'text-color':c.lugar, 'text-halo-color':c.halo, 'text-halo-width':1.6}}
    ]
  };
}
/* Camadas nossas, por cima dos prédios para nunca ficarem tapadas. */
function camadasNossas(escuro) {
  const c = CORES[escuro ? 'escuro' : 'claro'];
  const z = (...p) => ['interpolate', ['exponential', 1.6], ['zoom'], ...p], redondo = {'line-cap':'round', 'line-join':'round'};
  const nomes = (id, fonte, min) => ({id, type:'symbol', source:fonte, minzoom:min,
    layout:{'text-field':['get', 'nome'], 'text-font':['Noto Sans Bold'], 'text-size':12.5, 'text-anchor':'left', 'text-offset':[.9, 0], 'text-max-width':11, 'text-optional':true},
    paint:{'text-color':c.lugar, 'text-halo-color':c.halo, 'text-halo-width':1.8}});
  return [
    {antes:'nomes-ruas', id:'malha', type:'line', source:'malha', layout:redondo, paint:{'line-color':c.malha, 'line-width':z(11, 1, 14, 2, 17, 5), 'line-opacity':.55}},
    {id:'rota-brilho', type:'line', source:'rota', layout:redondo, paint:{'line-color':c.percurso, 'line-width':z(11, 13, 14, 22, 17, 40, 20, 100), 'line-opacity':.3, 'line-blur':z(11, 4, 14, 7, 17, 12, 20, 30)}},
    {id:'rota-leito', type:'line', source:'rota', layout:redondo, paint:{'line-color':c.leito, 'line-width':z(11, 5, 14, 9, 17, 17, 20, 50)}},
    {id:'rota', type:'line', source:'rota', layout:redondo, paint:{'line-color':c.percurso, 'line-width':z(11, 3, 14, 5, 17, 10, 20, 30)}},
    {id:'paragens', type:'circle', source:'paragens', minzoom:15, paint:{'circle-radius':z(15, 3, 18, 7), 'circle-color':c.paragem, 'circle-stroke-color':c.aro, 'circle-stroke-width':z(15, 1.5, 18, 2.5)}},
    {id:'paragens-rota', type:'circle', source:'paragens-rota', paint:{'circle-radius':z(11, 2, 14, 4, 18, 8), 'circle-color':c.paragem, 'circle-stroke-color':c.percurso, 'circle-stroke-width':z(11, 1, 14, 2, 18, 3)}},
    {id:'escolhida', type:'circle', source:'escolhida', paint:{'circle-radius':10, 'circle-color':'#d00a16', 'circle-stroke-color':'#ffffff', 'circle-stroke-width':4}},
    {id:'gps', type:'circle', source:'gps', paint:{'circle-radius':5, 'circle-color':c.leito, 'circle-stroke-color':c.lugar, 'circle-stroke-width':2}},
    {id:'eu', type:'circle', source:'eu', paint:{'circle-radius':8, 'circle-color':'#1c6fe8', 'circle-stroke-color':'#ffffff', 'circle-stroke-width':3}},
    nomes('nomes-paragens', 'paragens', 16.4), nomes('nomes-rota', 'paragens-rota', 14.6), nomes('nome-escolhida', 'escolhida', 10)
  ];
}
/* Mapa plano e claro com os troços lentos. A linha fica do lado direito da rua, para se distinguirem os dois sentidos. */
function estiloPlano() {
  const s = estiloMapa(false), vazio = {type:'geojson', data:{type:'FeatureCollection', features:[]}}, k = s.layers.findIndex(l => l.id === 'nomes-ruas');
  const larga = f => ['interpolate', ['linear'], ['zoom'], ...[[11, .5], [14, 1], [17, 2.4]].flatMap(([z, m]) => [z, ['*', m, ['interpolate', ['linear'], ['get', 'total'], 0, 2.5 + f, 20, 5 + f, 120, 10 + f, 480, 15 + f]]])];
  const desvio = ['interpolate', ['linear'], ['zoom'], ...[[11, .5], [14, 1], [17, 2.4]].flatMap(([z, m]) => [z, ['*', m, ['interpolate', ['linear'], ['get', 'total'], 0, 2.2, 20, 3.5, 120, 6, 480, 8.5]]])];
  const linha = {'line-cap':'round', 'line-join':'round', 'line-sort-key':['get', 'ordem']};
  s.sources.trocos = vazio; s.sources.escolhido = vazio; s.sources.zona = vazio;
  s.layers = s.layers.filter(l => l.id !== 'predios');
  s.layers.splice(k, 0,
    {id:'zona', type:'fill', source:'zona', paint:{'fill-color':'#1c6fe8', 'fill-opacity':.1}},
    {id:'zona-borda', type:'line', source:'zona', layout:{'line-join':'round'}, paint:{'line-color':'#1c6fe8', 'line-width':2.5, 'line-dasharray':[3, 2]}},
    {id:'escolhido', type:'line', source:'escolhido', layout:linha, paint:{'line-color':'#14213a', 'line-width':larga(7), 'line-offset':desvio}},
    {id:'trocos-borda', type:'line', source:'trocos', layout:linha, paint:{'line-color':'#ffffff', 'line-width':larga(2), 'line-offset':desvio}},
    {id:'trocos', type:'line', source:'trocos', layout:linha, paint:{'line-color':['match', ['get', 'classe'], 0, '#8c98ab', 1, '#df8b7c', 2, '#d4604f', 3, '#ad2320', '#650d12'], 'line-width':larga(0), 'line-offset':desvio}});
  return s;
}
/* Mapa plano com os autocarros de um dia, um ponto por autocarro. */
function estiloFilme() {
  const s = estiloMapa(false), vazio = {type:'geojson', data:{type:'FeatureCollection', features:[]}}, cor = ['match', ['get', 'c'], 0, '#0a8f6a', 1, '#8c98ab', 2, '#df8b7c', 3, '#d4604f', 4, '#8f1518', '#ffffff'];
  s.sources.autocarros = vazio;
  s.layers = s.layers.filter(l => l.id !== 'predios');
  s.layers.push(
    {id:'autocarros', type:'circle', source:'autocarros', layout:{'circle-sort-key':['get', 'c']}, paint:{'circle-color':cor, 'circle-radius':['interpolate', ['linear'], ['zoom'], 11, 4.5, 14, 8, 17, 14],
      'circle-stroke-color':['case', ['get', 'eleito'], '#0b5394', '#14213a'], 'circle-stroke-width':['case', ['get', 'eleito'], 4, 1.2]}},
    {id:'numeros', type:'symbol', source:'autocarros', minzoom:13, layout:{'text-field':['get', 'linha'], 'text-font':['Noto Sans Bold'], 'text-size':12, 'text-anchor':'left', 'text-offset':[.9, 0], 'text-optional':true},
      paint:{'text-color':'#14213a', 'text-halo-color':'#ffffff', 'text-halo-width':1.8}});
  return s;
}
/* Mapa plano de uma linha, com a cor da coroa tarifária, ou com os sítios perto da pessoa. */
const COR_COROA = ['match', ['get', 'coroa'], '1', '#0b5394', '2', '#d00a16', 'pe', '#8b95a7', '#55627a'];
function estiloSitios() {
  const s = estiloMapa(false), vazio = {type:'geojson', data:{type:'FeatureCollection', features:[]}}, redondo = {'line-cap':'round', 'line-join':'round'};
  for (const f of ['percurso', 'sitios', 'eu']) s.sources[f] = vazio;
  s.layers = s.layers.filter(l => l.id !== 'predios');
  s.layers.push(
    {id:'percurso-borda', type:'line', source:'percurso', layout:redondo, paint:{'line-color':'#ffffff', 'line-width':['interpolate', ['linear'], ['zoom'], 11, 6, 16, 13]}},
    {id:'percurso', type:'line', source:'percurso', layout:redondo, paint:{'line-color':COR_COROA, 'line-width':['interpolate', ['linear'], ['zoom'], 11, 3.5, 16, 8]}},
    {id:'sitios', type:'circle', source:'sitios', layout:{'circle-sort-key':['get', 'ordem']}, paint:{'circle-radius':['interpolate', ['linear'], ['zoom'], 11, ['case', ['get', 'grande'], 7, 2.5], 15, ['case', ['get', 'grande'], 9, 6]],
      'circle-color':['match', ['get', 'tipo'], 'posto', '#d00a16', 'agente', '#ffffff', 'paragem', '#0b5394', '#ffffff'],
      'circle-stroke-color':['match', ['get', 'tipo'], 'posto', '#ffffff', 'agente', '#d00a16', 'paragem', '#ffffff', COR_COROA], 'circle-stroke-width':['interpolate', ['linear'], ['zoom'], 11, 1.2, 15, 2.5]}},
    {id:'sitios-nomes', type:'symbol', source:'sitios', minzoom:14.2, layout:{'text-field':['get', 'nome'], 'text-font':['Noto Sans Bold'], 'text-size':12, 'text-anchor':'left', 'text-offset':[.9, 0], 'text-max-width':11, 'text-optional':true},
      paint:{'text-color':'#14213a', 'text-halo-color':'#ffffff', 'text-halo-width':1.8}},
    {id:'eu', type:'circle', source:'eu', paint:{'circle-radius':8, 'circle-color':'#1c6fe8', 'circle-stroke-color':'#ffffff', 'circle-stroke-width':3}});
  return s;
}
if (typeof module !== 'undefined') module.exports = {estiloMapa, camadasNossas, estiloPlano, estiloFilme, estiloSitios};
