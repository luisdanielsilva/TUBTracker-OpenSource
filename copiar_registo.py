#!/usr/bin/env python3
"""Cópia de segurança do que não se pode refazer em dados/: segura com o serviço a escrever, verificada e comprimida.

Ficam em dados/copias/: registo-AAAA-MM-DD.db.gz (os autocarros) e app-AAAA-MM-DD.tar.gz (avisos, mensagens e a chave dos avisos;
tem dados pessoais). Guarda as 4 mais recentes de cada e só apaga as mais velhas depois de a nova estar boa.
"""
import datetime as dt
import gzip
import os
import re
import shutil
import sqlite3
import sys
import tarfile
import tempfile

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
    limpar(pasta, r'registo-\d{4}-\d\d-\d\d\.db\.gz')
    return destino, n


def limpar(pasta, padrao):
    for velha in sorted(f for f in os.listdir(pasta) if re.fullmatch(padrao, f))[:-GUARDAR]:
        os.unlink(os.path.join(pasta, velha))


def copiar_app(dados, hoje=None):
    """Avisos, mensagens e chave num só ficheiro. Sem a chave, todos teriam de voltar a ligar os avisos."""
    nomes, pasta = [n for n in ('avisos.db', 'mensagens.db', 'vapid.pem', 'dono.json') if os.path.exists(os.path.join(dados, n))], os.path.join(dados, 'copias')
    if not nomes:
        return None, []
    os.makedirs(pasta, mode=0o700, exist_ok=True)
    destino = os.path.join(pasta, f'app-{hoje or dt.date.today().isoformat()}.tar.gz')
    with tempfile.TemporaryDirectory(dir=pasta) as tmp:              # só o dono do processo lá entra
        for n in nomes:
            if n.endswith('.db'):
                a, b = sqlite3.connect(os.path.join(dados, n), timeout=60), sqlite3.connect(os.path.join(tmp, n))
                try:
                    a.backup(b)
                    b.execute('PRAGMA journal_mode=DELETE')
                    if b.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                        raise ValueError(n + ' não passou na verificação')
                finally:
                    a.close()
                    b.close()
            else:
                shutil.copyfile(os.path.join(dados, n), os.path.join(tmp, n))
            os.chmod(os.path.join(tmp, n), 0o600)
        novo = os.path.join(tmp, 'novo.tar.gz')
        with tarfile.open(novo, 'w:gz') as t:
            for n in nomes:
                t.add(os.path.join(tmp, n), n)
        with tarfile.open(novo) as t:                                # lê tudo outra vez
            if sorted(x.name for x in t if t.extractfile(x).read() is not None) != sorted(nomes):
                raise ValueError('a cópia da app ficou incompleta')
        os.chmod(novo, 0o600)
        os.replace(novo, destino)
    limpar(pasta, r'app-\d{4}-\d\d-\d\d\.tar\.gz')
    return destino, nomes


if __name__ == '__main__':
    pasta, falhou = os.environ.get('DADOS') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'dados'), False
    for fazer in (copiar, copiar_app):                               # se uma falhar, a outra faz-se na mesma
        agora = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        try:
            caminho, o_que = fazer(pasta)
            if caminho:
                print(agora, f"OK {caminho}: {f'{o_que} leituras' if fazer is copiar else ', '.join(o_que)}, {os.path.getsize(caminho) / 1e6:.1f} MB")
        except Exception as e:
            print(agora, 'FALHOU', repr(e))
            falhou = True
    sys.exit(falhou)
