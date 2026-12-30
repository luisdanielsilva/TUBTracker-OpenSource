#!/usr/bin/env python3
"""Cópia de segurança de dados/registo.db: segura com o serviço a escrever, verificada e comprimida.

Fica em dados/copias/registo-AAAA-MM-DD.db.gz. Guarda as 4 mais recentes e só apaga as mais velhas depois de a nova estar boa.
"""
import datetime as dt
import gzip
import os
import re
import shutil
import sqlite3
import sys

GUARDAR = 4


def copiar(dados, hoje=None):
    origem, pasta = os.path.join(dados, 'registo.db'), os.path.join(dados, 'copias')
    if not os.path.exists(origem):
        raise FileNotFoundError('não existe ' + origem)
    os.makedirs(pasta, mode=0o700, exist_ok=True)
    destino = os.path.join(pasta, f'registo-{hoje or dt.date.today().isoformat()}.db.gz')
    tmp = os.path.join(pasta, 'a-copiar.tmp')
    try:
        a, b = sqlite3.connect(origem, timeout=60), sqlite3.connect(tmp)
        try:
            a.backup(b)
            b.execute('PRAGMA journal_mode=DELETE')      # a cópia fica num só ficheiro
            if b.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('a cópia não passou na verificação')
            n = b.execute('SELECT count(*) FROM leituras').fetchone()[0]
        finally:
            a.close()
            b.close()
        with open(tmp, 'rb') as f, gzip.open(tmp + '.gz', 'wb', 6) as g:
            shutil.copyfileobj(f, g, 1 << 20)
        with gzip.open(tmp + '.gz', 'rb') as g:          # lê tudo outra vez: um disco cheio ou um corte notam-se aqui
            while g.read(1 << 20):
                pass
        os.chmod(tmp + '.gz', 0o600)
        os.replace(tmp + '.gz', destino)
    finally:
        for f in (tmp, tmp + '.gz', tmp + '-journal'):
            if os.path.exists(f):
                os.unlink(f)
    copias = sorted(f for f in os.listdir(pasta) if re.fullmatch(r'registo-\d{4}-\d\d-\d\d\.db\.gz', f))
    for velha in copias[:-GUARDAR]:
        os.unlink(os.path.join(pasta, velha))
    return destino, n


if __name__ == '__main__':
    agora = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    try:
        caminho, n = copiar(os.environ.get('DADOS') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dados'))
        print(agora, f'OK {caminho}: {n} leituras, {os.path.getsize(caminho) / 1e6:.1f} MB')
    except Exception as e:
        print(agora, 'FALHOU', repr(e))
        sys.exit(1)
