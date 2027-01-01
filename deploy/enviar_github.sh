#!/bin/sh
# Envia para o GitHub os commits que ainda lá não estão. Corre uma vez por dia pelo cron.
# O repositório é público: se algum commit novo tiver uma chave ou um dos textos de dados/privado.txt, não envia nada.
cd "$(dirname "$0")/.." || exit 1
diz() { echo "$(date '+%F %T') $*"; }
git fetch -q origin main || { diz 'FALHOU: sem acesso ao GitHub'; exit 1; }
n=$(git rev-list --count origin/main..main)
[ "$n" = 0 ] && { diz 'OK nada para enviar'; exit 0; }
[ -s dados/privado.txt ] || { diz 'FALHOU: falta dados/privado.txt'; exit 1; }
novo=$(mktemp) && trap 'rm -f "$novo"' EXIT
git log -p --format='%an %ae%n%B' origin/main..main > "$novo" || { diz 'FALHOU: não foi possível ler os commits'; exit 1; }
if grep -qE 'gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9]|BEGIN [A-Z ]*PRIVATE KEY|(password|secret|token|api_key)["'"'"' ]*[:=] *["'"'"'][^"'"'"' ]{8,}' "$novo" || grep -qiFf dados/privado.txt "$novo"; then
  diz 'PAROU: há dados privados nos commits novos'; exit 2
fi
git push -q origin main && diz "OK $n commits enviados" || { diz 'FALHOU: o envio não foi aceite'; exit 1; }
