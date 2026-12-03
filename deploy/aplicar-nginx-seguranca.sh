#!/usr/bin/env bash
# Aplica no nginx da VPS, com backup e volta automática se algo falhar:
#   - cabeçalhos de segurança no site do Helpdesk (snippet incluído no server 443);
#   - /uploads/ passa pela API (que confere login) em vez de "alias" direto do disco.
# Uso (root):  bash aplicar-nginx-seguranca.sh caminho/do/nginx-helpdesk-seguranca.conf
set -euo pipefail
SNIPPET_SRC="$1"
SITE=/etc/nginx/sites-available/helpdesk
[[ -f "$SITE" ]] || SITE=$(readlink -f /etc/nginx/sites-enabled/helpdesk)
BK=/root/backup-nginx-$(date +%F-%H%M%S)
cp -a /etc/nginx "$BK"
echo "[nginx] backup completo em $BK"

install -m 644 "$SNIPPET_SRC" /etc/nginx/snippets/helpdesk-seguranca.conf

python3 - "$SITE" <<'PY'
import re, sys
p = sys.argv[1]
s = open(p, encoding='utf-8').read()
inc = '    include /etc/nginx/snippets/helpdesk-seguranca.conf;\n'
# 1) inclui os cabeçalhos no bloco 443 (logo após o ssl_dhparam), uma vez só
if 'helpdesk-seguranca.conf' not in s:
    s, n = re.subn(r'(\n(\s*)ssl_dhparam [^\n]*;\n)', lambda m: m.group(1) + inc, s, count=1)
    assert n == 1, 'não achei ssl_dhparam no bloco 443'
# 2) /uploads/ pela API (com cabeçalhos repetidos: location com add_header
#    próprio não herda os do server)
novo = ('    location /uploads/ {\n'
        '        include /etc/nginx/snippets/helpdesk-seguranca.conf;\n'
        '        proxy_pass http://127.0.0.1:5001;\n'
        '        proxy_set_header Host $host;\n'
        '        proxy_set_header Authorization $http_authorization;\n'
        '        proxy_set_header X-Real-IP $remote_addr;\n'
        '        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;\n'
        '        proxy_set_header X-Forwarded-Proto $scheme;\n'
        '    }\n')
s, n = re.subn(r'[ \t]*location /uploads/ \{[^}]*\}\n', novo, s, count=1)
assert n == 1, 'não achei location /uploads/'
open(p, 'w', encoding='utf-8').write(s)
PY

if nginx -t 2>&1; then
    systemctl reload nginx
    echo "[nginx] OK — aplicado e recarregado"
else
    echo "[nginx] ERRO no teste — voltando o backup"
    rm -rf /etc/nginx && cp -a "$BK" /etc/nginx && nginx -t && systemctl reload nginx
    exit 1
fi
