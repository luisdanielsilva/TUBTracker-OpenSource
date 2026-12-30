#!/usr/bin/env python3
"""Onde anda o autocarro? Servidor do mapa ao vivo dos autocarros de Braga (não oficial).

Só usa a biblioteca padrão do Python (3.9 ou mais recente).
    python3 servidor.py              arranca o site em http://127.0.0.1:8090
    python3 servidor.py --verificar  experimenta as três fontes de dados e sai
"""
import bisect
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import mimetypes
import os
import re
import ssl
import struct
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

AQUI = os.path.dirname(os.path.abspath(__file__))
PUBLICO = os.path.join(AQUI, 'public')
DADOS = os.path.abspath(os.environ.get('DADOS') or os.path.join(AQUI, 'dados'))
HOST = os.environ.get('HOST') or '127.0.0.1'
PORT = int(os.environ.get('PORT') or 8090)
CONTACTO = (os.environ.get('CONTACTO') or '').strip()
INTERVALO = max(30.0, float(os.environ.get('INTERVALO') or 30))   # a TUB pede moderação: nunca menos de 30 s
URL_GTFS = os.environ.get('URL_GTFS') or 'https://www.tub.pt/developer/gtfs/feed/tub.zip'
URL_RT = (os.environ.get('URL_RT') or 'https://mobibus-gateway.fleetaware.pt/gtfs-rt/feed').rstrip('/')
URL_OSRM = os.environ.get('URL_OSRM', 'https://router.project-osrm.org').rstrip('/')

LISBOA = ZoneInfo('Europe/Lisbon')
VALIDADE_PREVISOES = 300     # s: mais velho do que isto não é "ao vivo"
VALIDADE_POSICOES = 600
LIMITES = (41.3, 41.8, -8.7, -8.1)
MY, MX = 111200.0, 83300.0   # metros por grau de latitude e de longitude, em Braga


def registar(*partes):
    print(time.strftime('%Y-%m-%d %H:%M:%S'), *partes, file=sys.stderr, flush=True)


# ---------------------------------------------------------------- pedidos HTTP

def _contexto_tls():
    ctx = ssl.create_default_context()
    if not ctx.cert_store_stats().get('x509_ca') and os.path.exists('/etc/ssl/cert.pem'):
        ctx.load_verify_locations('/etc/ssl/cert.pem')   # Python de python.org no Mac
    return ctx


_tls = None


def obter(url, limite, prazo=30):
    """Descarrega um endereço, recusando respostas maiores do que o limite."""
    global _tls
    if _tls is None:
        _tls = _contexto_tls()
    agente = 'autocarros-braga/1.0' + (f' ({CONTACTO})' if CONTACTO else '')
    pedido = urllib.request.Request(url, headers={'User-Agent': agente})
    with urllib.request.urlopen(pedido, timeout=prazo, context=_tls) as r:
        corpo = r.read(limite + 1)
    if len(corpo) > limite:
        raise ValueError('resposta demasiado grande')
    return corpo


def explicar(erro):
    """O motivo de uma falha, em palavras simples."""
    if isinstance(erro, urllib.error.HTTPError):
        return f'o servidor respondeu com o erro {erro.code}'
    if isinstance(erro, TimeoutError) or isinstance(getattr(erro, 'reason', None), TimeoutError):
        return 'o servidor demorou demasiado a responder'
    if isinstance(erro, urllib.error.URLError):
        return 'não foi possível ligar ao servidor'
    if isinstance(erro, zipfile.BadZipFile):
        return 'o ficheiro recebido não é um zip válido'
    if isinstance(erro, (ValueError, KeyError, IndexError)):
        return 'os dados recebidos não são válidos'
    if isinstance(erro, OSError):
        return 'a ligação falhou'
    return 'erro inesperado'


