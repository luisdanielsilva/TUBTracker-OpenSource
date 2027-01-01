import gzip
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import copiar_registo as c


class Copia(unittest.TestCase):
    def test_copia_com_escrita_aberta_e_guarda_quatro(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                c.copiar(d)
            bd = sqlite3.connect(os.path.join(d, 'registo.db'))
            self.addCleanup(bd.close)
            bd.execute('PRAGMA journal_mode=WAL')
            bd.execute('CREATE TABLE leituras (a)')
            bd.execute('INSERT INTO leituras VALUES (7)')
            bd.commit()                                  # ainda só no ficheiro -wal
            os.makedirs(os.path.join(d, 'copias'))
            open(os.path.join(d, 'copias', 'outra-coisa.txt'), 'w').close()
            for dia in range(1, 7):
                caminho, n = c.copiar(d, f'2027-01-0{dia}')
            self.assertEqual(n, 1)
            self.assertEqual(sorted(os.listdir(os.path.join(d, 'copias'))), ['outra-coisa.txt'] + [f'registo-2027-01-0{k}.db.gz' for k in (3, 4, 5, 6)])
            with gzip.open(caminho) as f, open(os.path.join(d, 'x.db'), 'wb') as g:
                g.write(f.read())
            x = sqlite3.connect(os.path.join(d, 'x.db'))
            self.assertEqual(x.execute('SELECT a FROM leituras').fetchall(), [(7,)])
            x.close()



class TestCopiaApp(unittest.TestCase):
    def test_app(self):
        import tarfile
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(c.copiar_app(d), (None, []))
            bd = sqlite3.connect(os.path.join(d, 'mensagens.db'))
            with bd:
                bd.execute('CREATE TABLE m(x)')
                bd.execute("INSERT INTO m VALUES ('olá')")
            bd.close()
            with open(os.path.join(d, 'vapid.pem'), 'w') as f:
                f.write('chave')
            for dia in range(1, 7):
                destino, nomes = c.copiar_app(d, f'2027-01-0{dia}')
            self.assertEqual((nomes, os.stat(destino).st_mode & 0o77), (['mensagens.db', 'vapid.pem'], 0))
            self.assertEqual(sorted(os.listdir(os.path.join(d, 'copias'))), [f'app-2027-01-0{x}.tar.gz' for x in (3, 4, 5, 6)])
            with tarfile.open(destino) as t, tempfile.TemporaryDirectory() as r:
                for n in nomes:
                    with open(os.path.join(r, n), 'wb') as f:
                        f.write(t.extractfile(n).read())
                bd = sqlite3.connect(os.path.join(r, 'mensagens.db'))
                self.assertEqual(bd.execute('SELECT x FROM m').fetchone()[0], 'olá')
                bd.close()


if __name__ == '__main__':
    unittest.main()
