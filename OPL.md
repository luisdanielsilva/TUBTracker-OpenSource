# OPL: lista de pontos em aberto

| N.º | Aberto em | Ponto | Estado |
|---|---|---|---|
| 1 | 2026-12-31 | **Rever a maneira de fazer o ranking dos mais atrasados** (página `/ranking`). O critério atual não convence totalmente; falta definir o que mudar. | Aberto |
| 2 | 2026-12-31 | **Criar um horário realista** a partir dos tempos medidos em cada troço, por hora e tipo de dia. | À espera de dados |
| 3 | 2026-12-31 | **Mapa 2D dos pontos de estrangulamento**: que troços causam os maiores atrasos, desenhados sobre o mapa. | Feito em `/trocos`; rever quando houver noites suficientes para comparar |
| 4 | 2027-01-01 | **Desenhar uma zona no mapa** e ver lá a velocidade e os atrasos. | Ideia |
| 5 | 2027-01-01 | **Rever um dia em vídeo**: todos os autocarros a andar, com a cor do atraso. | Ideia |
| 6 | 2027-01-01 | **Mapa de fundo guardado no nosso servidor**, para não depender do OpenFreeMap. | Ideia, antes de divulgar o site |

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
- Ferramenta: [Terra Draw](https://github.com/JamesLMilner/terra-draw) (MIT, cerca de 50 KB), só na página `/trocos`.
- Mostrar os troços dentro da zona: velocidade, tempo perdido e linhas, por hora e tipo de dia. Os dados já existem.
- Saber que troços caem na zona: conta simples no browser, ou [Turf](https://github.com/Turfjs/turf).

### 5. Rever um dia
- As posições já estão guardadas, cerca de uma por minuto; entre elas, seguir o percurso.
- Experimentar primeiro só com o MapLibre. [deck.gl](https://github.com/visgl/deck.gl) (MIT) está feito para isto, mas pesa cerca de 1,3 MB: só numa página própria.

### 6. Mapa de fundo próprio
- Ferramenta: [PMTiles](https://github.com/protomaps/PMTiles): um só ficheiro com o mapa da região de Braga.
- Falta ver: tamanho do ficheiro, adaptar o estilo do mapa, servir partes do ficheiro (pelo Caddy) e como o atualizar.
