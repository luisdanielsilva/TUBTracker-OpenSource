# OPL: lista de pontos em aberto

| N.º | Aberto em | Ponto | Estado |
|---|---|---|---|
| 1 | 2026-12-31 | **Rever a maneira de fazer o ranking dos mais atrasados** (página `/ranking`). O critério atual não convence totalmente; falta definir o que mudar. | Aberto |
| 2 | 2026-12-31 | **Criar um horário realista** a partir dos tempos medidos em cada troço, por hora e tipo de dia. | À espera de dados |
| 3 | 2026-12-31 | **Mapa 2D dos pontos de estrangulamento**: que troços causam os maiores atrasos, desenhados sobre o mapa. | Feito em `/trocos`; rever quando houver noites suficientes para comparar |
| 4 | 2027-01-01 | **Desenhar uma zona no mapa** e ver lá a velocidade e os atrasos. | Feito em `/trocos` em 2027-01-01 |
| 5 | 2027-01-01 | **Rever um dia em vídeo**: todos os autocarros a andar, com a cor do atraso. | Feito em `/rever` em 2027-01-01 |
| 6 | 2027-01-01 | **Mapa de fundo guardado no nosso servidor**, para não depender do OpenFreeMap. | Feito em 2027-01-01 |
| 7 | Seguir um autocarro: repetir todos os dias no mesmo horário ("Os meus autocarros"), com as regras dos Avisos. | Aberto: experimentar primeiro o "Seguir" |
| 8 | Animação de um dia com rastos luminosos, com a cor do atraso (deck.gl, TripsLayer). | À espera de dias úteis normais |

## Notas

### 1. Ranking dos mais atrasados
Como está hoje (`Atrasos.ranking` em `servidor.py`; a ordem está em `Atrasos.criterio`):
- Cada viagem vale o mesmo e conta com o seu atraso médio nas paragens.
- A ordem é a da mediana das viagens da linha, por sentido, ou do autocarro.
- Conta como atrasada uma viagem com mais de 5 min de atraso médio.
- Mínimo para entrar: 3 viagens no dia, 10 na semana, 20 no mês.
- Só entram viagens vistas em pelo menos metade do percurso.

Ideia a estudar: ordenar pelo **atraso à chegada** (fim do percurso), ou compensar pela distância. O horário da TUB dá o mesmo tempo a todos os troços, curtos ou compridos, por isso a média de todas as paragens penaliza as linhas com troços compridos logo no início.

### 2. Horário realista
- **Medir:** tempo real entre paragens seguidas, por hora e tipo de dia, juntando as linhas que partilham o troço. O atraso à partida trata-se à parte.
- **Para passageiros (começar por aqui, com uma ou duas linhas, como a 24):** hora habitual em cada paragem e intervalo provável. Usar uma hora mais cedo do que a média, para ninguém perder o autocarro.
- **Para a TUB:** duração que cada viagem devia ter a cada hora, com folga acima da média.
- **Validar:** construir com umas semanas e comparar com o horário oficial na semana seguinte. Só mostrar se acertar melhor.
- **Dados:** 3 a 4 semanas de dias úteis normais, a contar do regresso às aulas em janeiro de 2027; 2 a 3 meses para sábados e domingos.
- Indicar sempre que é uma estimativa não oficial.

### 3. Mapa dos pontos de estrangulamento
- Troço = duas paragens seguidas, num sentido, juntando todas as linhas que lá passam.
- Cor: tempo perdido por autocarro. Espessura: tempo perdido por todos, para distinguir um troço mau com pouco movimento de um que atrasa a cidade inteira.
- Escolher hora e tipo de dia. Ao tocar num troço: tempo típico, velocidade, linhas e número de medições.
- Comparar com o tempo do próprio troço sem trânsito (21h às 7h), não com o horário da TUB. Enquanto não houver noites suficientes, usar a velocidade média da rede.
- Só entram medições sem falhas de GPS; troços com poucas aparecem a cinzento.

### 4. Desenhar uma zona
- Feito com o Terra Draw, que só se carrega ao tocar em "Desenhar". As contas são do servidor, por isso o Turf não foi preciso.
- A zona fica no endereço da página, para se poder guardar ou partilhar.
- Um troço conta se pelo menos metade dele estiver dentro da zona.

### 5. Rever um dia
- Feito só com o MapLibre; o deck.gl não foi preciso. Um dia inteiro são cerca de 360 KB.
- Entre duas leituras, o autocarro segue a rua do percurso. Com mais de 5 minutos sem sinal, desaparece até voltar a ser visto.

### 6. Mapa de fundo próprio
- Feito com um ficheiro MBTiles (`dados/mapa.mbtiles`, cerca de 34 MB) em vez do PMTiles: o servidor lê-o sem programas novos e sem mexer no Caddy.
- Renova-se sozinho uma vez por mês. Sem o ficheiro, o browser volta a usar o OpenFreeMap.

### 7. Seguir, com repetição
- Já existe o "Seguir" para uma viagem: botão, faixa no fundo e mapa.
- Falta poder repetir (por exemplo, a 2 na paragem Marginal, dias úteis, das 8h às 9h), a partir das mesmas regras dos Avisos.

### 8. Rastos de um dia com o deck.gl
- https://github.com/visgl/deck.gl (licença MIT). Corre no browser; no servidor não se instala nada.
- Página própria nas Estatísticas: são 1,28 MB comprimidos (o MapLibre tem 0,28 MB), e só os descarrega quem a abrir.
- A versão 10.0.0 saiu a 25 de dezembro de 2026: começar pela 9.4.3 ou esperar umas semanas.
- Não usar no mapa principal: cerca de 70 autocarros e 1.900 paragens, o MapLibre chega.
