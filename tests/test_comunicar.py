import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace as N

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import comunicar as c

E1, E2 = 'https://fcm.googleapis.com/fcm/send/abc', 'https://web.push.apple.com/xyz'
H = N(linhas={'95': ('95', 'X'), '2': ('2', 'Y')}, paragens={'123': ('Rua A', 0, 0), '124': ('Rua B', 0, 0)})
REGRA = {'linha': '95', 'paragem': '123', 'de': '08:00', 'ate': '09:00', 'dias': ['util'], 'antes': 5}
minuto = lambda t: int(t // 60) % 1440                   # nestes testes o dia começa em t = 0


def autocarro(linha, hora, viagem='v1', vivo=True, suprimida=False):
    return {'viagem': viagem, 'linha': linha, 'destino': 'CENTRO', 'hora': hora, 'horario': hora, 'vivo': vivo, 'suprimida': suprimida, 'veiculo': None}


class Base(unittest.TestCase):
    def setUp(self):
        p = tempfile.TemporaryDirectory()
        self.addCleanup(p.cleanup)
        self.pasta, self.enviados, self.codigo = p.name, [], 201
        self.a = c.Avisos(p.name, 'https://exemplo.pt', lambda e: self.enviados.append(e) or self.codigo)

    def gravar(self, **x):
        return self.a.gravar({'endereco': E1, 'lingua': 'pt', 'regras': [REGRA], **x}, H)

    def volta(self, agora, *carros, dia='util'):
        return self.a.vigiar(H, self.a.ativos(minuto(agora), dia), lambda p: list(carros) if p == '123' else [], agora, minuto)


class Avisos(Base):
    def test_regra(self):
        self.gravar()
        t = 8 * 3600 + 600
        self.assertEqual(self.volta(t, autocarro('95', t + 600)), 0)             # ainda faltam 10 min
        self.assertEqual(self.volta(t, autocarro('2', t + 60)), 0)               # outra linha
        self.assertEqual(self.volta(t, autocarro('95', t + 60, suprimida=True)), 0)
        self.assertEqual(self.volta(t, autocarro('95', t + 60), dia='sabado'), 0)
        self.assertEqual(self.volta(t, autocarro('95', t + 240)), 1)
        self.assertEqual(self.volta(t + 30, autocarro('95', t + 250) | {'horario': t + 240}), 0)     # a mesma viagem só avisa uma vez
        self.assertEqual(self.volta(t + 30, autocarro('95', t + 250, 'v2', vivo=False)), 1)
        x = self.a.pendentes(E1)['avisos']
        self.assertEqual([y['titulo'] for y in x], ['Linha 95 → CENTRO: 4 min', 'Linha 95 → CENTRO: 3 min (só pelo horário)'])
        self.assertEqual(x[0]['url'], './#paragem/123')
        self.assertEqual(self.a.pendentes(E1)['avisos'], [])                     # entregam-se uma vez

    def test_janela(self):
        self.gravar()
        t = 7 * 3600 + 57 * 60                                                   # chega às 08:01: conta, mesmo avisando antes das 8
        self.assertEqual(self.volta(t, autocarro('95', t + 240)), 1)
        self.assertEqual(self.volta(t, autocarro('95', t + 120, 'v2')), 0)       # chega às 07:59
        t = 9 * 3600 - 60
        self.assertEqual(self.volta(t, autocarro('95', t + 240, 'v3')), 0)       # chega às 09:03
        self.gravar(regras=[{**REGRA, 'de': '23:30', 'ate': '00:30'}])
        t = 86400 + 600
        self.assertEqual(self.volta(t, autocarro('95', t + 60, 'v4')), 1)        # janela que passa a meia-noite

    def test_perto(self):
        self.gravar(regras=[], perto='123', lingua='en')
        t = 15 * 3600
        self.assertEqual(self.volta(t, autocarro('95', t + 30), autocarro('2', t + 150, 'v2'), autocarro('2', t + 400, 'v3')), 1)
        x = self.a.pendentes(E1)['avisos'][0]
        self.assertEqual((x['titulo'], x['texto']), ('2 buses arriving at Rua A', '95 → CENTRO: now\n2 → CENTRO: 2 min'))
        with self.a._bd() as bd, bd:
            bd.execute('UPDATE subscricoes SET perto_ate = 1')                   # passou uma hora sem notícias
        self.assertEqual(self.a.ativos(minuto(t), 'util'), [])

    def test_apagar_e_erros(self):
        self.gravar(perto='123')
        self.gravar(endereco=E2)
        self.codigo = 410
        t = 8 * 3600 + 600
        self.volta(t, autocarro('95', t + 60))
        with self.a._bd() as bd:
            self.assertEqual([bd.execute(f'SELECT count(*) FROM {x}').fetchone()[0] for x in ('subscricoes', 'regras', 'enviados', 'pendentes')], [0] * 4)
        self.codigo = 500
        self.gravar()
        self.volta(t, autocarro('95', t + 60))
        self.assertEqual(self.a.pendentes(E1)['avisos'], [])
        self.assertEqual(os.stat(self.a.caminho).st_mode & 0o77, 0)

    def test_dono(self):
        self.assertIsNone(self.a.escolher_dono())
        self.assertIsNone(self.a.avisar_dono('x', 'y'))
        self.gravar()
        self.gravar(endereco=E2)
        with self.a._bd() as bd, bd:
            bd.execute('UPDATE subscricoes SET mexida = mexida - 100 WHERE endereco = ?', (E1,))
        self.assertTrue(self.a.escolher_dono())
        self.assertTrue(self.a.avisar_dono('Mensagem nova', 'Olá'))
        self.assertEqual((self.enviados, self.a.pendentes(E1)['avisos'], self.a.pendentes(E2)['avisos'][0]['texto']), ([E2], [], 'Olá'))
        self.assertEqual(os.stat(self.a.dono).st_mode & 0o77, 0)
        self.a.apagar(E2)
        self.assertIsNone(self.a.avisar_dono('x', 'y'))                          # desligou os avisos

    def test_recusas(self):
        for e in ('http://fcm.googleapis.com/x', 'https://127.0.0.1/x', 'https://push.apple.com.mau.pt/x', 'https://fcm.googleapis.com:8080/x', 'https://a@fcm.googleapis.com/x', None, 5):
            with self.assertRaises(ValueError, msg=e):
                self.gravar(endereco=e)
        for mau in ({'linha': '9'}, {'paragem': 'z'}, {'de': '8h'}, {'de': '25:00'}, {'dias': []}, {'dias': ['x']}, {'antes': 0}, {'antes': '5'}, {'antes': True}):
            with self.assertRaises(ValueError, msg=mau):
                self.gravar(regras=[{**REGRA, **mau}])
        with self.assertRaises(ValueError):
            self.gravar(regras=[REGRA] * 21)

    def test_assinatura(self):
        a = self.a.chave.autorizacao(E1)
        t, k = a[len('vapid t='):].split(', k=')
        cab, corpo, ass = t.split('.')
        de = lambda s: base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))
        x = json.loads(de(corpo))
        self.assertEqual((json.loads(de(cab))['alg'], x['aud'], x['sub']), ('ES256', 'https://fcm.googleapis.com', 'https://exemplo.pt'))
        self.assertTrue(time.time() < x['exp'] <= time.time() + 86400)
        self.assertEqual((len(de(ass)), len(de(k))), (64, 65))
        # O openssl confirma a assinatura, outra vez em DER.
        def inteiro(b):
            b = b.lstrip(b'\0') or b'\0'
            b = b'\0' + b if b[0] > 127 else b
            return b'\x02' + bytes([len(b)]) + b
        corpo_der = inteiro(de(ass)[:32]) + inteiro(de(ass)[32:])
        f = os.path.join(self.pasta, 'ass')
        with open(f, 'wb') as g:
            g.write(b'\x30' + bytes([len(corpo_der)]) + corpo_der)
        r = subprocess.run(['openssl', 'dgst', '-sha256', '-prverify', self.a.chave.caminho, '-signature', f], input=f'{cab}.{corpo}'.encode(), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertEqual(os.stat(self.a.chave.caminho).st_mode & 0o77, 0)
        self.assertEqual(self.a.chave.publica(), c.Chave(self.a.chave.caminho, 'x').publica())      # a chave sobrevive a um reinício


class Mensagens(Base):
    def test_mensagens(self):
        m, q = c.Mensagens(self.pasta), {'tipo': 'sugestao', 'nome': 'Ana', 'email': 'ana@exemplo.pt', 'mensagem': 'Olá, gosto disto'}
        m.receber(q, 'x')
        m.receber({**q, 'site': 'http://spam'}, 'x')                             # robô: finge que aceita
        self.assertEqual([x[2:] for x in m.listar()], [('sugestao', 'Ana', 'ana@exemplo.pt', 'Olá, gosto disto')])
        for mau in ({'tipo': 'x'}, {'mensagem': 'oi'}, {'mensagem': 'a' * 3001}, {'email': 'semarroba'}):
            with self.assertRaises(ValueError):
                m.receber({**q, **mau}, 'y')
        for _ in range(4):
            m.receber(q, 'x')
        with self.assertRaises(PermissionError):
            m.receber(q, 'x')
        m.receber(q, 'outra pessoa')


if __name__ == '__main__':
    unittest.main()
