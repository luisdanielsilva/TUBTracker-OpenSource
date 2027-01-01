"""Testes sem internet: python3 -m unittest discover tests"""
import datetime as dt
import gzip
import io
import json
import os
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import servidor as s


# ---------------------------------------------------- codificar feeds à mão

def varint(n):
    n &= (1 << 64) - 1
    b = bytearray()
    while n > 127:
        b.append(n & 127 | 128)
        n >>= 7
    b.append(n)
    return bytes(b)


def campo(n, v):
    if isinstance(v, int):
        return varint(n << 3) + varint(v)
    if isinstance(v, float):
        return varint(n << 3 | 5) + struct.pack('<f', v)
    v = v.encode() if isinstance(v, str) else v
    return varint(n << 3 | 2) + varint(len(v)) + v


def feed(hora, *entidades):
    return campo(1, campo(1, '2.0') + campo(3, int(hora))) + b''.join(campo(2, e) for e in entidades)


def previsao(viagem, paragens=(), data='20261230', estado=0, atraso=None):
    """paragens: (seq, {'atraso'|'hora': n} ou None, estado)"""
    b = campo(1, campo(1, viagem) + (campo(3, data) if data else b'') + campo(4, estado))
    for seq, e, st in paragens:
        x = campo(1, seq) + campo(5, st)
        if e:
            x += campo(2, b''.join(campo(1 if k == 'atraso' else 2, v) for k, v in e.items()))
        b += campo(2, x)
    if atraso is not None:
        b += campo(5, atraso)
    return campo(1, viagem) + campo(3, b)


def veiculo(nome, viagem, lat, lon, hora, seq=2, situacao=2):
    v = campo(1, campo(1, viagem) + campo(3, '20261230')) + campo(2, campo(1, float(lat)) + campo(2, float(lon)))
    return campo(1, nome) + campo(4, v + campo(3, seq) + campo(4, situacao) + campo(5, int(hora)) + campo(8, campo(1, nome) + campo(2, nome)))


# ---------------------------------------------------------- um horário pequeno
# Quatro paragens a direito para leste, a 500 m umas das outras.
LAT, LON, PASSO = 41.55, -8.43, 500 / s.MX


def fazer_zip(formas=None, extra_viagens='', extra_horas='', pasta=''):
    stops = 'stop_id,stop_name,stop_lat,stop_lon\n' + ''.join(f'{c},"Rua {c}",{LAT},{LON + i * PASSO}\n' for i, c in enumerate('ABCD'))
    if formas is None:
        formas = [('f', LAT, LON + i * PASSO / 5, i) for i in range(16)]
    f = {'stops.txt': stops,
         'routes.txt': 'route_id,route_short_name,route_long_name\n10,10,DEZ\n2,2,DOIS\n9,9,VAZIA\n',
         'trips.txt': 'trip_id,route_id,service_id,trip_headsign,shape_id\n' 't1,2,util,LESTE,f\nt2,2,util,LESTE,f\n'
                      'noite,2,util,LESTE,f\ndom,10,domingo,LESTE,f\nmaluca,9,util,LESTE,f\n' + extra_viagens,
         'stop_times.txt': 'trip_id,arrival_time,departure_time,stop_id,stop_sequence\n' + ''.join(
             f'{t},{h:02}:{m + 2 * i:02}:00,{h:02}:{m + 2 * i:02}:00,{c},{i + 1}\n' for t, h, m in
             (('t1', 12, 0), ('t2', 12, 30), ('noite', 25, 0), ('dom', 12, 10)) for i, c in enumerate('ABCD')) +
             'maluca,12:00:00,12:00:00,A,1\nmaluca,43:45:00,43:45:00,B,2\n' + extra_horas,
         'shapes.txt': 'shape_id, shape_pt_lat, shape_pt_lon, shape_pt_sequence\n' + ''.join(f'{a},{b},{c},{d}\n' for a, b, c, d in formas),
         'calendar.txt': 'service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n'
                         'util,1,1,1,1,1,0,0,20260101,20271231\ndomingo,0,0,0,0,0,0,1,20260101,20271231\n',
         'calendar_dates.txt': 'service_id,date,exception_type\nutil,20190101,2\n'}
    b = io.BytesIO()
    with zipfile.ZipFile(b, 'w') as z:
        for n, t in f.items():
            z.writestr(pasta + n, ('\ufeff' + t).encode())
    return b.getvalue()


DIA = dt.date(2026, 12, 30)                              # quarta-feira
BASE = s.inicio_dia(DIA)


def as_(h, m=0, seg=0):
    return BASE + h * 3600 + m * 60 + seg


def ler(*entidades, hora=None):
    return s.ler_feed(feed(hora or as_(12), *entidades))[1]


class Leitor(unittest.TestCase):
    def test_atraso_negativo_e_posicao(self):
        hora, p, v = s.ler_feed(feed(1000, previsao('t1', [(2, {'atraso': -90}, 0)]), veiculo('77', 't1', 41.5, -8.4, 990)))
        self.assertEqual(hora, 1000)
        self.assertEqual(p['t1']['paragens'][0]['chegada']['atraso'], -90)
        self.assertAlmostEqual(v[0]['p']['lon'], -8.4, 5)
        self.assertEqual((v[0]['c']['nome'], v[0]['hora']), ('77', 990))

    def test_recusa_html_e_cortes(self):
        for mau in (b'<!DOCTYPE html><html><body>502 Bad Gateway</body></html>', b'', feed(1000, previsao('t1'))[:-3]):
            with self.assertRaises(ValueError):
                s.ler_feed(mau)

    def test_apagados(self):
        self.assertEqual(s.ler_feed(feed(1, campo(2, 1) + previsao('t1')))[1], {})


class Calendario(unittest.TestCase):
    def test_feriados(self):
        self.assertEqual(s.pascoa(2026), dt.date(2026, 4, 5))
        self.assertEqual(s.pascoa(2027), dt.date(2027, 3, 28))
        for d in ((2026, 4, 3), (2026, 4, 5), (2026, 6, 4), (2026, 6, 24), (2027, 1, 1)):
            self.assertTrue(s.feriado(dt.date(*d)), d)
        self.assertFalse(s.feriado(DIA))

    def test_ano_novo_usa_domingo(self):
        h = s.Horario(fazer_zip())
        self.assertEqual(h.ativos(dt.date(2027, 1, 1)), {'domingo'})
        self.assertEqual(h.ativos(DIA), {'util'})

    def test_excecao_no_feriado_manda(self):
        h = s.Horario(fazer_zip())
        h.excecoes[dt.date(2027, 1, 1)] = {'util': False, 'domingo': True}
        self.assertEqual(h.ativos(dt.date(2027, 1, 1)), {'domingo'})

    def test_mudanca_da_hora(self):
        self.assertEqual(s.inicio_dia(dt.date(2026, 3, 29)), int(dt.datetime(2026, 3, 28, 23, tzinfo=s.LISBOA).timestamp()))


