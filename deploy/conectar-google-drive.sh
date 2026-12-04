#!/usr/bin/env bash
# Conecta o rclone da VPS ao Google Drive com escopo drive.file (o rclone só
# enxerga os arquivos que ele mesmo criar). Fluxo sem navegador na VPS:
#   1) mostra o link do Google; abra no navegador e autorize;
#   2) o Google manda para http://127.0.0.1:53682/?...code=...  (dá erro no PC,
#      é esperado) — copie esse endereço e cole quando pedido.
# O token nunca é exibido na tela.
set -uo pipefail
LOG=$(mktemp); chmod 600 "$LOG"
trap 'pkill -f "rclone authorize" 2>/dev/null; shred -u "$LOG" 2>/dev/null' EXIT

# {"scope":"drive.file"} em base64url
rclone authorize "drive" "eyJzY29wZSI6ImRyaXZlLmZpbGUifQ" >"$LOG" 2>&1 &
for _ in $(seq 20); do grep -q "53682/auth" "$LOG" && break; sleep 0.5; done
LOCAL=$(grep -oE "http://127.0.0.1:53682/auth\?state=[A-Za-z0-9_-]+" "$LOG" | head -1)
[[ -n "$LOCAL" ]] || { echo "ERRO: rclone não gerou o link"; exit 1; }
echo "LINK_GOOGLE=$(curl -s -o /dev/null -w '%{redirect_url}' "$LOCAL")"
echo
# Ignora linhas vazias/lixo (a colagem do Web Console pode chegar com uma
# quebra de linha antes) e só aceita o endereço de retorno do Google.
while true; do
    read -r -p "COLE AQUI o endereco da aba 127.0.0.1 (Ctrl+Shift+V) e aperte Enter: " URL || exit 1
    URL=$(printf '%s' "$URL" | tr -d '\r' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
    [[ "$URL" == http://127.0.0.1:53682/\?*code=* ]] && break
    [[ -n "$URL" ]] && echo "(isso não parece o endereço da aba 127.0.0.1 — tente de novo)"
done
curl -s "$URL" >/dev/null

# espera o rclone trocar o código pelo token (até 30 s)
for _ in $(seq 60); do grep -q "End paste" "$LOG" && break; sleep 0.5; done
BLOCO=$(sed -n '/--->/,/<---/p' "$LOG" | grep -v -e '--->' -e '<---' | tr -d ' \n\r')
[[ -n "$BLOCO" ]] || { echo "ERRO: o rclone não devolveu o token. Saída:"; grep -v -i token "$LOG" | tail -5; exit 1; }

# o resultado pode vir em JSON direto ou em base64url (rclone novo)
if [[ "$BLOCO" == \{* ]]; then JSON="$BLOCO"
else
    P=$(( (4 - ${#BLOCO} % 4) % 4 )); B64="$BLOCO$(printf '=%.0s' $(seq 1 $P) 2>/dev/null)"
    JSON=$(printf '%s' "$B64" | tr '_-' '/+' | base64 -d 2>/dev/null)
fi
# se vier embrulhado como {"token":"{...}"}, desembrulha
TOKEN=$(printf '%s' "$JSON" | python3 -c 'import json,sys; d=json.load(sys.stdin); t=d.get("token",d); print(t if isinstance(t,str) else json.dumps(t))' 2>/dev/null)
printf '%s' "$TOKEN" | grep -q '"refresh_token"' || { echo "ERRO: token em formato inesperado (não exibido)"; exit 1; }

# Guarda o token num arquivo só do root até confirmar que funcionou (se algo
# falhar daqui pra frente, dá para tentar de novo sem pedir outro código).
SALVO=/root/.rclone-token-pendente.json
( umask 077; printf '%s\n' "$TOKEN" > "$SALVO" )
unset JSON BLOCO B64

# Escreve a configuração direto (o "rclone config create" desta versão abre
# um novo pedido de autorização em vez de aceitar o token).
CONF=/root/.config/rclone/rclone.conf
mkdir -p "$(dirname "$CONF")" && chmod 700 "$(dirname "$CONF")"
[[ -f "$CONF" ]] && cp -p "$CONF" "$CONF.bak-$(date +%s)"
python3 - "$CONF" "$SALVO" <<'PY'
import configparser, sys
conf, salvo = sys.argv[1], sys.argv[2]
c = configparser.RawConfigParser()
c.read(conf)
if c.has_section('gdrive'):
    c.remove_section('gdrive')
c.add_section('gdrive')
c.set('gdrive', 'type', 'drive')
c.set('gdrive', 'scope', 'drive.file')
c.set('gdrive', 'token', open(salvo).read().strip())
with open(conf, 'w') as f:
    c.write(f)
PY
chmod 600 "$CONF"
unset TOKEN

if rclone mkdir gdrive:Backup-Helpdesk-Delta 2>/tmp/rclone-erro.txt; then
    shred -u "$SALVO"
    echo "GOOGLE_DRIVE_CONECTADO"
else
    echo "ERRO ao acessar o Drive (token guardado em $SALVO para nova tentativa):"
    tail -3 /tmp/rclone-erro.txt
fi
