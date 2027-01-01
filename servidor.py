#!/usr/bin/env python3
"""Onde anda o autocarro? Servidor do mapa ao vivo dos autocarros de Braga (não oficial).

Só usa a biblioteca padrão do Python (3.9 ou mais recente).
    python3 servidor.py              arranca o site em http://127.0.0.1:8090
    python3 servidor.py --verificar  experimenta as três fontes de dados e sai
    python3 servidor.py --mensagens  mostra as mensagens do formulário de apoio
    python3 servidor.py --quilometros | --viagens | --paragens | --transito [2026-12-31] [--csv]
        km e tempo de cada autocarro, cada viagem, tempo em cada paragem, ou velocidade nas ruas de TROCOS (precisa de REGISTO=1 no serviço)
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
import sqlite3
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
from array import array
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, quote, unquote, urlsplit
from zoneinfo import ZoneInfo

from caminhos import Caminhos
from comunicar import Avisos, Mensagens

AQUI = os.path.dirname(os.path.abspath(__file__))
PUBLICO = os.path.join(AQUI, 'public')
DADOS = os.path.abspath(os.environ.get('DADOS') or os.path.join(AQUI, 'dados'))
HOST = os.environ.get('HOST') or '127.0.0.1'
PORT = int(os.environ.get('PORT') or 8090)
SITE = os.environ.get('SITE') or 'https://tub.singleuseapps.com'   # identifica o site nos serviços de avisos
CONTACTO = (os.environ.get('CONTACTO') or '').strip()
INTERVALO = max(30.0, float(os.environ.get('INTERVALO') or 30))   # a TUB pede moderação: nunca menos de 30 s
REGISTO = os.environ.get('REGISTO') == '1'              # contar km o dia todo, mesmo sem visitas
INTERVALO_REGISTO = 60.0     # s: sem visitas, as posições pedem-se só uma vez por minuto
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


TIPOS_DIA = {}                                           # {dia: tipo} dos dias em que a TUB usou outro horário sem o dizer no ficheiro dela


def ler_tipos_dia(pasta):
    """dados/dias.json só tem as exceções, descobertas pelas viagens vistas (Registo._conferir_dias)."""
    TIPOS_DIA.clear()
    try:
        with open(os.path.join(pasta, 'dias.json'), encoding='utf-8') as f:
            TIPOS_DIA.update(json.load(f))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as e:
        registar('dias.json ilegível:', repr(e))


def tipo_calendario(d):
    return 'domingo/feriado' if d.weekday() == 6 or feriado(d) else 'sábado' if d.weekday() == 5 else 'dia útil'


def tipo_dia(d):
    """O tipo de dia pelo horário que circulou mesmo: uma véspera de Ano Novo pode ser um sábado."""
    return TIPOS_DIA.get(d.isoformat()) or tipo_calendario(d)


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
    __slots__ = ('id', 'linha', 'servico', 'destino', 'direcao', 'padrao', 'paragens', 'seqs', 'cheg', 'part')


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
                    tem = len(cab)
                    cab += ['direction_id', 'zone_id']   # opcionais: sem elas, ficam vazias
                    onde = [cab.index(c) for c in colunas]
                    minimo = max(k for k in onde if k < tem) + 1
                    for x in linhas:
                        if len(x) >= minimo:
                            yield [x[k].strip() if k < len(x) else '' for k in onde]

            paragens, self.coroas = {}, {}
            for i, n, la, lo, z_ in tabela('stops.txt', ('stop_id', 'stop_name', 'stop_lat', 'stop_lon', 'zone_id')):
                paragens[i], self.coroas[i] = (n, float(la), float(lo)), z_
            self.precos = {}                             # {número de coroas: preço do bilhete a bordo}
            for i, p in tabela('fare_attributes.txt', ('fare_id', 'price'), False):
                m = re.match(r'(\d)_coroa', i)
                if m:
                    self.precos[m.group(1)] = float(p)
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

            info = {t: (l, s, h, f, d) for t, l, s, h, f, d in tabela('trips.txt', ('trip_id', 'route_id', 'service_id', 'trip_headsign', 'shape_id', 'direction_id'))}
            horas = defaultdict(list)
            comum = {}                                   # cada valor repetido guardado uma só vez
            for t, a, p, s, q in tabela('stop_times.txt', ('trip_id', 'arrival_time', 'departure_time', 'stop_id', 'stop_sequence')):
                if t in info and s in paragens:
                    horas[t].append((int(q), segundos(a or p) if a or p else None, segundos(p or a) if a or p else None, comum.setdefault(s, s)))

        self.viagens, self.passagens, self.por_linha = {}, defaultdict(list), defaultdict(list)
        self.ignoradas = 0
        for t, lista in horas.items():
            linha, servico, destino, forma, direcao = info[t]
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
            v.direcao = comum.setdefault(direcao, direcao) or v.destino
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
        if dia.isoformat() in TIPOS_DIA:
            dia = self.dia_modelo(dia, TIPOS_DIA[dia.isoformat()]) or dia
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

    def dia_modelo(self, dia, tipo):
        """O dia normal mais próximo de um certo tipo, com serviços neste horário."""
        for k in range(1, 22):
            for d in (dia + dt.timedelta(k), dia - dt.timedelta(k)):
                if d.isoformat() not in TIPOS_DIA and not self.excecoes.get(d) and tipo_calendario(d) == tipo and self.ativos(d):
                    return d
        return None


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
        self.tentativas = {}
        self.hora_previsoes = self.hora_veiculos = 0
        self.previsoes, self.veiculos = {}, []
        self.erros = {}

    def atualizar(self, nomes=('vehicle_positions', 'trip_updates')):
        with self.trinco:                                # quem chega a meio espera por este pedido
            agora, minimo = time.monotonic(), max(30.0, INTERVALO)
            nomes = [n for n in nomes if n not in self.tentativas or agora - self.tentativas[n] >= minimo]
            fios = [threading.Thread(target=self._pedir, args=(n,), daemon=True) for n in nomes]
            for n, f in zip(nomes, fios):
                self.tentativas[n] = agora
                f.start()
            for f in fios:
                f.join()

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


# ------------------------------------------------------- previsões e passagens

class Previsao:
    """Horas previstas de uma viagem: horas[k] é None quando não há previsão para a paragem k."""
    __slots__ = ('dia', 'base', 'horas', 'atrasos', 'proxima', 'saltadas', 'suprimida', 'viva')


def dia_da_viagem(v, data, agora):
    if data and re.fullmatch(r'\d{8}', data):
        try:
            return data_de(data)
        except ValueError:
            pass
    hoje, meio = hoje_em(agora), (v.part[0] + v.cheg[-1]) / 2
    return min((hoje, hoje - dt.timedelta(1)), key=lambda d: abs(inicio_dia(d) + meio - agora))


def _evento(u, k):
    """O acontecimento a usar numa paragem: na primeira conta a partida, nas outras a chegada."""
    for nome in (('partida', 'chegada') if k == 0 else ('chegada', 'partida')):
        e = u.get(nome)
        if e and (e.get('hora') or 'atraso' in e):
            return nome, e
    return None, None


def prever(v, p, agora):
    r, n = Previsao(), len(v.paragens)
    r.dia = dia_da_viagem(v, p['v'].get('data'), agora)
    r.base = inicio_dia(r.dia)
    r.suprimida = p['v'].get('estado') == 3
    r.saltadas, r.proxima = set(), 0
    por_seq, dados, k = {q: i for i, q in enumerate(v.seqs)}, {}, 0
    for u in p['paragens']:
        if 'seq' in u:
            i = por_seq.get(u['seq'])
        else:                                            # sem número de ordem: a próxima vez que a paragem aparece
            i = next((j for j in range(k, n) if v.paragens[j] == u.get('paragem')), None)
        if i is not None:
            dados[i] = u
            k = i + 1
    atraso = None if dados else p.get('atraso')
    r.proxima = min(dados) if dados else 0
    r.horas, r.atrasos = [None] * n, [None] * n
    for i in range(r.proxima, n):
        u = dados.get(i)
        if u:
            estado = u.get('estado', 0)
            if estado == 1:
                r.saltadas.add(i)
            elif estado == 2:
                atraso = None
            else:
                nome, e = _evento(u, i)
                if e and e.get('hora'):
                    atraso = e['hora'] - r.base - (v.part[i] if nome == 'partida' else v.cheg[i])
                elif e:
                    atraso = e['atraso']
        if atraso is not None:
            r.atrasos[i] = atraso
            r.horas[i] = r.base + (v.part[i] if i == 0 else v.cheg[i]) + atraso
    r.viva = any(h is not None for h in r.horas)
    return r


def passagens(h, paragem, previsoes, agora, veiculos=None):
    """As próximas passagens numa paragem, ao vivo quando se sabe e pelo horário no resto."""
    saida, veiculos, feitas = [], veiculos or {}, {}
    lista, hoje = h.passagens.get(paragem, []), hoje_em(agora)
    for delta in (-1, 0, 1):
        dia = hoje + dt.timedelta(delta)
        base, ativos = inicio_dia(dia), h.ativos(dia)
        a = bisect.bisect_left(lista, (agora - base - 3600,))
        b = bisect.bisect_right(lista, (agora - base + 5400 + 900,))
        for s, v, k in lista[a:b]:
            r = None
            if v.id in previsoes:
                r = feitas.get(v.id) or feitas.setdefault(v.id, prever(v, previsoes[v.id], agora))
                if r.dia != dia:
                    r = None
            if r is None and v.servico not in ativos:
                continue
            if r and k < r.proxima:
                continue
            suprimida = bool(r and (r.suprimida or k in r.saltadas))
            prevista = None if suprimida or not r else r.horas[k]
            hora = prevista if prevista is not None else base + s
            if agora - 30 <= hora <= agora + 5400:
                saida.append({'viagem': v.id, 'linha': v.linha, 'destino': v.destino, 'hora': hora, 'horario': base + s,
                              'vivo': prevista is not None, 'suprimida': suprimida, 'veiculo': veiculos.get(v.id)})
    saida.sort(key=lambda x: (x['hora'], x['viagem']))
    return saida[:25]


# --------------------------------------------------------- geometria das rotas

def metros(la, lo):
    return lo * MX, la * MY


class Traco:
    """Uma linha no chão, em metros, com a distância acumulada em cada ponto."""
    __slots__ = ('xs', 'ys', 'ds')

    def __init__(self, pontos):
        self.xs, self.ys, self.ds = [], [], []
        for x, y in pontos:
            if self.xs:
                d = math.hypot(x - self.xs[-1], y - self.ys[-1])
                if d < .01:
                    continue
                self.ds.append(self.ds[-1] + d)
            else:
                self.ds.append(0.0)
            self.xs.append(x)
            self.ys.append(y)

    @property
    def comprimento(self):
        return self.ds[-1] if self.ds else 0.0

    def ponto(self, d):
        d = min(max(d, 0.0), self.comprimento)
        k = min(max(bisect.bisect_right(self.ds, d) - 1, 0), len(self.ds) - 1)
        if k == len(self.ds) - 1:
            return self.xs[k], self.ys[k]
        f = (d - self.ds[k]) / (self.ds[k + 1] - self.ds[k])
        return self.xs[k] + (self.xs[k + 1] - self.xs[k]) * f, self.ys[k] + (self.ys[k + 1] - self.ys[k]) * f

    def corte(self, a, b):
        """Os pontos entre duas distâncias."""
        a, b = max(a, 0.0), min(b, self.comprimento)
        if b <= a:
            return [self.ponto(a)]
        i, j = bisect.bisect_right(self.ds, a), bisect.bisect_left(self.ds, b)
        return [self.ponto(a)] + list(zip(self.xs[i:j], self.ys[i:j])) + [self.ponto(b)]

    def mais_perto(self, x, y, a=0.0, b=math.inf):
        """(afastamento, distância ao longo da linha) do ponto mais próximo entre a e b."""
        xs, ys, ds = self.xs, self.ys, self.ds
        a, b = max(a, 0.0), min(b, self.comprimento)
        if b < a or not xs:
            return math.inf, a
        px, py = self.ponto(a)
        melhor, onde = (px - x) ** 2 + (py - y) ** 2, a
        for k in range(max(bisect.bisect_right(ds, a) - 1, 0), len(xs) - 1):
            if ds[k] > b:
                break
            ux, uy, d = xs[k + 1] - xs[k], ys[k + 1] - ys[k], ds[k + 1] - ds[k]
            t = ((x - xs[k]) * ux + (y - ys[k]) * uy) / d
            t = min(max(t, 0.0, a - ds[k]), d, b - ds[k])
            q = (xs[k] + ux * t / d - x) ** 2 + (ys[k] + uy * t / d - y) ** 2
            if q < melhor:
                melhor, onde = q, ds[k] + t
        return math.sqrt(melhor), onde

    def lugares(self, x, y, raio=60.0, juntar=30.0):
        """Todos os sítios onde a linha passa perto do ponto: [(distância ao longo, afastamento)]."""
        xs, ys, ds, saida, n = self.xs, self.ys, self.ds, [], len(self.xs)
        r2, fim_antes = raio * raio, True
        for k in range(n - 1):
            x0, y0, x1, y1 = xs[k], ys[k], xs[k + 1], ys[k + 1]
            ux, uy, d = x1 - x0, y1 - y0, ds[k + 1] - ds[k]
            t = ((x - x0) * ux + (y - y0) * uy) / d
            inicio, fim = t <= 0, t >= d
            # Preso a uma ponta só conta se o troço vizinho também se afasta a partir dela.
            if (inicio and not fim_antes) or (fim and k < n - 2):
                fim_antes = fim
                continue
            fim_antes = fim
            t = min(max(t, 0.0), d)
            q = (x0 + ux * t / d - x) ** 2 + (y0 + uy * t / d - y) ** 2
            if q <= r2:
                p, q = ds[k] + t, math.sqrt(q)
                if saida and p - saida[-1][0] < juntar:
                    if q < saida[-1][1]:
                        saida[-1] = (p, q)
                else:
                    saida.append((p, q))
        return saida


def corresponder(traco, pontos):
    """Escolhe, por ordem, o sítio de cada paragem na linha (None quando não encaixa)."""
    parciais = [(0.0, None, None, None)]                 # custo, última distância, última paragem, cadeia de escolhas
    for i, (x, y) in enumerate(pontos):
        sitios, novos = traco.lugares(x, y) if len(traco.xs) > 1 else [], []
        for custo, onde, ultima, cadeia in parciais:
            novos.append((custo + 200.0, onde, ultima, (cadeia, None)))
            for p, q in sitios:
                if onde is None:
                    novos.append((custo + q + .01 * p, p, i, (cadeia, p)))
                elif p >= onde:
                    reto = math.hypot(x - pontos[ultima][0], y - pontos[ultima][1])
                    novos.append((custo + q + .05 * max(0.0, p - onde - 1.5 * reto), p, i, (cadeia, p)))
        novos.sort(key=lambda s: s[0])
        parciais, vistos = [], set()
        for s in novos:                                  # as 12 melhores, sem repetir o mesmo estado
            if (s[1], s[2]) not in vistos:
                vistos.add((s[1], s[2]))
                parciais.append(s)
                if len(parciais) == 12:
                    break
    saida, cadeia = [], parciais[0][3]
    while cadeia:
        cadeia, p = cadeia
        saida.append(p)
    return saida[::-1]


def codificar(pontos):
    """Polilinha codificada (5 casas) a partir de pontos (lat, lon)."""
    s, la0, lo0 = [], 0, 0
    for la, lo in pontos:
        la, lo = round(la * 1e5), round(lo * 1e5)
        for v in (la - la0, lo - lo0):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 32:
                s.append(chr((32 | (v & 31)) + 63))
                v >>= 5
            s.append(chr(v + 63))
        la0, lo0 = la, lo
    return ''.join(s)


def codificar_numeros(grupos):
    """O mesmo código das polilinhas, para grupos de inteiros com qualquer número de colunas; cada um conta a partir do anterior."""
    s, antes = [], None
    for g in grupos:
        for v in (g if antes is None else [a - b for a, b in zip(g, antes)]):
            v = ~(v << 1) if v < 0 else v << 1
            while v >= 32:
                s.append(chr((32 | (v & 31)) + 63))
                v >>= 5
            s.append(chr(v + 63))
        antes = g
    return ''.join(s)


def descodificar(s):
    saida, i, la, lo = [], 0, 0, 0
    while i < len(s):
        par = []
        for _ in (0, 1):
            v = desvio = 0
            while True:
                b = ord(s[i]) - 63
                i += 1
                v |= (b & 31) << desvio
                desvio += 5
                if b < 32:
                    break
            par.append(~(v >> 1) if v & 1 else v >> 1)
        la, lo = la + par[0], lo + par[1]
        saida.append((la / 1e5, lo / 1e5))
    return saida


def codificar_metros(pontos):
    return codificar([(y / MY, x / MX) for x, y in pontos])


def simplificar(pontos, tolerancia):
    """Douglas-Peucker."""
    if len(pontos) < 3:
        return pontos
    ficam, pilha = {0, len(pontos) - 1}, [(0, len(pontos) - 1)]
    while pilha:
        a, b = pilha.pop()
        (x0, y0), (x1, y1) = pontos[a], pontos[b]
        ux, uy = x1 - x0, y1 - y0
        c2, pior, onde = ux * ux + uy * uy, tolerancia, None
        for k in range(a + 1, b):
            x, y = pontos[k]
            t = min(max(((x - x0) * ux + (y - y0) * uy) / c2, 0), 1) if c2 else 0
            d = math.hypot(x0 + ux * t - x, y0 + uy * t - y)
            if d > pior:
                pior, onde = d, k
        if onde is not None:
            ficam.add(onde)
            pilha += [(a, onde), (onde, b)]
    return [pontos[k] for k in sorted(ficam)]


# ---------------------------------------------------------------- estradas (OSRM)

def chave_troco(a, b):
    """a e b são (lat, lon); o OSRM quer longitude primeiro."""
    return f'{a[1]:.5f},{a[0]:.5f};{b[1]:.5f},{b[0]:.5f}'


class Estradas:
    """Troços de estrada pedidos ao OSRM, cada um uma única vez e guardado para sempre."""
    LOTE, ESPERA = 40, 1.5

    def __init__(self, caminho, obter=obter):
        self.caminho, self.obter, self.ultimo = caminho, obter, None
        try:
            with open(caminho, encoding='utf-8') as f:
                self.trocos = json.load(f)
            if not isinstance(self.trocos, dict):
                raise ValueError('formato inesperado')
        except FileNotFoundError:
            self.trocos = {}
        except ValueError as e:
            registar('estradas.json ilegível, começa de novo:', repr(e))
            self.trocos = {}

    def pedir(self, chaves):
        """Pede os troços que faltam. Devolve quantos guardou; desiste após 3 falhas seguidas."""
        fila = [k for k in dict.fromkeys(chaves) if k not in self.trocos]
        lotes, falhas, novos = [fila[i:i + self.LOTE] for i in range(0, len(fila), self.LOTE)], 0, 0
        while lotes and falhas < 3 and URL_OSRM:
            lote = lotes.pop(0)
            if self.ultimo is not None:
                time.sleep(max(0.0, self.ultimo + self.ESPERA - time.monotonic()))
            try:
                resposta = self._perguntar(lote)
            except Exception as e:
                falhas += 1
                lotes.insert(0, lote)
                registar('OSRM falhou:', repr(e))
                continue
            finally:
                self.ultimo = time.monotonic()
            falhas = 0
            if resposta is None:                         # sem caminho: descobre qual dos troços é o culpado
                if len(lote) > 1:
                    lotes[:0] = [lote[:len(lote) // 2], lote[len(lote) // 2:]]
                    continue
                resposta = [[0, 9999, '']]
            self.trocos.update(zip(lote, resposta))
            novos += len(lote)
            gravar(self.caminho, json.dumps(self.trocos, separators=(',', ':')).encode())
        return novos

    def _perguntar(self, lote):
        url = f'{URL_OSRM}/route/v1/driving/{";".join(lote)}?overview=false&steps=true&geometries=geojson&continue_straight=false'
        try:
            r = json.loads(self.obter(url, 30_000_000))
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
            r = json.loads(e.read(100_000))
        if r.get('code') in ('NoRoute', 'NoSegment'):
            return None
        if r.get('code') != 'Ok':
            raise ValueError(f'resposta {r.get("code")}')
        pernas, marcos, saida = r['routes'][0]['legs'], r['waypoints'], []
        if len(pernas) != 2 * len(lote) - 1 or len(marcos) != 2 * len(lote):
            raise ValueError('resposta incompleta')
        for k in range(len(lote)):
            pontos = []
            for passo in pernas[2 * k]['steps']:
                for lo, la in passo['geometry']['coordinates']:
                    if not pontos or pontos[-1] != (la, lo):
                        pontos.append((la, lo))
            longe = max(marcos[2 * k]['distance'], marcos[2 * k + 1]['distance'])
            saida.append([round(pernas[2 * k]['distance'], 1), round(longe, 1), codificar(pontos)])
        return saida

    def caminho_entre(self, a, b, maximo, afastamento, aparar=True):
        """Pontos em metros, ou None se não há resposta ou se é um desvio de carro sem sentido."""
        t = self.trocos.get(chave_troco(a, b))
        if not t or not t[2]:
            return None
        (x0, y0), (x1, y1) = metros(*a), metros(*b)
        reto = math.hypot(x1 - x0, y1 - y0)
        if t[1] > afastamento or not .85 * reto - 10 <= t[0] <= maximo * reto + 20:
            return None
        pontos = [metros(*p) for p in descodificar(t[2])]
        if not aparar:                                   # entre paragens, as pontas são o próprio percurso na estrada
            return pontos
        return [p for p in pontos if math.hypot(p[0] - x0, p[1] - y0) > 8 and math.hypot(p[0] - x1, p[1] - y1) > 8]


# ------------------------------------------------------------- rotas dos autocarros

class Rotas:
    """O percurso de cada padrão (forma + lista de paragens), corrigido onde a TUB falha."""

    def __init__(self, horario, estradas):
        self.h, self.estradas = horario, estradas
        self.trinco, self.feitas = threading.Lock(), {}
        self.padroes = list(dict.fromkeys(v.padrao for v in horario.viagens.values()))
        usadas = {f for f, _ in self.padroes}
        self.tracos = {i: self._afinar(p) for i, p in horario.formas.items() if i in usadas}
        self.sitios, self.pares = {}, defaultdict(list)
        vazio = Traco([])
        for n, padrao in enumerate(self.padroes):
            forma, paragens = padrao
            traco = self.tracos.get(forma, vazio)
            sitios = self.sitios[padrao] = corresponder(traco, [self._m(s) for s in paragens])
            for k in range(len(paragens) - 1):
                a, b = sitios[k], sitios[k + 1]
                if a is not None and b is not None and self._serve(paragens[k], paragens[k + 1], b - a):
                    self.pares[paragens[k], paragens[k + 1]].append((b - a, forma, a, b))
            if n % 20 == 0:
                time.sleep(.002)                         # deixa respirar os pedidos do site
        self.pares = {k: sorted(set(x))[len(set(x)) // 2] for k, x in self.pares.items()}
        self.reconstruidos = [p for p in self.padroes if self.sitios[p].count(None) >= 2]

    def _coord(self, s):
        return self.h.paragens[s][1:]

    def _m(self, s):
        return metros(*self._coord(s))

    def _reto(self, a, b):
        (x0, y0), (x1, y1) = self._m(a), self._m(b)
        return math.hypot(x1 - x0, y1 - y0)

    def _serve(self, a, b, comprimento):
        r = self._reto(a, b)
        return .9 * r - 60 <= comprimento <= 3 * r + 500

    def _afinar(self, pontos):
        """Troca as retas compridas da forma da TUB pela estrada verdadeira, se o OSRM a souber."""
        saida = []
        for k, p in enumerate(pontos):
            if k and _reta(pontos[k - 1], p) > 150:
                saida += self.estradas.caminho_entre(pontos[k - 1], p, 1.2, 25) or []
            saida.append(metros(*p))
        return Traco(saida)

    def trocos_compridos(self):
        usadas = {f for f, _ in self.padroes}
        return [chave_troco(a, b) for i, p in self.h.formas.items() if i in usadas for a, b in zip(p, p[1:]) if _reta(a, b) > 150]

    def _peca(self, padrao, k):
        """(origem, pontos) do bocado entre a paragem k e a seguinte."""
        forma, paragens = padrao
        a, b = self.sitios[padrao][k:k + 2]
        s, t = paragens[k], paragens[k + 1]
        if a is not None and b is not None and self._serve(s, t, b - a):
            return 'propria', self.tracos[forma].corte(a, b)
        if (s, t) in self.pares:
            _, outra, a, b = self.pares[s, t]
            return 'outra', self.tracos[outra].corte(a, b)
        pontos = self.estradas.caminho_entre(self._coord(s), self._coord(t), 3.5, 60, aparar=False)
        if pontos:
            return 'osrm', pontos
        return 'reta', [self._m(s), self._m(t)]

    def pares_em_falta(self):
        falta = {}
        for p in self.reconstruidos:
            for k in range(len(p[1]) - 1):
                if self._peca(p, k)[0] in ('osrm', 'reta'):
                    falta[chave_troco(self._coord(p[1][k]), self._coord(p[1][k + 1]))] = (p[1][k], p[1][k + 1])
        return falta

    def rota(self, padrao):
        """(traço, distância de cada paragem ao longo dele)"""
        r = self.feitas.get(padrao)
        if r is None:
            r = self._construir(padrao)
            with self.trinco:
                r = self.feitas.setdefault(padrao, r)
        return r

    def _construir(self, padrao):
        forma, paragens = padrao
        sitios = self.sitios[padrao]
        if sitios.count(None) < 2 and len(self.tracos.get(forma, Traco([])).xs) > 1:
            return self.tracos[forma], _preencher(sitios, self.tracos[forma].comprimento)
        pontos, marcas = [], [0]
        for k in range(len(paragens) - 1):
            peca = self._peca(padrao, k)[1]
            if pontos:                                   # evita dobras onde duas peças se encontram
                x, y = pontos[-1]
                corta = next((j for j, p in enumerate(peca) if math.hypot(p[0] - x, p[1] - y) > 8), len(peca))
                peca = peca[corta:]
            pontos += peca
            marcas.append(max(len(pontos) - 1, 0))
        # A distância é somada aqui para as marcas baterem certo com os pontos que o traço junta.
        acumulado, d = [0.0], 0.0
        for p, q in zip(pontos, pontos[1:]):
            d += math.hypot(q[0] - p[0], q[1] - p[1])
            acumulado.append(d)
        traco = Traco(pontos)
        return traco, [min(acumulado[m], traco.comprimento) for m in marcas]


def _reta(a, b):
    return math.hypot((a[0] - b[0]) * MY, (a[1] - b[1]) * MX)


def _preencher(sitios, fim):
    s = list(sitios)
    for k, x in enumerate(s):
        if x is None:
            antes = s[k - 1] if k else 0.0
            depois = next((y for y in s[k + 1:] if y is not None), fim)
            s[k] = 0.0 if not k else (antes + depois) / 2 if k < len(s) - 1 else fim
    return s


def desenhar_malha(rotas):
    """Todas as ruas com autocarros, sem repetir as que têm várias linhas."""
    PASSO, CELA = 10.0, 14.0
    grelha, saida = defaultdict(list), []
    tracos = {id(t): t for t in (rotas.rota(p)[0] for p in rotas.padroes)}
    for t in sorted(tracos.values(), key=lambda t: -t.comprimento):
        n = int(t.comprimento // PASSO) + 1
        espera, corrida, antes, k = [], [], None, 0
        for i in range(n + 1):
            d = min(i * PASSO, t.comprimento)
            while k < len(t.ds) - 2 and t.ds[k + 1] < d:
                k += 1
            if len(t.ds) < 2:
                break
            c = t.ds[k + 1] - t.ds[k]
            ux, uy = (t.xs[k + 1] - t.xs[k]) / c, (t.ys[k + 1] - t.ys[k]) / c
            x, y = t.xs[k] + ux * (d - t.ds[k]), t.ys[k] + uy * (d - t.ds[k])
            cx, cy = int(x // CELA), int(y // CELA)
            repetido = any((x - q[0]) ** 2 + (y - q[1]) ** 2 < 150 and abs(ux * q[2] + uy * q[3]) > .8
                           for gx in (cx - 1, cx, cx + 1) for gy in (cy - 1, cy, cy + 1) for q in grelha.get((gx, gy), ()))
            if not repetido:
                if not corrida and antes:
                    corrida.append(antes)
                # os vértices verdadeiros da linha, para as curvas não ficarem cortadas
                if corrida:
                    j = bisect.bisect_right(t.ds, d - PASSO)
                    while j < len(t.ds) and t.ds[j] < d:
                        corrida.append((t.xs[j], t.ys[j]))
                        j += 1
                corrida.append((x, y))
                espera.append(((cx, cy), (x, y, ux, uy)))
                if len(espera) > 5:                      # só conta como repetida quando a própria linha volta mais tarde
                    cela, q = espera.pop(0)
                    grelha[cela].append(q)
            elif corrida:
                corrida.append((x, y))
                saida.append(corrida)
                corrida = []
            antes = (x, y)
        if corrida:
            saida.append(corrida)
        for cela, q in espera:
            grelha[cela].append(q)
        time.sleep(.001)
    return [codificar_metros(simplificar(c, 2.5)) for c in saida if len(c) > 3]


# ------------------------------------------------------ movimento entre leituras

class Movimento:
    """Onde está cada autocarro na sua rota e a que velocidade deve andar até à próxima leitura."""

    def __init__(self):
        self.trinco = threading.Lock()
        self.chave, self.memoria, self.feito = None, {}, None

    def calcular(self, h, rotas, desenho, vivo, agora):
        with self.trinco:                                # uma vez por leitura, partilhado por todos os pedidos
            geral = (h.versao, desenho)
            if self.chave != geral:
                self.chave, self.memoria, self.feito = geral, {}, None
            posicoes, previsoes = vivo.posicoes(agora), vivo.previsoes_validas(agora)
            marca = (vivo.hora_veiculos, vivo.hora_previsoes, len(posicoes), len(previsoes))
            if self.feito and self.feito[0] == marca:
                return self.feito[1]
            saida, memoria = [], {}
            for x in posicoes:
                v = h.viagens.get(x.get('v', {}).get('viagem'))
                if v is None:
                    continue
                c = x.get('c', {})
                quem = c.get('nome') or c.get('id') or x['entidade']
                prev = prever(v, previsoes[v.id], agora) if v.id in previsoes else None
                if prev:
                    proxima = prev.proxima
                else:
                    proxima = next((k for k, q in enumerate(v.seqs) if q >= x['seq']), None) if 'seq' in x else None
                hora = x.get('hora') or vivo.hora_veiculos
                la, lo = x['p']['lat'], x['p']['lon']
                antes = self.memoria.get(quem)
                if antes and antes['viagem'] == v.id and hora <= antes['hora']:
                    m = antes                            # a mesma leitura nunca conta duas vezes
                else:
                    m = self._ler(v, rotas, la, lo, hora, proxima, antes)
                memoria[quem] = m
                atraso = next((a for a in prev.atrasos[proxima:] if a is not None), None) if prev else None
                saida.append({'id': quem, 'viagem': v.id, 'linha': v.linha, 'destino': v.destino, 'lat': m['lat'], 'lon': m['lon'],
                              'hora': m['hora'], 'atraso': atraso, **m['rota']})
            for quem, m in self.memoria.items():         # um autocarro que falhe uma leitura não perde a memória
                if quem not in memoria and vivo.hora_veiculos - m['hora'] < 180:
                    memoria[quem] = m
            self.memoria = memoria
            saida.sort(key=lambda x: x['id'])
            self.feito = (marca, saida)
            return saida

    def _ler(self, v, rotas, la, lo, hora, proxima, antes):
        m = {'viagem': v.id, 'hora': hora, 'lat': round(la, 6), 'lon': round(lo, 6), 'pos': None, 'rota': {}}
        traco, sitios = rotas.rota(v.padrao)
        x, y = metros(la, lo)
        passou = hora - antes['hora'] if antes and antes['viagem'] == v.id and antes['pos'] is not None else None
        if passou is not None and passou < 180:
            longe, pos = traco.mais_perto(x, y, antes['pos'] - 60, antes['pos'] + 20 * passou + 300)
        else:
            passou = None
            if proxima is not None:
                longe, pos = traco.mais_perto(x, y, sitios[max(proxima - 1, 0)] - 200, sitios[proxima] + 200)
            else:
                longe = math.inf
        if longe > 50:
            longe, pos = traco.mais_perto(x, y)
        if longe > 50:
            return m
        ritmo = 0.0
        if proxima:
            tempo = max(20, v.cheg[proxima] - v.part[proxima - 1])
            ritmo = min(12.0, max(0.0, sitios[proxima] - sitios[proxima - 1]) / tempo)
        if passou:
            recente = min(max((pos - antes['pos']) / passou, 0.0), 14.0)
            vel = .6 * recente + .2 * ritmo
        else:
            vel = .6 * ritmo
        # A posição é medida sobre os pontos já arredondados, os mesmos que o browser vai receber.
        def certos(pontos):
            return [metros(*p) for p in descodificar(codificar_metros(pontos))]
        atras, frente = traco.corte(pos - 700, pos), traco.corte(pos, pos + 90 * vel + 60)
        medida = Traco(certos(atras)).comprimento
        m['pos'] = pos
        m['rota'] = {'rota': codificar_metros(atras + frente[1:]), 'pos': round(medida, 1), 'vel': round(vel, 2)}
        return m


# ------------------------------------------------- registo diário dos quilómetros

# Ruas onde se mede a velocidade dos autocarros: nome: [(sentido, início, fim)], em (lat, lon), sem as rotundas das pontas.
TROCOS = {'Rua de Caires': [('para sul', (41.5489, -8.4337), (41.5447, -8.4334)), ('para norte', (41.5447, -8.4334), (41.5489, -8.4337))]}

ESQUEMA = '''
CREATE TABLE IF NOT EXISTS viagens (          -- uma viagem feita por um autocarro num dia; metros e segundos
  id INTEGER PRIMARY KEY, dia TEXT NOT NULL, veiculo TEXT NOT NULL, viagem TEXT NOT NULL, linha TEXT NOT NULL, destino TEXT NOT NULL,
  inicio INTEGER NOT NULL, fim INTEGER NOT NULL, leituras INTEGER NOT NULL,
  m_rota REAL NOT NULL, m_estimados REAL NOT NULL, m_previstos REAL NOT NULL, s_andar INTEGER NOT NULL,
  m_antes REAL NOT NULL, s_antes INTEGER NOT NULL,      -- desde a viagem anterior do mesmo autocarro, em linha reta
  n_paragens INTEGER NOT NULL,
  pos REAL, hora_pos INTEGER, fora INTEGER, x REAL, y REAL, hora_xy INTEGER,   -- para continuar depois de reiniciar
  UNIQUE (dia, veiculo, viagem));
CREATE TABLE IF NOT EXISTS passagens (        -- quando passou em cada paragem e uma estimativa do tempo que lá esteve (só a média de muitas é de fiar)
  id_viagem INTEGER NOT NULL REFERENCES viagens(id), ordem INTEGER NOT NULL, paragem TEXT NOT NULL,
  hora INTEGER NOT NULL, s_parado INTEGER NOT NULL,
  previsto INTEGER,                           -- a hora do horário oficial nesse dia
  falha INTEGER,                              -- s entre as duas leituras que dão a hora: quanto maior, menos certa; INCERTA se estiver errada
  PRIMARY KEY (id_viagem, ordem)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS leituras (         -- cada posição recebida; lat e lon multiplicadas por 100000
  id_viagem INTEGER NOT NULL REFERENCES viagens(id), hora INTEGER NOT NULL, lat INTEGER NOT NULL, lon INTEGER NOT NULL,
  pos INTEGER, parado_em INTEGER,             -- metros ao longo do percurso; ordem da paragem onde a TUB o dá como parado
  PRIMARY KEY (id_viagem, hora)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS paragens (id TEXT PRIMARY KEY, nome TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS travessias (       -- cada autocarro que fez um troço de TROCOS do princípio ao fim; horas interpoladas
  id_viagem INTEGER NOT NULL REFERENCES viagens(id), troco TEXT NOT NULL, sentido TEXT NOT NULL,
  inicio REAL NOT NULL, fim REAL NOT NULL, metros REAL NOT NULL, PRIMARY KEY (id_viagem, troco, sentido)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS trocos_vistos (troco TEXT PRIMARY KEY) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS resumo_dias (      -- atrasos dos dias já acabados, por linha e hora do horário
  dia TEXT NOT NULL, linha TEXT NOT NULL, hora INTEGER NOT NULL, n INTEGER NOT NULL, soma INTEGER NOT NULL, pontuais INTEGER NOT NULL,
  PRIMARY KEY (dia, linha, hora)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS previstas (        -- as viagens do horário oficial em cada dia, para se saber sempre o que faltou
  dia TEXT NOT NULL, viagem TEXT NOT NULL, linha TEXT NOT NULL, direcao TEXT NOT NULL, destino TEXT NOT NULL,
  partida INTEGER NOT NULL, chegada INTEGER NOT NULL, n_paragens INTEGER NOT NULL, PRIMARY KEY (dia, viagem)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sem_viagem (       -- autocarros que a TUB mostra sem viagem conhecida; lat e lon multiplicadas por 100000
  veiculo TEXT NOT NULL, hora INTEGER NOT NULL, lat INTEGER NOT NULL, lon INTEGER NOT NULL, viagem TEXT NOT NULL, PRIMARY KEY (veiculo, hora)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS eventos (          -- o que saiu do normal numa viagem: 'desvio' da rua prevista ou 'paragem' longa de mais
  id_viagem INTEGER NOT NULL REFERENCES viagens(id), tipo TEXT NOT NULL, inicio INTEGER NOT NULL, fim INTEGER NOT NULL,
  lat INTEGER NOT NULL, lon INTEGER NOT NULL, paragem TEXT NOT NULL,           -- a paragem mais próxima no percurso
  metros INTEGER NOT NULL,                    -- desvio: o mais longe que esteve da rua prevista; paragem: distância à paragem
  normal INTEGER NOT NULL,                    -- paragem: s que ali é costume parar
  repetido INTEGER NOT NULL,                  -- desvio: outras viagens da mesma linha que fizeram o mesmo nos últimos dias
  PRIMARY KEY (id_viagem, tipo, inicio)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS viagens_linha ON viagens (linha, dia);
CREATE INDEX IF NOT EXISTS passagens_paragem ON passagens (paragem);
'''
ESTADO = ('dia', 'veiculo', 'viagem', 'linha', 'destino', 'inicio', 'fim', 'leituras', 'm_rota', 'm_estimados', 'm_previstos', 's_andar', 'm_antes', 's_antes',
          'n_paragens', 'pos', 'hora_pos', 'fora', 'x', 'y', 'hora_xy')


FALHA_BOA, INCERTA = 120, 99999                          # s: até aqui a hora de passagem entra nas contas; marca de hora errada


def trocos_da_rota(traco):
    """[(troço, sentido, metro inicial, metro final)] dos troços por onde a rota passa inteiros."""
    saida = []
    for nome, sentidos in TROCOS.items():
        for sentido, a, b in sentidos:
            reto = _reta(a, b)
            pares = [(q - p, p, q) for p, _ in traco.lugares(*metros(*a), raio=40) for q, _ in traco.lugares(*metros(*b), raio=40) if .9 * reto <= q - p <= 1.3 * reto]
            if pares:
                saida.append((nome, sentido, *min(pares)[1:]))
    return saida


def travessia(leituras, a, b, falha):
    """Horas em que passou nos metros a e b, a partir de [(hora, metros)] por ordem. None se faltar sinal pelo meio."""
    horas = []
    for alvo in (a, b):
        x = next(((p, q) for p, q in zip(leituras, leituras[1:]) if p[1] < alvo <= q[1]), None)
        if x is None:
            return None
        (t0, p0), (t1, p1) = x
        horas.append(t0 + (t1 - t0) * (alvo - p0) / (p1 - p0))
    dentro = [t for t, p in leituras if a <= p <= b]
    marcas = [max((t for t, p in leituras if p < a), default=horas[0])] + dentro + [min((t for t, p in leituras if p >= b), default=horas[1])]
    return tuple(horas) if all(y - x <= falha for x, y in zip(marcas, marcas[1:])) else None


class Registo:
    """Quantos km faz cada autocarro por dia, em que viagens e em quanto tempo. Só mede o que o GPS da TUB mostra.

    Os metros contam-se ao longo do percurso. São estimados quando o autocarro sai dele (linha reta entre leituras)
    ou quando o sinal falha mais de 3 minutos. Fica tudo em dados/registo.db, que nunca é servido pelo site.
    """
    FALHA, PARADO, MAXIMO, PERTO = 180, 15, 30, 100      # s sem sinal; m que não contam como andar; m/s impossíveis; m até à paragem onde se diz parado
    planeado, conferido = None, -math.inf

    def __init__(self, caminho):
        self.pasta = os.path.dirname(caminho)
        ler_tipos_dia(self.pasta)
        self.bd = sqlite3.connect(caminho, timeout=30, check_same_thread=False)
        self.bd.row_factory = sqlite3.Row
        self.bd.execute('PRAGMA journal_mode=WAL')
        self.bd.execute('PRAGMA synchronous=NORMAL')
        self.bd.executescript(ESQUEMA)
        if 'previsto' not in {x['name'] for x in self.bd.execute('PRAGMA table_info(passagens)')}:      # base de dados de antes dos atrasos
            with self.bd:
                self.bd.execute('ALTER TABLE passagens ADD COLUMN previsto INTEGER')
        if 'falha' not in {x['name'] for x in self.bd.execute('PRAGMA table_info(passagens)')}:         # de antes de se medir a qualidade
            with self.bd:
                self.bd.execute('ALTER TABLE passagens ADD COLUMN falha INTEGER')
                self.bd.execute('DELETE FROM resumo_dias')       # só contas feitas: voltam a fazer-se sozinhas, já com a regra nova
        self.dias, self.ultima, self.nomes, self.trocos, self.soltos = {}, {}, None, {}, {}

    def _dia(self, dia):
        if dia not in self.dias:
            self.dias[dia] = {}
            for l in self.bd.execute('SELECT * FROM viagens WHERE dia = ?', (dia,)).fetchall():
                r = dict(l)
                r['paragens'] = {p['ordem']: [p['hora'], p['s_parado'], p['falha']] for p in self.bd.execute('SELECT * FROM passagens WHERE id_viagem = ?', (r['id'],))}
                self.dias[dia][r['veiculo'], r['viagem']] = r
                if r['fim'] > self.ultima.get(r['veiculo'], {'fim': 0})['fim']:
                    self.ultima[r['veiculo']] = r
            for velho in sorted(self.dias)[:-2]:         # os dias antigos ficam só no disco
                del self.dias[velho]
        return self.dias[dia]

    def receber(self, h, rotas, veiculos, hora_feed):
        """Junta uma leitura de todos os autocarros, numa só transação."""
        try:
            with self.bd:
                if self.nomes != h.versao:
                    self.bd.executemany('INSERT INTO paragens VALUES (?, ?) ON CONFLICT (id) DO UPDATE SET nome = excluded.nome', [(i, p[0]) for i, p in h.paragens.items()])
                    self._trocos_novos(h, rotas)
                    self._previstos_em_falta(h)
                    self._falhas_em_falta(h, rotas)
                if self.planeado != (h.versao, hoje_em(hora_feed)):
                    self._planear(h, hora_feed)
                for x in veiculos:
                    self._veiculo(h, rotas, x, hora_feed)
                if self.nomes != h.versao or hora_feed - self.conferido >= 1800:
                    self._conferir_dias(h, hora_feed, 30 if self.nomes != h.versao else 1)
                    self.conferido = hora_feed
            self.nomes = h.versao
        except BaseException:                            # o que está em memória tem de ser sempre igual ao que ficou no disco
            self.dias, self.ultima = {}, {}
            raise

    def _trocos_novos(self, h, rotas):
        """Um troço acabado de juntar a TROCOS aproveita as viagens já guardadas que ainda estão no horário."""
        novos = set(TROCOS) - {x[0] for x in self.bd.execute('SELECT troco FROM trocos_vistos')}
        if novos:
            for i, viagem in self.bd.execute('SELECT id, viagem FROM viagens').fetchall():
                if viagem in h.viagens:
                    self._travessias(i, rotas.rota(h.viagens[viagem].padrao)[0], 0, math.inf)
            self.bd.executemany('INSERT INTO trocos_vistos VALUES (?)', [(n,) for n in novos])

    def _previstos_em_falta(self, h):
        """Junta a hora do horário às passagens guardadas sem ela, se a viagem ainda existir tal e qual."""
        for i, dia, viagem, ordem, paragem in self.bd.execute('''SELECT v.id, v.dia, v.viagem, p.ordem, p.paragem FROM passagens p
                JOIN viagens v ON v.id = p.id_viagem WHERE p.previsto IS NULL''').fetchall():
            v = h.viagens.get(viagem)
            if v and ordem < len(v.paragens) and v.paragens[ordem] == paragem:
                self.bd.execute('UPDATE passagens SET previsto = ? WHERE id_viagem = ? AND ordem = ?', (previsto(v, dia, ordem), i, ordem))

    def _falhas_em_falta(self, h, rotas):
        """Mede a qualidade das passagens guardadas antes de se fazer essa conta, a partir das leituras."""
        grupos = defaultdict(list)
        for i, viagem, k, hora in self.bd.execute('SELECT v.id, v.viagem, p.ordem, p.hora FROM passagens p JOIN viagens v ON v.id = p.id_viagem WHERE p.falha IS NULL ORDER BY 1, 3'):
            grupos[i, viagem].append((k, hora))
        for (i, viagem), passos in grupos.items():
            v = h.viagens.get(viagem)
            sitios = rotas.rota(v.padrao)[1] if v else None
            leituras = [tuple(x) for x in self.bd.execute('SELECT hora, pos, parado_em FROM leituras WHERE id_viagem = ? ORDER BY hora', (i,))]
            certas, paradas = [t for t, p, _ in leituras if p is not None], {(t, e): p for t, p, e in leituras if e is not None}
            notas = {}
            for k, hora in passos:
                j = bisect.bisect_left(certas, hora)
                notas[k] = certas[j] - certas[j - 1] if 0 < j < len(certas) else 0 if certas and hora == certas[0] else INCERTA
                if (hora, k) in paradas and sitios and k < len(sitios):
                    p = paradas[hora, k]
                    if p is None or abs(p - sitios[k]) > self.PERTO:
                        notas[k] = INCERTA
            boas = [(k, hora) for k, hora in passos if notas[k] != INCERTA]
            for (k, a), (l, b) in zip(boas, boas[1:]):
                if b < a:
                    notas[k] = notas[l] = INCERTA
            self.bd.executemany('UPDATE passagens SET falha = ? WHERE id_viagem = ? AND ordem = ?', [(n, i, k) for k, n in notas.items()])

    def _planear(self, h, agora):
        """Guarda as viagens previstas para hoje (e para ontem, se houve registo e ainda faltarem)."""
        hoje = hoje_em(agora)
        for d in (hoje - dt.timedelta(1), hoje):
            dia = d.isoformat()
            if self.bd.execute('SELECT 1 FROM previstas WHERE dia = ? LIMIT 1', (dia,)).fetchone() or (
                    d != hoje and not self.bd.execute('SELECT 1 FROM viagens WHERE dia = ? LIMIT 1', (dia,)).fetchone()):
                continue
            self._previstas(h, d)
        self.planeado = (h.versao, hoje)

    def _previstas(self, h, d):
        ativos, zero = h.ativos(d), inicio_dia(d)
        self.bd.executemany('INSERT INTO previstas VALUES (?, ?, ?, ?, ?, ?, ?, ?)', [
            (d.isoformat(), v.id, h.linhas[v.linha][0], v.direcao, v.destino, zero + v.part[0], zero + v.cheg[-1], len(v.paragens)) for v in h.viagens.values() if v.servico in ativos])

    def _conferir_dias(self, h, agora, quantos):
        """Às vezes a TUB circula com o horário de outro tipo de dia (31 de dezembro com o de sábado) e o ficheiro dela não o diz.
        Descobre-se pelas viagens vistas: se quase nenhuma é do horário do dia e quase todas são do de outro tipo, foi esse."""
        hoje = hoje_em(agora)
        for (dia,) in self.bd.execute('SELECT DISTINCT dia FROM viagens WHERE dia BETWEEN ? AND ?', ((hoje - dt.timedelta(quantos)).isoformat(), hoje.isoformat())).fetchall():
            d, vistas = dt.date.fromisoformat(dia), [x[0] for x in self.bd.execute('SELECT DISTINCT viagem FROM viagens WHERE dia = ?', (dia,))]
            servicos = Counter(h.viagens[v].servico for v in vistas if v in h.viagens)
            n = sum(servicos.values())
            if n < 20:
                continue

            def parte(modelo):
                return sum(servicos[s] for s in h.ativos(modelo)) / n if modelo else 0
            if parte(d) < .5:
                certo, tipo = max((parte(h.dia_modelo(d, t)), t) for t in Atrasos.TIPOS.values())
                if certo < .8:
                    continue
                TIPOS_DIA[dia] = tipo
                gravar(os.path.join(self.pasta, 'dias.json'), json.dumps(dict(sorted(TIPOS_DIA.items())), ensure_ascii=False, indent=1).encode())
                registar(f'registo: {dia} circulou com o horário de {tipo}')
            if dia in TIPOS_DIA:                         # a lista guardada de manhã era a do outro horário
                planeadas = {x[0] for x in self.bd.execute('SELECT viagem FROM previstas WHERE dia = ?', (dia,))}
                if sum(v in planeadas for v in vistas) < .5 * len(vistas) and parte(d) >= .8:
                    self.bd.execute('DELETE FROM previstas WHERE dia = ?', (dia,))
                    self._previstas(h, d)

    def _solto(self, x, quem, hora):
        """Um autocarro sem viagem conhecida: guarda onde anda, sem repetir quando está parado."""
        lat, lon = x.get('p', {}).get('lat'), x.get('p', {}).get('lon')
        if lat is None or lon is None:
            return
        xy, antes = metros(lat, lon), self.soltos.get(quem)
        if antes and (hora <= antes[0] or (hora - antes[0] < 900 and math.dist(xy, antes[1]) < 30)):
            return
        self.soltos[quem] = (hora, xy)
        self.bd.execute('INSERT OR IGNORE INTO sem_viagem VALUES (?, ?, ?, ?, ?)', (quem, hora, round(lat * 1e5), round(lon * 1e5), x.get('v', {}).get('viagem') or ''))

    def resumir(self, agora):
        """Fecha as contas dos dias acabados, para os gráficos de meses não terem de ler tudo."""
        limite = (hoje_em(agora - 6 * 3600) - dt.timedelta(1)).isoformat()                 # um dia de serviço acaba na madrugada seguinte
        for (dia,) in self.bd.execute('SELECT DISTINCT dia FROM viagens WHERE dia <= ? AND dia NOT IN (SELECT dia FROM resumo_dias)', (limite,)).fetchall():
            linhas = [(dia, l, hora, *c) for (l, hora), c in contas_do_dia(self.bd, dia).items()]
            with self.bd:
                self.bd.executemany('INSERT INTO resumo_dias VALUES (?, ?, ?, ?, ?, ?)', linhas or [(dia, '', 0, 0, 0, 0)])

    def _travessias(self, i, traco, antes, pos):
        """Guarda os troços que acabaram entre as duas posições."""
        if id(traco) not in self.trocos:
            if len(self.trocos) > 2000:
                self.trocos = {}
            self.trocos[id(traco)] = (traco, trocos_da_rota(traco))      # guardar o traço impede que o id seja reutilizado
        for nome, sentido, a, b in self.trocos[id(traco)][1]:
            if antes < b <= pos:
                leituras = [tuple(x) for x in self.bd.execute('SELECT hora, pos FROM leituras WHERE id_viagem = ? AND pos IS NOT NULL ORDER BY hora', (i,))]
                horas = travessia(leituras, a, b, self.FALHA)
                if horas:
                    self.bd.execute('INSERT OR IGNORE INTO travessias VALUES (?, ?, ?, ?, ?, ?)', (i, nome, sentido, *horas, b - a))

    def _veiculo(self, h, rotas, x, hora_feed):
        v = h.viagens.get(x.get('v', {}).get('viagem'))
        c, hora = x.get('c', {}), x.get('hora') or hora_feed
        quem = c.get('nome') or c.get('id') or x['entidade']
        if v is None:
            return self._solto(x, quem, hora)
        dia = dia_da_viagem(v, x['v'].get('data'), hora).isoformat()
        do_dia, xy = self._dia(dia), metros(x['p']['lat'], x['p']['lon'])
        traco, sitios = rotas.rota(v.padrao)
        r, ordem = do_dia.get((quem, v.id)), v.seqs.index(x['seq']) if x.get('seq') in v.seqs else None
        if r is not None and hora <= r['fim']:
            return                                       # a mesma leitura nunca conta duas vezes
        antes, passou = dict(r['paragens']) if r else {}, hora - r['fim'] if r else 0
        pos_antes, hora_antes = (r['pos'], r['hora_pos']) if r else (None, hora)
        antes = {k: tuple(p) for k, p in antes.items()}
        if r is None:
            r = do_dia[quem, v.id] = self._comecar(h, v, dia, quem, hora, xy, traco, sitios, ordem)
        else:
            self._andar(r, hora, passou, xy, traco, sitios)
        # Para a TUB, "parado" é estar a menos de uns 20 m da paragem, mesmo a passar devagar. Às vezes engana-se e di-lo longe.
        parado = ordem if x.get('situacao') == 1 and ordem is not None else None
        if parado is not None and math.dist(xy, metros(*h.paragens[v.paragens[parado]][1:])) > 50:
            parado = None
        if parado is not None and (r['fora'] or abs(r['pos'] - sitios[parado]) > self.PERTO):
            parado = None                                # o percurso passa ali duas vezes e a TUB confundiu-as
        if parado is not None:
            # Cada leitura parado vale o tempo desde a anterior. Numa passagem só é um palpite; na média de muitas dá certo.
            r['paragens'].setdefault(parado, [hora, 0, hora - hora_antes])[1] += min(passou, self.FALHA)
        self.ultima[quem] = r
        valores = [r[k] for k in ESTADO]
        if 'id' in r:
            self.bd.execute(f'UPDATE viagens SET {", ".join(k + " = ?" for k in ESTADO)} WHERE id = ?', valores + [r['id']])
        else:
            r['id'] = self.bd.execute(f'INSERT INTO viagens ({", ".join(ESTADO)}) VALUES ({", ".join("?" * len(ESTADO))})', valores).lastrowid
        self.bd.executemany('INSERT OR REPLACE INTO passagens (id_viagem, ordem, paragem, hora, s_parado, falha, previsto) VALUES (?, ?, ?, ?, ?, ?, ?)',
                            [(r['id'], k, v.paragens[k], *p, previsto(v, dia, k)) for k, p in r['paragens'].items() if antes.get(k) != tuple(p)])
        self.bd.execute('INSERT OR IGNORE INTO leituras VALUES (?, ?, ?, ?, ?, ?)', (r['id'], hora, round(x['p']['lat'] * 1e5), round(x['p']['lon'] * 1e5),
                                                                                  None if r['fora'] else round(r['pos']), parado))
        if pos_antes is not None and not r['fora']:
            self._travessias(r['id'], traco, round(pos_antes), round(r['pos']))

    def _comecar(self, h, v, dia, quem, hora, xy, traco, sitios, ordem):
        longe = math.inf
        if ordem is not None:
            longe, pos = traco.mais_perto(*xy, sitios[max(ordem - 1, 0)] - 200, sitios[ordem] + 200)
        if longe > 50:
            longe, pos = traco.mais_perto(*xy)
        certo = longe <= 50
        r = {'dia': dia, 'veiculo': quem, 'viagem': v.id, 'linha': h.linhas[v.linha][0], 'destino': v.destino, 'inicio': hora, 'fim': hora,
             'm_rota': 0.0, 'm_estimados': 0.0, 'm_antes': 0.0, 's_antes': 0, 's_andar': 0, 'leituras': 1,
             'm_previstos': round(sitios[-1] - sitios[0], 1), 'n_paragens': len(sitios), 'paragens': {},
             'pos': pos if certo else None, 'hora_pos': hora, 'fora': int(not certo), 'x': xy[0], 'y': xy[1], 'hora_xy': hora}
        if certo:
            k = min(range(len(sitios)), key=lambda k: abs(sitios[k] - pos))
            if abs(sitios[k] - pos) <= 30:
                r['paragens'][k] = [hora, 0, 0]
        a = self.ultima.get(quem)
        if a and 0 <= hora - a['fim'] <= 1800:           # entre viagens só se sabe a linha reta
            r['s_antes'] = hora - a['fim']
            r['m_antes'] = round(math.hypot(xy[0] - a['x'], xy[1] - a['y']), 1)
        return r

    def _andar(self, r, hora, passou, xy, traco, sitios):
        r['fim'], r['leituras'] = hora, r['leituras'] + 1
        longe, pos = math.inf, None
        if r['pos'] is not None:
            longe, pos = traco.mais_perto(*xy, r['pos'] - 60, r['pos'] + 20 * (hora - r['hora_pos']) + 300)
        elif r['fora']:
            longe, pos = traco.mais_perto(*xy)
        if longe <= 50 and not r['fora']:
            pos = max(pos, r['pos'])                     # o GPS treme: nunca se anda para trás
            d = pos - r['pos']
            r['m_estimados' if passou > self.FALHA else 'm_rota'] += d
            for k, p in enumerate(sitios):
                folga = 30 if k == len(sitios) - 1 else 0        # na última, o autocarro pode ficar uns metros antes
                if r['pos'] < p <= pos + folga and k not in r['paragens']:
                    r['paragens'][k] = [round(r['hora_pos'] + (hora - r['hora_pos']) * min(1, (p - r['pos']) / d if d else 1)), 0, hora - r['hora_pos']]
        else:                                            # fora do percurso, ou a voltar a ele
            d = math.hypot(xy[0] - r['x'], xy[1] - r['y'])
            if d <= self.PARADO or d > self.MAXIMO * (hora - r['hora_xy']):
                d = 0.0
            r['m_estimados'] += d
        if longe <= 50:
            r['pos'], r['hora_pos'], r['fora'] = pos, hora, 0
        else:
            r['fora'] = 1
        if longe <= 50 or d:
            r['x'], r['y'], r['hora_xy'] = xy[0], xy[1], hora
        if d > self.PARADO:
            r['s_andar'] += passou


def _ao_segmento(p, a, b):
    ux, uy = b[0] - a[0], b[1] - a[1]
    n = ux * ux + uy * uy
    f = max(0, min(1, ((p[0] - a[0]) * ux + (p[1] - a[1]) * uy) / n)) if n else 0
    return math.hypot(a[0] + ux * f - p[0], a[1] + uy * f - p[1])


def _a_linha(p, pontos):
    return min((_ao_segmento(p, a, b) for a, b in zip(pontos, pontos[1:])), default=math.inf)


class Desvios:
    """Paragens por onde os autocarros deixaram de passar (obras, ruas cortadas), descobertas pelo GPS das viagens acabadas.

    Uma viagem passou numa paragem se teve uma leitura a menos de PERTO metros. Falhou-a se o caminho ficou sempre mais longe
    do que isso e saiu da rua prevista. No resto dos casos não se sabe: com uma leitura por minuto, as curvas enganam.
    """
    PERTO, FORA, SINAL, DIAS = 60, 50, 130, 5

    def __init__(self):
        self.mapa = {}                                   # {(linha, paragem): metros a que costumam passar}; troca-se de uma vez
        self.fechadas = frozenset()                      # paragens onde nenhuma linha está a passar
        self._recomecar(None)

    def _recomecar(self, versao):
        self.versao, self.vistas = versao, {}
        self.linhas, self.paragens = defaultdict(lambda: deque(maxlen=8)), defaultdict(lambda: deque(maxlen=12))

    def atualizar(self, bd, h, rotas, agora):
        if self.versao != h.versao:
            self._recomecar(h.versao)
        desde = agora - self.DIAS * 86400
        self.vistas = {i: f for i, f in self.vistas.items() if f >= desde}
        errados = []
        for i, viagem, fim in bd.execute('SELECT id, viagem, fim FROM viagens WHERE dia >= ? AND fim BETWEEN ? AND ? ORDER BY fim',
                                         (hoje_em(desde - 86400).isoformat(), desde, agora - 900)).fetchall():
            if i in self.vistas:
                continue
            self.vistas[i] = fim
            v = h.viagens.get(viagem)
            if v is None:
                continue
            leituras = [(t, lon / 1e5 * MX, lat / 1e5 * MY, p) for t, lat, lon, p in bd.execute('SELECT hora, lat, lon, pos FROM leituras WHERE id_viagem = ? ORDER BY hora', (i,))]
            for k, passou, m in self.ver(leituras, *rotas.rota(v.padrao), [metros(*h.paragens[p][1:]) for p in v.paragens]):
                self.linhas[v.linha, v.paragens[k]].append((passou, m))
                self.paragens[v.paragens[k]].append((passou, m))
                if not passou:
                    errados.append((INCERTA, i, k, FALHA_BOA))
            time.sleep(.001)                             # não prende o site enquanto lê os dias anteriores
        if errados:                                      # a hora "de passagem" numa paragem por onde não passou não conta para nada
            with bd:
                bd.executemany('UPDATE passagens SET falha = ? WHERE id_viagem = ? AND ordem = ? AND falha <= ?', errados)
        self._decidir(h)

    def ver(self, leituras, traco, sitios, lugares):
        """[(ordem da paragem, passou?, metros)] do que se consegue afirmar. Os terminais ficam de fora."""
        saida = []
        for k in range(1, len(sitios) - 1):
            a = next((j for j in range(len(leituras) - 1, -1, -1) if leituras[j][3] is not None and leituras[j][3] < sitios[k]), None)
            b = None if a is None else next((j for j in range(a + 1, len(leituras)) if leituras[j][3] is not None and leituras[j][3] >= sitios[k]), None)
            if b is None:
                continue
            perto = leituras[max(0, a - 1):b + 2]
            if any(y[0] - x[0] > self.SINAL for x, y in zip(perto, perto[1:])):
                continue
            pontos = [x[1:3] for x in perto]
            if min(math.dist(lugares[k], p) for p in pontos) < self.PERTO:
                saida.append((k, True, 0))
                continue
            m = _a_linha(lugares[k], pontos)
            if m > self.PERTO:
                rua = traco.corte(leituras[a][3] - 150, leituras[b][3] + 150)
                if any(_a_linha(x[1:3], rua) > self.FORA for x in leituras[a + 1:b]):
                    saida.append((k, False, m))
        return saida

    def _decidir(self, h):
        conta = lambda l: (sum(not x for x, _ in l), sum(x for x, _ in l))
        meio = lambda l: round(sorted(m for x, m in l if not x)[sum(not x for x, _ in l) // 2])
        mapa, fechadas = {}, set()
        for p, l in self.paragens.items():
            n, s = conta(l)
            if n >= 8 and s <= 2 and not all(x for x, _ in list(l)[-2:]):
                fechadas.add(p)
                mapa.update({(linha, p): meio(l) for linha in h.linhas_paragem.get(p, [])})
        for (linha, p), l in self.linhas.items():
            n, s = conta(l)
            if n >= 5 and s <= 1 and not l[-1][0]:
                mapa[linha, p] = meio(l)
            elif s > n:                                  # as outras linhas desviam, mas esta continua a passar
                if mapa.pop((linha, p), None) is not None:
                    fechadas.discard(p)
        novos = set(mapa) - set(self.mapa)
        if novos:
            registar('desvios:', ', '.join(f'{h.linhas[l][0]} na paragem {p}' for l, p in sorted(novos)))
        self.mapa, self.fechadas = mapa, frozenset(fechadas)

    def na_paragem(self, h, p):
        """O que dizer na página da paragem, com as paragens vizinhas onde essas linhas ainda passam."""
        mapa = self.mapa
        linhas = [l for l in h.linhas_paragem.get(p, []) if (l, p) in mapa]
        if not linhas:
            return None
        aqui, perto = metros(*h.paragens[p][1:]), {}
        for l in linhas:
            for v in principais(h.por_linha[l]).values():
                if p in v.paragens:
                    k = v.paragens.index(p)
                    for q in v.paragens[max(0, k - 3):k + 4]:
                        if (l, q) not in mapa and any(x for x, _ in list(self.linhas.get((l, q), ()))):
                            perto.setdefault(q, []).append(h.linhas[l][0])
        perto = sorted((round(math.dist(aqui, metros(*h.paragens[q][1:]))), q, ls) for q, ls in perto.items())
        return {'linhas': [h.linhas[l][0] for l in linhas], 'todas': p in self.fechadas, 'metros': max(mapa[l, p] for l in linhas),
                'perto': [[q, d, ls] for d, q, ls in perto if d <= 700][:3]}


class Eventos:
    """O que sai do normal em cada viagem: andar fora da rua prevista, ou ficar parado a meio mais tempo do que ali é costume.

    O horário da TUB não diz quanto tempo se para em cada sítio. Por isso compara-se com o costume, e não conta
    quem só espera pela hora de seguir.
    """
    LONGE, PARADO, FOLGA, JUNTOS, HABITUAL, DIAS = 100, 300, 120, 250, 3, 5

    def __init__(self):
        self.vistas, self.desvios, self.agora = {}, {}, {}        # id -> fim já visto; id -> [(linha, x, y, fim)]; viagem -> evento a decorrer

    def atualizar(self, bd, h, rotas, agora):
        desde, novos, vivos = agora - self.DIAS * 86400, {}, {}
        self.vistas = {i: f for i, f in self.vistas.items() if f >= desde}
        self.desvios = {i: l for i, l in self.desvios.items() if i in self.vistas}
        for i, viagem, dia, fim in bd.execute('SELECT id, viagem, dia, fim FROM viagens WHERE dia >= ? AND fim >= ? ORDER BY fim', (hoje_em(desde - 86400).isoformat(), desde)).fetchall():
            v = h.viagens.get(viagem)
            if v is None or self.vistas.get(i) == fim:
                continue
            leituras = [(t, lon / 1e5 * MX, lat / 1e5 * MY, p) for t, lat, lon, p in bd.execute('SELECT hora, lat, lon, pos FROM leituras WHERE id_viagem = ? ORDER BY hora', (i,))]
            novos[i], self.vistas[i] = (v, self.ver(leituras, *rotas.rota(v.padrao), [previsto(v, dia, k) for k in range(len(v.paragens))])), fim
            self.desvios[i] = [(v.linha, e['x'], e['y'], e['fim']) for e in novos[i][1] if e['tipo'] == 'desvio']
            time.sleep(.001)
        costume, linhas = {}, []
        for i, (v, eventos) in novos.items():
            for e in eventos:
                p, normal, repetido = v.paragens[e['ordem']], 0, 0
                if e['tipo'] == 'desvio':
                    repetido = sum(j != i and any(l == v.linha and math.hypot(x - e['x'], y - e['y']) < self.JUNTOS for l, x, y, _ in d) for j, d in self.desvios.items())
                elif e['metros'] <= 60:
                    if p not in costume:
                        s = sorted(x for x, in bd.execute('SELECT s_parado FROM passagens WHERE paragem = ? ORDER BY id_viagem DESC LIMIT 300', (p,)))
                        costume[p] = s[int(len(s) * .9)] if len(s) >= 10 else 0
                    normal = costume[p]
                    if e['fim'] - e['inicio'] < normal + self.FOLGA:
                        continue
                linhas.append((i, e['tipo'], e['inicio'], e['fim'], round(e['y'] / MY * 1e5), round(e['x'] / MX * 1e5), p, round(e['metros']), normal, repetido))
                if e['aberto'] and agora - e['fim'] < 300:
                    vivos[v.id] = {'tipo': e['tipo'], 'inicio': e['inicio'], 'repetido': repetido >= self.HABITUAL}
        with bd:
            bd.executemany('DELETE FROM eventos WHERE id_viagem = ?', [(i,) for i in novos])      # a viagem ainda pode estar a meio: refaz-se
            bd.executemany('INSERT OR REPLACE INTO eventos VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', linhas)
        antigos = {k: e for k, e in self.agora.items() if k not in {v.id for v, _ in novos.values()} and agora - e['visto'] < 300}
        self.agora = {**antigos, **{k: {**e, 'visto': agora} for k, e in vivos.items()}}

    def ver(self, leituras, traco, sitios, horas):
        """Os eventos de uma viagem, a partir de [(hora, x, y, metros no percurso ou None)]."""
        saida, n, j = [], len(leituras), 0
        ao_pe = lambda pos: min(range(len(sitios)), key=lambda k: abs(sitios[k] - pos))
        while j < n:                                     # fora da rua prevista, entre duas leituras nela (ou até deixar de ser visto)
            if leituras[j][3] is not None:
                j += 1
                continue
            k = j
            while k < n and leituras[k][3] is None:
                k += 1
            if j and k - j >= (2 if k < n else 3) and leituras[j - 1][3] < sitios[-1] - 300:
                longe, pior = max((traco.mais_perto(x[1], x[2])[0], x) for x in leituras[j:k])
                if longe > self.LONGE:
                    saida.append({'tipo': 'desvio', 'inicio': leituras[j][0], 'fim': leituras[k - 1][0], 'x': pior[1], 'y': pior[2], 'metros': longe,
                                  'ordem': ao_pe(leituras[j - 1][3]), 'aberto': k == n})
            j = k
        j = 0
        while j < n:                                     # parado a meio do percurso; nos terminais é normal esperar
            k = j
            while k + 1 < n and math.dist(leituras[k + 1][1:3], leituras[j][1:3]) < 30 and leituras[k + 1][0] - leituras[k][0] <= 180:
                k += 1
            (inicio, x, y, pos), fim = leituras[j], leituras[k][0]
            if fim - inicio >= self.PARADO and pos is not None and sitios[0] + 150 < pos < sitios[-1] - 200:
                ordem = ao_pe(pos)
                metros_ = abs(sitios[ordem] - pos)
                if not (metros_ <= 60 and fim < horas[ordem] + 60):        # adiantado, à espera da hora
                    saida.append({'tipo': 'paragem', 'inicio': inicio, 'fim': fim, 'x': x, 'y': y, 'metros': metros_, 'ordem': ordem, 'aberto': k == n - 1})
            j = k + 1
        return saida


def previsto(v, dia, k):
    """A hora do horário oficial (Unix) na paragem k."""
    return inicio_dia(dt.date.fromisoformat(dia)) + (v.cheg[k] if k else v.part[0])


# ------------------------------------------------------------ atrasos (só leitura)

PONTUAL = 120                                            # s: até 2 minutos para qualquer lado conta como "à hora"
# A primeira paragem não conta (o autocarro espera lá pela hora de sair) nem os atrasos de mais de uma hora, que são enganos.
CEDO, TARDE = -3600, 7200                 # fora disto é engano; ao fim da tarde há mesmo atrasos de mais de uma hora
_ATRASOS = f'''FROM passagens p JOIN viagens v ON v.id = p.id_viagem WHERE p.previsto IS NOT NULL AND p.ordem > 0
    AND p.falha <= {FALHA_BOA} AND p.hora - p.previsto BETWEEN {CEDO} AND {TARDE}'''


class Conta:
    """Soma atrasos: quantos, média e parte dentro da hora."""
    __slots__ = ('n', 'soma', 'pontuais')

    def __init__(self):
        self.n = self.soma = self.pontuais = 0

    def juntar(self, n, soma, pontuais):
        self.n, self.soma, self.pontuais = self.n + n, self.soma + soma, self.pontuais + pontuais

    def um(self, atraso):
        self.juntar(1, atraso, abs(atraso) <= PONTUAL)

    def ver(self):
        return {'n': self.n, 'media': round(self.soma / self.n) if self.n else None, 'pontuais': round(self.pontuais / self.n, 3) if self.n else None}


def _hora_do_dia(quando, dia, inicios={}):
    if dia not in inicios:
        inicios[dia] = inicio_dia(dt.date.fromisoformat(dia))
    return (quando - inicios[dia]) // 3600 % 24


def contas_do_dia(bd, dia):
    contas = defaultdict(lambda: [0, 0, 0])
    for linha, quando, atraso in bd.execute(f'SELECT v.linha, p.previsto, p.hora - p.previsto {_ATRASOS} AND v.dia = ?', (dia,)):
        c = contas[linha, _hora_do_dia(quando, dia)]
        c[0] += 1
        c[1] += atraso
        c[2] += abs(atraso) <= PONTUAL
    return contas


def principais(viagens):
    """{direção: viagem modelo}: o percurso principal de cada sentido, o que mais viagens e mais paragens tem."""
    saida = {}
    for d in sorted({v.direcao for v in viagens}):
        vezes = Counter(v.padrao for v in viagens if v.direcao == d)
        padrao = max(vezes, key=lambda p: (vezes[p] * len(p[1]), p))
        saida[d] = next(v for v in viagens if v.direcao == d and v.padrao is padrao)
    return saida


def _mediana(x):
    x, m = sorted(x), len(x) // 2
    return x[m] if len(x) % 2 else (x[m - 1] + x[m]) / 2


def _alinhar(paragens, principal):
    """{k: lugar no percurso principal} para as paragens em comum, sempre por ordem."""
    lugar, j = {}, 0
    for k, p in enumerate(paragens):
        if p in principal[j:]:
            x = principal.index(p, j)
            if x - j > 3 and lugar and p in principal[:j]:       # repetida mais à frente: seria um salto enganador
                continue
            lugar[k], j = x, x + 1
    return lugar


class Atrasos:
    """As contas da página /atrasos e dos atrasos habituais no mapa. Abre o registo só para leitura e guarda as respostas por uns minutos."""
    TIPOS = {'util': 'dia útil', 'sabado': 'sábado', 'domingo': 'domingo/feriado'}

    def __init__(self, caminho):
        self.caminho, self.guardado, self.pares = caminho, {}, (None, {})
        ler_tipos_dia(os.path.dirname(caminho))
        self.trincos = {'pagina': threading.Lock(), 'mapa': threading.Lock()}        # uma conta pesada nunca faz esperar o mapa

    def _ler(self, chave, validade, fazer, trinco='pagina'):
        with self.trincos[trinco]:
            x = self.guardado.get(chave)
            if x is None or time.monotonic() - x[0] > validade:
                if not os.path.exists(self.caminho):
                    return None
                bd = sqlite3.connect(f'file:{self.caminho}?mode=ro', uri=True, timeout=10)
                try:
                    r = fazer(bd)
                except sqlite3.OperationalError as e:    # base de dados ainda por atualizar
                    registar('atrasos:', repr(e))
                    return None
                finally:
                    bd.close()
                if len(self.guardado) > 300:
                    self.guardado = {}
                if chave[0] == 'filme':                  # são grandes: guarda-se só o último
                    self.guardado = {k: y for k, y in self.guardado.items() if k[0] != 'filme'}
                x = self.guardado[chave] = (time.monotonic(), r)
            return x[1]

    def dias(self):
        def fazer(bd):
            contas = defaultdict(Conta)
            for dia, *c in bd.execute('SELECT dia, sum(n), sum(soma), sum(pontuais) FROM resumo_dias GROUP BY dia'):
                contas[dia].juntar(*c)
            for (dia,) in bd.execute('SELECT DISTINCT dia FROM viagens WHERE dia NOT IN (SELECT dia FROM resumo_dias)').fetchall():
                for c in contas_do_dia(bd, dia).values():
                    contas[dia].juntar(*c)
            return [{'dia': d, **c.ver()} for d, c in sorted(contas.items()) if c.n]
        return self._ler('dias', 120, fazer)

    def dia(self, dia):
        def fazer(bd):
            geral, grupos, viagens = Conta(), [defaultdict(Conta) for _ in range(4)], [defaultdict(set) for _ in range(4)]
            for i, linha, veiculo, paragem, quando, atraso in bd.execute(
                    f'SELECT v.id, v.linha, v.veiculo, p.paragem, p.previsto, p.hora - p.previsto {_ATRASOS} AND v.dia = ?', (dia,)):
                geral.um(atraso)
                for g, vs, k in zip(grupos, viagens, (_hora_do_dia(quando, dia), linha, paragem, veiculo)):
                    g[k].um(atraso)
                    vs[k].add(i)
            horas, *resto = [[{'id': k, 'viagens': len(vs[k]), **c.ver()} for k, c in g.items()] for g, vs in zip(grupos, viagens)]
            horas.sort(key=lambda x: (x['id'] - 4) % 24)
            d = dt.date.fromisoformat(dia)
            return {'dia': dia, 'tipo': tipo_dia(d), 'trocado': tipo_dia(d) != tipo_calendario(d), 'geral': {**geral.ver(), 'viagens': len(set().union(*viagens[1].values()))},
                    'horas': horas, **dict(zip(('linhas', 'paragens', 'veiculos'), resto))}
        return self._ler(('dia', dia), 60, fazer)

    def viagens(self, dia, coluna, valor):
        """Todas as viagens de uma linha ou de um autocarro num dia, paragem a paragem: [paragem, prevista, real, ordem]."""
        coluna = {'linha': 'linha', 'veiculo': 'veiculo'}[coluna]

        def fazer(bd):
            saida = {}
            for i, viagem, linha, destino, veiculo, k, paragem, quando, hora, falha in bd.execute(
                    f'''SELECT v.id, v.viagem, v.linha, v.destino, v.veiculo, p.ordem, p.paragem, p.previsto, p.hora, p.falha FROM viagens v JOIN passagens p ON p.id_viagem = v.id
                    WHERE v.dia = ? AND v.{coluna} = ? AND p.previsto IS NOT NULL ORDER BY v.inicio, v.id, p.ordem''', (dia, valor)):
                v = saida.setdefault(i, {'viagem': viagem, 'linha': linha, 'destino': destino, 'veiculo': veiculo, 'paragens': [], 'conta': Conta()})
                boa = falha is not None and falha <= FALHA_BOA
                v['paragens'].append([paragem, quando, hora, k, int(boa)])
                if k and boa and CEDO <= hora - quando <= TARDE:
                    v['conta'].um(hora - quando)
            return {'viagens': [{**v, **v['conta'].ver(), 'conta': None} for v in saida.values()]}
        return self._ler(('viagens', dia, coluna, valor), 60, fazer)

    def media(self, linha, paragem, tipo, dias, agora):
        """Atraso médio por hora e por dia, para uma linha, uma paragem ou as duas."""
        desde = (hoje_em(agora) - dt.timedelta(dias)).isoformat()

        def fazer(bd):
            geral, horas, por_dia, por_linha = Conta(), defaultdict(Conta), defaultdict(Conta), defaultdict(Conta)

            def juntar(dia, l, hora, *c):
                if tipo and tipo_dia(dt.date.fromisoformat(dia)) != self.TIPOS[tipo]:
                    return
                for x in (geral, horas[hora], por_dia[dia], por_linha[l]):
                    x.juntar(*c)
            if paragem:
                for dia, l, quando, a in bd.execute(f'SELECT v.dia, v.linha, p.previsto, p.hora - p.previsto {_ATRASOS} AND p.paragem = ? AND v.dia >= ?', (paragem, desde)):
                    if not linha or l == linha:
                        juntar(dia, l, _hora_do_dia(quando, dia), 1, a, abs(a) <= PONTUAL)
            else:
                for x in bd.execute('SELECT * FROM resumo_dias WHERE dia >= ? AND n > 0 AND (? IS NULL OR linha = ?)', (desde, linha, linha)):
                    juntar(*x)
                for (dia,) in bd.execute('SELECT DISTINCT dia FROM viagens WHERE dia >= ? AND dia NOT IN (SELECT dia FROM resumo_dias)', (desde,)).fetchall():
                    for (l, hora), c in contas_do_dia(bd, dia).items():
                        if not linha or l == linha:
                            juntar(dia, l, hora, *c)
            return {'geral': geral.ver(), 'horas': [{'id': k, **horas[k].ver()} for k in sorted(horas, key=lambda k: (k - 4) % 24)],
                    'dias': [{'id': k, **por_dia[k].ver()} for k in sorted(por_dia)], 'linhas': [{'id': k, **c.ver()} for k, c in por_linha.items()]}
        return self._ler(('media', linha, paragem, tipo, dias, desde), 300, fazer)

    def perfil(self, h, rotas, linha, sentido, base, hora, tipo, dias, dia, viagem, agora):
        """Onde se perde e se ganha tempo ao longo do percurso.

        O horário da TUB reparte o tempo da viagem por igual entre as paragens, sem olhar às distâncias: contra ele, um troço comprido
        "perde" sempre tempo. Por isso há três bases: 'distancia' (o mesmo tempo total, repartido pelos metros), 'horario' (tal como
        está) e 'calmas' (o tempo que esta linha leva mesmo das 21h às 7h).
        """
        viagens = [v for i in h.linhas if h.linhas[i][0] == linha for v in h.por_linha[i]]
        if not viagens:
            return None
        # Um sentido junta todas as variantes: as viagens curtas contam nos troços que têm em comum com o percurso principal.
        modelos = principais(viagens)
        sentido = sentido if sentido in modelos else next(iter(modelos))
        padrao = modelos[sentido].padrao
        if viagem and viagem in h.viagens and h.linhas[h.viagens[viagem].linha][0] == linha:
            padrao, sentido = h.viagens[viagem].padrao, h.viagens[viagem].direcao
        paragens, metros_ = padrao[1], rotas.rota(padrao)[1]
        n, desde = len(paragens), (hoje_em(agora) - dt.timedelta(dias)).isoformat()

        def corridas(bd, calmas):
            """[(início previsto, {k: hora real}, [segundos previstos], [metros], {k: lugar no percurso principal})] das viagens escolhidas."""
            filtro, valores = 'v.linha = ? AND v.dia >= ?', [linha, desde]
            if not calmas and viagem:
                filtro, valores = 'v.linha = ? AND v.dia = ? AND v.viagem = ?', [linha, dia, viagem]
            elif not calmas and dia:
                filtro, valores = filtro + ' AND v.dia = ?', valores + [dia]
            grupos = {}
            for i, d, vg, np, k, p, real, plano in bd.execute(f'''SELECT v.id, v.dia, v.viagem, v.n_paragens, p.ordem, p.paragem, p.hora, p.previsto
                    FROM viagens v JOIN passagens p ON p.id_viagem = v.id WHERE {filtro} AND p.previsto IS NOT NULL AND (p.ordem = 0 OR p.falha <= {FALHA_BOA}) ORDER BY v.id, p.ordem''', valores):
                grupos.setdefault((i, d, vg, np), []).append((k, p, real, plano))
            for (_, d, vg, np), passos in grupos.items():
                v, plano = h.viagens.get(vg), {k: x for k, _, _, x in passos}
                if v and all(k < len(v.paragens) and v.paragens[k] == p and previsto(v, d, k) == x for k, p, _, x in passos):
                    if v.direcao != sentido:
                        continue
                    inicio, previstos = previsto(v, d, 0), [v.cheg[k] - v.part[0] if k else 0 for k in range(len(v.paragens))]
                    mets, lugar = rotas.rota(v.padrao)[1], _alinhar(v.paragens, paragens)
                elif np == n and 0 in plano and n - 1 in plano and all(k < n and paragens[k] == p for k, p, _, _ in passos):
                    if base == 'horario' and len(plano) < n:     # viagem de um horário antigo: só as pontas chegam para a base por distância
                        continue
                    inicio, previstos = plano[0], [plano.get(k, plano[0]) - plano[0] for k in range(n)]
                    mets, lugar = metros_, {k: k for k in range(n)}
                else:
                    continue
                hd = _hora_do_dia(inicio, d)
                if calmas and not (hd >= 21 or hd < 7):
                    continue
                if not calmas and not viagem and ((hora is not None and hd != hora) or (tipo and tipo_dia(dt.date.fromisoformat(d)) != self.TIPOS[tipo])):
                    continue
                yield inicio, {k: r for k, _, r, x in passos if k and CEDO <= r - x <= TARDE}, previstos, mets, lugar

        def fazer(bd):
            calmos = [[] for _ in range(n)]
            for _, reais, _, _, lugar in corridas(bd, True):
                for k in reais:
                    if k - 1 in reais and k in lugar and lugar.get(k - 1) == lugar[k] - 1 and 0 <= reais[k] - reais[k - 1] <= 1200:
                        calmos[lugar[k]].append(reais[k] - reais[k - 1])
            ha_calmas = all(len(x) >= 5 for x in calmos[2:])
            usar = 'distancia' if base == 'calmas' and not ha_calmas else base
            deltas, reais_s, planos_s, curvas, iguais = [[] for _ in range(n)], [[] for _ in range(n)], [[] for _ in range(n)], [], True
            for inicio, reais, previstos, mets, lugar in corridas(bd, False):
                m = len(previstos)
                if not viagem and len(reais) < .8 * (m - 1):
                    continue                             # com viagens vistas só em parte, o início e o fim seriam de autocarros diferentes
                passos = [b - a for a, b in zip(previstos, previstos[1:])][:-1] or [0]           # o último leva o acerto dos minutos
                iguais = iguais and max(passos) - min(passos) <= 2
                plano = previstos if usar == 'horario' else [previstos[-1] * (x - mets[0]) / max(mets[-1] - mets[0], 1) for x in mets]
                if usar == 'calmas':                     # fora do percurso principal não há tempos calmos: fica a distância
                    noite = [0.0]
                    for k in range(1, m):
                        x = calmos[lugar[k]] if k in lugar and lugar.get(k - 1) == lugar[k] - 1 else None
                        noite.append(noite[-1] + (sum(x) / len(x) if x else plano[k] - plano[k - 1]))
                    plano = noite
                curvas.append({lugar[k]: r - inicio - plano[k] for k, r in reais.items() if k in lugar})
                for k, r in reais.items():
                    if k - 1 in reais and k in lugar and lugar.get(k - 1) == lugar[k] - 1 and 0 <= r - reais[k - 1] <= 1200:
                        j = lugar[k]
                        reais_s[j].append(r - reais[k - 1])
                        planos_s[j].append(plano[k] - plano[k - 1])
                        deltas[j].append(reais_s[j][-1] - planos_s[j][-1])
            # A curva só junta viagens do percurso todo, pela mesma razão. Se não houver nenhuma, mostra as curtas.
            inteiras = [c for c in curvas if len(c) >= .8 * (n - 1)] or curvas
            atrasos = [[c[j] for c in inteiras if j in c] for j in range(n)]

            def media(x):
                return round(sum(x) / len(x)) if x else None
            return {'linha': linha, 'sentido': sentido, 'sentidos': [{'id': d, 'destino': v.destino, 'inicio': v.paragens[0]} for d, v in modelos.items()],
                    'base': usar, 'ha_calmas': ha_calmas, 'iguais': iguais, 'viagens': len(curvas), 'inteiras': len(inteiras),
                    'paragens': [{'id': p, 'metros': round(metros_[k] - metros_[0]), 'atraso': media(atrasos[k]), 'n': len(atrasos[k]), 'delta': media(deltas[k]),
                                  'n_delta': len(deltas[k]), 'real': media(reais_s[k]), 'previsto': media(planos_s[k])} for k, p in enumerate(paragens)]}
        return self._ler(('perfil', h.versao, linha, sentido, base, hora, tipo, dias, dia, viagem, desde), 120, fazer)

    def cobertura(self, bd, inicio, fim, agora):
        """{(dia, linha, direção): [previstas, vistas]}. Num dia começado a meio, só conta a partir da primeira leitura."""
        return {(d, l, x): (n, v) for d, l, x, n, v in bd.execute('''SELECT q.dia, q.linha, q.direcao, count(*), count(v.viagem) FROM previstas q
            JOIN (SELECT dia, min(inicio) AS desde FROM viagens WHERE dia BETWEEN :a AND :b GROUP BY dia) d ON d.dia = q.dia
            LEFT JOIN (SELECT DISTINCT dia, viagem FROM viagens WHERE dia BETWEEN :a AND :b) v ON v.dia = q.dia AND v.viagem = q.viagem
            WHERE q.dia BETWEEN :a AND :b AND q.partida BETWEEN d.desde AND :agora GROUP BY 1, 2, 3''', {'a': inicio, 'b': fim, 'agora': agora - 900})}

    def eventos(self, dia, agora):
        """Os eventos excecionais de um dia, do mais recente para o mais antigo."""
        def fazer(bd):
            bd.row_factory = sqlite3.Row
            return [{**dict(x), 'lat': x['lat'] / 1e5, 'lon': x['lon'] / 1e5, 'habitual': x['repetido'] >= Eventos.HABITUAL} for x in bd.execute('''
                SELECT e.tipo, e.inicio, e.fim, e.lat, e.lon, e.paragem, e.metros, e.normal, e.repetido, v.linha, v.veiculo, v.destino, v.viagem
                FROM eventos e JOIN viagens v ON v.id = e.id_viagem WHERE v.dia = ? ORDER BY e.inicio DESC''', (dia,))]
        return self._ler(('eventos', dia), 60, fazer) or []

    def qualidade(self, dia, agora):
        """Até que ponto os dados de um dia são de fiar, por linha: viagens previstas, vistas, completas e parte das horas que são exatas."""
        def fazer(bd):
            linhas = defaultdict(lambda: [0] * 5)        # previstas, vistas, completas, passagens boas, passagens
            for (_, l, _), (n, v) in self.cobertura(bd, dia, dia, agora).items():
                linhas[l][0] += n
                linhas[l][1] += v
            melhor = {}
            for l, vg, np, boas, todas in bd.execute(f'''SELECT v.linha, v.viagem, v.n_paragens, sum(p.falha <= {FALHA_BOA}), count(*) FROM viagens v JOIN passagens p ON p.id_viagem = v.id
                    WHERE v.dia = ? AND p.ordem > 0 GROUP BY v.id''', (dia,)):
                linhas[l][3] += boas or 0
                linhas[l][4] += todas
                melhor[l, vg] = max(melhor.get((l, vg), 0), (boas or 0) / max(np - 1, 1))
            contam = {x[0] for x in bd.execute('''SELECT viagem FROM previstas WHERE dia = :d AND partida BETWEEN (SELECT min(inicio) FROM viagens WHERE dia = :d) AND :a''', {'d': dia, 'a': agora - 900})}
            for (l, vg), parte in melhor.items():
                linhas[l][2] += parte >= .8 and vg in contam

            def ver(x):
                return {'previstas': x[0], 'vistas': x[1], 'completas': x[2], 'exatas': round(x[3] / x[4], 3) if x[4] else None}
            desde, ate = bd.execute('SELECT min(inicio), max(fim) FROM viagens WHERE dia = ?', (dia,)).fetchone()
            zero = inicio_dia(dt.date.fromisoformat(dia))
            soltos = bd.execute('SELECT count(DISTINCT veiculo) FROM sem_viagem WHERE hora BETWEEN ? AND ?', (zero + 4 * 3600, zero + 28 * 3600)).fetchone()[0]
            return {'dia': dia, 'desde': desde, 'ate': ate, 'sem_viagem': soltos, 'geral': ver([sum(x) for x in zip(*linhas.values())] or [0] * 5),
                    'linhas': [{'id': l, **ver(x)} for l, x in linhas.items()]}
        return self._ler(('qualidade', dia), 120, fazer)

    MUITO = 300                                          # acima de 5 minutos, uma viagem conta como atrasada no ranking
    MINIMO = {'dia': 3, 'semana': 10, 'mes': 20}         # com menos viagens não entra no ranking
    MINIMO_PASSAGENS = {'dia': 10, 'semana': 30, 'mes': 100}             # o mesmo, para paragens e troços

    @staticmethod
    def criterio(r):
        """Quem fica à frente no ranking dos atrasos. Está só aqui, para ser fácil de trocar (OPL, ponto 1)."""
        return -r['tipico'], -r['tarde'], r['id']

    def ranking(self, h, periodo, dia, grupo, agora, rotas=None):
        """Linhas (por sentido), autocarros, paragens ou troços, do mais ao menos atrasado. Nas linhas e nos autocarros cada viagem vale o mesmo:
        conta o seu atraso médio. A ordem é a da mediana, para que uma só viagem desastrosa não leve ninguém ao topo.
        Os troços ordenam-se pelo tempo perdido por dia, como em /trocos."""
        d = dt.date.fromisoformat(dia)
        inicio = {'dia': d, 'semana': d - dt.timedelta(d.weekday()), 'mes': d.replace(day=1)}[periodo]
        fim = {'dia': d, 'semana': inicio + dt.timedelta(6), 'mes': (inicio + dt.timedelta(32)).replace(day=1) - dt.timedelta(1)}[periodo]
        cabeca = {'periodo': periodo, 'inicio': inicio.isoformat(), 'fim': fim.isoformat()}
        if grupo == 'trocos':
            r, minimo = self.trocos(h, rotas, None, None, None, agora, (inicio, fim)), self.MINIMO_PASSAGENS[periodo]
            maus = r and [x for x in r['trocos'] if x['perda'] >= 15 and x['total'] > 0]
            return r and {**cabeca, 'dias': r['dias'], 'viagens': sum(x['n'] for x in r['trocos']), 'minimo': minimo, 'fora': sum(x['n'] < minimo for x in maus),
                          'lista': [{k: x[k] for k in ('de', 'para', 'metros', 'n', 'tempo', 'perda', 'total')} for x in maus if x['n'] >= minimo][:50]}

        def das_paragens(bd):
            grupos, dias_ = defaultdict(lambda: defaultdict(lambda: array('i'))), set()
            for dia_, p, atraso in bd.execute(f'SELECT v.dia, p.paragem, p.hora - p.previsto {_ATRASOS} AND v.dia BETWEEN ? AND ?', (inicio.isoformat(), fim.isoformat())):
                grupos[p][dia_].append(atraso)
                dias_.add(dia_)
            lista, minimo = [], self.MINIMO_PASSAGENS[periodo]
            for p, por_dia in grupos.items():
                x = [a for y in por_dia.values() for a in y]
                if len(x) >= minimo:
                    lista.append({'id': p, 'viagens': len(x), 'tipico': round(_mediana(x)), 'media': round(sum(x) / len(x)), 'tarde': round(sum(a > self.MUITO for a in x) / len(x), 3),
                                  'pontuais': round(sum(abs(a) <= PONTUAL for a in x) / len(x), 3), 'dias': len(por_dia), 'dias_tarde': sum(_mediana(y) > self.MUITO for y in por_dia.values())})
            lista.sort(key=self.criterio)
            return {**cabeca, 'dias': len(dias_), 'viagens': sum(len(y) for g in grupos.values() for y in g.values()), 'minimo': minimo, 'fora': len(grupos) - len(lista), 'lista': lista}

        def fazer(bd):
            por_num, sentidos = defaultdict(list), {}
            for v in h.viagens.values():
                por_num[h.linhas[v.linha][0]].append(v)
            nomes = {(num, x): v.destino for num, vs in por_num.items() for x, v in principais(vs).items()}
            for num, vs in por_num.items():              # os números das viagens mudam com o horário; os destinos, raramente
                for v in vs:
                    sentidos.setdefault((num, v.destino), Counter())[v.direcao] += 1
            sentidos = {k: c.most_common(1)[0][0] for k, c in sentidos.items()}
            viagens = []
            for dia_, linha, destino, vg, veiculo, np, n, soma, pontuais in bd.execute(
                    f'SELECT v.dia, v.linha, v.destino, v.viagem, v.veiculo, v.n_paragens, count(*), sum(p.hora - p.previsto), sum(abs(p.hora - p.previsto) <= {PONTUAL}) {_ATRASOS} AND v.dia BETWEEN ? AND ? GROUP BY v.id',
                    (inicio.isoformat(), fim.isoformat())):
                if n < .5 * (np - 1):                    # vista em menos de metade do percurso
                    continue
                v = h.viagens.get(vg)
                certa = v and v.destino == destino and h.linhas[v.linha][0] == linha
                viagens.append((dia_, (linha, v.direcao if certa else sentidos.get((linha, destino), destino)), veiculo, soma / n, n, pontuais))
            das_linhas, grupos = defaultdict(list), defaultdict(list)
            for x in viagens:
                das_linhas[x[1]].append(x[3])
                grupos[x[1] if grupo == 'linhas' else x[2]].append(x)
            das_linhas = {k: _mediana(x) for k, x in das_linhas.items()}
            cobertas = defaultdict(lambda: [0, 0])
            for (_, l, x), c in self.cobertura(bd, inicio.isoformat(), fim.isoformat(), agora).items():
                cobertas[l, x] = [a + b for a, b in zip(cobertas[l, x], c)]
            lista = []
            for k, xs in grupos.items():
                if len(xs) < self.MINIMO[periodo]:
                    continue
                por_dia = defaultdict(list)
                for x in xs:
                    por_dia[x[0]].append(x[3])
                r = {'id': k, 'viagens': len(xs), 'tipico': round(_mediana([x[3] for x in xs])), 'media': round(sum(x[3] for x in xs) / len(xs)),
                     'tarde': round(sum(x[3] > self.MUITO for x in xs) / len(xs), 3), 'pontuais': round(sum(x[5] for x in xs) / sum(x[4] for x in xs), 3), 'dias': len(por_dia), 'dias_tarde': sum(_mediana(x) > self.MUITO for x in por_dia.values())}
                if grupo == 'linhas':
                    r.update(id=k[0], sentido=k[1], destino=nomes.get(k, k[1]), previstas=cobertas[k][0], vistas=cobertas[k][1])
                else:                                    # quem só faz linhas difíceis parece pior do que é
                    r.update(linhas=[n for n, _ in Counter(x[1][0] for x in xs).most_common()], face=round(_mediana([x[3] - das_linhas[x[1]] for x in xs])))
                lista.append(r)
            lista.sort(key=self.criterio)
            return {**cabeca, 'dias': len({x[0] for x in viagens}), 'viagens': len(viagens),
                    'minimo': self.MINIMO[periodo], 'fora': len(grupos) - len(lista), 'lista': lista}
        return self._ler(('ranking', h.versao, periodo, inicio, grupo), 600, das_paragens if grupo == 'paragens' else fazer)

    def _pares(self, h, rotas):
        """{(paragem, paragem seguinte): (metros, desenho, linhas)} de todo o horário."""
        if self.pares[0] != h.versao:
            pares, linhas = {}, defaultdict(set)
            for v in h.viagens.values():
                for par in zip(v.paragens, v.paragens[1:]):
                    linhas[par].add(h.linhas[v.linha][0])
            for padrao in rotas.padroes:
                traco, sitios = rotas.rota(padrao)
                for k, par in enumerate(zip(padrao[1], padrao[1][1:])):
                    if par not in pares and sitios[k + 1] - sitios[k] > 1:
                        pares[par] = (round(sitios[k + 1] - sitios[k]), codificar_metros(simplificar(traco.corte(sitios[k], sitios[k + 1]), 1)), sorted(linhas[par], key=lambda x: (len(x), x)))
            self.pares = (h.versao, pares)
        return self.pares[1]

    MEDICOES = 5                                         # com menos, um troço não se mostra

    def trocos(self, h, rotas, horas, tipo, dias, agora, entre=None):
        """Quanto tempo se perde entre cada par de paragens seguidas, juntando todas as linhas que lá passam.
        Perder é demorar mais do que à noite (21h às 7h) no mesmo troço; sem noites que cheguem, do que à velocidade média da rede.
        Com entre=(primeiro dia, último dia) conta só esses; as noites vêm também do mês anterior."""
        desde = (hoje_em(agora) - dt.timedelta(dias) if entre is None else min(entre[0], entre[1] - dt.timedelta(30))).isoformat()
        a_contar = ('', '9') if entre is None else tuple(x.isoformat() for x in entre)
        horas = frozenset(horas or range(24))

        def fazer(bd):
            pares = self._pares(h, rotas)
            escolha, noite, usados = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0]), 0
            for (dia,) in bd.execute('SELECT DISTINCT dia FROM viagens WHERE dia BETWEEN ? AND ? ORDER BY dia', (desde, a_contar[1])).fetchall():
                conta = dia >= a_contar[0] and (not tipo or tipo_dia(dt.date.fromisoformat(dia)) == self.TIPOS[tipo])
                medidas = 0
                for a, b, hora, n, soma in bd.execute(f'''SELECT a.paragem, b.paragem, (a.hora - ?) / 3600 % 24, count(*), sum(b.hora - a.hora) FROM viagens v
                        JOIN passagens a ON a.id_viagem = v.id JOIN passagens b ON b.id_viagem = a.id_viagem AND b.ordem = a.ordem + 1
                        WHERE v.dia = ? AND a.ordem > 0 AND a.falha <= {FALHA_BOA} AND b.falha <= {FALHA_BOA} AND b.hora - a.hora BETWEEN 1 AND 1800 GROUP BY 1, 2, 3''',
                        (inicio_dia(dt.date.fromisoformat(dia)), dia)):
                    if (a, b) not in pares:
                        continue
                    medidas += n
                    for x in ([escolha[a, b]] if conta and hora in horas else []) + ([noite[a, b]] if hora >= 21 or hora < 7 else []):
                        x[0] += n
                        x[1] += soma

                usados += conta and medidas >= 500       # um dia acabado de começar não conta para a média por dia

            def ritmo(grupo):                            # segundos por metro em toda a rede
                return sum(x[1] for x in grupo.values()) / max(sum(x[0] * pares[p][0] for p, x in grupo.items()), 1)
            geral = ritmo(noite) if sum(x[0] for x in noite.values()) >= 500 else ritmo(escolha)
            saida = []
            for p, (n, soma) in escolha.items():
                if n < self.MEDICOES:
                    continue
                metros_, desenho, linhas = pares[p]
                propria = noite[p][0] >= self.MEDICOES if p in noite else False
                normal = noite[p][1] / noite[p][0] if propria else geral * metros_
                saida.append({'de': p[0], 'para': p[1], 'metros': metros_, 'n': n, 'tempo': round(soma / n), 'normal': round(normal), 'noite': propria,
                              'perda': round(soma / n - normal), 'total': round((soma - normal * n) / max(usados, 1) / 60, 1), 'linhas': linhas, 'desenho': desenho})
            saida.sort(key=lambda x: -x['total'])
            return {'dias': max(usados, 1), 'poucos': sum(x[0] < self.MEDICOES for x in escolha.values()), 'trocos': saida}
        return self._ler(('trocos', h.versao, horas, tipo, dias, desde, a_contar), 600, fazer)

    def zona(self, h, rotas, poligono, horas, tipo, dias, agora):
        """Velocidade, tempo perdido e atraso dentro de uma zona desenhada no mapa. poligono: [(lat, lon)].
        Um troço conta se pelo menos metade dele estiver lá dentro; uma paragem, se estiver lá dentro."""
        todos = self.trocos(h, rotas, horas, tipo, dias, agora)
        if todos is None:
            return None
        desde, escolhidas = (hoje_em(agora) - dt.timedelta(dias)).isoformat(), frozenset(horas or range(24))

        def base(bd):
            """Tudo somado por hora, uma só vez: cada zona nova aproveita estas contas."""
            pares, paragens = defaultdict(list), defaultdict(list)
            for (dia,) in bd.execute('SELECT DISTINCT dia FROM viagens WHERE dia >= ?', (desde,)).fetchall():
                if tipo and tipo_dia(dt.date.fromisoformat(dia)) != self.TIPOS[tipo]:
                    continue
                zero = inicio_dia(dt.date.fromisoformat(dia))
                for a, b, hora, n, soma in bd.execute(f'''SELECT a.paragem, b.paragem, (a.hora - ?) / 3600 % 24, count(*), sum(b.hora - a.hora) FROM viagens v
                        JOIN passagens a ON a.id_viagem = v.id JOIN passagens b ON b.id_viagem = a.id_viagem AND b.ordem = a.ordem + 1
                        WHERE v.dia = ? AND a.ordem > 0 AND a.falha <= {FALHA_BOA} AND b.falha <= {FALHA_BOA} AND b.hora - a.hora BETWEEN 1 AND 1800 GROUP BY 1, 2, 3''', (zero, dia)):
                    pares[a, b].append((hora, n, soma))
                for p, hora, n, soma, pontuais in bd.execute(f'''SELECT p.paragem, (p.previsto - ?) / 3600 % 24, count(*), sum(p.hora - p.previsto), sum(abs(p.hora - p.previsto) <= {PONTUAL})
                        {_ATRASOS} AND v.dia = ? GROUP BY 1, 2''', (zero, dia)):
                    paragens[p].append((hora, n, soma, pontuais))
            return dict(pares), dict(paragens)
        medidos, passados = self._ler(('zona', h.versao, tipo, desde), 600, base)
        desenhos = self._ler(('pares', h.versao), 86400, lambda bd: self._pares(h, rotas))
        sul, norte, oeste, leste = (f(p[k] for p in poligono) for k in (0, 1) for f in (min, max))

        def dentro(la, lo):
            if not (sul <= la <= norte and oeste <= lo <= leste):
                return False
            sim = False
            for (y0, x0), (y1, x1) in zip(poligono, poligono[1:] + poligono[:1]):
                if (y0 > la) != (y1 > la) and lo < (x1 - x0) * (la - y0) / (y1 - y0) + x0:
                    sim = not sim
            return sim

        def metade(par):
            t = Traco([metros(*p) for p in descodificar(desenhos[par][1])])
            n = max(4, min(40, round(t.comprimento / 15)))
            marcas = [t.ponto(t.comprimento * (k + .5) / n) for k in range(n)]
            return sum(dentro(y / MY, x / MX) for x, y in marcas) >= n / 2
        la_dentro = {p for p in medidos if p in desenhos and metade(p)}
        paragens = {i for i, (_, la, lo) in h.paragens.items() if dentro(la, lo)}
        por_hora = defaultdict(lambda: [0, 0, 0, Conta()])           # medições, metros, segundos, atrasos
        for p in la_dentro:
            for hora, n, soma in medidos[p]:
                x = por_hora[hora]
                x[0] += n
                x[1] += n * desenhos[p][0]
                x[2] += soma
        for p in paragens:
            for hora, *c in passados.get(p, ()):
                por_hora[hora][3].juntar(*c)

        def ver(xs):
            n, m, seg = (sum(x[k] for x in xs) for k in range(3))
            c = Conta()
            for x in xs:
                c.juntar(x[3].n, x[3].soma, x[3].pontuais)
            return {'medicoes': n, 'kmh': round(m / seg * 3.6, 1) if seg else None, **c.ver()}
        trocos = [x for x in todos['trocos'] if (x['de'], x['para']) in la_dentro]
        return {'dias': todos['dias'], 'trocos': len(la_dentro), 'paragens': len(paragens), 'linhas': sorted({l for p in la_dentro for l in desenhos[p][2]}, key=lambda x: (len(x), x)),
                'perdido': round(sum(max(x['total'], 0) for x in trocos)), 'geral': ver([x for k, x in por_hora.items() if k in escolhidas]),
                'horas': [{'id': k, **ver([por_hora[k]])} for k in sorted(por_hora, key=lambda k: (k - 4) % 24)],
                'piores': [{k: x[k] for k in ('de', 'para', 'metros', 'tempo', 'perda', 'total', 'n')} for x in trocos[:3] if x['perda'] >= 15 and x['total'] > 0]}

    BURACO = 300                                         # s sem posições: o autocarro desaparece do filme em vez de atravessar a cidade

    def filme(self, h, rotas, dia):
        """Por onde andou cada autocarro num dia e com que atraso. Entre duas leituras segue a rua do percurso.
        Cada viagem traz pedaços de [segundo do dia, latitude, longitude] e os atrasos medidos como [segundo do dia, atraso]."""
        def fazer(bd):
            zero, atrasos, saida = inicio_dia(dt.date.fromisoformat(dia)), defaultdict(list), []
            for i, hora, atraso in bd.execute(f'SELECT v.id, p.hora, p.hora - p.previsto {_ATRASOS} AND v.dia = ? ORDER BY v.id, p.hora', (dia,)):
                atrasos[i].append((hora - zero, atraso))
            lidas = defaultdict(list)
            for i, *x in bd.execute('SELECT l.id_viagem, l.hora, l.lat, l.lon, l.pos FROM viagens v JOIN leituras l ON l.id_viagem = v.id WHERE v.dia = ? ORDER BY 1, 2', (dia,)):
                lidas[i].append(x)
            for i, veiculo, vg, linha, destino in bd.execute('SELECT id, veiculo, viagem, linha, destino FROM viagens WHERE dia = ? ORDER BY inicio', (dia,)):
                v = h.viagens.get(vg)
                traco = rotas.rota(v.padrao)[0] if v and v.destino == destino and h.linhas[v.linha][0] == linha else None
                pedacos, antes = [], None
                for hora, la, lo, pos in lidas[i]:
                    t, xy = hora - zero, metros(la / 1e5, lo / 1e5)
                    if traco is None or pos is None or math.dist(traco.ponto(pos), xy) > 150:       # fora do percurso, ou de um horário que já mudou
                        pos = None
                    if antes is None or t - antes[0] > self.BURACO:
                        pedacos.append([])
                    elif pos is not None and antes[1] is not None and pos - antes[1] > 20:
                        meio, feito = simplificar(traco.corte(antes[1], pos), 4), 0
                        for a, b in zip(meio, meio[1:-1]):
                            feito += math.dist(a, b)
                            pedacos[-1].append((round(antes[0] + (t - antes[0]) * min(feito / (pos - antes[1]), 1)), round(b[1] / MY * 1e5), round(b[0] / MX * 1e5)))
                    if pos is not None:
                        x, y = traco.ponto(pos)
                        la, lo = round(y / MY * 1e5), round(x / MX * 1e5)
                    pedacos[-1].append((t, la, lo))
                    antes = (t, pos)
                pedacos = [codificar_numeros(p) for p in pedacos if len(p) > 1]
                if pedacos:
                    saida.append({'linha': linha, 'destino': destino, 'veiculo': veiculo, 'pedacos': pedacos, 'atrasos': codificar_numeros(atrasos[i])})
            return {'dia': dia, 'viagens': saida}
        return self._ler(('filme', h.versao, dia), 600, fazer)

    def habitual(self, paragem, agora):
        """Função (linha ou None, hora Unix) -> {atraso, n}: o costume nesta paragem nos últimos 60 dias, ou None se há poucos dados."""
        def fazer(bd):
            contas = defaultdict(Conta)
            for dia, linha, quando, a in bd.execute(f'SELECT v.dia, v.linha, p.previsto, p.hora - p.previsto {_ATRASOS} AND p.paragem = ? AND v.dia >= ?',
                                                    (paragem, (hoje_em(agora) - dt.timedelta(60)).isoformat())):
                for l in (linha, None):
                    contas[l].um(a)
                    contas[l, tipo_dia(dt.date.fromisoformat(dia)), _hora_do_dia(quando, dia)].um(a)
            return dict(contas)
        contas = self._ler(('habitual', paragem), 1800, fazer, 'mapa') or {}

        def ver(linha, quando):
            d = dt.datetime.fromtimestamp(quando, LISBOA)
            c = Conta()
            for h in (d.hour - 1, d.hour, d.hour + 1):   # a mesma altura de um dia do mesmo tipo
                x = contas.get((linha, tipo_dia((d - dt.timedelta(hours=4)).date()), h % 24))
                if x:
                    c.juntar(x.n, x.soma, x.pontuais)
            perto = c.n >= 5
            if not perto:                                # ainda há pouco: serve a média de todas as horas
                c = contas.get(linha) or c
            return {'atraso': round(c.soma / c.n), 'n': c.n, 'a_esta_hora': perto} if c.n >= (5 if perto else 10) else None
        return ver


def ha_servico(h, agora):
    """Há viagens previstas para agora, com folga para adiantados e atrasados?"""
    hoje = hoje_em(agora)
    for dia in (hoje, hoje - dt.timedelta(1)):
        t, ativos = agora - inicio_dia(dia), h.ativos(dia)
        if any(v.servico in ativos and v.part[0] - 600 <= t <= v.cheg[-1] + 3600 for v in h.viagens.values()):
            return True
    return False


# Relatórios: python3 servidor.py --quilometros | --viagens | --paragens | --transito | --qualidade [dia] [--csv]
_KM = 'round((m_rota + m_estimados) / 1000, 2) AS km, round(m_estimados / 1000, 2) AS "km estimados"'
RELATORIOS = {
    '--quilometros': '''SELECT veiculo AS autocarro, round(sum(m_rota + m_estimados) / 1000, 2) AS km, round(sum(m_estimados) / 1000, 2) AS "km estimados",
        count(*) AS viagens, round(sum(fim - inicio) / 3600.0, 2) AS "h em viagem", round(sum(s_andar) / 3600.0, 2) AS "h a andar",
        round(sum(fim - inicio - s_andar) / 3600.0, 2) AS "h parado", round(sum(s_antes) / 3600.0, 2) AS "h entre viagens",
        round(sum(m_rota + m_estimados) / max(sum(fim - inicio), 1) * 3.6, 1) AS "km/h", hora(min(inicio)) AS "das", hora(max(fim)) AS "às",
        group_concat(DISTINCT linha) AS linhas FROM viagens WHERE dia = :dia GROUP BY veiculo ORDER BY km DESC''',
    '--viagens': f'''SELECT veiculo AS autocarro, linha, destino, hora(inicio) AS "das", hora(fim) AS "às", {_KM}, round(m_previstos / 1000, 2) AS "km previstos",
        round((fim - inicio) / 60.0, 1) AS "min", round(s_andar / 60.0, 1) AS "min a andar", (SELECT count(*) FROM passagens WHERE id_viagem = viagens.id) AS "paragens",
        n_paragens AS "de", round(s_antes / 60.0, 1) AS "min desde a anterior", viagem FROM viagens WHERE dia = :dia ORDER BY veiculo, inicio''',
    # A primeira e a última paragem ficam de fora: aí o autocarro espera pela hora, não por passageiros.
    '--paragens': '''SELECT p.paragem, n.nome, count(*) AS passagens, round(avg(p.s_parado), 1) AS "s na paragem, em média", sum(p.s_parado > 0) AS "vezes visto lá"
        FROM passagens p JOIN viagens v ON v.id = p.id_viagem LEFT JOIN paragens n ON n.id = p.paragem
        WHERE (:dia IS NULL OR v.dia = :dia) AND p.ordem > 0 AND p.ordem < v.n_paragens - 1 GROUP BY p.paragem ORDER BY 4 DESC, 3 DESC'''}


def transito(bd, dia):
    """Velocidade dos autocarros em cada troço, por tipo de dia e hora, comparada com as horas calmas (21h às 7h)."""
    grupos, calmas = defaultdict(list), defaultdict(list)
    for d, troco, sentido, a, b, m in bd.execute('''SELECT v.dia, t.troco, t.sentido, t.inicio, t.fim, t.metros FROM travessias t JOIN viagens v ON v.id = t.id_viagem'''):
        quando = dt.datetime.fromtimestamp(a, LISBOA)
        if quando.hour >= 21 or quando.hour < 7:
            calmas[troco, sentido].append((m, b - a))
        if dia is None or d == dia:
            x = data_de(d.replace('-', ''))
            grupos[troco, sentido, tipo_dia(x), quando.hour].append((m, b - a))

    def kmh(l):
        return sum(x[0] for x in l) / max(sum(x[1] for x in l), 1) * 3.6
    linhas = []
    for (troco, sentido, tipo, hora), l in sorted(grupos.items()):
        calma = calmas[troco, sentido]
        lento = f'{round((1 - kmh(l) / kmh(calma)) * 100)}%' if len(calma) >= 20 else 'ainda não se sabe'
        linhas.append((troco, sentido, tipo, f'{hora:02}h', round(kmh(l), 1), round(sum(x[1] for x in l) / len(l) / 60, 1), len(l), lento, 'poucas viagens' if len(l) < 20 else ''))
    return ['troço', 'sentido', 'dias', 'hora', 'km/h', 'min a atravessar', 'viagens', 'mais lento que nas horas calmas', 'aviso'], linhas


def relatorio(nome, args):
    dia = next((a for a in args if re.fullmatch(r'\d{4}-\d\d-\d\d', a)), None) or (None if nome in ('--paragens', '--transito') else hoje_em(time.time()).isoformat())
    caminho = os.path.join(DADOS, 'registo.db')
    if not os.path.exists(caminho):
        print('Ainda não há registo. Precisa de REGISTO=1 no serviço.')
        return 1
    ler_tipos_dia(DADOS)
    bd = sqlite3.connect(caminho, timeout=30)
    try:
        bd.create_function('hora', 1, lambda t: dt.datetime.fromtimestamp(t, LISBOA).strftime('%H:%M:%S'))
        if nome == '--transito':
            cab, linhas = transito(bd, dia)
        elif nome == '--qualidade':
            q = Atrasos(caminho).qualidade(dia, time.time()) or {'linhas': []}
            cab = ['linha', 'viagens previstas', 'vistas', 'completas', '% vistas', '% horas exatas']
            linhas = [(x['id'], x['previstas'], x['vistas'], x['completas'], round(100 * x['vistas'] / x['previstas']) if x['previstas'] else None,
                       None if x['exatas'] is None else round(100 * x['exatas'])) for x in sorted(q['linhas'] + ([{'id': 'TODAS', **q['geral']}] if q['linhas'] else []), key=lambda x: -x['previstas'])]
        else:
            c = bd.execute(RELATORIOS[nome], {'dia': dia})
            cab, linhas = [x[0] for x in c.description], c.fetchall()
    except sqlite3.OperationalError as e:
        print('Não foi possível ler o registo. Se acabaste de atualizar o código, reinicia o serviço e espera um minuto:', e)
        return 1
    finally:
        bd.close()
    if '--csv' in args:                                  # como o Excel português gosta: ponto e vírgula, vírgula decimal, BOM
        sys.stdout.write('\ufeff')
        w = csv.writer(sys.stdout, delimiter=';')
        w.writerow(cab)
        w.writerows([str(x).replace('.', ',') if isinstance(x, float) else x for x in l] for l in linhas)
        return 0
    textos = [cab] + [['' if x is None else str(x)[:38] for x in l] for l in linhas]
    larguras = [max(len(l[k]) for l in textos) for k in range(len(cab))]
    for l in textos:
        print('  '.join(x.ljust(larguras[k]) for k, x in enumerate(l)).rstrip())
    print(f'\n{len(linhas)} linhas, {dia or "todos os dias"}' + (f', {sum(l[1] for l in linhas):.0f} km no total' if nome == '--quilometros' else ''))
    return 0


# --------------------------------------------------------------- mapa de fundo

URL_MAPA = os.environ.get('URL_MAPA', 'https://tiles.openfreemap.org')


class MapaFundo:
    """Cópia local do mapa de fundo da região de Braga, num só ficheiro MBTiles (SQLite), para o site não depender do OpenFreeMap a cada visita.

    Renova-se uma vez por mês, em segundo plano. Enquanto não existir, o browser vai buscar o mapa ao OpenFreeMap."""
    ZONA = (-8.80, 41.32, -8.05, 41.79)                  # um pouco maior do que a zona onde o mapa se pode mover
    NIVEIS, IDADE, FIOS = range(7, 15), 30 * 86400, 4
    LETRAS, GAMAS = ('Noto Sans Regular', 'Noto Sans Bold'), ('0-255', '256-511', '512-767', '768-1023', '8192-8447')

    def __init__(self, caminho, obter=obter):
        self.caminho, self.obter = caminho, obter
        self.versao = self._ler_versao()

    def _bd(self):
        return sqlite3.connect(f'file:{self.caminho}?mode=ro', uri=True, timeout=10)

    def _um(self, sql, args=()):
        try:
            bd = self._bd()
            try:
                x = bd.execute(sql, args).fetchone()
                return x and x[0]
            finally:
                bd.close()
        except sqlite3.Error:
            return None

    def _ler_versao(self):
        return self._um("SELECT value FROM metadata WHERE name = 'version'")

    def quadrados(self):
        def xy(lon, lat, z):
            n = 2 ** z
            return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
        o, s, e, n = self.ZONA
        for z in self.NIVEIS:
            (x0, y0), (x1, y1) = xy(o, n, z), xy(e, s, z)
            yield from ((z, x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1))

    def atualizar(self):
        """Descarrega tudo para um ficheiro novo e só o troca se estiver completo."""
        if self.versao and time.time() - os.path.getmtime(self.caminho) < self.IDADE:
            return
        fonte = json.loads(self.obter(URL_MAPA + '/planet', 2_000_000))
        modelo, lista = fonte['tiles'][0], list(self.quadrados())

        def um(q):
            z, x, y = q
            url = modelo.replace('{z}', str(z)).replace('{x}', str(x)).replace('{y}', str(y))
            for tentativa in range(3):
                try:
                    return q, self.obter(url, 5_000_000)
                except Exception:
                    if tentativa == 2:
                        raise
                    time.sleep(2 + 3 * tentativa)
        novo = self.caminho + '.novo'
        if os.path.exists(novo):
            os.unlink(novo)
        os.makedirs(os.path.dirname(self.caminho), exist_ok=True)
        bd = sqlite3.connect(novo)
        try:
            bd.executescript('''CREATE TABLE metadata (name TEXT, value TEXT);
                CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB, PRIMARY KEY (zoom_level, tile_column, tile_row)) WITHOUT ROWID;
                CREATE TABLE letras (tipo TEXT, gama TEXT, dados BLOB, PRIMARY KEY (tipo, gama)) WITHOUT ROWID;''')
            cheios = 0
            with ThreadPoolExecutor(self.FIOS) as fios:
                for (z, x, y), dados in fios.map(um, lista):
                    if dados:
                        cheios += 1
                        bd.execute('INSERT INTO tiles VALUES (?, ?, ?, ?)', (z, x, 2 ** z - 1 - y, gzip.compress(dados, 9, mtime=0)))       # no MBTiles as linhas contam-se de sul para norte
            if cheios < .95 * len(lista):
                raise ValueError(f'só {cheios} de {len(lista)} quadrados do mapa vieram com dados')
            for tipo in self.LETRAS:
                for gama in self.GAMAS:
                    bd.execute('INSERT INTO letras VALUES (?, ?, ?)', (tipo, gama, gzip.compress(self.obter(f'{URL_MAPA}/fonts/{quote(tipo)}/{gama}.pbf', 2_000_000), 9, mtime=0)))
            versao = hashlib.sha256(modelo.encode()).hexdigest()[:8] + str(int(time.time()))
            bd.executemany('INSERT INTO metadata VALUES (?, ?)', {'name': 'Braga', 'format': 'pbf', 'version': versao, 'bounds': ','.join(map(str, self.ZONA)), 'minzoom': str(self.NIVEIS[0]),
                           'maxzoom': str(self.NIVEIS[-1]), 'attribution': fonte.get('attribution') or '', 'json': json.dumps({'vector_layers': fonte.get('vector_layers', [])})}.items())
            bd.commit()
            bd.close()
            os.replace(novo, self.caminho)
        except BaseException:
            bd.close()
            if os.path.exists(novo):
                os.unlink(novo)
            raise
        self.versao = versao
        registar(f'mapa de fundo: {cheios} quadrados, {os.path.getsize(self.caminho) / 1e6:.1f} MB')

    def resposta(self, caminho):
        """(corpo comprimido, tipo) de /mapa/<caminho>, ou None."""
        m = re.fullmatch(r'[0-9a-f]+/(\d\d?)/(\d{1,6})/(\d{1,6})\.pbf', caminho)
        if m:
            z, x, y = map(int, m.groups())
            return self._um('SELECT tile_data FROM tiles WHERE zoom_level = ? AND tile_column = ? AND tile_row = ?', (z, x, 2 ** z - 1 - y))
        m = re.fullmatch(r'letras/([\w ]{1,40})/(\d{1,5}-\d{1,5})\.pbf', caminho)
        return self._um('SELECT dados FROM letras WHERE tipo = ? AND gama = ?', m.groups()) if m else None

    def local_js(self):
        """O que o browser precisa de saber para usar a cópia local. Vazio se não a houver."""
        if not self.versao:
            return b''
        x = {'versao': self.versao, 'zona': self.ZONA, 'min': self.NIVEIS[0], 'max': self.NIVEIS[-1], 'creditos': self._um("SELECT value FROM metadata WHERE name = 'attribution'") or ''}
        return ('const MAPA_LOCAL = ' + json.dumps(x, ensure_ascii=False) + ';\n').encode()


# ----------------------------------------------------------------- a aplicação

class SemHorario(Exception):
    pass


class App:
    def __init__(self, obter=obter, dados=None):
        self.obter, self.dados = obter, dados or DADOS
        self.horario = self.rotas = None
        self.desenho = 0
        self.erro_horario = None
        self.vivo, self.movimento = Vivo(obter), Movimento()
        self.estradas = Estradas(os.path.join(self.dados, 'estradas.json'), obter)
        self.trinco, self.guardado = threading.Lock(), {}
        self.atrasos = Atrasos(os.path.join(self.dados, 'registo.db'))
        self.mapa = MapaFundo(os.path.join(self.dados, 'mapa.mbtiles'), obter)
        self.desvios, self.eventos = Desvios(), Eventos()
        self.caminhos = Caminhos(inicio_dia, hoje_em, metros, prever)
        self.avisos, self.mensagens = Avisos(self.dados, SITE), Mensagens(self.dados)

    # --- horário e percursos, em segundo plano

    def carregar(self):
        """Usa o horário guardado e descarrega um novo se faltar ou tiver mais de 20 horas."""
        zip_ = os.path.join(self.dados, 'tub.zip')
        if self.horario is None and os.path.exists(zip_):
            try:
                with open(zip_, 'rb') as f:
                    self._usar(Horario(f.read()))
            except Exception as e:
                self.erro_horario = explicar(e)
                registar('horário guardado ilegível:', repr(e))
        if self.horario and time.time() - os.path.getmtime(zip_) < 20 * 3600:
            return
        try:
            conteudo = self.obter(URL_GTFS, 60_000_000)
            novo = self.horario
            if novo is None or hashlib.sha256(conteudo).hexdigest()[:12] != novo.versao:
                novo = Horario(conteudo)                 # só troca se for válido do princípio ao fim
            gravar(zip_, conteudo)
            self.erro_horario = None
            if novo is not self.horario:
                self._usar(novo)
        except Exception as e:
            self.erro_horario = explicar(e)
            registar('horário falhou:', repr(e))

    def _usar(self, horario):
        rotas = Rotas(horario, self.estradas)
        with self.trinco:
            self.horario, self.rotas, self.guardado = horario, rotas, {}
            self.desenho += 1
        registar(f'horário {horario.versao}: {len(horario.linhas)} linhas, {len(horario.viagens)} viagens, '
                 f'{len(rotas.padroes)} padrões, {len(rotas.reconstruidos)} reconstruídos')

    def completar_estradas(self):
        """Pede ao OSRM o que falta: primeiro pares de paragens, depois retas compridas."""
        for nome, falta in (('pares de paragens', lambda r: r.pares_em_falta()), ('retas compridas', lambda r: r.trocos_compridos()),
                            ('pares de paragens', lambda r: r.pares_em_falta())):
            novos = self.estradas.pedir(falta(self.rotas))
            if novos:
                registar(f'estradas: {novos} {nome} guardados')
                self._usar(self.horario)
        self.api_malha()

    def fundo(self):
        while True:
            try:
                self.carregar()
                if self.horario:
                    self.completar_estradas()
            except Exception:
                registar(traceback.format_exc())
            try:
                self.mapa.atualizar()
            except Exception as e:                       # fica o mapa que houver; tenta-se outra vez daqui a umas horas
                registar('mapa de fundo falhou:', repr(e))
            time.sleep(6 * 3600 if self.horario else 60)

    def contar(self):
        """Segue os autocarros o dia todo. Aproveita os pedidos do site e só faz os seus quando falta mais de um minuto. Para quando não há viagens."""
        registo, vista, resumido, desviado, visto = None, 0, -math.inf, -math.inf, -math.inf
        while True:
            espera = 5
            try:
                registo = registo or Registo(os.path.join(self.dados, 'registo.db'))
                h, rotas = self.horario, self.rotas
                if h and ha_servico(h, time.time()):
                    ultimo = self.vivo.tentativas.get('vehicle_positions')
                    if ultimo is None or time.monotonic() - ultimo >= INTERVALO_REGISTO:
                        self.vivo.atualizar(('vehicle_positions',))
                    hora, veiculos = self.vivo.hora_veiculos, self.vivo.veiculos
                    if hora != vista and time.time() - hora < VALIDADE_POSICOES:
                        registo.receber(h, rotas, veiculos, hora)
                        vista = hora
                elif h:
                    espera = 60
                if h and time.monotonic() - resumido > 1800:
                    registo.resumir(time.time())
                    resumido = time.monotonic()
                if h and time.monotonic() - desviado > 600:
                    self.desvios.atualizar(registo.bd, h, rotas, time.time())
                    desviado = time.monotonic()
                if h and time.monotonic() - visto > 120:
                    self.eventos.atualizar(registo.bd, h, rotas, time.time())
                    visto = time.monotonic()
            except Exception:
                registar('registo:', traceback.format_exc())
                espera = 60
            time.sleep(espera)

    def avisar(self):
        """Uma volta dos avisos. Só pede previsões à TUB quando há alguém à espera de um autocarro."""
        h, agora = self.horario, time.time()
        if h is None:
            return 0
        minuto = lambda t: (lambda d: d.hour * 60 + d.minute)(dt.datetime.fromtimestamp(t, LISBOA))
        tipo = {v: k for k, v in Atrasos.TIPOS.items()}[tipo_calendario(hoje_em(agora))]
        ativos = self.avisos.ativos(minuto(agora), tipo)
        if not ativos:
            return 0
        self.vivo.atualizar()
        agora = time.time()
        previsoes = self.vivo.previsoes_validas(agora)
        return self.avisos.vigiar(h, ativos, lambda p: [x for x in passagens(h, p, previsoes, int(agora)) if (x['linha'], p) not in self.desvios.mapa], agora, minuto)

    def vigiar(self):
        while True:
            try:
                if os.path.exists(self.avisos.caminho):
                    self.avisar()
            except Exception:
                registar('avisos:', traceback.format_exc())
            time.sleep(30)

    # --- respostas

    def api_avisos(self, i, q):
        return {'chave': self.avisos.chave.publica()} if i == 'chave' else None

    def receber(self, caminho, q, quem):
        """Os pedidos que gravam alguma coisa (POST)."""
        if caminho == 'mensagem':
            r = self.mensagens.receber(q, quem)
            if not q.get('site'):                        # os robôs não incomodam ninguém
                threading.Thread(target=self._avisar_dono, args=(q,), daemon=True).start()
            return r
        if caminho == 'avisos/gravar':
            return self.avisos.gravar(q, self._tudo()[0])
        if caminho == 'avisos/mostrado':                 # o telemóvel diz se conseguiu mostrar o aviso
            self.avisos.endereco(q.get('endereco'))
            registar('avisos: telemóvel', 'mostrou' if not q.get('erro') else 'falhou ' + repr(str(q['erro'])[:200]),
                     repr({k: str(q.get(k))[:20] for k in ('autorizacao', 'visiveis', 'aberta', 'programa')}))
            return {'ok': True}
        if caminho in ('avisos/apagar', 'avisos/pendentes', 'avisos/experimentar'):
            return getattr(self.avisos, caminho[7:])(self.avisos.endereco(q.get('endereco')))
        return None

    def _avisar_dono(self, q):
        tipo = {'sugestao': 'sugestão', 'informacao': 'pedido de informação', 'problema': 'problema'}.get(q.get('tipo'), 'outro assunto')
        texto = ' '.join(str(q.get('mensagem') or '').split())
        try:
            entregue = self.avisos.avisar_dono(f'Mensagem nova: {tipo}', texto[:140] + ('…' if len(texto) > 140 else ''))
            registar('mensagens: chegou uma;', {True: 'telemóvel avisado', False: 'o aviso falhou', None: 'sem telemóvel para avisar'}[entregue])
        except Exception:
            registar('mensagens:', traceback.format_exc())

    def api_horarios(self, i, q):
        """Todas as viagens de uma linha num dia, com a hora prevista em cada paragem."""
        h, rotas, _ = self._tudo()
        if i not in h.linhas:
            return None
        hoje = hoje_em(time.time())
        try:
            dia = dt.date.fromisoformat(q['dia']) if q.get('dia') else hoje
        except ValueError:
            return None
        ativos, sentidos = h.ativos(dia), []
        for d, modelo in principais(h.por_linha[i]).items():
            padroes, viagens = {modelo.paragens: 0}, []
            for v in sorted((v for v in h.por_linha[i] if v.direcao == d and v.servico in ativos), key=lambda v: (v.part[0], v.id)):
                k = padroes.setdefault(v.paragens, len(padroes))
                viagens.append([v.id, k, v.destino, [v.part[0] // 60] + [x // 60 for x in v.cheg[1:]]])
            sentidos.append({'destino': modelo.destino, 'inicio': modelo.paragens[0], 'pedacos': _pedacos(h, rotas, modelo),
                             'padroes': [list(p) for p in padroes], 'viagens': viagens})
        sentidos.sort(key=lambda s: -len(s['viagens']))
        usadas = {p for s in sentidos for x in s['padroes'] for p in x}
        return {'linha': [i, *h.linhas[i]], 'dia': dia.isoformat(), 'hoje': hoje.isoformat(), 'tipo': tipo_dia(dia), 'valido_ate': h.valido_ate and h.valido_ate.isoformat(),
                'coroas': {p: h.coroas.get(p, '') for p in usadas}, 'precos': h.precos, 'sentidos': sentidos,
                'desvios': {p: m for (l, p), m in self.desvios.mapa.items() if l == i}}

    def api_hoje(self):
        """Por linha: coroas, quantas viagens tem hoje e quais as que estão na estrada a esta hora, pelo horário."""
        h, agora = self._tudo()[0], time.time()
        hoje, linhas = hoje_em(agora), {i: [0, 0] for i in h.linhas}
        for delta in (-1, 0):
            dia = hoje + dt.timedelta(delta)
            base, ativos = inicio_dia(dia), h.ativos(dia)
            for v in h.viagens.values():
                if v.servico in ativos:
                    linhas[v.linha][0] += delta == 0
                    linhas[v.linha][1] += base + v.part[0] <= agora <= base + v.cheg[-1]
        coroas = {i: sorted({h.coroas.get(p, '') for v in h.por_linha[i] for p in v.paragens} - {''}) for i in h.linhas}
        return {'agora': int(agora), 'linhas': {i: {'viagens': n, 'agora': a, 'coroas': coroas[i]} for i, (n, a) in linhas.items()}, 'precos': h.precos}

    def _tudo(self):
        with self.trinco:
            if self.horario is None:
                raise SemHorario()
            return self.horario, self.rotas, self.desenho

    def _guardar(self, nome, fazer):
        """Respostas grandes que só mudam com o horário ou com as rotas."""
        h, rotas, desenho = self._tudo()
        guardado = self.guardado
        if nome not in guardado:
            guardado[nome] = json.dumps(fazer(h, rotas), ensure_ascii=False, separators=(',', ':')).encode()
        return guardado[nome]

    def api_caminho(self, q):
        """Como ir de umas paragens a outras: ?de=paragem:metros,…&para=paragem:metros,…&quando=epoch"""
        h, rotas, _ = self._tudo()
        agora = time.time()
        try:
            lados = []
            for nome in ('de', 'para'):
                lado = {i: int(m) for i, m in (x.rsplit(':', 1) for x in q.get(nome, '').split(',')[:40])}
                if any(i not in h.paragens or not 0 <= m <= 5000 for i, m in lado.items()):
                    return None
                lados.append(lado)
            quando = int(q['quando']) if q.get('quando') else int(agora)
        except ValueError:
            return None
        if not agora - 86400 <= quando <= agora + 60 * 86400:
            return None
        self.vivo.atualizar()
        agora = time.time()
        achados = self.caminhos.procurar(h, *lados, quando, agora, self.vivo.previsoes_validas(agora), self.desvios.mapa)

        def perna(p):
            v, a, b = p['viagem'], p['a'], p['b']
            traco, sitios = rotas.rota(v.padrao)
            return {'viagem': v.id, 'linha': v.linha, 'destino': v.destino, 'de': p['de'], 'para': p['para'], 'sai': int(p['sai']), 'chega': int(p['chega']),
                    'horario': p['zero'] + v.part[a], 'vivo': p['vivo'], 'paragens': b - a, 'coroas': sorted({h.coroas.get(s, '') for s in v.paragens[a:b + 1]} - {''}),
                    'tracado': codificar_metros(simplificar(traco.corte(sitios[a], sitios[b]), .5))}
        return {'agora': int(agora), 'quando': quando, 'valido_ate': h.valido_ate and h.valido_ate.isoformat(),
                'caminhos': [{'partida': int(x['partida']), 'chegada': int(x['chegada']), 'pernas': [perna(p) for p in x['pernas']]} for x in achados]}

    def api_versao(self):
        """Quando mudou o último ficheiro do site. A app compara com a versão que tem aberta e atualiza-se."""
        with os.scandir(PUBLICO) as ficheiros:
            return {'versao': int(max(f.stat().st_mtime for f in ficheiros if f.is_file()))}

    def api_estado(self):
        h, agora = self.horario, time.time()
        return {'horario': h is not None, 'erro_horario': self.erro_horario, 'valido_ate': h and h.valido_ate and h.valido_ate.isoformat(),
                'feed_veiculos': self.vivo.hora_veiculos, 'feed_previsoes': self.vivo.hora_previsoes,
                'veiculos': len(self.vivo.posicoes(agora)), 'agora': int(agora)}

    def api_rede(self):
        return self._guardar('rede', lambda h, _: {
            'versao': h.versao, 'linhas': [[i, n, l] for i, (n, l) in h.linhas.items()],
            'paragens': [[i, n, la, lo, h.linhas_paragem[i], h.destinos_paragem[i]] for i, (n, la, lo) in h.paragens.items()]})

    def api_malha(self):
        return self._guardar('malha', lambda _, rotas: {'linhas': desenhar_malha(rotas)})

    def _veiculos(self, agora):
        h, rotas, desenho = self._tudo()
        self.vivo.atualizar()
        return h, desenho, self.movimento.calcular(h, rotas, desenho, self.vivo, agora)

    def api_veiculos(self):
        self._tudo()
        self.vivo.atualizar()
        agora = time.time()
        h, desenho, lista = self._veiculos(agora)
        return {'agora': round(agora, 1), 'feed': self.vivo.hora_veiculos, 'ao_vivo': agora - self.vivo.hora_veiculos < VALIDADE_PREVISOES,
                'versao': h.versao, 'desenho': desenho, 'veiculos': lista}

    def api_paragem(self, i):
        h = self._tudo()[0]
        if i not in h.paragens:
            return None
        self.vivo.atualizar()
        agora = time.time()
        previsoes = self.vivo.previsoes_validas(agora)
        carros = {x['viagem']: x['id'] for x in self._veiculos(agora)[2]}
        lista, habitual = passagens(h, i, previsoes, int(agora), carros), self.atrasos.habitual(i, agora)
        for x in lista:
            x['desvio'] = (x['linha'], i) in self.desvios.mapa
            if not x['vivo'] and not x['suprimida']:
                x['habitual'] = habitual(h.linhas[x['linha']][0], x['horario'])
        return {'agora': int(agora), 'ao_vivo': agora - self.vivo.hora_previsoes < VALIDADE_PREVISOES,
                'passagens': lista, 'habitual': habitual(None, agora), 'desvio': self.desvios.na_paragem(h, i)}

    def api_atrasos(self, i, q):
        a, dia, linha, paragem = self.atrasos, q.get('dia', ''), q.get('linha') or None, q.get('paragem') or None
        try:
            dia = dt.date.fromisoformat(dia).isoformat() if dia else None
            dias = min(max(int(q.get('dias') or 90), 1), 730)
            hora = int(q['hora']) if q.get('hora') else None
        except ValueError:
            return None
        if i == 'dias':
            return {'agora': int(time.time()), 'dias': a.dias() or []}
        if i == 'dia' and dia:
            return a.dia(dia)
        if i == 'eventos' and dia:
            h, agora = self._tudo()[0], time.time()
            fechadas = [{'paragem': p, **self.desvios.na_paragem(h, p)} for p in sorted({p for _, p in self.desvios.mapa}) if p in h.paragens]
            return {'agora': int(agora), 'dia': dia, 'desvios': fechadas, 'eventos': a.eventos(dia, agora)}
        if i == 'viagens' and dia and (linha or q.get('veiculo')):
            return a.viagens(dia, *(('linha', linha) if linha else ('veiculo', q['veiculo'])))
        if i == 'perfil' and linha and q.get('tipo', '') in ('', *a.TIPOS) and q.get('base', 'distancia') in ('distancia', 'horario', 'calmas'):
            h, rotas, _ = self._tudo()
            viagem = q.get('viagem') if dia else None
            return a.perfil(h, rotas, linha, q.get('sentido'), q.get('base', 'distancia'), hora, q.get('tipo') or None, dias, dia, viagem or None, time.time())
        if i == 'ranking' and dia and q.get('periodo') in a.MINIMO and q.get('grupo') in ('linhas', 'veiculos', 'paragens', 'trocos'):
            h, rotas, _ = self._tudo()
            return a.ranking(h, q['periodo'], dia, q['grupo'], time.time(), rotas)
        if i in ('trocos', 'zona') and q.get('tipo', '') in ('', *a.TIPOS) and re.fullmatch(r'(\d\d?-\d\d?)?', q.get('horas', '')):
            x = [int(n) % 24 for n in q['horas'].split('-')] if q.get('horas') else None
            h, rotas, _ = self._tudo()
            filtros = x and [(x[0] + k) % 24 for k in range((x[1] - x[0]) % 24 or 24)], q.get('tipo') or None, dias, time.time()
            if i == 'trocos':
                return a.trocos(h, rotas, *filtros)
            try:
                poligono = descodificar(q.get('area', ''))
            except (IndexError, ValueError):
                return None
            return a.zona(h, rotas, poligono, *filtros) if 3 <= len(poligono) <= 100 and all(40 < la < 43 and -10 < lo < -7 for la, lo in poligono) else None
        if i == 'filme' and dia:
            h, rotas, _ = self._tudo()
            return a.filme(h, rotas, dia)
        if i == 'qualidade' and dia:
            return a.qualidade(dia, time.time())
        if i == 'media' and q.get('tipo', '') in ('', *a.TIPOS):
            return a.media(linha, paragem, q.get('tipo') or None, dias, time.time())
        return None

    def api_viagem(self, i):
        h, rotas, _ = self._tudo()
        v = h.viagens.get(i)
        if v is None:
            return None
        self.vivo.atualizar()
        agora = time.time()
        p = self.vivo.previsoes_validas(agora).get(i)
        r = prever(v, p, agora) if p else None
        base = r.base if r else inicio_dia(dia_da_viagem(v, None, agora))
        return {'linha': v.linha, 'destino': v.destino, 'vivo': bool(r and r.viva and not r.suprimida), 'suprimida': bool(r and r.suprimida),
                'evento': self.eventos.agora.get(i),
                'agora': int(agora), 'tracado': _tracado(rotas, v),
                'paragens': [{'id': s, 'horario': base + (v.cheg[k] if k else v.part[k]), 'hora': r.horas[k] if r else None,
                              'passou': bool(r and k < r.proxima), 'saltada': bool(r and k in r.saltadas), 'desvio': (v.linha, s) in self.desvios.mapa} for k, s in enumerate(v.paragens)]}

    def api_linha(self, i):
        h, rotas, _ = self._tudo()
        if i not in h.linhas:
            return None
        ativos, saida = h.ativos(hoje_em(time.time())), []
        for d, v in principais(h.por_linha[i]).items():
            hoje = Counter({x.destino: 0 for x in h.por_linha[i] if x.direcao == d})
            hoje.update(x.destino for x in h.por_linha[i] if x.direcao == d and x.servico in ativos)
            saida.append({'destino': v.destino, 'inicio': v.paragens[0], 'hoje': sum(hoje.values()), 'tracado': _tracado(rotas, v), 'paragens': list(v.paragens),
                          'outros': [[x, n] for x, n in hoje.most_common() if x != v.destino]})
        saida.sort(key=lambda s: -s['hoje'])
        hoje = self.atrasos.dia(hoje_em(time.time() - 4 * 3600).isoformat()) or {'linhas': []}
        return {'sentidos': saida, 'atraso_hoje': next((x for x in hoje['linhas'] if x['id'] == h.linhas[i][0]), None)}


def _pedacos(h, rotas, v):
    """O percurso partido onde muda a coroa: [[coroa, traçado]]."""
    t, sitios = rotas.rota(v.padrao)
    coroas, saida, a = [h.coroas.get(p, '') for p in v.paragens], [], 0
    for k in range(1, len(coroas) + 1):
        if k == len(coroas) or coroas[k] != coroas[a]:
            pontos = t.corte(sitios[a], sitios[min(k, len(sitios) - 1)])
            if len(pontos) > 1:
                saida.append([coroas[a], codificar_metros(simplificar(pontos, .5))])
            a = k
    return saida


def _tracado(rotas, v):
    t = rotas.rota(v.padrao)[0]
    return codificar_metros(simplificar(list(zip(t.xs, t.ys)), .5))


# ----------------------------------------------------------------- servidor HTTP

mimetypes.add_type('application/manifest+json', '.webmanifest')
mimetypes.add_type('text/javascript', '.js')
mimetypes.add_type('font/woff2', '.woff2')


class Pedido(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version, sys_version = 'autocarros', ''
    timeout = 30
    app = None
    ficheiros = {}                                       # {caminho: (alteração, comprimido)}

    def do_GET(self):
        try:
            endereco = urlsplit(self.path)
            caminho = unquote(endereco.path)
            if caminho == '/api' or caminho.startswith('/api/'):
                self._api(caminho[5:], dict(parse_qsl(endereco.query[:1000])))
            elif caminho.startswith('/mapa/'):
                self._mapa(caminho[6:])
            else:
                self._ficheiro(caminho)
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            registar('erro em', repr(self.path[:200]), traceback.format_exc())
            try:
                self._json(500, {'erro': 'Erro interno do servidor.'})
            except OSError:
                self.close_connection = True

    do_HEAD = do_GET

    def do_POST(self):
        """Só JSON pequeno e vindo das nossas páginas."""
        try:
            n = int(self.headers.get('Content-Length') or -1)
            if not 0 <= n <= 20000:
                self.close_connection = True
                return self._json(413, {'erro': 'Pedido demasiado grande.'})
            corpo, caminho = self.rfile.read(n), urlsplit(self.path).path
            origem = self.headers.get('Origin')
            if not caminho.startswith('/api/') or not self.headers.get('Content-Type', '').startswith('application/json') \
                    or (origem and urlsplit(origem).netloc != self.headers.get('Host')):
                return self._json(403, {'erro': 'Pedido recusado.'})
            try:
                q = json.loads(corpo)
                if not isinstance(q, dict):
                    raise ValueError('não é um objeto')
                # O Caddy acrescenta o endereço real no fim; o que vier antes pode ser inventado.
                r = self.app.receber(caminho[5:], q, (self.headers.get('X-Forwarded-For') or self.client_address[0]).split(',')[-1].strip())
            except PermissionError:
                return self._json(429, {'erro': 'Já recebemos várias mensagens. Tenta outra vez mais tarde.'})
            except (ValueError, TypeError, AttributeError, KeyError):
                return self._json(400, {'erro': 'Há dados em falta ou errados.'})
            except SemHorario:
                return self._json(503, {'erro': 'O horário da TUB ainda não está disponível. Está a ser carregado.'})
            self._json(200, r) if r is not None else self._json(404, {'erro': 'Endereço desconhecido.'})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception:
            registar('erro em', repr(self.path[:200]), traceback.format_exc())
            try:
                self._json(500, {'erro': 'Erro interno do servidor.'})
            except OSError:
                self.close_connection = True

    def _api(self, caminho, parametros):
        nome, _, i = caminho.partition('/')
        com_id = nome in ('paragem', 'viagem', 'linha', 'atrasos', 'horarios', 'avisos')
        if nome not in ('estado', 'versao', 'caminho', 'rede', 'veiculos', 'malha', 'hoje', 'paragem', 'viagem', 'linha', 'atrasos', 'horarios', 'avisos') or com_id != bool(i):
            return self._json(404, {'erro': 'Endereço desconhecido.'})
        try:
            funcao = getattr(self.app, 'api_' + nome)
            r = funcao(parametros) if nome == 'caminho' else funcao(i, parametros) if nome in ('atrasos', 'horarios', 'avisos') else funcao(i) if com_id else funcao()
        except SemHorario:
            motivo = self.app.erro_horario
            return self._json(503, {'erro': 'O horário da TUB ainda não está disponível' + (f': {motivo}.' if motivo else '. Está a ser carregado.')})
        if r is None:
            return self._json(404, {'erro': 'Não encontrado.'})
        self._json(200, r, 'public, max-age=600' if nome in ('rede', 'malha') else 'no-store')

    def _json(self, codigo, corpo, cache='no-store'):
        if not isinstance(corpo, bytes):
            corpo = json.dumps(corpo, ensure_ascii=False, separators=(',', ':')).encode()
        self._enviar(codigo, corpo, 'application/json; charset=utf-8', cache)

    def _mapa(self, caminho):
        mapa = self.app.mapa
        if caminho == 'local.js':
            return self._enviar(200, mapa.local_js(), 'text/javascript; charset=utf-8', 'no-cache')
        gz = mapa.resposta(caminho)
        if gz is None:
            if caminho.startswith('letras/') and re.fullmatch(r'letras/[\w ]{1,40}/\d{1,5}-\d{1,5}\.pbf', caminho):      # letras raras: só no OpenFreeMap
                self.send_response(302)
                self.send_header('Location', f'{URL_MAPA}/fonts/{quote(caminho[7:])}')
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            return self._enviar(404, b'', 'application/x-protobuf', 'no-store')
        self._enviar(200, gzip.decompress(gz), 'application/x-protobuf', 'public, max-age=604800', gz)

    def _ficheiro(self, caminho):
        if re.fullmatch(r'/[a-z]+', caminho) and os.path.isfile(os.path.join(PUBLICO, caminho[1:] + '.html')):
            caminho += '.html'
        real = os.path.realpath(os.path.join(PUBLICO, caminho.lstrip('/') or 'index.html')) if '\0' not in caminho else ''
        if not real.startswith(os.path.realpath(PUBLICO) + os.sep) or not os.path.isfile(real):
            return self._enviar(404, 'Não encontrado.'.encode(), 'text/plain; charset=utf-8', 'no-store')
        tipo = mimetypes.guess_type(real)[0] or 'application/octet-stream'
        if tipo.startswith('text/') or tipo.endswith(('json', 'javascript')):
            tipo += '; charset=utf-8'
        cache = 'public, max-age=604800' if real.startswith(os.path.join(os.path.realpath(PUBLICO), 'vendor') + os.sep) else 'no-cache'
        with open(real, 'rb') as f:
            corpo = f.read()
        marca, pronto = os.stat(real).st_mtime_ns, None
        if not tipo.startswith(('image/png', 'font/')):
            pronto = self.ficheiros.get(real)
            if not pronto or pronto[0] != marca:
                pronto = self.ficheiros[real] = (marca, gzip.compress(corpo, 6))
        self._enviar(200, corpo, tipo, cache, pronto and pronto[1], compressivel=pronto is not None)

    def _enviar(self, codigo, corpo, tipo, cache, comprimido=None, compressivel=True):
        gz = compressivel and len(corpo) > 1000 and 'gzip' in self.headers.get('Accept-Encoding', '')
        if gz:
            corpo = comprimido or gzip.compress(corpo, 5)
        self.send_response(codigo)
        self.send_header('Content-Type', tipo)
        self.send_header('Content-Length', str(len(corpo)))
        self.send_header('Cache-Control', cache)
        if compressivel:
            self.send_header('Vary', 'Accept-Encoding')
        if gz:
            self.send_header('Content-Encoding', 'gzip')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(corpo)

    def log_message(self, *a):
        pass


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            registar(traceback.format_exc())


def servir():
    app = Pedido.app = App()
    threading.Thread(target=app.fundo, daemon=True).start()
    threading.Thread(target=app.vigiar, daemon=True).start()
    if REGISTO:
        registar('registo de quilómetros ligado')
        threading.Thread(target=app.contar, daemon=True).start()
    with Servidor((HOST, PORT), Pedido) as s:
        registar(f'a servir em http://{HOST}:{PORT}')
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            pass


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
    if '--mensagens' in sys.argv:
        for i, hora, tipo, nome, email, texto in Mensagens(DADOS).listar():
            print(f'#{i}  {dt.datetime.fromtimestamp(hora, LISBOA):%Y-%m-%d %H:%M}  {tipo}  {nome or "(sem nome)"}  {email or "(sem email)"}\n{texto}\n')
        sys.exit(0)
    if '--avisar-me' in sys.argv:
        quando = Avisos(DADOS, SITE).escolher_dono()
        print('Nenhum telemóvel tem os avisos ligados. Liga-os na app e repete.' if quando is None else
              f'As mensagens do formulário passam a avisar o telemóvel que usou a app às {dt.datetime.fromtimestamp(quando, LISBOA):%H:%M de %d/%m}.')
        sys.exit(quando is None)
    for nome in (*RELATORIOS, '--transito', '--qualidade'):
        if nome in sys.argv:
            sys.exit(relatorio(nome, sys.argv[1:]))
    servir()
