# OPL: lista de pontos em aberto

| N.º | Aberto em | Ponto | Estado |
|---|---|---|---|
| 1 | 2026-12-31 | **Rever a maneira de fazer o ranking dos mais atrasados** (`/atrasos`, secção "Os mais atrasados"). O critério atual não convence totalmente; falta definir o que mudar. | Aberto |

## Notas

### 1. Ranking dos mais atrasados
Como está hoje (`Atrasos.ranking` em `servidor.py`):
- Cada viagem vale o mesmo e conta com o seu atraso médio nas paragens.
- A ordem é a da mediana das viagens da linha, por sentido, ou do autocarro.
- Conta como atrasada uma viagem com mais de 5 min de atraso médio.
- Mínimo para entrar: 3 viagens no dia, 10 na semana, 20 no mês.
- Só entram viagens vistas em pelo menos metade do percurso.
