#!/usr/bin/env python3
"""Gera os ícones PNG da app a partir do desenho de public/icone.svg (retângulos e círculos). Só usa a biblioteca padrão.
Correr depois de mudar o desenho: python3 deploy/icones.py"""
import os
import re
import struct
import zlib

PUBLICO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'public')
N = 4                                                    # amostras por lado de cada píxel


def formas():
    with open(os.path.join(PUBLICO, 'icone.svg'), encoding='utf-8') as f:
        svg = f.read()
    for nome, resto in re.findall(r'<(rect|circle)\b([^>]*)/>', svg):
        a = dict(re.findall(r'([\w-]+)="([^"]*)"', resto))
        n = {k: float(v) for k, v in a.items() if k != 'fill'}
        cor = bytes.fromhex(a['fill'][1:])
        if nome == 'circle':
            yield n['cx'] - n['r'], n['cy'] - n['r'], 2 * n['r'], 2 * n['r'], n['r'], cor
        else:
            yield n.get('x', 0), n.get('y', 0), n['width'], n['height'], n.get('rx', 0), cor


def dentro(px, py, x, y, w, h, r):
    dx, dy = max(x + r - px, 0, px - (x + w - r)), max(y + r - py, 0, py - (y + h - r))
    return dx * dx + dy * dy <= r * r if r else x <= px <= x + w and y <= py <= y + h


def desenhar(lado, escala=1.0, cheio=False):
    """cheio: o fundo vai até às margens, porque é o telemóvel que corta os cantos."""
    fundo, *resto = formas()
    linhas = bytearray()
    for j in range(lado):
        linhas.append(0)
        for i in range(lado):
            soma, alfa = [0, 0, 0], 0
            for s in range(N * N):
                u, v = (i + (s % N + .5) / N) * 64 / lado, (j + (s // N + .5) / N) * 64 / lado
                if not cheio and not dentro(u, v, *fundo[:5]):
                    continue
                cor, u, v = fundo[5], 32 + (u - 32) / escala, 32 + (v - 32) / escala
                for f in resto:
                    if dentro(u, v, *f[:5]):
                        cor = f[5]
                alfa += 1
                soma = [a + b for a, b in zip(soma, cor)]
            linhas += bytes(round(c / alfa) if alfa else 0 for c in soma)
            if not cheio:
                linhas.append(round(255 * alfa / (N * N)))
    bloco = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    return (b'\x89PNG\r\n\x1a\n' + bloco(b'IHDR', struct.pack('>IIBBBBB', lado, lado, 8, 2 if cheio else 6, 0, 0, 0))
            + bloco(b'IDAT', zlib.compress(bytes(linhas), 9)) + bloco(b'IEND', b''))


if __name__ == '__main__':
    for nome, *opcoes in (('icone-180.png', 180, .92, True), ('icone-192.png', 192), ('icone-512.png', 512),
                          ('icone-recorte-512.png', 512, .8, True)):
        dados = desenhar(*opcoes)
        with open(os.path.join(PUBLICO, nome), 'wb') as f:
            f.write(dados)
        print(nome, len(dados), 'bytes')
