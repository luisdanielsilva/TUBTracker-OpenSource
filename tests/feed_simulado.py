#!/usr/bin/env python3
"""Feed ao vivo a fingir, para experimentar o site à noite. NUNCA usar no site público.

    python3 tests/feed_simulado.py 8099 [HORAS]
    URL_RT=http://127.0.0.1:8099 PORT=8091 python3 servidor.py

Se a esta hora não houver autocarros, HORAS atrasa o horário inteiro (por exemplo 9 faz as 18h parecerem as 3h):
arranca então o site com DADOS=/tmp/outra-pasta e URL_GTFS=http://127.0.0.1:8099/tub.zip.
"""
import io
import os
import random
import sys
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]
import servidor as s
from test_servidor import feed, previsao, veiculo


def deslocar(conteudo, horas):
    """Soma horas a todas as passagens do horário."""
    saida = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(conteudo)) as a, zipfile.ZipFile(saida, 'w', zipfile.ZIP_DEFLATED) as b:
        for i in a.infolist():
            x = a.read(i)
            if os.path.basename(i.filename) == 'stop_times.txt':
                linhas = x.decode('utf-8-sig').splitlines()
                for k in range(1, len(linhas)):
                    c = linhas[k].split(',')
                    for j in (1, 2):
                        h, resto = c[j].strip().split(':', 1)
                        c[j] = f'{int(h) + horas:02}:{resto}'
                    linhas[k] = ','.join(c)
                x = '\n'.join(linhas).encode()
            b.writestr(i.filename, x)
    return saida.getvalue()


class Simulador:
    def __init__(self, conteudo):
        self.zip = conteudo
        self.h = s.Horario(conteudo)
        self.rotas = s.Rotas(self.h, s.Estradas(os.path.join(s.DADOS, 'estradas.json')))

    def estado(self):
        """Autocarros a esta hora; muda só de 30 em 30 segundos."""
        agora = int(time.time()) // 30 * 30
        for delta in (0, 1):
            dia = s.hoje_em(agora) - s.dt.timedelta(delta)
            base, ativos = s.inicio_dia(dia), self.h.ativos(dia)
            for v in self.h.viagens.values():
                atraso = random.Random(v.id).choice((-90, 0, 20, 60, 150, 240, 420))
                t = agora - base - atraso
                if v.servico in ativos and v.part[0] <= t < v.cheg[-1]:
                    k = next(i for i, c in enumerate(v.cheg) if c > t)
                    yield dia, v, k, atraso, t, agora

    def posicoes(self):
        for n, (dia, v, k, _, t, agora) in enumerate(self.estado()):
            traco, sitios = self.rotas.rota(v.padrao)
            f = min(max((t - v.part[k - 1]) / max(1, v.cheg[k] - v.part[k - 1]), 0), 1)
            x, y = traco.ponto(sitios[k - 1] + f * (sitios[k] - sitios[k - 1]))
            yield veiculo(str(9000 + n), v.id, y / s.MY, x / s.MX, agora, v.seqs[k])

    def previsoes(self):
        for dia, v, k, atraso, _, _ in self.estado():
            yield previsao(v.id, [(v.seqs[j], {'atraso': atraso}, 0) for j in range(k, len(v.seqs))], data=dia.strftime('%Y%m%d'))


class Pedido(BaseHTTPRequestHandler):
    sim = None

    def do_GET(self):
        if self.path == '/tub.zip':
            corpo = self.sim.zip
        elif self.path.endswith('.pb'):
            corpo = feed(int(time.time()) // 30 * 30, *(self.sim.posicoes() if 'vehicle' in self.path else self.sim.previsoes()))
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header('Content-Length', str(len(corpo)))
        self.end_headers()
        self.wfile.write(corpo)


if __name__ == '__main__':
    porta, horas = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 0
    with open(os.path.join(s.DADOS, 'tub.zip'), 'rb') as f:
        dados = f.read()
    Pedido.sim = Simulador(deslocar(dados, horas) if horas else dados)
    print(f'{len(list(Pedido.sim.estado()))} autocarros a fingir em http://127.0.0.1:{porta}')
    ThreadingHTTPServer(('127.0.0.1', porta), Pedido).serve_forever()
