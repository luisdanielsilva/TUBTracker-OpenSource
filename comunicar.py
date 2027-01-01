"""Avisos no telemóvel (Web Push) e mensagens do formulário de apoio. Usado pelo servidor.py.

Os avisos vão sem conteúdo: o telemóvel acorda e vem cá buscar o texto. Assim nada passa pelos serviços da Google, da Apple ou da
Mozilla em claro, e só é preciso assinar o pedido (VAPID), o que fica a cargo do programa openssl.
"""
import base64
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import closing
from urllib.parse import urlsplit

SERVICOS = re.compile(r'(fcm\.googleapis\.com|(.+\.)?push\.apple\.com|(.+\.)?push\.services\.mozilla\.com|(.+\.)?notify\.windows\.com)')
DIAS = ('util', 'sabado', 'domingo')
MAX_REGRAS, MAX_SUBSCRICOES, MAX_MENSAGENS = 20, 5000, 5000
VALIDADE_PERTO = 3600        # s: sem notícias do telemóvel, a paragem "perto de mim" deixa de contar
ANTES_PERTO = 3              # min


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def _hora(t):
    if not isinstance(t, str) or not re.fullmatch(r'([01]\d|2[0-3]):[0-5]\d', t):
        raise ValueError('hora')
    return int(t[:2]) * 60 + int(t[3:])


def _ligar(caminho, esquema):
    bd = sqlite3.connect(caminho, timeout=10)
    os.chmod(caminho, 0o600)                             # tem dados pessoais
    bd.executescript(esquema)
    return closing(bd)


