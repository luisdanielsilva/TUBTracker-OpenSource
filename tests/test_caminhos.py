import datetime as dt
import math
import os
import sys
import unittest
from types import SimpleNamespace as N

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from caminhos import PASSO, Caminhos

DIA = dt.date(2027, 1, 4)
ZERO = lambda d: (d - DIA).days * 86400                  # nestes testes, o dia 4 começa no segundo 0
H = 3600


def viagem(i, linha, paragens, *minutos):
    t = tuple(8 * H + m * 60 for m in minutos)
    return N(id=i, linha=linha, servico='s', destino=paragens[-1], paragens=tuple(paragens), cheg=t, part=t)


class TestCaminhos(unittest.TestCase):
    def setUp(self):
        # A-B-C-D na linha 1; C-E na linha 2; X está a 200 m de C, e a linha 3 vai de X a F; a linha 4 vai de A a E, mas devagar
        self.onde = {'A': 0, 'B': 2000, 'C': 4000, 'D': 6000, 'X': 4200, 'E': 9000, 'F': 12000}
        v = [viagem('1a', '1', 'ABCD', 0, 5, 10, 15), viagem('1b', '1', 'ABCD', 30, 35, 40, 45), viagem('2a', '2', 'CE', 12, 20), viagem('2b', '2', 'CE', 42, 50),
             viagem('3a', '3', 'XF', 13, 25), viagem('3b', '3', 'XF', 16, 28), viagem('4a', '4', 'AE', 1, 40)]
        self.h = N(versao='v', viagens={x.id: x for x in v}, paragens={k: (k, 0, x) for k, x in self.onde.items()}, ativos=lambda d: frozenset({'s'}) if d == DIA else frozenset())
        self.vivas = {}
        self.c = Caminhos(ZERO, lambda t: DIA, lambda la, lo: (lo, la), lambda v, p, agora: p)

    def ir(self, de, para, minuto=0, desvios=()):
        r = self.c.procurar(self.h, de, para, 8 * H + minuto * 60, 8 * H, self.vivas, desvios)
        return [('+'.join(p['viagem'].id for p in x['pernas']), round((x['partida'] - 8 * H) / 60), round((x['chegada'] - 8 * H) / 60)) for x in r]

    def viva(self, i, atraso, suprimida=False):
        v = self.h.viagens[i]
        self.vivas[i] = N(base=0, suprimida=suprimida, proxima=0, saltadas=set(), horas=[t + atraso * 60 for t in v.cheg])

    def test_direto_e_mudanca(self):
        self.assertEqual(self.ir({'A': 0}, {'D': 0}), [('1a', 0, 15), ('1b', 30, 45)])
        self.assertEqual(self.ir({'A': 0}, {'E': 0}), [('1a+2a', 0, 20), ('4a', 1, 40), ('1b+2b', 30, 50)])
        self.assertEqual(self.ir({'D': 0}, {'A': 0}), [])                        # não há autocarros para trás

    def test_mudar_a_pe(self):
        self.assertEqual(self.ir({'A': 0}, {'F': 0}), [('1a+3b', 0, 28)])        # 200 m a pé: o das 13 já não se apanha
        self.assertEqual(self.ir({'A': 0}, {'X': 0, 'C': 180})[0], ('1a', 0, 13))  # o fim a pé vem nas paragens de destino

    def test_ao_vivo(self):
        self.viva('1a', 4)
        self.assertEqual(self.ir({'A': 0}, {'E': 0})[0], ('4a', 1, 40))          # atrasado 4 min, perde a ligação
        self.viva('2a', 6)
        self.assertEqual(self.ir({'A': 0}, {'E': 0})[0], ('1a+2a', 4, 26))       # mas a outra também vem atrasada
        self.viva('1a', 0, True)
        self.assertEqual(self.ir({'A': 0}, {'D': 0}), [('1b', 30, 45)])          # suprimida

    def test_paragem_mais_perto_e_desvio(self):
        r = self.c.procurar(self.h, {'A': 900, 'B': 30}, {'D': 90}, 8 * H - 1200, 8 * H, {})[0]
        self.assertEqual((r['pernas'][0]['de'], r['partida']), ('B', 8 * H + 300 - 30 / PASSO))
        self.assertTrue(math.isclose(r['chegada'], 8 * H + 900 + 90 / PASSO))
        self.assertEqual(self.ir({'A': 0}, {'E': 0}, desvios={('1', 'C')}), [('4a', 1, 40)])


if __name__ == '__main__':
    unittest.main()