def gravar(caminho, conteudo):
    """Escreve para um ficheiro temporário e troca-o de uma vez."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(caminho), suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(conteudo)
        os.replace(tmp, caminho)
    except BaseException:
        os.unlink(tmp)
        raise


# ------------------------------------------------- protobuf e GTFS-Realtime

def _varint(b, i):
    valor = desvio = 0
    while True:
        if i >= len(b) or desvio > 63:
            raise ValueError('mensagem cortada')
        x = b[i]
        i += 1
        valor |= (x & 127) << desvio
        if x < 128:
            return valor, i
        desvio += 7


def campos(b):
    """Percorre os campos de uma mensagem: (número, valor)."""
    i, n = 0, len(b)
    while i < n:
        chave, i = _varint(b, i)
        numero, tipo = chave >> 3, chave & 7
        if numero == 0:
            raise ValueError('campo inválido')
        if tipo == 0:
            valor, i = _varint(b, i)
        elif tipo in (1, 2, 5):
            if tipo == 2:
                tamanho, i = _varint(b, i)
            else:
                tamanho = 8 if tipo == 1 else 4
            if i + tamanho > n:
                raise ValueError('mensagem cortada')
            valor = b[i:i + tamanho]
            i += tamanho
        else:
            raise ValueError('tipo de campo desconhecido')
        yield numero, valor


def _int(v):
    if not isinstance(v, int):
        raise ValueError('esperava um número')
    return v - (1 << 64) if v >= 1 << 63 else v


def _bytes(v):
    if isinstance(v, int):
        raise ValueError('esperava um bloco')
    return v


def _txt(v):
    return _bytes(v).decode('utf-8', 'replace')


def _f32(v):
    if len(_bytes(v)) != 4:
        raise ValueError('esperava um decimal')
    return struct.unpack('<f', v)[0]


def _ler(b, tabela):
    """Lê uma mensagem com uma tabela {número: (nome, conversor)}; ignora o resto."""
    saida = {}
    for n, v in campos(_bytes(b)):
        if n in tabela:
            nome, conv = tabela[n]
            saida[nome] = conv(v)
    return saida


_VIAGEM = {1: ('viagem', _txt), 3: ('data', _txt), 4: ('estado', _int), 5: ('linha', _txt)}
_EVENTO = {1: ('atraso', _int), 2: ('hora', _int)}
_PARAGEM = {1: ('seq', _int), 2: ('chegada', lambda b: _ler(b, _EVENTO)), 3: ('partida', lambda b: _ler(b, _EVENTO)),
            4: ('paragem', _txt), 5: ('estado', _int)}
_POSICAO = {1: ('lat', _f32), 2: ('lon', _f32), 3: ('rumo', _f32)}
_CARRO = {1: ('id', _txt), 2: ('nome', _txt)}
_VEICULO = {1: ('v', lambda b: _ler(b, _VIAGEM)), 2: ('p', lambda b: _ler(b, _POSICAO)), 3: ('seq', _int), 4: ('situacao', _int),
            5: ('hora', _int), 7: ('paragem', _txt), 8: ('c', lambda b: _ler(b, _CARRO))}


def _previsao(b):
    p = {'v': {}, 'paragens': []}
    for n, v in campos(_bytes(b)):
        if n == 1:
            p['v'] = _ler(v, _VIAGEM)
        elif n == 2:
            p['paragens'].append(_ler(v, _PARAGEM))
        elif n == 5:
            p['atraso'] = _int(v)
    return p


def ler_feed(b):
    """Devolve (hora do feed, {viagem: previsão}, [veículos])."""
    hora, previsoes, veiculos, cabecalho = 0, {}, [], False
    for n, v in campos(b):
        if n == 1:
            hora, cabecalho = _ler(v, {3: ('hora', _int)}).get('hora', 0), True
        elif n == 2:
            e = _ler(v, {1: ('id', _txt), 2: ('apagado', _int), 3: ('previsao', _previsao), 4: ('veiculo', lambda x: _ler(x, _VEICULO))})
            if e.get('apagado'):
                continue
            if 'previsao' in e and e['previsao']['v'].get('viagem'):
                previsoes[e['previsao']['v']['viagem']] = e['previsao']
            if 'veiculo' in e:
                e['veiculo']['entidade'] = e.get('id', '')
                veiculos.append(e['veiculo'])
    if not cabecalho:
        raise ValueError('não é um feed GTFS-Realtime')
    return hora, previsoes, veiculos


# ------------------------------------------------------------------- calendário

def pascoa(ano):
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    mes, dia = divmod(h + m - 7 * n + 114, 31)
    return dt.date(ano, mes, dia + 1)


FERIADOS = {(1, 1), (25, 4), (1, 5), (10, 6), (24, 6), (15, 8), (5, 10), (1, 11), (1, 12), (8, 12), (25, 12)}


def feriado(d):
    return (d.day, d.month) in FERIADOS or (d - pascoa(d.year)).days in (-2, 0, 60)


def inicio_dia(d):
    """Meio-dia menos 12 horas: a origem dos horários, certa também nos dias de mudança da hora."""
    return int(dt.datetime(d.year, d.month, d.day, 12, tzinfo=LISBOA).timestamp()) - 43200


def data_de(texto):
    return dt.date(int(texto[:4]), int(texto[4:6]), int(texto[6:8]))


def hoje_em(agora):
    return dt.datetime.fromtimestamp(agora, LISBOA).date()


# ----------------------------------------------------------------------- horário

def segundos(t):
    h, m, s = t.split(':')
    return int(h) * 3600 + int(m) * 60 + int(s)


def ordem_linha(numero):
    m = re.match(r'\d+', numero)
    return (0, int(m.group()), numero) if m else (1, 0, numero)


class Viagem:
    __slots__ = ('id', 'linha', 'servico', 'destino', 'padrao', 'paragens', 'seqs', 'cheg', 'part')


class Horario:
    """O horário da TUB (GTFS), já organizado para responder depressa."""

    def __init__(self, conteudo):
        self.versao = hashlib.sha256(conteudo).hexdigest()[:12]
        with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
            nomes = {os.path.basename(i.filename): i for i in z.infolist() if not i.is_dir()}

            def tabela(nome, colunas, obrigatorio=True):
                if nome not in nomes:
                    if obrigatorio:
                        raise ValueError('falta ' + nome)
                    return
                if nomes[nome].file_size > 200_000_000:
                    raise ValueError(nome + ' é demasiado grande')
                with z.open(nomes[nome]) as f:
                    linhas = csv.reader(io.TextIOWrapper(f, 'utf-8-sig', newline=''), skipinitialspace=True)
                    cab = [c.strip() for c in next(linhas, [])]
                    onde = [cab.index(c) for c in colunas]
                    minimo = max(onde) + 1
                    for x in linhas:
                        if len(x) >= minimo:
                            yield [x[k].strip() for k in onde]

            paragens = {i: (n, float(la), float(lo)) for i, n, la, lo in tabela('stops.txt', ('stop_id', 'stop_name', 'stop_lat', 'stop_lon'))}
            linhas = {i: (c or l, l) for i, c, l in tabela('routes.txt', ('route_id', 'route_short_name', 'route_long_name'))}
            dias = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
            self.calendario = {x[0]: (tuple(d == '1' for d in x[1:8]), data_de(x[8]), data_de(x[9]))
                               for x in tabela('calendar.txt', ('service_id',) + dias + ('start_date', 'end_date'), False)}
            self.excecoes = defaultdict(dict)
            for s, d, t in tabela('calendar_dates.txt', ('service_id', 'date', 'exception_type'), False):
                self.excecoes[data_de(d)][s] = t == '1'

            formas = defaultdict(list)
            for i, la, lo, q in tabela('shapes.txt', ('shape_id', 'shape_pt_lat', 'shape_pt_lon', 'shape_pt_sequence'), False):
                formas[i].append((int(q), float(la), float(lo)))
            self.formas = {}
            for i, p in formas.items():
                p.sort()
                self.formas[i] = [(la, lo) for _, la, lo in p]
            del formas

            info = {t: (l, s, h, f) for t, l, s, h, f in tabela('trips.txt', ('trip_id', 'route_id', 'service_id', 'trip_headsign', 'shape_id'))}
            horas = defaultdict(list)
            comum = {}                                   # cada valor repetido guardado uma só vez
            for t, a, p, s, q in tabela('stop_times.txt', ('trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence')):
                if t in info and s in paragens:
                    horas[t].append((int(q), segundos(a or p) if a or p else None, segundos(p or a) if a or p else None, comum.setdefault(s, s)))

        self.viagens, self.passagens, self.por_linha = {}, defaultdict(list), defaultdict(list)
        self.ignoradas = 0
        for t, lista in horas.items():
            linha, servico, destino, forma = info[t]
            lista.sort(key=lambda x: x[0])
            if len(lista) < 2 or linha not in linhas or not _completar(lista):
                self.ignoradas += 1
                continue
            v = Viagem()
            v.id, v.linha, v.servico, v.destino = t, comum.setdefault(linha, linha), comum.setdefault(servico, servico), comum.setdefault(destino, destino)
            for campo, k in (('seqs', 0), ('cheg', 1), ('part', 2), ('paragens', 3)):
                x = tuple(p[k] for p in lista)
                setattr(v, campo, comum.setdefault(x, x))
            if not v.destino:
                v.destino = paragens[v.paragens[-1]][0]
            p = (forma, v.paragens)
            v.padrao = comum.setdefault(p, p)
            self.viagens[t] = v
            self.por_linha[linha].append(v)
            for k in range(len(lista) - 1):              # na última paragem já ninguém entra
                self.passagens[v.paragens[k]].append((v.part[k], v, k))
        if not self.viagens:
            raise ValueError('o horário não tem viagens')
        self.passagens = dict(self.passagens)
        for x in self.passagens.values():
            x.sort(key=lambda p: (p[0], p[1].id))
        self.linhas = {i: linhas[i] for i in sorted(self.por_linha, key=lambda i: (ordem_linha(linhas[i][0]), i))}
        usadas, destinos = defaultdict(set), defaultdict(Counter)
        for v in self.viagens.values():
            for k, s in enumerate(v.paragens):
                usadas[s].add(v.linha)
                if k < len(v.paragens) - 1:
                    destinos[s][v.destino] += 1
        ordem = {l: k for k, l in enumerate(self.linhas)}
        self.paragens = {i: paragens[i] for i in paragens if i in usadas}
        self.linhas_paragem = {i: sorted(usadas[i], key=ordem.get) for i in self.paragens}
        self.destinos_paragem = {i: [d for d, _ in destinos[i].most_common(2)] for i in self.paragens}
        fins = [c[2] for c in self.calendario.values()] + [d for d, x in self.excecoes.items() if any(x.values())]
        self.valido_ate = max(fins) if fins else None
        self._ativos = {}

    def ativos(self, dia):
        """Os serviços que circulam num dia."""
        x = self._ativos.get(dia)
        if x is None:
            exc = self.excecoes.get(dia, {})
            semana = 6 if feriado(dia) and not exc else dia.weekday()
            normais = {s for s, (d, a, b) in self.calendario.items() if d[semana] and a <= dia <= b}
            x = frozenset({s for s in normais if exc.get(s, True)} | {s for s, sim in exc.items() if sim})
            if len(self._ativos) > 50:
                self._ativos = {}
            self._ativos[dia] = x
        return x


def _completar(lista):
    """Preenche horas em branco entre paragens e diz se a viagem faz sentido."""
    if lista[0][1] is None or lista[-1][1] is None:
        return False
    for k, (q, a, p, s) in enumerate(lista):
        if a is None:
            fim = next(j for j in range(k, len(lista)) if lista[j][1] is not None)
            a0, a1 = lista[k - 1][2], lista[fim][1]
            t = a0 + (a1 - a0) // (fim - k + 1)
            lista[k] = (q, t, t, s)
    antes = lista[0][1]
    for _, a, p, _ in lista:
        if a < antes or p < a:
            return False
        antes = p
    return lista[-1][1] - lista[0][2] <= 3 * 3600


# --------------------------------------------------------------- dados ao vivo

class Vivo:
    """Os dois feeds da TUB, pedidos só quando alguém precisa e no máximo uma vez por INTERVALO."""

    def __init__(self, obter=obter):
        self.obter = obter
        self.trinco = threading.Lock()
        self.tentativa = None
        self.hora_previsoes = self.hora_veiculos = 0
        self.previsoes, self.veiculos = {}, []
        self.erros = {}

    def atualizar(self):
        with self.trinco:                                # quem chega a meio espera por este pedido
            agora = time.monotonic()
            if self.tentativa is not None and agora - self.tentativa < max(30.0, INTERVALO):
                return
            self.tentativa = agora
            outro = threading.Thread(target=self._pedir, args=('trip_updates',), daemon=True)
            outro.start()
            self._pedir('vehicle_positions')
            outro.join()

    def _pedir(self, nome):
        try:
            hora, previsoes, veiculos = ler_feed(self.obter(f'{URL_RT}/{nome}.pb', 8_000_000))
            hora = hora or int(time.time())
            if nome == 'trip_updates':
                self.previsoes, self.hora_previsoes = previsoes, hora
            else:
                self.veiculos, self.hora_veiculos = [v for v in veiculos if _na_zona(v)], hora
            self.erros.pop(nome, None)
        except Exception as e:                           # fica o que já havia
            if nome not in self.erros:
                registar('feed', nome, 'falhou:', repr(e))
            self.erros[nome] = explicar(e)

    def previsoes_validas(self, agora):
        return self.previsoes if agora - self.hora_previsoes < VALIDADE_PREVISOES else {}

    def posicoes(self, agora):
        return [v for v in self.veiculos if agora - (v.get('hora') or self.hora_veiculos) < VALIDADE_POSICOES]


def _na_zona(v):
    p = v.get('p', {})
    la, lo = p.get('lat'), p.get('lon')
    return la is not None and lo is not None and LIMITES[0] <= la <= LIMITES[1] and LIMITES[2] <= lo <= LIMITES[3]


# ------------------------------------------------------------------- verificação

def verificar():
    bem, h = True, None
    try:
        h = Horario(obter(URL_GTFS, 60_000_000))
        print(f'OK      horário: {len(h.linhas)} linhas, {len(h.paragens)} paragens, {len(h.viagens)} viagens '
              f'({h.ignoradas} ignoradas), válido até {h.valido_ate}')
    except Exception as e:
        bem = False
        print('FALHOU  horário:', explicar(e), repr(e))
    vivo = Vivo()
    vivo.atualizar()
    agora = time.time()
    for nome, rotulo, hora in (('vehicle_positions', 'posições', vivo.hora_veiculos), ('trip_updates', 'previsões', vivo.hora_previsoes)):
        if nome in vivo.erros:
            bem = False
            print(f'FALHOU  {rotulo}:', vivo.erros[nome])
        else:
            print(f'OK      {rotulo}: {len(vivo.veiculos if nome[0] == "v" else vivo.previsoes)}, feed com {agora - hora:.0f} s')
    if h:
        com = [v for v in vivo.veiculos if v.get('v', {}).get('viagem')]
        print(f'        {sum(v["v"]["viagem"] in h.viagens for v in com)} de {len(com)} autocarros em viagem estão no horário')
    if URL_OSRM:
        try:
            r = json.loads(obter(URL_OSRM + '/route/v1/driving/-8.4245,41.5507;-8.4200,41.5520?overview=false', 1_000_000))
            if r.get('code') != 'Ok':
                raise ValueError(r.get('code'))
            print('OK      estradas (OSRM)')
        except Exception as e:
            bem = False
            print('FALHOU  estradas (OSRM):', explicar(e))
    return 0 if bem else 1


if __name__ == '__main__':
    if '--verificar' in sys.argv:
        sys.exit(verificar())