class Chave:
    """A chave que identifica este site nos serviços de avisos. Cria-se sozinha em dados/vapid.pem."""

    def __init__(self, caminho, site):
        self.caminho, self.site, self.guardados, self.trinco = caminho, site, {}, threading.Lock()
        self._publica = None

    def _openssl(self, *args, entrada=None):
        return subprocess.run(['openssl', *args], input=entrada, capture_output=True, check=True, timeout=15).stdout

    def publica(self):
        with self.trinco:
            if self._publica is None:
                if not os.path.exists(self.caminho):
                    pem = self._openssl('genpkey', '-algorithm', 'EC', '-pkeyopt', 'ec_paramgen_curve:P-256')
                    with open(os.open(self.caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
                        f.write(pem)
                ponto = self._openssl('pkey', '-in', self.caminho, '-pubout', '-outform', 'DER')[-65:]
                if ponto[0] != 4:
                    raise ValueError('chave pública inesperada')
                self._publica = b64(ponto)
            return self._publica

    def autorizacao(self, endereco):
        u = urlsplit(endereco)
        origem, agora = f'{u.scheme}://{u.netloc}', time.time()
        publica = self.publica()
        with self.trinco:
            if self.guardados.get(origem, (0,))[0] < agora + 3600:
                fim = int(agora) + 12 * 3600
                texto = '.'.join(b64(json.dumps(x, separators=(',', ':')).encode()) for x in
                                 ({'typ': 'JWT', 'alg': 'ES256'}, {'aud': origem, 'exp': fim, 'sub': self.site}))
                der = self._openssl('dgst', '-sha256', '-sign', self.caminho, entrada=texto.encode())
                self.guardados[origem] = fim, texto + '.' + b64(crua(der))
            return f'vapid t={self.guardados[origem][1]}, k={publica}'


def crua(der):
    """Assinatura ECDSA em DER (dois inteiros) para os 64 bytes que o JWT pede."""
    i, partes = 2, []
    for _ in range(2):
        n = der[i + 1]
        partes.append(int.from_bytes(der[i + 2:i + 2 + n], 'big').to_bytes(32, 'big'))
        i += 2 + n
    return b''.join(partes)


class Avisos:
    ESQUEMA = '''
CREATE TABLE IF NOT EXISTS subscricoes(id INTEGER PRIMARY KEY, endereco TEXT UNIQUE NOT NULL, lingua TEXT NOT NULL, perto TEXT, perto_ate INTEGER, mexida INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS regras(id INTEGER PRIMARY KEY, sub INTEGER NOT NULL, linha TEXT, paragem TEXT NOT NULL, de INTEGER NOT NULL, ate INTEGER NOT NULL, dias TEXT NOT NULL, antes INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS enviados(sub INTEGER, chave TEXT, hora INTEGER, PRIMARY KEY(sub, chave));
CREATE TABLE IF NOT EXISTS pendentes(id INTEGER PRIMARY KEY, sub INTEGER, hora INTEGER, aviso TEXT);
'''

    def __init__(self, pasta, site, enviar=None):
        self.caminho, self.dono = os.path.join(pasta, 'avisos.db'), os.path.join(pasta, 'dono.json')
        self.chave = Chave(os.path.join(pasta, 'vapid.pem'), site)
        self.enviar = enviar or self._enviar
        self.idos = set()                                # telemóveis que desapareceram durante esta volta

    def _bd(self):
        return _ligar(self.caminho, self.ESQUEMA)

    # --- pedidos do telemóvel

    @staticmethod
    def endereco(x):
        u = urlsplit(x) if isinstance(x, str) and len(x) < 1000 else None
        if not u or u.scheme != 'https' or u.port not in (None, 443) or u.username or not SERVICOS.fullmatch(u.hostname or ''):
            raise ValueError('endereço de avisos')
        return x

    def gravar(self, q, h):
        """Troca tudo o que este telemóvel pediu: as regras e, se quiser, a paragem onde está."""
        e, regras = self.endereco(q.get('endereco')), []
        for r in (q.get('regras') or [])[:MAX_REGRAS + 1]:
            linha, paragem, dias, antes = r.get('linha') or None, r.get('paragem'), r.get('dias'), r.get('antes')
            if (linha is not None and linha not in h.linhas) or paragem not in h.paragens:
                raise ValueError('linha ou paragem')
            if not isinstance(dias, list) or not dias or any(d not in DIAS for d in dias) or type(antes) is not int or not 1 <= antes <= 30:
                raise ValueError('dias ou minutos')
            regras.append((linha, paragem, _hora(r.get('de')), _hora(r.get('ate')), ','.join(d for d in DIAS if d in dias), antes))
        if len(regras) > MAX_REGRAS:
            raise ValueError('demasiados avisos')
        perto = q.get('perto') or None
        if perto is not None and perto not in h.paragens:
            raise ValueError('paragem')
        agora = int(time.time())
        with self._bd() as bd, bd:
            if bd.execute('SELECT count(*) FROM subscricoes WHERE endereco != ?', (e,)).fetchone()[0] >= MAX_SUBSCRICOES:
                raise ValueError('limite de telemóveis')
            bd.execute('INSERT INTO subscricoes(endereco, lingua, perto, perto_ate, mexida) VALUES(?,?,?,?,?) ON CONFLICT(endereco) DO UPDATE SET '
                       'lingua = excluded.lingua, perto = excluded.perto, perto_ate = excluded.perto_ate, mexida = excluded.mexida',
                       (e, 'en' if q.get('lingua') == 'en' else 'pt', perto, perto and agora + VALIDADE_PERTO, agora))
            i = bd.execute('SELECT id FROM subscricoes WHERE endereco = ?', (e,)).fetchone()[0]
            bd.execute('DELETE FROM regras WHERE sub = ?', (i,))
            bd.executemany('INSERT INTO regras(sub, linha, paragem, de, ate, dias, antes) VALUES(?,?,?,?,?,?,?)', [(i, *r) for r in regras])
        return {'regras': len(regras), 'perto': perto}

    def apagar(self, endereco):
        with self._bd() as bd, bd:
            x = bd.execute('SELECT id FROM subscricoes WHERE endereco = ?', (endereco,)).fetchone()
            if x:
                for t in ('regras', 'enviados', 'pendentes'):
                    bd.execute(f'DELETE FROM {t} WHERE sub = ?', x)
                bd.execute('DELETE FROM subscricoes WHERE id = ?', x)
        return {'apagado': bool(x)}

    def pendentes(self, endereco):
        """Os textos à espera deste telemóvel. Cada um entrega-se uma vez."""
        with self._bd() as bd, bd:
            x = bd.execute('SELECT p.id, p.aviso FROM pendentes p JOIN subscricoes s ON s.id = p.sub WHERE s.endereco = ? AND p.hora > ? ORDER BY p.id',
                           (endereco, time.time() - 600)).fetchall()
            bd.executemany('DELETE FROM pendentes WHERE id = ?', [(i,) for i, _ in x])
        return {'avisos': [json.loads(a) for _, a in x]}

    def experimentar(self, endereco):
        with self._bd() as bd:
            x = bd.execute('SELECT id, lingua FROM subscricoes WHERE endereco = ?', (endereco,)).fetchone()
        if not x:
            raise ValueError('telemóvel desconhecido')
        t = ('Notifications are working', "This is how we'll tell you when your bus is close.") if x[1] == 'en' else \
            ('Os avisos estão a funcionar', 'É assim que te dizemos quando o teu autocarro está perto.')
        return {'enviado': self._mandar(x[0], endereco, {'titulo': t[0], 'texto': t[1], 'etiqueta': 'teste', 'url': 'avisos.html'})}

    # --- quem gere o site: recebe um aviso por cada mensagem do formulário

    def escolher_dono(self):
        """Marca como dono o telemóvel que usou a app há menos tempo. Só se faz no servidor, nunca pelo site."""
        with self._bd() as bd:
            x = bd.execute('SELECT endereco, mexida FROM subscricoes ORDER BY mexida DESC LIMIT 1').fetchone()
        if not x:
            return None
        with open(os.open(self.dono, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
            json.dump({'endereco': x[0]}, f)
        return x[1]

    def avisar_dono(self, titulo, texto):
        """True se foi entregue; None se não há dono ou se esse telemóvel já não tem os avisos ligados."""
        try:
            with open(self.dono) as f:
                endereco = json.load(f)['endereco']
        except (OSError, ValueError, KeyError):
            return None
        with self._bd() as bd:
            x = bd.execute('SELECT id FROM subscricoes WHERE endereco = ?', (endereco,)).fetchone()
        return self._mandar(x[0], endereco, {'titulo': titulo, 'texto': texto, 'etiqueta': 'mensagem', 'url': './'}) if x else None

    # --- vigia

    def ativos(self, minuto, dia):
        """[(sub, endereço, língua, linha ou None, paragem, antes, é perto de mim)] do que interessa agora."""
        with self._bd() as bd:
            r = bd.execute('SELECT s.id, s.endereco, s.lingua, r.linha, r.paragem, r.antes, r.de, r.ate, r.dias FROM regras r JOIN subscricoes s ON s.id = r.sub').fetchall()
            p = bd.execute('SELECT id, endereco, lingua, perto FROM subscricoes WHERE perto IS NOT NULL AND perto_ate > ?', (time.time(),)).fetchall()
        # A janela é a da chegada do autocarro; por isso começa-se a olhar "antes" minutos mais cedo.
        saida = [(i, e, l, linha, par, antes, False, de, ate) for i, e, l, linha, par, antes, de, ate, dias in r
                 if dia in dias.split(',') and (de - antes <= minuto <= ate if de <= ate else minuto >= de - antes or minuto <= ate)]
        return saida + [(i, e, l, None, par, ANTES_PERTO, True, 0, 1439) for i, e, l, par in p]

    def vigiar(self, h, ativos, passagens, agora, minuto_de):
        """passagens(paragem) dá as próximas; cada viagem avisa-se uma só vez por telemóvel e paragem."""
        vistas, mandados, self.idos = {}, 0, set()
        for sub, endereco, lingua, linha, paragem, antes, perto, de, ate in ativos:
            if paragem not in h.paragens or endereco in self.idos:
                continue
            if paragem not in vistas:
                vistas[paragem] = passagens(paragem)
            novos = []
            for x in vistas[paragem]:
                m = minuto_de(x['hora'])
                if x['suprimida'] or (linha and x['linha'] != linha) or not -20 <= x['hora'] - agora <= antes * 60:
                    continue
                if (de <= m <= ate if de <= ate else m >= de or m <= ate):
                    novos.append(x)
            if novos:
                with self._bd() as bd, bd:
                    novos = [x for x in novos if bd.execute('INSERT OR IGNORE INTO enviados VALUES(?,?,?)',
                                                            (sub, f"{paragem}|{x['viagem']}|{x['horario']}", int(agora))).rowcount]
            if novos:
                mandados += self._mandar(sub, endereco, texto_aviso(h, paragem, novos, agora, lingua, perto))
        with self._bd() as bd, bd:
            bd.execute('DELETE FROM enviados WHERE hora < ?', (agora - 86400,))
            bd.execute('DELETE FROM pendentes WHERE hora < ?', (agora - 3600,))
        return mandados

    def _mandar(self, sub, endereco, aviso):
        with self._bd() as bd, bd:
            i = bd.execute('INSERT INTO pendentes(sub, hora, aviso) VALUES(?,?,?)', (sub, int(time.time()), json.dumps(aviso, ensure_ascii=False))).lastrowid
        try:
            codigo = self.enviar(endereco)
        except (OSError, subprocess.SubprocessError):
            codigo = 0
        if codigo in (404, 410):                         # a pessoa desinstalou a app ou tirou a autorização
            self.apagar(endereco)
            self.idos.add(endereco)
        elif not 200 <= codigo < 300:
            with self._bd() as bd, bd:
                bd.execute('DELETE FROM pendentes WHERE id = ?', (i,))
        return 200 <= codigo < 300

    def _enviar(self, endereco):
        r = urllib.request.Request(endereco, data=b'', method='POST', headers={
            'Authorization': self.chave.autorizacao(endereco), 'TTL': '180', 'Urgency': 'high', 'Content-Length': '0', 'User-Agent': 'autocarros-braga/1.0'})
        try:
            with urllib.request.build_opener(SemDesvios).open(r, timeout=10) as x:
                return x.status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code


class SemDesvios(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


def texto_aviso(h, paragem, novos, agora, lingua, perto):
    en, nome = lingua == 'en', h.paragens[paragem][0]
    def quando(x):
        m = int((x['hora'] - agora) // 60)
        t = ('now' if en else 'a chegar') if m < 1 else f'{m} min'
        return t if x['vivo'] else t + (' (timetable only)' if en else ' (só pelo horário)')
    def quem(x):
        return f"{h.linhas[x['linha']][0]} → {x['destino']}"
    if len(novos) == 1:
        x = novos[0]
        titulo = f"{'Bus' if en else 'Linha'} {quem(x)}: {quando(x)}"
        texto = (('Your nearest stop: ' if en else 'A paragem mais perto de ti: ') if perto else ('At ' if en else 'Na paragem ')) + nome
    else:
        titulo = f"{len(novos)} {'buses arriving at' if en else 'autocarros a chegar a'} {nome}"
        texto = '\n'.join(f'{quem(x)}: {quando(x)}' for x in novos[:5]) + (f'\n+{len(novos) - 5}' if len(novos) > 5 else '')
    return {'titulo': titulo, 'texto': texto, 'etiqueta': 'paragem-' + paragem, 'url': './#paragem/' + paragem}


class Mensagens:
    """O formulário de apoio. Ficam em dados/mensagens.db; lê-se com: python3 servidor.py --mensagens"""
    ESQUEMA = 'CREATE TABLE IF NOT EXISTS mensagens(id INTEGER PRIMARY KEY, hora INTEGER NOT NULL, tipo TEXT NOT NULL, nome TEXT, email TEXT, mensagem TEXT NOT NULL);'
    TIPOS = ('sugestao', 'informacao', 'problema', 'outro')

    def __init__(self, pasta):
        self.caminho, self.recentes, self.trinco = os.path.join(pasta, 'mensagens.db'), {}, threading.Lock()

    def receber(self, q, quem):
        if q.get('site'):                                # campo escondido: só os robôs o preenchem
            return {'recebida': True}
        nome, email, texto = (str(q.get(k) or '').strip() for k in ('nome', 'email', 'mensagem'))
        if q.get('tipo') not in self.TIPOS or not 5 <= len(texto) <= 3000 or len(nome) > 100 or len(email) > 200:
            raise ValueError('mensagem')
        if email and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
            raise ValueError('email')
        agora = time.time()
        with self.trinco:
            self.recentes = {k: [t for t in v if t > agora - 3600] for k, v in self.recentes.items() if v[-1] > agora - 3600}
            if len(self.recentes.get(quem, [])) >= 5 or sum(map(len, self.recentes.values())) >= 100:
                raise PermissionError('demasiadas mensagens')
            self.recentes.setdefault(quem, []).append(agora)
        with _ligar(self.caminho, self.ESQUEMA) as bd, bd:
            if bd.execute('SELECT count(*) FROM mensagens').fetchone()[0] >= MAX_MENSAGENS:
                raise PermissionError('caixa cheia')
            bd.execute('INSERT INTO mensagens(hora, tipo, nome, email, mensagem) VALUES(?,?,?,?,?)', (int(agora), q['tipo'], nome or None, email or None, texto))
        return {'recebida': True}

    def listar(self):
        if not os.path.exists(self.caminho):
            return []
        with _ligar(self.caminho, self.ESQUEMA) as bd:
            return bd.execute('SELECT id, hora, tipo, nome, email, mensagem FROM mensagens ORDER BY id DESC LIMIT 200').fetchall()
