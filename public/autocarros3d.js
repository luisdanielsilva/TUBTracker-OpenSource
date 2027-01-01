'use strict';
/* Autocarros em 3D: um único modelo, desenhado uma vez por autocarro na placa gráfica.
   Medidas em metros; x para a direita, y para a frente, z para cima. */
const COMPRIMENTO = 12;
function modeloAutocarro() {
  const v = [];                                  // posição(3) normal(3) cor(3) brilho(1)
  const cor = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
  const tri = (a, b, c, k, br) => {
    const u = b.map((x, i) => x - a[i]), w = c.map((x, i) => x - a[i]);
    const n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], t = Math.hypot(...n) || 1;
    for (const p of [a, b, c]) v.push(...p, n[0] / t, n[1] / t, n[2] / t, ...k, br);
  };
  const quad = (a, b, c, d, k, br = 0) => { tri(a, b, c, k, br); tri(a, c, d, k, br); };
  // Prisma com os cantos cortados, visto de cima; "topo" encolhe a parte de cima.
  const prisma = (x, y0, y1, z0, z1, h, corte = .35, topo = 0, br = 0) => {
    const k = cor(h), f = e => { const X = x - e, A = y0 + e, B = y1 - e, c = corte;
      return [[X, A + c], [X, B - c], [X - c, B], [-X + c, B], [-X, B - c], [-X, A + c], [-X + c, A], [X - c, A]]; };
    const p = f(0), q = f(topo);
    p.forEach((a, i) => { const j = (i + 1) % 8, b = p[j]; quad([...a, z0], [...b, z0], [...q[j], z1], [...q[i], z1], k, br); });
    for (let i = 1; i < 7; i++) tri([...q[0], z1], [...q[i], z1], [...q[i + 1], z1], k, br);
  };
  const caixa = (x0, x1, y0, y1, z0, z1, h, br = 0) => {
    const k = cor(h), P = (x, y, z) => [x, y, z];
    quad(P(x1, y0, z0), P(x1, y1, z0), P(x1, y1, z1), P(x1, y0, z1), k, br); quad(P(x0, y1, z0), P(x0, y0, z0), P(x0, y0, z1), P(x0, y1, z1), k, br);
    quad(P(x1, y1, z0), P(x0, y1, z0), P(x0, y1, z1), P(x1, y1, z1), k, br); quad(P(x0, y0, z0), P(x1, y0, z0), P(x1, y0, z1), P(x0, y0, z1), k, br);
    quad(P(x0, y0, z1), P(x1, y0, z1), P(x1, y1, z1), P(x0, y1, z1), k, br);
  };
  const VERM = '#d00a16', BRANCO = '#f7f9fc', AZUL = '#0b5394', TINTA = '#14213a', VIDRO = '#26365a';
  prisma(1.2, -5.8, 5.8, .22, .5, '#1a2234', .3);                          // chassis
  prisma(1.27, -6, 6, .45, 1.17, VERM, .32); prisma(1.27, -6, 6, 1.17, 1.35, AZUL, .32);                                // carroçaria
  prisma(1.23, -5.95, 5.97, 1.35, 2.5, VIDRO, .32, .03, .55);              // vidros
  for (const y of [-4.6, -2.9, -1.2, .5, 2.2, 3.9]) caixa(-1.25, 1.25, y - .09, y + .09, 1.35, 2.5, BRANCO);
  caixa(-1.25, 1.25, -5.68, -5.2, 1.35, 2.5, BRANCO); caixa(-.95, .95, -6, -5.6, 1.35, 2.5, VERM);                            // painel traseiro
  prisma(1.27, -6, 6, 2.5, 2.86, BRANCO, .32, .14);                           // tejadilho
  caixa(-.85, .85, -3.9, -1.3, 2.86, 3.14, '#f4f6fa');                     // ar condicionado
  caixa(-.6, .6, .6, 1.8, 2.86, 2.95, '#dfe5ee'); caixa(-.6, .6, 3, 4.2, 2.86, 2.95, '#dfe5ee');
  caixa(-.85, .85, 5.9, 6.03, 2.34, 2.72, TINTA); caixa(-.7, .7, 6.03, 6.05, 2.43, 2.63, '#ffd27a', 1);   // letreiro
  for (const x of [-.86, .86]) {
    caixa(x - .2, x + .2, 5.95, 6.05, .68, .92, '#fffbe8', 1);             // faróis
    caixa(x - .17, x + .17, -6.05, -5.95, .7, 1.05, '#e5321f', .8);        // farolins
  }
  caixa(1.24, 1.29, 4.0, 5.1, .55, 2.4, VIDRO, .4); caixa(1.24, 1.29, -.9, .9, .55, 2.4, VIDRO, .4);      // portas à direita
  for (const y of [-3.3, 3.2]) for (const x of [-1.12, 1.12]) for (let i = 0; i < 10; i++) {              // rodas
    const a = i * Math.PI / 5, b = (i + 1) * Math.PI / 5, r = .5, k = cor('#0d1320'), s = Math.sign(x), X = x + s * .19;
    tri([X, y, r], [X, y + s * Math.cos(a) * r, r + Math.sin(a) * r], [X, y + s * Math.cos(b) * r, r + Math.sin(b) * r], k, 0);
    tri([X, y, r], [X, y + s * Math.cos(a) * .22, r + Math.sin(a) * .22], [X, y + s * Math.cos(b) * .22, r + Math.sin(b) * .22], cor('#aab4c4'), 0);
  }
  return new Float32Array(v);
}
/* cena(): lista de {x, y (mercator 0..1), rumo (rad), escala, apagado 0..1} */
function camadaAutocarros(cena, escuro) {
  const M = maplibregl.MercatorCoordinate;
  let gl, prog, sombra, vaoB, vaoS, inst, nB, dados = new Float32Array(0), u = {}, us = {};
  const VS = `#version 300 es
in vec3 p; in vec3 n; in vec4 c; in vec4 i; in vec2 j; uniform mat4 m; uniform float inflar; out vec3 vn; out vec4 vc; out float va; out vec2 vp;
void main(){ mat2 r = mat2(i.w, -i.z, i.z, i.w); vec3 q = p * j.x; vp = p.xy; vec2 d = r * q.xy;
  gl_Position = m * vec4(i.xy + d, q.z, 1.); vn = vec3(r * n.xy, n.z); vc = c; va = j.y; }`;
  const FS = `#version 300 es
precision highp float; in vec3 vn; in vec4 vc; in float va; in vec2 vp; uniform float noite; uniform vec3 neutro; out vec4 o;
void main(){ vec3 n = normalize(vn); float l = max(dot(n, normalize(vec3(-.45, -.55, .9))), 0.);
  vec3 dia = vc.rgb * (.78 + .32 * l); vec3 esc = vc.rgb * (.56 + .34 * l) + (vc.a > .75 ? vc.rgb * .6 : vec3(1., .8, .46) * vc.a * vc.a * 1.5);
  vec3 k = mix(dia + vc.rgb * step(.75, vc.a) * .4, esc, noite); o = vec4(mix(k, neutro * (.7 + .4 * l), va), 1.); }`;
  const FSOMBRA = `#version 300 es
precision highp float; in vec2 vp; in float va; in vec3 vn; in vec4 vc; uniform float noite; out vec4 o;
void main(){ vec2 d = max(abs(vp) - vec2(.95, 5.7), 0.); float a = 1. - smoothstep(0., 1.5, length(d)); a *= a * mix(.42, .6, noite) * (1. - .6 * va); o = vec4(vec3(.03, .05, .12) * a, a); }`;
  const compilar = (vs, fs) => {
    const pr = gl.createProgram();
    for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
      const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x);
      if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(x));
      gl.attachShader(pr, x);
    }
    ['p', 'n', 'c', 'i', 'j'].forEach((a, k) => gl.bindAttribLocation(pr, k, a));
    gl.linkProgram(pr);
    if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(pr));
    return pr;
  };
  const malha = verts => {
    const vao = gl.createVertexArray(), b = gl.createBuffer();
    gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);
    [[0, 3, 0], [1, 3, 12], [2, 4, 24]].forEach(([k, t, o]) => { gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, t, gl.FLOAT, false, 40, o); });
    gl.bindBuffer(gl.ARRAY_BUFFER, inst);
    [[3, 4, 0], [4, 2, 16]].forEach(([k, t, o]) => { gl.enableVertexAttribArray(k); gl.vertexAttribPointer(k, t, gl.FLOAT, false, 24, o); gl.vertexAttribDivisor(k, 1); });
    gl.bindVertexArray(null);
    return vao;
  };
  return {
    id:'autocarros', type:'custom', renderingMode:'3d',
    onAdd(mapa, contexto) {
      this.mapa = mapa; gl = contexto;
      if (!(gl instanceof WebGL2RenderingContext)) { this.semSuporte = true; return; }
      prog = compilar(VS, FS); sombra = compilar(VS, FSOMBRA); inst = gl.createBuffer();
      const m = modeloAutocarro(); nB = m.length / 10; vaoB = malha(m);
      const s = []; for (const [x, y] of [[-1, -1], [1, -1], [1, 1], [-1, -1], [1, 1], [-1, 1]]) s.push(x * 2.6, y * 7.4, .03, 0, 0, 1, 0, 0, 0, 0);
      vaoS = malha(new Float32Array(s));
      for (const [pr, o] of [[prog, u], [sombra, us]]) for (const k of ['m', 'noite', 'neutro']) o[k] = gl.getUniformLocation(pr, k);
    },
    onRemove() { if (prog) { gl.deleteProgram(prog); gl.deleteProgram(sombra); gl.deleteBuffer(inst); gl.deleteVertexArray(vaoB); gl.deleteVertexArray(vaoS); } },
    render(_, args) {
      const lista = cena();
      if (!prog || !lista.length) return;
      // Coordenadas relativas ao centro do mapa, para não perder precisão.
      const c = M.fromLngLat(this.mapa.getCenter()), e = c.meterInMercatorCoordinateUnits(), a = args.defaultProjectionData.mainMatrix, m = new Float32Array(16);
      for (let k = 0; k < 4; k++) { m[k] = a[k] * e; m[4 + k] = -a[4 + k] * e; m[8 + k] = a[8 + k] * e; m[12 + k] = a[k] * c.x + a[4 + k] * c.y + a[12 + k]; }
      if (dados.length < lista.length * 6) dados = new Float32Array(lista.length * 12);
      lista.forEach((v, k) => dados.set([(v.x - c.x) / e, (c.y - v.y) / e, Math.sin(v.rumo), Math.cos(v.rumo), v.escala, v.apagado], k * 6));
      gl.bindBuffer(gl.ARRAY_BUFFER, inst); gl.bufferData(gl.ARRAY_BUFFER, dados.subarray(0, lista.length * 6), gl.DYNAMIC_DRAW);
      gl.disable(gl.CULL_FACE); gl.disable(gl.STENCIL_TEST); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.colorMask(true, true, true, true);
      // Os prédios não tapam os autocarros: num mapa interessa vê-los sempre.
      gl.depthRange(0, 1); gl.depthMask(true); gl.clearDepth(1); gl.clear(gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LEQUAL);
      const pintar = (pr, o, vao, n) => { gl.useProgram(pr); gl.uniformMatrix4fv(o.m, false, m); gl.uniform1f(o.noite, escuro ? 1 : 0); if (o.neutro) gl.uniform3fv(o.neutro, escuro ? [.27, .33, .45] : [.74, .78, .85]);
        gl.bindVertexArray(vao); gl.drawArraysInstanced(gl.TRIANGLES, 0, n, lista.length); };
      gl.depthMask(false); pintar(sombra, us, vaoS, 6);
      gl.depthMask(true); pintar(prog, u, vaoB, nB);
      gl.bindVertexArray(null);
    }
  };
}
