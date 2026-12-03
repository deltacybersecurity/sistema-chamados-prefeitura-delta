# -*- coding: utf-8 -*-
"""
Backup do Firestore do Sistema de Chamados Delta — SOMENTE LEITURA.

Exporta todas as coleções (e subcoleções) para um arquivo JSON compactado:
    /var/backups/firestore/firestore-AAAA-MM-DD-HHMM.json.gz
e apaga os arquivos com mais de 30 dias.

Usa a mesma chave de service account da API de anexos (/opt/delta-anexos).
Nunca grava nada no banco.

Rodar na mão:   sudo /opt/delta-anexos/venv/bin/python /opt/helpdesk-deploy/backup_firestore.py
Logs:           journalctl -u firestore-backup -n 50
"""
import base64
import datetime
import gzip
import json
import os
import sys
import time

import firebase_admin
from firebase_admin import credentials, firestore

CRED = os.environ.get('FIREBASE_CRED', '/opt/delta-anexos/sistema-chamados-firebase-adminsdk.json')
DESTINO = os.environ.get('BACKUP_DIR', '/var/backups/firestore')
DIAS = int(os.environ.get('BACKUP_DIAS', '30'))


def valor(v):
    if isinstance(v, datetime.datetime):
        return {'__ts__': v.isoformat()}
    if isinstance(v, bytes):
        return {'__bytes__': base64.b64encode(v).decode()}
    if isinstance(v, dict):
        return {k: valor(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [valor(x) for x in v]
    if hasattr(v, 'latitude') and hasattr(v, 'longitude'):
        return {'__geo__': [v.latitude, v.longitude]}
    if hasattr(v, 'path') and hasattr(v, 'id'):  # DocumentReference
        return {'__ref__': v.path}
    return v


def exportar_colecao(col, contagem):
    docs = {}
    for snap in col.stream():
        item = {'dados': valor(snap.to_dict() or {})}
        subs = {}
        for sub in snap.reference.collections():
            subs[sub.id] = exportar_colecao(sub, contagem)
        if subs:
            item['subcolecoes'] = subs
        docs[snap.id] = item
        contagem[0] += 1
    return docs


def main():
    os.makedirs(DESTINO, mode=0o700, exist_ok=True)
    firebase_admin.initialize_app(credentials.Certificate(CRED))
    db = firestore.client()

    contagem = [0]
    tudo = {}
    for col in db.collections():
        tudo[col.id] = exportar_colecao(col, contagem)

    nome = time.strftime('firestore-%Y-%m-%d-%H%M.json.gz')
    caminho = os.path.join(DESTINO, nome)
    tmp = caminho + '.tmp'
    with gzip.open(tmp, 'wt', encoding='utf-8') as f:
        json.dump({'gerado_em': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                   'projeto': firebase_admin.get_app().project_id,
                   'colecoes': tudo}, f, ensure_ascii=False)
    os.chmod(tmp, 0o600)
    os.replace(tmp, caminho)

    resumo = ', '.join(f'{k}={len(v)}' for k, v in tudo.items())
    print(f'[backup] {contagem[0]} documentos ({resumo}) -> {caminho} '
          f'({os.path.getsize(caminho)//1024} KB)')

    limite = time.time() - DIAS * 86400
    for arq in os.listdir(DESTINO):
        p = os.path.join(DESTINO, arq)
        if arq.startswith('firestore-') and arq.endswith('.json.gz') and os.path.getmtime(p) < limite:
            os.remove(p)
            print(f'[backup] removido antigo: {arq}')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print(f'[backup] ERRO: {e!r}', file=sys.stderr)
        sys.exit(1)
