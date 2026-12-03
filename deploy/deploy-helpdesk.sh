#!/usr/bin/env bash
# Deploy automático do Helpdesk (Sistema de Chamados Delta) na VPS.
#
# A cada execução, confere o último commit da branch "main" no GitHub.
# Se mudou desde o último deploy:
#   1) copia public/ para a pasta do site (/var/www/helpdesk);
#   2) se server/app.py mudou, atualiza a API de anexos (/opt/delta-anexos)
#      e reinicia o serviço delta-anexos.
#
# Roda pelo timer systemd deploy/helpdesk-deploy.timer (a cada 5 minutos).
# Para rodar na mão:   sudo /opt/helpdesk-deploy/deploy-helpdesk.sh
# Para forçar:         sudo FORCAR=1 /opt/helpdesk-deploy/deploy-helpdesk.sh
# Logs:                journalctl -u helpdesk-deploy -n 50
#
# Antes de cada troca, os arquivos que serão sobrescritos vão para
# /var/backups/helpdesk/<data>/ (mantém os 10 últimos).
# Não apaga nada do site: arquivos removidos do repositório continuam lá.

set -euo pipefail

REPO="deltacybersecurity/sistema-chamados-prefeitura-delta"
BRANCH="main"
SITE="/var/www/helpdesk"
API_DIR="/opt/delta-anexos"
ESTADO="/opt/helpdesk-deploy/ultimo_commit"
BACKUPS="/var/backups/helpdesk"

log() { echo "[deploy] $*"; }

SHA=$(curl -fsS --max-time 20 -H "Accept: application/vnd.github.sha" \
      "https://api.github.com/repos/$REPO/commits/$BRANCH")
if ! [[ "$SHA" =~ ^[0-9a-f]{40}$ ]]; then
    log "resposta inesperada do GitHub: ${SHA:0:80}"; exit 1
fi

ULTIMO=$(cat "$ESTADO" 2>/dev/null || true)
if [[ "$SHA" == "$ULTIMO" && -z "${FORCAR:-}" ]]; then
    exit 0   # nada novo
fi
log "novo commit ${SHA:0:7} (anterior: ${ULTIMO:0:7}) — atualizando"

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -fsSL --max-time 120 "https://codeload.github.com/$REPO/tar.gz/$SHA" -o "$TMP/repo.tgz"
tar -xzf "$TMP/repo.tgz" -C "$TMP"
SRC=$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -n1)
[[ -f "$SRC/public/index.html" && -f "$SRC/public/admin.html" ]] || { log "pacote sem public/ — abortado"; exit 1; }

# Backup do que vai ser sobrescrito
BK="$BACKUPS/$(date +%F-%H%M%S)-${SHA:0:7}"
mkdir -p "$BK/site"
( cd "$SRC/public" && find . -type f -print0 ) | while IFS= read -r -d '' f; do
    if [[ -f "$SITE/$f" ]]; then
        mkdir -p "$BK/site/$(dirname "$f")"
        cp -p "$SITE/$f" "$BK/site/$f"
    fi
done
ls -1dt "$BACKUPS"/*/ 2>/dev/null | tail -n +11 | xargs -r rm -rf

# 1) Site estático
find "$SRC/public" -type d -exec chmod 755 {} + && find "$SRC/public" -type f -exec chmod 644 {} +
cp -r "$SRC/public/." "$SITE/"
chown -R www-data:www-data "$SITE"
log "site atualizado em $SITE"

# 2) API de anexos (só se o app.py mudou)
if [[ -f "$SRC/server/app.py" ]] && ! cmp -s "$SRC/server/app.py" "$API_DIR/app.py"; then
    mkdir -p "$BK/api"
    cp -p "$API_DIR/app.py" "$BK/api/" 2>/dev/null || true
    python3 -m py_compile "$SRC/server/app.py"
    install -o www-data -g www-data -m 644 "$SRC/server/app.py" "$API_DIR/app.py"
    if ! cmp -s "$SRC/server/requirements.txt" "$API_DIR/requirements.txt"; then
        log "requirements.txt mudou — instalando dependências"
        install -o www-data -g www-data -m 644 "$SRC/server/requirements.txt" "$API_DIR/requirements.txt"
        "$API_DIR/venv/bin/pip" install -q -r "$API_DIR/requirements.txt"
    fi
    systemctl restart delta-anexos
    sleep 3
    if systemctl is-active --quiet delta-anexos; then
        log "API de anexos atualizada e reiniciada"
    else
        log "ERRO: delta-anexos não subiu — voltando o app.py anterior"
        install -o www-data -g www-data -m 644 "$BK/api/app.py" "$API_DIR/app.py"
        systemctl restart delta-anexos
        exit 1
    fi
fi

echo "$SHA" > "$ESTADO"
log "deploy concluído (${SHA:0:7}); backup em $BK"
