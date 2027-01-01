"""Como ir de um sítio a outro de autocarro: a chegada mais cedo com 0, 1 ou 2 mudanças, pelo horário e pelos tempos ao vivo.

Usa o método RAPTOR: em cada volta entra-se em mais um autocarro. Recebe só paragens com a distância a pé até elas;
a posição da pessoa nunca sai do telemóvel.
"""
import bisect
import datetime as dt
import math
import threading
from collections import defaultdict

PASSO = .9                                               # m/s em linha reta: já conta com as voltas que as ruas dão
MUDAR, A_PE, VOLTAS, OPCOES = 60, 350, 3, 5              # s para mudar; m a pé entre paragens; autocarros no máximo; respostas
ATRASADO, ADIANTADO = 2400, 900                          # s que um autocarro ao vivo pode estar fora do horário


class _Percurso:
    """As viagens de três dias seguidos que fazem as mesmas paragens, por ordem."""
    __slots__ = ('linha', 'paragens', 'viagens', 'saidas')


class Caminhos:
    def __init__(self, inicio_dia, hoje_em, metros, prever):
        self.inicio_dia, self.hoje_em, self.metros, self.prever = inicio_dia, hoje_em, metros, prever
        self.trinco, self.chave, self.vizinhas = threading.Lock(), None, {}

    def _preparar(self, h, dia):
        """Junta ontem (viagens depois da meia-noite), hoje e amanhã."""
        dias = [dia + dt.timedelta(k) for k in (-1, 0, 1)]
        chave = (h.versao, dia, tuple(h.ativos(d) for d in dias))
        if chave == self.chave:
            return
        if self.chave is None or self.chave[0] != h.versao:
            self.vizinhas = self._vizinhas(h)
        grupos = defaultdict(list)
        for d in dias:
            ativos, zero = h.ativos(d), self.inicio_dia(d)
            for v in h.viagens.values():
                if v.servico in ativos:
                    grupos[v.linha, v.paragens].append((zero + v.part[0], v.id, zero, v))
        self.percursos, self.em = [], defaultdict(list)
        for (linha, paragens), viagens in grupos.items():
            viagens.sort(key=lambda x: x[:2])
            p = _Percurso()
            p.linha, p.paragens, p.viagens, p.saidas = linha, paragens, [x[2:] for x in viagens], {}
            for k, s in enumerate(paragens[:-1]):
                self.em[s].append((len(self.percursos), k))
            self.percursos.append(p)
        self.chave = chave

    def _vizinhas(self, h):
        """{paragem: [(outra, segundos a pé)]}"""
        onde, grelha, saida = {i: self.metros(la, lo) for i, (_, la, lo) in h.paragens.items()}, defaultdict(list), {}
        for i, (x, y) in onde.items():
            grelha[int(x // A_PE), int(y // A_PE)].append(i)
        for i, (x, y) in onde.items():
            cx, cy = int(x // A_PE), int(y // A_PE)
            perto = ((j, math.dist(onde[j], (x, y))) for a in (-1, 0, 1) for b in (-1, 0, 1) for j in grelha.get((cx + a, cy + b), ()) if j != i)
            saida[i] = [(j, d / PASSO) for j, d in perto if d <= A_PE]
        return saida

    def procurar(self, h, origens, destinos, quando, agora, previsoes, desvios=()):
        """origens e destinos: {paragem: metros a pé}. Devolve até OPCOES caminhos, sem os que outro bate em tudo."""
        with self.trinco:                                # uma pesquisa de cada vez: o servidor é pequeno
            self._preparar(h, self.hoje_em(quando))
            self.h, self.desvios, self.vivas = h, desvios, {}
            for i, p in previsoes.items():
                if i in h.viagens:
                    r = self.prever(h.viagens[i], p, agora)
                    self.vivas[i, r.base] = r
            achados, t = [], quando
            for _ in range(6):
                novos = self._volta({p: t + m / PASSO for p, m in origens.items()}, {p: m / PASSO for p, m in destinos.items()})
                if not novos:
                    break
                achados += novos
                # Para ver a seguir, sai-se um minuto depois do que apanhou o primeiro autocarro mais cedo.
                t = min(x['pernas'][0]['sai'] - origens[x['pernas'][0]['de']] / PASSO for x in novos) + 60
                if len(achados) >= 3 * OPCOES or t > quando + 4 * 3600:
                    break
        for x in achados:
            self._entrar_perto(x['pernas'][0], origens)
            x['partida'] = x['pernas'][0]['sai'] - origens[x['pernas'][0]['de']] / PASSO
            x['chegada'] = x['pernas'][-1]['chega'] + destinos[x['pernas'][-1]['para']] / PASSO
            x['mudancas'] = len(x['pernas']) - 1
        bons = []
        for x in sorted(achados, key=lambda x: (x['chegada'], x['mudancas'], -x['partida'])):
            if not any(y['chegada'] <= x['chegada'] and y['partida'] >= x['partida'] and y['mudancas'] <= x['mudancas'] for y in bons):
                bons.append(x)
        return bons[:OPCOES]

    def _entrar_perto(self, perna, origens):
        """O mesmo autocarro apanha-se na paragem que deixa sair de casa mais tarde, e não na primeira a que se chega."""
        v, zero, melhor = perna['viagem'], perna['zero'], perna['sai'] - origens[perna['de']] / PASSO
        for k in range(perna['a'] + 1, perna['b']):
            s = v.paragens[k]
            if s in origens and (v.linha, s) not in self.desvios:
                sai, vivo = self._hora(zero, v, k, True)
                if sai is not None and sai - origens[s] / PASSO > melhor:
                    melhor = sai - origens[s] / PASSO
                    perna.update(a=k, de=s, sai=sai, vivo=vivo)

    def _hora(self, zero, v, k, sair):
        """Hora a que esta viagem está na paragem k, ou None se já passou, não para ou foi suprimida. E se é ao vivo."""
        r = self.vivas.get((v.id, zero))
        if r:
            if r.suprimida or k < r.proxima or k in r.saltadas:
                return None, False
            if r.horas[k] is not None:
                return r.horas[k], True
        return zero + (v.part[k] if sair else v.cheg[k]), False

    def _apanhar(self, p, k, t):
        """A viagem deste percurso que sai mais cedo da paragem k a partir de t: (saída, zero, viagem)."""
        horas = p.saidas.get(k)
        if horas is None:
            horas = p.saidas[k] = [zero + v.part[k] for zero, v in p.viagens]
        melhor = None
        for i in range(bisect.bisect_left(horas, t - ATRASADO), len(horas)):
            if horas[i] > t and melhor and horas[i] > melhor[0] + ADIANTADO:
                break
            zero, v = p.viagens[i]
            hora, _ = self._hora(zero, v, k, True)
            if hora is not None and hora >= t and (melhor is None or hora < melhor[0]):
                melhor = (hora, zero, v)
        return melhor

    def _volta(self, inicio, fim):
        melhor, limite = dict(inicio), math.inf
        antes, marcadas, passos, saida = dict(inicio), set(inicio), [], []
        for volta in range(VOLTAS):
            fila = {}
            for s in marcadas:
                for i, k in self.em.get(s, ()):
                    if k < fila.get(i, math.inf):
                        fila[i] = k
            de_carro = {}
            for i, k0 in fila.items():
                p, atual, entrou = self.percursos[i], None, 0
                for k in range(k0, len(p.paragens)):
                    s = p.paragens[k]
                    if (p.linha, s) in self.desvios:
                        continue
                    if atual:
                        chega, _ = self._hora(atual[1], atual[2], k, False)
                        if chega is not None and chega >= atual[0] and chega < min(melhor.get(s, math.inf), limite):
                            melhor[s] = chega
                            de_carro[s] = (chega, p, atual, entrou, k)
                            if s in fim:
                                limite = min(limite, chega + fim[s])
                    if s in antes and k < len(p.paragens) - 1:
                        t = antes[s] + (MUDAR if volta else 0)
                        if atual is None or t <= (self._hora(atual[1], atual[2], k, True)[0] or 0):
                            novo = self._apanhar(p, k, t)
                            if novo and (atual is None or novo[2] is not atual[2] or novo[1] != atual[1]):
                                atual, entrou = novo, k
            a_pe = {}
            for s, x in de_carro.items():
                for j, seg in self.vizinhas.get(s, ()):
                    if x[0] + seg < min(melhor.get(j, math.inf), limite):
                        melhor[j] = x[0] + seg
                        a_pe[j] = s
            passos.append((de_carro, a_pe))
            chegadas = [(x[0] + fim[s], s) for s, x in de_carro.items() if s in fim]
            if chegadas and min(chegadas)[0] <= limite:
                saida.append({'pernas': self._refazer(passos, min(chegadas)[1])})
            marcadas = set(de_carro) | set(a_pe)
            antes = {s: melhor[s] for s in set(antes) | marcadas}
            if not marcadas:
                break
        return saida

    def _refazer(self, passos, s):
        pernas = []
        for n in range(len(passos) - 1, -1, -1):
            de_carro, a_pe = passos[n]
            if pernas and s in a_pe:                     # veio a pé de outra paragem nesta volta
                s = a_pe[s]
            if s not in de_carro:                        # já cá estava de uma volta anterior
                continue
            chega, p, (sai, zero, v), a, b = de_carro[s]
            pernas.append({'viagem': v, 'zero': zero, 'a': a, 'b': b, 'de': p.paragens[a], 'para': p.paragens[b], 'sai': sai, 'chega': chega,
                           'vivo': self._hora(zero, v, a, True)[1]})
            s = p.paragens[a]
        return pernas[::-1]