class Passagens(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = s.Horario(fazer_zip(pasta='gtfs/'))

    def ver(self, paragem, agora, previsoes=None):
        return s.passagens(self.h, paragem, previsoes or {}, agora)

    def test_horario(self):
        self.assertEqual(list(self.h.linhas), ['2', '10'])       # por número, sem a linha só com horas impossíveis
        self.assertEqual(self.h.ignoradas, 1)
        r = self.ver('B', as_(11, 55))
        self.assertEqual([(x['viagem'], x['hora'], x['vivo']) for x in r], [('t1', as_(12, 2), False), ('t2', as_(12, 32), False)])

    def test_ultima_paragem_nao_tem_passagens(self):
        self.assertEqual(self.ver('D', as_(11, 55)), [])

    def test_atrasado_continua_na_lista(self):
        p = ler(previsao('t1', [(2, {'hora': as_(12, 12)}, 0)]))
        r = self.ver('B', as_(12, 10), p)[0]
        self.assertEqual((r['viagem'], r['hora'], r['horario'], r['vivo']), ('t1', as_(12, 12), as_(12, 2), True))
        self.assertEqual(self.ver('C', as_(12, 10), p)[0]['hora'], as_(12, 14))    # leva o atraso para a frente
        self.assertNotIn('t1', [x['viagem'] for x in self.ver('A', as_(11, 59), p)])
        r = s.prever(self.h.viagens['t1'], p['t1'], as_(12, 10))
        self.assertEqual((r.proxima, r.horas[0], r.atrasos[1:]), (1, None, [600, 600, 600]))

    def test_suprimida_e_saltada(self):
        r = self.ver('B', as_(11, 55), ler(previsao('t1', estado=3)))[0]
        self.assertTrue(r['suprimida'] and not r['vivo'])
        p = ler(previsao('t1', [(1, {'atraso': 60}, 0), (2, None, 1)]))
        self.assertTrue(self.ver('B', as_(11, 55), p)[0]['suprimida'])
        self.assertEqual(self.ver('C', as_(11, 55), p)[0]['hora'], as_(12, 5))

    def test_atraso_so_da_viagem(self):
        self.assertEqual(self.ver('C', as_(11, 55), ler(previsao('t1', atraso=120)))[0]['hora'], as_(12, 6))
        self.assertFalse(self.ver('C', as_(11, 55), ler(previsao('t1')))[0]['vivo'])

    def test_feed_velho_nao_conta(self):
        v = s.Vivo()
        v.previsoes, v.hora_previsoes = ler(previsao('t1', atraso=60)), as_(12)
        self.assertTrue(v.previsoes_validas(as_(12, 4)))
        self.assertFalse(v.previsoes_validas(as_(12, 6)))

    def test_depois_da_meia_noite(self):
        agora = as_(25, 1)                               # 01:01 de quinta, viagem de quarta
        r = self.ver('B', agora)[0]
        self.assertEqual((r['viagem'], r['hora']), ('noite', as_(25, 2)))
        p = ler(previsao('noite', [(2, {'atraso': 60}, 0)], data=None), hora=agora)
        r = self.ver('B', agora, p)
        self.assertEqual((r[0]['hora'], r[0]['vivo']), (as_(25, 3), True))
        self.assertEqual(s.prever(self.h.viagens['noite'], p['noite'], agora).dia, DIA)


class Geometria(unittest.TestCase):
    def test_rua_nos_dois_sentidos(self):
        # Vai 1000 m para leste e volta pela mesma rua: B é servida à ida e à volta.
        t = s.Traco([(0, 0), (1000, 0), (1000, 6), (0, 6)])
        r = s.corresponder(t, [(0, -5), (500, -5), (1000, 0), (500, 10), (0, 10)])
        self.assertEqual([round(x, -1) for x in r], [0, 500, 1000, 1510, 2010])

    def test_paragem_longe_fica_de_fora(self):
        self.assertEqual(s.corresponder(s.Traco([(0, 0), (1000, 0)]), [(0, 0), (500, 300), (900, 0)]), [0, None, 900])

    def test_polilinha(self):
        p = [(41.55, -8.43), (41.55123, -8.42999), (41.5, -8.5)]
        self.assertEqual(s.descodificar(s.codificar(p)), p)
        self.assertEqual(s.codificar([(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]), '_p~iF~ps|U_ulLnnqC_mqNvxq`@')


def resposta_osrm(url, fator=1.0, longe=5.0, codigo='Ok'):
    """Imita o OSRM: cada troço faz um desvio pelo meio."""
    p = [tuple(map(float, x.split(','))) for x in url.split('/driving/')[1].split('?')[0].split(';')]
    pernas = []
    for (a, b), (c, d) in zip(p, p[1:]):
        meio = [(a + c) / 2, (b + d) / 2 + .0002]
        reto = s._reta((b, a), (d, c))
        pernas.append({'distance': reto * fator, 'steps': [{'geometry': {'coordinates': [[a, b], meio]}}, {'geometry': {'coordinates': [meio, [c, d]]}}]})
    return json.dumps({'code': codigo, 'routes': [{'legs': pernas}], 'waypoints': [{'distance': longe}] * len(p)}).encode()


class PercursosOSRM(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.caminho = os.path.join(self.pasta.name, 'estradas.json')
        self.h = s.Horario(fazer_zip(formas=[]))
        self.padrao = self.h.viagens['t1'].padrao
        m = mock.patch.object(s.Estradas, 'ESPERA', 0)
        m.start()
        self.addCleanup(m.stop)

    def estradas(self, **k):
        self.pedidos = []
        return s.Estradas(self.caminho, lambda url, *_: self.pedidos.append(url) or resposta_osrm(url, **k))

    def test_usa_guarda_e_nao_repete(self):
        e = self.estradas()
        r = s.Rotas(self.h, e)
        self.assertEqual(r._peca(self.padrao, 0)[0], 'reta')
        self.assertEqual(e.pedir(r.pares_em_falta()), 3)
        self.assertEqual(len(self.pedidos), 1)
        r = s.Rotas(self.h, e)
        self.assertEqual([r._peca(self.padrao, k)[0] for k in range(3)], ['osrm'] * 3)
        self.assertGreater(max(r.rota(self.padrao)[0].ys) - min(r.rota(self.padrao)[0].ys), 15)
        e = self.estradas()                              # noutro arranque, vem tudo do disco
        self.assertEqual((e.pedir(r.pares_em_falta()), self.pedidos), (0, []))

    def test_desvio_absurdo_recusado(self):
        for k in ({'fator': 5.0}, {'longe': 90.0}):
            e = self.estradas(**k)
            e.trocos = {}
            e.pedir(s.Rotas(self.h, e).pares_em_falta())
            self.assertEqual(s.Rotas(self.h, e)._peca(self.padrao, 0)[0], 'reta')

    def test_reta_comprida_da_tub(self):
        h = s.Horario(fazer_zip(formas=[('f', LAT, LON, 0), ('f', LAT, LON + 3 * PASSO, 1)]))
        for fator, curva in ((1.1, True), (1.5, False)):
            e = self.estradas(fator=fator)
            e.trocos = {}
            e.pedir(s.Rotas(h, e).trocos_compridos())
            ys = s.Rotas(h, e).rota(h.viagens['t1'].padrao)[0].ys
            self.assertEqual(max(ys) - min(ys) > 15, curva)

    def test_desiste_apos_tres_falhas(self):
        vezes = []

        def falha(url, *_):
            vezes.append(url)
            raise urllib.error.URLError('sem rede')
        e = s.Estradas(self.caminho, falha)
        with mock.patch.object(s, 'registar'):
            self.assertEqual(e.pedir(['0,0;1,1']), 0)
        self.assertEqual(len(vezes), 3)


class Movimento(unittest.TestCase):
    def setUp(self):
        self.h = s.Horario(fazer_zip())
        self.rotas = s.Rotas(self.h, s.Estradas('/nao/existe.json'))
        self.m, self.vivo = s.Movimento(), s.Vivo()

    def leitura(self, metros, hora, desvio=0):
        dados = feed(hora, veiculo('77', 't1', LAT + desvio / s.MY, LON + metros / s.MX, hora))
        _, _, self.vivo.veiculos = s.ler_feed(dados)
        self.vivo.hora_veiculos = hora
        return self.m.calcular(self.h, self.rotas, 1, self.vivo, hora)[0]

    def test_formula(self):
        ritmo = 500 / 120
        a = self.leitura(200, as_(12, 1))
        self.assertAlmostEqual(a['vel'], .6 * ritmo, 1)
        self.assertAlmostEqual(a['pos'], 200, delta=2)
        b = self.leitura(500, as_(12, 1, 30))
        self.assertAlmostEqual(b['vel'], .6 * 10 + .2 * ritmo, 1)
        self.assertIs(self.leitura(500, as_(12, 1, 30)), b)
        # Só mudam as previsões: a posição é a mesma leitura e a velocidade não pode cair.
        self.vivo.hora_previsoes = as_(12, 1, 40)
        self.assertEqual(self.m.calcular(self.h, self.rotas, 1, self.vivo, as_(12, 1, 40))[0]['vel'], b['vel'])
        c = self.leitura(400, as_(12, 2))                # recuou: nunca dá velocidade negativa
        self.assertGreaterEqual(c['vel'], 0)

    def test_fora_da_rota(self):
        self.assertNotIn('rota', self.leitura(500, as_(12, 1), desvio=1000))

    def test_recomeca_com_novo_desenho(self):
        self.leitura(200, as_(12, 1))
        self.leitura(500, as_(12, 1, 30))
        v = self.m.calcular(self.h, self.rotas, 2, self.vivo, as_(12, 1, 30))[0]['vel']
        self.assertAlmostEqual(v, .6 * 500 / 120, 1)


class Quilometros(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.addCleanup(self.pasta.cleanup)
        self.h = s.Horario(fazer_zip())
        self.rotas = s.Rotas(self.h, s.Estradas('/nao/existe.json'))
        self.abrir()

    def abrir(self):
        self.r = s.Registo(os.path.join(self.pasta.name, 'registo.db'))
        self.addCleanup(self.r.bd.close)

    def ler(self, viagem, metros, hora, desvio=0, seq=1, situacao=2):
        v = s.ler_feed(feed(hora, veiculo('77', viagem, LAT + desvio / s.MY, LON + metros / s.MX, hora, seq, situacao)))[2]
        self.r.receber(self.h, self.rotas, v, hora)
        return self.r.dias['2026-12-30']['77', viagem]

    def ver(self, sql):
        return [tuple(x) for x in self.r.bd.execute(sql)]

    def test_viagem_e_resumo(self):
        for k, m in enumerate((0, 300, 300, 290, 700, 1100, 1500)):      # parado e a tremer pelo meio
            r = self.ler('t1', m, as_(12, 0, 40 * k))
            self.ler('t1', m, as_(12, 0, 40 * k))        # repetida
        self.assertAlmostEqual(r['m_rota'], 1500, delta=3)
        self.assertEqual((r['m_estimados'], r['leituras'], r['s_andar']), (0, 7, 160))
        p = self.ver('SELECT paragem, hora FROM passagens ORDER BY ordem')
        self.assertEqual([x[0] for x in p], list('ABCD'))
        self.assertAlmostEqual(p[1][1], as_(12, 0, 140), delta=2)
        self.assertEqual(self.ver('SELECT count(*) FROM leituras'), [(7,)])
        r = self.ler('t2', 0, as_(12, 14))               # o mesmo autocarro noutra viagem, 10 min depois
        self.assertAlmostEqual(r['m_antes'], 1500, delta=3)
        self.assertEqual(r['s_antes'], 600)
        saida = io.StringIO()
        with mock.patch.object(s, 'DADOS', self.pasta.name), mock.patch('sys.stdout', saida):
            for nome in s.RELATORIOS:
                self.assertEqual(s.relatorio(nome, ['2026-12-30', '--csv']), 0)
        self.assertIn('\n77;1,5;0,0;2;', saida.getvalue().replace('\r', ''))

    def test_tempo_parado(self):
        self.ler('t1', 0, as_(12))
        self.ler('t1', 495, as_(12, 1), seq=2, situacao=1)       # ainda não passou o ponto exato da paragem
        self.ler('t1', 498, as_(12, 2), seq=2, situacao=1)
        self.ler('t1', 900, as_(12, 3), seq=3)
        self.assertEqual(self.ver("SELECT hora, s_parado FROM passagens WHERE paragem = 'B'"), [(as_(12, 1), 120)])
        self.ler('t1', 1200, as_(12, 4), seq=2, situacao=1)      # diz-se parado, mas está a 700 m da paragem
        self.assertEqual(self.ver('SELECT sum(s_parado) FROM passagens'), [(120,)])

    def test_atrasos(self):
        for dia in range(2):                             # t1 e t2 a 5 m/s: chegam às paragens antes da hora
            for v, m0 in (('t1', 0), ('t2', 30)):
                for k in range(9):
                    self.ler(v, min(200 * k, 1500), as_(12, m0, 40 * k + 300))      # mas com 5 minutos de atraso
        bd = os.path.join(self.pasta.name, 'registo.db')
        a = s.Atrasos(bd)
        d = a.dia('2026-12-30')
        self.assertEqual((d['geral'], d['tipo']), ({'n': 6, 'media': 267, 'pontuais': 0.0, 'viagens': 2}, 'dia útil'))
        self.assertEqual({x['id'] for x in d['paragens']}, set('BCD'))       # a primeira paragem não conta
        self.assertEqual([(x['id'], x['n'], x['viagens']) for x in d['linhas'] + d['horas'] + d['veiculos']], [('2', 6, 2), (12, 6, 2), ('77', 6, 2)])
        v = a.viagens('2026-12-30', 'linha', '2')['viagens']
        self.assertEqual((len(v), v[0]['paragens'][1][:2], v[0]['media']), (2, ['B', as_(12, 2)], 267))
        self.assertAlmostEqual(v[0]['paragens'][1][2], as_(12, 2) + 280, delta=2)
        antes = a.media('2', None, None, 90, as_(20))
        self.assertAlmostEqual(a.media('2', 'B', 'util', 90, as_(20))['geral']['media'], 280, delta=2)
        self.assertEqual(a.media('2', 'B', 'sabado', 90, as_(20))['geral']['n'], 0)
        self.r.resumir(as_(24 + 5))                      # às 5 h o dia ainda não está fechado
        self.assertEqual(self.ver('SELECT count(*) FROM resumo_dias'), [(0,)])
        self.r.resumir(as_(24 + 7))
        self.assertEqual(self.ver('SELECT dia, linha, hora, n FROM resumo_dias'), [('2026-12-30', '2', 12, 6)])
        self.assertEqual(s.Atrasos(bd).media('2', None, None, 90, as_(20)), antes)       # igual com ou sem resumo
        self.assertEqual(s.Atrasos(bd).dias()[0]['n'], 6)
        self.assertIsNone(a.habitual('B', as_(20))('2', as_(12)))            # 2 passagens é pouco para dizer "costuma"
        with self.r.bd:
            self.r.bd.execute("UPDATE passagens SET paragem = 'B' WHERE ordem > 0")
        x = s.Atrasos(bd).habitual('B', as_(20))
        self.assertEqual(x('2', as_(13)), {'atraso': 267, 'n': 6, 'a_esta_hora': True})
        self.assertIsNone(x('2', as_(17)))
        self.assertIsNone(s.Atrasos('/nao/existe').dias())

    def test_qualidade(self):
        for hora, m in ((0, 0), (60, 300), (120, 600), (420, 1100), (480, 1500)):          # 5 minutos sem sinal antes de C
            self.ler('t1', m, as_(12, 0, hora))
        self.assertEqual(self.ver('SELECT paragem, falha FROM passagens ORDER BY ordem'), [('A', 0), ('B', 60), ('C', 300), ('D', 60)])
        self.ler('t2', 520, as_(12, 30))
        self.ler('t2', 495, as_(12, 31), seq=1, situacao=1)       # diz-se parado em A, a 495 m
        self.assertEqual(self.ver("SELECT count(*) FROM passagens p JOIN viagens v ON v.id = p.id_viagem WHERE viagem = 't2' AND p.paragem = 'A'"), [(0,)])
        a = s.Atrasos(os.path.join(self.pasta.name, 'registo.db'))
        self.assertEqual(a.dia('2026-12-30')['geral']['n'], 3)    # B e D de t1, B de t2: C não entra
        self.assertEqual([x[4] for x in a.viagens('2026-12-30', 'linha', '2')['viagens'][0]['paragens']], [1, 1, 0, 1])
        previstas = self.ver("SELECT viagem, linha, partida FROM previstas WHERE dia = '2026-12-30'")
        self.assertIn(('t1', '2', as_(12)), previstas)
        q = a.qualidade('2026-12-30', as_(23))
        l = next(x for x in q['linhas'] if x['id'] == '2')
        depois = sum(x[1] == '2' and as_(12) <= x[2] <= as_(23) for x in previstas)
        self.assertEqual((l['previstas'], l['vistas'], l['completas'], l['exatas']), (depois, 2, 0, .75))
        self.assertEqual(self.ver("SELECT count(*) FROM previstas WHERE dia = '2026-12-29'"), [(0,)])
        # sem viagem conhecida: guarda-se a posição, mas não a de quem está parado
        for k, m in enumerate((0, 5, 400)):
            t = as_(14, k)
            v = s.ler_feed(feed(t, veiculo('99', 'desconhecida', LAT, LON + m / s.MX, t, 1, 2)))[2]
            self.r.receber(self.h, self.rotas, v, t)
        self.assertEqual(self.ver('SELECT veiculo, hora, viagem FROM sem_viagem'), [('99', as_(14), 'desconhecida'), ('99', as_(14, 2), 'desconhecida')])
        # uma base de dados antiga fica com a mesma qualidade
        antes = self.ver('SELECT id_viagem, ordem, falha FROM passagens ORDER BY 1, 2')
        with self.r.bd:
            self.r.bd.execute('ALTER TABLE passagens DROP COLUMN falha')
        self.r.bd.close()
        self.abrir()
        self.r.receber(self.h, self.rotas, [], as_(15))
        self.assertEqual(self.ver('SELECT id_viagem, ordem, falha FROM passagens ORDER BY 1, 2'), antes)

    def test_dia_com_o_horario_de_outro_tipo(self):
        extra = ''.join(f'd{k},2,domingo,LESTE,f\n' for k in range(25))
        horas = ''.join(f'd{k},{h:02}:{2 * i:02}:00,{h:02}:{2 * i:02}:00,{c},{i + 1}\n' for k in range(25) for h in (10,) for i, c in enumerate('ABCD'))
        self.h = s.Horario(fazer_zip(extra_viagens=extra, extra_horas=horas))
        self.rotas = s.Rotas(self.h, s.Estradas('/nao/existe.json'))
        self.addCleanup(s.TIPOS_DIA.clear)
        quarta = dt.date(2026, 12, 30)
        for k in range(25):                              # quarta-feira, mas só circulam as viagens de domingo
            with mock.patch.object(s, 'registar'):
                self.ler(f'd{k}', 0, as_(10, 0, k))
            if k == 0:
                self.assertEqual(s.tipo_dia(quarta), 'dia útil')
                self.assertIn(('t1',), self.ver("SELECT viagem FROM previstas"))
        with mock.patch.object(s, 'registar'):
            self.ler('d0', 300, as_(10, 40))
        self.assertEqual((s.tipo_dia(quarta), s.tipo_calendario(quarta), s.tipo_dia(quarta + dt.timedelta(1))), ('domingo/feriado', 'dia útil', 'dia útil'))
        self.assertEqual(self.h.ativos(quarta), frozenset({'domingo'}))      # o mapa também passa a mostrar as horas certas
        previstas = {x[0] for x in self.ver("SELECT viagem FROM previstas WHERE dia = '2026-12-30'")}
        self.assertTrue('d3' in previstas and 't1' not in previstas)
        a = s.Atrasos(os.path.join(self.pasta.name, 'registo.db'))       # lê outra vez o ficheiro
        d = a.dia('2026-12-30')
        self.assertEqual((d['tipo'], d['trocado']), ('domingo/feriado', True))
        self.abrir()                                     # depois de reiniciar fica tudo igual
        self.r.receber(self.h, self.rotas, [], as_(11))
        self.assertEqual({x[0] for x in self.ver("SELECT viagem FROM previstas WHERE dia = '2026-12-30'")}, previstas)

    def test_zona_desenhada(self):
        for v, m0 in (('t1', 0), ('t2', 30)):
            for k in range(6):                           # 5 m/s
                self.ler(v, 300 * k, as_(12, m0 + k))
        a = s.Atrasos(os.path.join(self.pasta.name, 'registo.db'))

        def ver(x0, x1, horas=None):
            lo = [LON + x / s.MX for x in (x0, x1, x1, x0)]
            return a.zona(self.h, self.rotas, list(zip((LAT - .001, LAT - .001, LAT + .001, LAT + .001), lo)), horas, None, 30, as_(20))
        r = ver(450, 1050)                               # B e C, e o troço entre elas
        self.assertEqual((r['trocos'], r['paragens'], r['geral']['medicoes'], r['geral']['kmh'], r['geral']['n'], [x['id'] for x in r['horas']]), (1, 2, 2, 18.0, 4, [12]))
        self.assertEqual(ver(450, 1100)['geral'], r['geral'])
        self.assertEqual(ver(450, 1260)['trocos'], 2)    # já apanha metade de C-D
        self.assertEqual(ver(450, 1050, [13])['geral'], {'medicoes': 0, 'kmh': None, 'n': 0, 'media': None, 'pontuais': None})
        r = ver(5000, 6000)
        self.assertEqual((r['trocos'], r['paragens'], r['horas'], r['piores']), (0, 0, [], []))

    def test_filme_de_um_dia(self):
        for k, m in ((0, 0), (1, 300), (2, 600), (12, 1050), (13, 1500)):        # 10 minutos sem sinal a meio
            self.ler('t1', m, as_(12, k))
        r = s.Atrasos(os.path.join(self.pasta.name, 'registo.db')).filme(self.h, self.rotas, '2026-12-30')

        def ler(c, n):
            saida, i, a = [], 0, [0] * n
            while i < len(c):
                for k in range(n):
                    v = d = 0
                    while True:
                        b = ord(c[i]) - 63
                        i, v, d = i + 1, v | (b & 31) << d, d + 5
                        if b < 32:
                            break
                    a[k] += ~(v >> 1) if v & 1 else v >> 1
                saida.append(tuple(a))
            return saida
        v, = r['viagens']
        a, b = [ler(p, 3) for p in v['pedacos']]
        self.assertEqual((v['linha'], v['veiculo'], a[0][0], a[-1][0], b[0][0], b[-1][0]), ('2', '77', 43200, 43320, 43920, 43980))
        self.assertAlmostEqual((a[-1][2] / 1e5 - LON) * s.MX, 600, delta=3)
        self.assertEqual([t for t, _ in ler(v['atrasos'], 2)], [43300, 43980])   # B e D; C ficou no buraco

    def test_trocos_lentos(self):
        with self.r.bd:
            for k in range(12):                          # 6 de tarde e 6 à noite: B-C demora 5 min de tarde e 1 à noite; C-D sempre 1
                i, t = k + 1, as_(17 if k < 6 else 22, k)
                self.r.bd.execute("INSERT INTO viagens VALUES (?, '2026-12-30', ?, 't1', '2', 'LESTE', ?, ?, 1, 0, 0, 0, 0, 0, 0, 4, 0, 0, 0, 0, 0, 0)", (i, str(k), t, t))
                bc = 300 if k < 6 else 60
                self.r.bd.executemany('INSERT INTO passagens (id_viagem, ordem, paragem, hora, s_parado, falha) VALUES (?, ?, ?, ?, 0, ?)',
                                      [(i, 1, 'B', t, 60), (i, 2, 'C', t + bc, 60), (i, 3, 'D', t + bc + 60, 60 if k else 500)])
        a = s.Atrasos(os.path.join(self.pasta.name, 'registo.db'))
        r = a.trocos(self.h, self.rotas, range(16, 20), 'util', 30, as_(23))
        self.assertEqual([(x['de'], x['para'], x['metros'], x['n'], x['tempo'], x['perda'], x['total'], x['noite'], '2' in x['linhas']) for x in r['trocos']],
                         [('B', 'C', 500, 6, 300, 240, 24.0, True, True), ('C', 'D', 500, 5, 60, 0, 0.0, True, True)])
        self.assertEqual(a.trocos(self.h, self.rotas, None, 'sabado', 30, as_(23))['trocos'], [])
        r = a.ranking(self.h, 'dia', '2026-12-30', 'trocos', as_(23), self.rotas)            # o dia todo: 6 a 5 min e 6 a 1, contra 1 à noite
        self.assertEqual([(x['de'], x['para'], x['n'], x['perda'], x['total']) for x in r['lista']], [('B', 'C', 12, 120, 24.0)])
        self.assertEqual(a.ranking(self.h, 'dia', '2026-12-29', 'trocos', as_(23), self.rotas)['lista'], [])

    def test_ranking(self):
        with self.r.bd:
            def viagem(dia, veiculo, linha, destino, atraso, vistas=3):
                i = self.r.bd.execute("""INSERT INTO viagens (dia, veiculo, viagem, linha, destino, inicio, fim, leituras, m_rota, m_estimados, m_previstos, s_andar, m_antes, s_antes, n_paragens)
                    VALUES (?, ?, ?, ?, ?, 0, 0, 1, 0, 0, 0, 0, 0, 0, 4)""", (dia, veiculo, f'v{self.r.bd.total_changes}', linha, destino)).lastrowid
                self.r.bd.executemany('INSERT INTO passagens (id_viagem, ordem, paragem, hora, s_parado, previsto, falha) VALUES (?, ?, ?, ?, 0, ?, 60)', [(i, k, 'ABCD'[k], 100000 + atraso, 100000) for k in range(1, vistas + 1)])
            for k in range(12):                          # segunda 28 e terça 29: a linha 2 sempre 10 min tarde, a 9 quase sempre a horas
                viagem(f'2026-12-{28 + k % 2}', '77', '2', 'LESTE', 600)
                viagem(f'2026-12-{28 + k % 2}', '88', '9', 'X', 3500 if k < 2 else 0)
            viagem('2026-12-28', '99', '2', 'LESTE', 4500)            # mais de uma hora também conta
            viagem('2026-12-28', '99', '2', 'LESTE', 9000)            # mais de duas é engano
            viagem('2026-12-28', '77', '9', 'X', 3000, vistas=1)      # vista só em parte
            viagem('2026-12-27', '77', '9', 'X', 3000)                # domingo: é da semana anterior
        a = s.Atrasos(os.path.join(self.pasta.name, 'registo.db'))
        r = a.ranking(self.h, 'semana', '2026-12-30', 'linhas', as_(20))
        self.assertEqual((r['inicio'], r['fim'], r['viagens'], r['dias'], r['fora']), ('2026-12-28', '2027-01-03', 25, 2, 0))
        self.assertEqual([(x['id'], x['destino'], x['viagens'], x['tipico'], x['tarde'], x['dias_tarde'], x['dias']) for x in r['lista']],
                         [('2', 'LESTE', 13, 600, 1.0, 2, 2), ('9', 'X', 12, 0, 0.167, 0, 2)])
        r = a.ranking(self.h, 'semana', '2026-12-30', 'veiculos', as_(20))
        self.assertEqual(([(x['id'], x['linhas'], x['face']) for x in r['lista']], r['fora']), ([('77', ['2'], 0), ('88', ['9'], 0)], 1))
        self.assertEqual([a.ranking(self.h, 'mes', x, 'linhas', as_(20))[k] for x, k in (('2026-12-30', 'inicio'), ('2026-12-30', 'fim'), ('2027-02-10', 'fim'))], ['2026-12-01', '2026-12-31', '2027-02-28'])
        self.assertEqual(a.ranking(self.h, 'dia', '2026-12-28', 'linhas', as_(20))['viagens'], 13)
        r = a.ranking(self.h, 'semana', '2026-12-30', 'linhas', as_(20))
        self.assertEqual([x['pontuais'] for x in r['lista']], [0, .833])
        r = a.ranking(self.h, 'dia', '2026-12-28', 'paragens', as_(20))      # B, C e D: 6 a 10 min, 1 a 75 min, 5 à hora, 1 a 58 min; em B mais uma
        self.assertEqual([(x['id'], x['viagens'], x['tipico'], x['dias_tarde']) for x in r['lista']], [('B', 14, 600, 1), ('C', 13, 600, 1), ('D', 13, 600, 1)])

    def test_onde_se_perde_tempo(self):
        # Horário: 2 min por troço de 500 m. O autocarro sai 1 min tarde, faz B-C em 4 min e C-D em 1 min.
        for q, m in ((60, 0), (180, 500), (300, 750), (420, 1000), (480, 1500)):
            self.ler('t1', m, as_(12, 0, q))
        a = s.Atrasos(os.path.join(self.pasta.name, 'registo.db'))

        def ver(base='distancia', hora=None, viagem=None, tipo=None):
            return a.perfil(self.h, self.rotas, '2', None, base, hora, tipo, 90, '2026-12-30' if viagem else None, viagem, as_(20))
        for r in (ver(), ver('horario'), ver('calmas'), ver(hora=12), ver(viagem='t1')):
            self.assertEqual((r['sentidos'][0]['destino'], r['viagens'], r['iguais'], r['ha_calmas'], r['base'] != 'calmas'), ('LESTE', 1, True, False, True))
            for x, certo in zip(r['paragens'], ((None, None), (60, None), (180, 120), (120, -60))):
                for v, c in zip((x['atraso'], x['delta']), certo):
                    self.assertTrue(v == c or abs(v - c) <= 2, (x, certo))
        self.ler('t2', 900, as_(12, 40))                 # vista só a meio: não entra nas médias
        self.ler('t2', 1100, as_(12, 40, 40))
        a.guardado = {}
        self.assertEqual((ver()['viagens'], ver(viagem='t2')['viagens']), (1, 1))
        self.assertEqual((ver(hora=13)['viagens'], ver(tipo='sabado')['viagens']), (0, 0))
        self.assertIsNone(a.perfil(self.h, self.rotas, 'zz', None, 'horario', None, None, 90, None, None, as_(20)))

    def test_viagens_curtas_ficam_no_mesmo_sentido(self):
        z = fazer_zip(extra_viagens='curta,2,util,RUA C,f\n', extra_horas='curta,13:00:00,13:00:00,B,1\ncurta,13:02:00,13:02:00,C,2\ncurta,13:04:00,13:04:00,D,3\n')
        saida = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(z)) as a, zipfile.ZipFile(saida, 'w') as b:
            for n in a.namelist():
                x = a.read(n).decode('utf-8-sig')
                if n == 'trips.txt':
                    x = '\n'.join(l + (',direction_id' if k == 0 else ',0') for k, l in enumerate(x.strip().split('\n')))
                b.writestr(n, x)
        self.h = s.Horario(saida.getvalue())
        self.rotas = s.Rotas(self.h, s.Estradas('/nao/existe.json'))
        app = s.App(lambda *_: b'', self.pasta.name)     # no mapa, a mesma regra: um só sentido, com o outro destino em nota
        app.horario, app.rotas = self.h, self.rotas
        x = app.api_linha('2')['sentidos']
        self.assertEqual([(y['destino'], y['inicio'], y['paragens'], [d for d, _ in y['outros']]) for y in x], [('LESTE', 'A', list('ABCD'), ['RUA C'])])
        for k, m in enumerate((0, 500, 1000, 1500)):
            self.ler('t1', m, as_(12, 2 * k))
        for k, m in enumerate((500, 1000, 1500)):        # a curta perde 1 min entre C e D
            if k == 2:
                self.ler('curta', 1250, as_(13, 3, 30))
            self.ler('curta', m, as_(13, 2 * k + (k == 2)))
        r = s.Atrasos(os.path.join(self.pasta.name, 'registo.db')).perfil(self.h, self.rotas, '2', None, 'distancia', None, None, 90, None, None, as_(20))
        self.assertEqual(([(x['id'], x['destino'], x['inicio']) for x in r['sentidos']], r['viagens'], r['inteiras']), ([('0', 'LESTE', 'A')], 2, 1))
        self.assertEqual([x['n_delta'] for x in r['paragens']], [0, 0, 1, 2])
        self.assertAlmostEqual(r['paragens'][3]['delta'], 30, delta=2)       # média das duas
        self.assertAlmostEqual(r['paragens'][3]['atraso'], 0, delta=2)       # a curva é só da inteira

    def test_base_de_dados_antiga_ganha_a_hora_prevista(self):
        self.ler('t1', 0, as_(12))
        self.ler('t1', 700, as_(12, 1, 30))
        self.r.bd.execute('ALTER TABLE passagens DROP COLUMN previsto')
        self.r.bd.close()
        self.abrir()
        self.ler('t1', 1200, as_(12, 3))
        self.assertEqual(self.ver('SELECT paragem, previsto FROM passagens ORDER BY ordem'), [('A', as_(12)), ('B', as_(12, 2)), ('C', as_(12, 4))])

    def test_velocidade_num_troco(self):
        a, b = (LAT, LON + 600 / s.MX), (LAT, LON + 1100 / s.MX)
        with mock.patch.object(s, 'TROCOS', {}):
            for k in range(8):                           # viagem guardada antes de o troço existir: 5 m/s
                self.ler('t1', 200 * k, as_(12, 0, 40 * k))
        saida = io.StringIO()
        with mock.patch.object(s, 'TROCOS', {'Rua X': [('leste', a, b), ('oeste', b, a)]}), mock.patch.object(s, 'DADOS', self.pasta.name):
            self.abrir()
            for k in range(4):                           # 10 m/s
                self.ler('t2', 400 * k, as_(12, 30, 40 * k))
            t = self.ver('SELECT sentido, round(fim - inicio), round(metros) FROM travessias ORDER BY id_viagem')
            self.assertEqual(t, [('leste', 100, 500), ('leste', 50, 500)])
            with mock.patch('sys.stdout', saida):
                self.assertEqual(s.relatorio('--transito', []), 0)
        self.assertRegex(saida.getvalue(), r'Rua X +leste +dia útil +12h +24.0 +1.2 +2 +ainda não se sabe +poucas viagens')
        self.assertIsNone(s.travessia([(0, 0), (300, 700)], 100, 600, 180))      # sem sinal pelo meio

    def test_fora_da_rota_e_falha_de_sinal_sao_estimados(self):
        self.ler('t1', 0, as_(12))
        self.ler('t1', 200, as_(12, 0, 40), desvio=200)
        self.ler('t1', 400, as_(12, 1, 20))
        r = self.ler('t1', 900, as_(12, 6))
        self.assertEqual(r['m_rota'], 0)
        self.assertAlmostEqual(r['m_estimados'], 2 * 282.8 + 500, delta=5)
        self.ler('t1', 900, as_(12, 6, 40), desvio=9000)         # salto impossível não conta
        self.assertAlmostEqual(r['m_estimados'], 2 * 282.8 + 500, delta=5)

    def test_continua_depois_de_reiniciar(self):
        self.ler('t1', 0, as_(12))
        self.ler('t1', 400, as_(12, 0, 40))
        self.abrir()
        self.assertAlmostEqual(self.ler('t1', 800, as_(12, 1, 20))['m_rota'], 800, delta=3)
        self.assertEqual(self.ver('SELECT count(*), round(sum(m_rota), -1), max(leituras) FROM viagens'), [(1, 800, 3)])

    def test_ha_servico(self):
        self.assertTrue(s.ha_servico(self.h, as_(12, 1)))
        self.assertTrue(s.ha_servico(self.h, as_(25, 1)))
        self.assertFalse(s.ha_servico(self.h, as_(4)))


class AoVivo(unittest.TestCase):
    def test_no_maximo_um_pedido_por_intervalo(self):
        pedidos = []

        def obter(url, *_):
            pedidos.append(url)
            if 'trip' in url:
                raise urllib.error.URLError('x')
            return feed(time.time(), veiculo('1', 't1', LAT, LON, time.time()), veiculo('2', 't1', 40.0, LON, time.time()))
        v = s.Vivo(obter)
        with mock.patch.object(s, 'registar'):
            fios = [threading.Thread(target=v.atualizar) for _ in range(8)]
            [f.start() for f in fios]
            [f.join() for f in fios]
        self.assertEqual(len(pedidos), 2)
        self.assertEqual(len(v.veiculos), 1)             # um falhou, o outro ficou; fora de Braga não conta
        self.assertIn('trip_updates', v.erros)
        with mock.patch.object(s, 'INTERVALO', 1):       # o mínimo de 30 s não se contorna
            v.atualizar()
        self.assertEqual(len(pedidos), 2)


class Fundo(unittest.TestCase):
    def test_copia_do_mapa(self):
        falhar = [True]

        def obter(url, *_):
            if url.endswith('/planet'):
                return json.dumps({'tiles': ['http://x/{z}/{x}/{y}.pbf'], 'attribution': 'OSM'}).encode()
            if falhar[0] and '/14/' in url:
                raise urllib.error.URLError('x')
            return url.encode()
        with tempfile.TemporaryDirectory() as d, mock.patch.object(s, 'registar'), mock.patch.object(s.time, 'sleep'):
            m = s.MapaFundo(os.path.join(d, 'mapa.mbtiles'), obter)
            self.assertEqual(m.local_js(), b'')
            self.assertRaises(urllib.error.URLError, m.atualizar)
            self.assertEqual(os.listdir(d), [])          # um mapa incompleto nunca fica
            falhar[0] = False
            m.atualizar()
            m = s.MapaFundo(os.path.join(d, 'mapa.mbtiles'), obter)
            v = json.loads(m.local_js()[19:-2])
            self.assertEqual((v['versao'], v['creditos'], v['min'], v['max']), (m.versao, 'OSM', 7, 14))
            self.assertEqual(gzip.decompress(m.resposta(m.versao + '/14/7808/6123.pbf')), b'http://x/14/7808/6123.pbf')
            self.assertTrue(gzip.decompress(m.resposta('letras/Noto Sans Bold/0-255.pbf')).endswith(b'/fonts/Noto%20Sans%20Bold/0-255.pbf'))
            for x in ('ab/14/1/1.pbf', 'ab/14/7808/6123', 'letras/../0-255.pbf', '', 'letras/Outra/0-255.pbf'):
                self.assertIsNone(m.resposta(x))
            falhar[0] = True
            m.atualizar()                                # com menos de um mês, não pede nada


class Site(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pasta = tempfile.TemporaryDirectory()
        cls.gtfs = None

        def obter(url, *_):
            if url == s.URL_GTFS:
                if cls.gtfs is None:
                    raise urllib.error.URLError('x')
                return cls.gtfs
            if 'router' in url:
                return resposta_osrm(url)
            return feed(time.time())
        cls.app = s.Pedido.app = s.App(obter, cls.pasta.name)
        cls.srv = s.Servidor(('127.0.0.1', 0), s.Pedido)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.pasta.cleanup()

    def pedir(self, caminho, **cab):
        r = urllib.request.Request(f'http://127.0.0.1:{self.srv.server_port}{caminho}', headers=cab)
        try:
            with urllib.request.urlopen(r, timeout=10) as x:
                return x.status, dict(x.headers), x.read()
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers), e.read()

    def test_tudo(self):
        with mock.patch.object(s, 'registar'):
            self.app.carregar()
            codigo, _, corpo = self.pedir('/api/rede')
            self.assertEqual(codigo, 503)
            self.assertIn('não foi possível ligar', json.loads(corpo)['erro'])
            type(self).gtfs = fazer_zip()
            self.app.carregar()
            type(self).gtfs = b'<html>'                  # um horário inválido não estraga o que existe
            os.utime(os.path.join(self.pasta.name, 'tub.zip'), (0, 0))
            self.app.carregar()
        self.assertTrue(self.app.erro_horario)
        for c in ('estado', 'rede', 'veiculos', 'malha', 'paragem/B', 'viagem/t1', 'linha/2', 'atrasos/dias'):
            self.assertEqual(self.pedir('/api/' + c)[0], 200, c)
        for c in ('/', '/estatisticas', '/ranking', '/atrasos', '/trocos', '/rever', '/mapa/local.js'):
            self.assertEqual(self.pedir(c)[0], 200, c)
        for c in ('/api/paragem/zz', '/api/viagem/zz', '/api/linha/9', '/api/x', '/api/atrasos', '/api/atrasos/x', '/api/atrasos/dia?dia=ontem', '/api/atrasos/perfil?linha=zz', '/api/atrasos/perfil?linha=2&hora=x', '/../servidor.py', '/..%2fservidor.py', '/%2e%2e/servidor.py',
                  '/dados/tub.zip', '/vendor', '/%00', '/mapa/x', '/mapa/../servidor.py', '/api/atrasos/zona', '/api/atrasos/zona?area=abc', '/api/atrasos/zona?area=%7F%7F%7F', '/mapa/ab/14/1/1.pbf'):
            self.assertEqual(self.pedir(c)[0], 404, c)
        rede = json.loads(self.pedir('/api/rede')[2])
        self.assertEqual(rede['paragens'][0], ['A', 'Rua A', LAT, LON, ['2', '10'], ['LESTE']])
        self.assertIn('Adicionar ao ecrã principal', self.pedir('/instalar')[2].decode())
        manifesto = json.loads(self.pedir('/app.webmanifest')[2])
        for i in manifesto['icons'][:3]:                 # o Android exige PNG de 192 e 512; o tamanho tem de ser o anunciado
            codigo, cab, png = self.pedir('/' + i['src'])
            self.assertEqual((codigo, cab['Content-Type'], png[:4]), (200, 'image/png', b'\x89PNG'))
            self.assertEqual('x'.join(str(int.from_bytes(png[k:k + 4], 'big')) for k in (16, 20)), i['sizes'])
        x = json.loads(self.pedir('/api/horarios/2?dia=2026-12-30')[2])
        self.assertEqual((x['dia'], x['tipo'], [len(y['viagens']) > 0 for y in x['sentidos']]), ('2026-12-30', 'dia útil', [True] * len(x['sentidos'])))
        y = x['sentidos'][0]
        self.assertTrue(all(len(h_) == len(y['padroes'][k]) for _, k, _, h_ in y['viagens']))
        self.assertEqual(set(json.loads(self.pedir('/api/hoje')[2])['linhas']), {'2', '10'})
        for c in ('/api/horarios/9', '/api/horarios/2?dia=ontem', '/api/avisos/x', '/comunicar.py', '/api/mensagem'):
            self.assertEqual(self.pedir(c)[0], 404, c)
        def enviar(c, corpo, **cab):
            r = urllib.request.Request(f'http://127.0.0.1:{self.srv.server_port}{c}', data=corpo, method='POST', headers={'Content-Type': 'application/json', **cab})
            try:
                with urllib.request.urlopen(r, timeout=10) as z:
                    return z.status
            except urllib.error.HTTPError as e:
                e.close()
                return e.code
        bom = json.dumps({'tipo': 'outro', 'mensagem': 'Olá a todos'}).encode()
        eu = f'http://127.0.0.1:{self.srv.server_port}'
        self.assertEqual(enviar('/api/mensagem', bom, Origin=eu), 200)
        self.assertEqual(enviar('/api/mensagem', bom, Origin='https://mau.pt'), 403)
        self.assertEqual(enviar('/api/mensagem', bom, **{'Content-Type': 'text/plain'}), 403)
        self.assertEqual(enviar('/api/mensagem', b'[1]'), 400)
        self.assertEqual(enviar('/api/mensagem', b'x' * 20001), 413)
        self.assertEqual(enviar('/api/nada', b'{}'), 404)
        self.assertEqual(enviar('/api/avisos/gravar', json.dumps({'endereco': 'https://mau.pt/x'}).encode()), 400)
        self.assertGreater(json.loads(self.pedir('/api/versao')[2])['versao'], 1.7e9)
        cab = self.pedir('/vendor/maplibre-gl.js', **{'Accept-Encoding': 'gzip'})[1]
        self.assertEqual((cab['Content-Encoding'], cab['X-Content-Type-Options']), ('gzip', 'nosniff'))
        self.assertIn('604800', cab['Cache-Control'])



class TestDesvios(unittest.TestCase):
    def setUp(self):
        self.d = s.Desvios()
        self.rua = s.Traco([(0, 0), (1000, 0)])          # uma rua a direito, com a paragem do meio aos 500 m

    def ver(self, pontos, passo=60):
        l = []
        for n, (x, y) in enumerate(pontos):
            l.append((n * passo, x, y, None if abs(y) > 50 else x))
        return [(k, ok) for k, ok, _ in self.d.ver(l, self.rua, [0, 500, 1000], [(0, 0), (500, 5), (1000, 0)])]

    def test_ver(self):
        self.assertEqual(self.ver([(100, 0), (480, 0), (900, 0)]), [(1, True)])
        self.assertEqual(self.ver([(100, 0), (300, 150), (700, 150), (900, 0)]), [(1, False)])     # foi pela rua de cima
        self.assertEqual(self.ver([(100, 0), (900, 0)]), [])                                       # passou entre duas leituras: não se sabe
        self.assertEqual(self.ver([(100, 0), (300, 150), (700, 150), (900, 0)], 200), [])          # falhou o sinal
        self.assertEqual(self.ver([(100, 0), (300, 0)]), [])                                       # ainda não chegou lá

    def test_decidir(self):
        from types import SimpleNamespace as N
        h = N(linhas={'a': ('1', ''), 'b': ('2', '')}, linhas_paragem={'p': ['a', 'b']})
        def por(linha, *passou):
            for x in passou:
                self.d.linhas[linha, 'p'].append((x, 0 if x else 100))
                self.d.paragens['p'].append((x, 0 if x else 100))
            self.d._decidir(h)
        por('a', *[False] * 4)
        self.assertEqual(self.d.mapa, {})                                                          # ainda são poucas
        por('a', *[False] * 4)
        self.assertEqual((self.d.mapa, self.d.fechadas), ({('a', 'p'): 100, ('b', 'p'): 100}, {'p'}))
        por('b', True, True)
        self.assertEqual((self.d.mapa, self.d.fechadas), ({('a', 'p'): 100}, set()))               # só a linha 1 é que desvia
        por('a', True, True)
        self.assertEqual(self.d.mapa, {})                                                          # a rua reabriu



class TestEventos(unittest.TestCase):
    def ver(self, pontos, horas=(0, 0, 0)):
        rua = s.Traco([(0, 0), (3000, 0)])
        l = [(n * 60, x, y, None if abs(y) > 50 else x) for n, (x, y) in enumerate(pontos)]
        return [(e['tipo'], e['inicio'], e['fim'], round(e['metros']), e['ordem'], e['aberto']) for e in s.Eventos().ver(l, rua, [0, 1500, 3000], horas)]

    def test_desvio(self):
        self.assertEqual(self.ver([(600, 0), (900, 120), (1300, 200), (1900, 0)]), [('desvio', 60, 120, 200, 0, False)])
        self.assertEqual(self.ver([(600, 0), (900, 200), (1900, 0)]), [])                          # uma só leitura pode ser erro do GPS
        self.assertEqual(self.ver([(600, 0), (900, 70), (1300, 80), (1900, 0)]), [])               # perto de mais para contar
        self.assertEqual(self.ver([(600, 0), (900, 150), (1300, 300), (1500, 400)]), [('desvio', 60, 180, 400, 0, True)])
        self.assertEqual(self.ver([(2900, 0), (3000, 150), (3000, 300), (3000, 400)]), [])         # já tinha acabado a viagem

    def test_parado(self):
        self.assertEqual(self.ver([(900, 0)] + [(1500, 0)] * 7 + [(2000, 0)]), [('paragem', 60, 420, 0, 1, False)])
        self.assertEqual(self.ver([(900, 0)] + [(1500, 0)] * 5 + [(2000, 0)]), [])                 # 4 minutos
        self.assertEqual(self.ver([(900, 0)] + [(1500, 0)] * 7 + [(2000, 0)], (0, 420, 900)), [])  # adiantado, à espera da hora
        self.assertEqual(self.ver([(20, 0)] * 9 + [(900, 0)]), [])                                 # no terminal é normal


if __name__ == '__main__':
    unittest.main()
