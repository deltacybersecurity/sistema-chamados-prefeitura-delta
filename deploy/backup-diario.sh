#!/usr/bin/env bash
# Backup diário do Sistema de Chamados Delta (executado pelo backup-diario.timer).
#   1) Firestore -> /var/backups/firestore/*.json.gz   (somente leitura no banco)
#   2) Anexos    -> /var/backups/anexos/AAAA-MM-DD/     (cópia com hard links:
#      arquivo igual ao do dia anterior não ocupa espaço de novo)
# Mantém 30 dias de cada.  Logs: journalctl -u backup-diario -n 50
set -uo pipefail
FALHOU=0

/opt/delta-anexos/venv/bin/python /opt/helpdesk-deploy/backup_firestore.py || FALHOU=1

ORIGEM=/opt/delta-anexos/uploads/
DEST=/var/backups/anexos
HOJE=$(date +%F)
mkdir -p "$DEST" && chmod 700 "$DEST"
ULTIMO=$(ls -1d "$DEST"/20??-??-?? 2>/dev/null | grep -v "/$HOJE$" | tail -n1)
if [[ -n "$ULTIMO" ]]; then
    rsync -a --delete --link-dest="$ULTIMO" "$ORIGEM" "$DEST/$HOJE/" || FALHOU=1
else
    rsync -a "$ORIGEM" "$DEST/$HOJE/" || FALHOU=1
fi
echo "[backup] anexos: $(find "$DEST/$HOJE" -type f | wc -l) arquivos em $DEST/$HOJE ($(du -sh "$DEST" | cut -f1) no total)"
ls -1d "$DEST"/20??-??-?? 2>/dev/null | head -n -30 | xargs -r rm -rf

# 3) Cópia fora da VPS (Google Drive, remote "gdrive" do rclone com escopo
#    drive.file: só enxerga os arquivos que ele mesmo criou). Só "copy", nunca
#    "sync": nada é apagado no Drive, nem quando some da VPS.
if command -v rclone >/dev/null && rclone listremotes 2>/dev/null | grep -q '^gdrive:$'; then
    PASTA=gdrive:Backup-Helpdesk-Delta
    rclone copy /var/backups/firestore "$PASTA/firestore" --max-age 72h || FALHOU=1
    rclone copy "$DEST/$HOJE" "$PASTA/anexos" || FALHOU=1
    echo "[backup] cópia no Google Drive: $(rclone size "$PASTA" 2>/dev/null | tr '\n' ' ')"
else
    echo "[backup] Google Drive não configurado (rclone remote 'gdrive') — cópia externa pulada"
fi

exit $FALHOU
