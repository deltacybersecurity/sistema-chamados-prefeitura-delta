# -*- coding: utf-8 -*-
"""
Troca o site antigo do Firebase Hosting (sistema-chamados-c3e61.web.app e
.firebaseapp.com) por um redirecionamento 301 para o helpdesk na VPS.

A versão antiga (agosto/2026) não tinha as correções de segurança e usava o
mesmo banco. Quem abrir o endereço antigo cai direto no sistema atual.

Usa a API do Firebase Hosting com a service account que já está na VPS
(/opt/delta-anexos). Para desfazer: Console do Firebase > Hosting > histórico
de versões > "Reverter" na versão anterior.

Uso:  /opt/delta-anexos/venv/bin/python redirecionar_firebase_hosting.py [--aplicar]
      (sem --aplicar só mostra a versão atual e o que seria feito)
"""
import json
import sys

import google.auth.transport.requests
from google.oauth2 import service_account

CRED = '/opt/delta-anexos/sistema-chamados-firebase-adminsdk.json'
SITE = 'sistema-chamados-c3e61'
DESTINO = 'https://helpdesk.deltacybersecurity.com.br/index.html'
API = f'https://firebasehosting.googleapis.com/v1beta1/sites/{SITE}'

cred = service_account.Credentials.from_service_account_file(
    CRED, scopes=['https://www.googleapis.com/auth/firebase.hosting',
                  'https://www.googleapis.com/auth/cloud-platform'])
sessao = google.auth.transport.requests.AuthorizedSession(cred)


def chamar(metodo, url, **kw):
    r = sessao.request(metodo, url, timeout=60, **kw)
    if r.status_code >= 300:
        print(f'[hosting] ERRO {r.status_code} em {metodo} {url}\n{r.text[:800]}')
        sys.exit(1)
    return r.json() if r.text else {}


atual = chamar('GET', f'{API}/releases?pageSize=1').get('releases', [])
if atual:
    v = atual[0]['version']
    print(f"[hosting] versão no ar: {v['name'].split('/')[-1]} "
          f"({v.get('fileCount', '?')} arquivos, publicada {atual[0].get('releaseTime')})")
    print(f"[hosting] config atual: {json.dumps(v.get('config', {}))[:300]}")

if '--aplicar' not in sys.argv:
    print(f'[hosting] simulação: redirecionaria tudo para {DESTINO}. Rode com --aplicar.')
    sys.exit(0)

versao = chamar('POST', f'{API}/versions', json={
    'config': {'redirects': [{'glob': '**', 'statusCode': 301, 'location': DESTINO}]}})
nome = versao['name']
chamar('PATCH', f'https://firebasehosting.googleapis.com/v1beta1/{nome}',
       params={'update_mask': 'status'}, json={'status': 'FINALIZED'})
rel = chamar('POST', f'{API}/releases', params={'versionName': nome},
             json={'message': 'Redireciona para o helpdesk na VPS (versão antiga sem correções de segurança)'})
print(f"[hosting] OK — release {rel['name'].split('/')[-1]}: tudo redireciona para {DESTINO}")
