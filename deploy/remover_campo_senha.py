# -*- coding: utf-8 -*-
"""
Remove o campo "senha" (texto puro, não usado pelo login) das coleções
"admins" e "tecnicos" do Firestore — com backup antes e opção de restaurar.

O login do sistema é pelo Firebase Authentication; nenhuma linha do código lê
o campo "senha". Nenhum valor de senha é exibido na tela.

Uso (na VPS):
  PY=/opt/delta-anexos/venv/bin/python
  $PY remover_campo_senha.py verificar              # só conta, não altera nada
  $PY remover_campo_senha.py remover --nome Lucas   # backup + remove de UM documento de admins
  $PY remover_campo_senha.py remover --todos        # backup + remove de admins e tecnicos
  $PY remover_campo_senha.py restaurar ARQUIVO      # devolve os campos do backup
Backups: /var/backups/firestore/senhas-*.json (só root lê)
"""
import json
import os
import sys
import time

import firebase_admin
from firebase_admin import credentials, firestore

CRED = '/opt/delta-anexos/sistema-chamados-firebase-adminsdk.json'
DIR = '/var/backups/firestore'
COLECOES = ('admins', 'tecnicos')

firebase_admin.initialize_app(credentials.Certificate(CRED))
db = firestore.client()


def docs_com_senha():
    for col in COLECOES:
        for snap in db.collection(col).stream():
            d = snap.to_dict() or {}
            if 'senha' in d:
                yield col, snap.id, d


def verificar():
    for col in COLECOES:
        total = com = 0
        for snap in db.collection(col).stream():
            total += 1
            d = snap.to_dict() or {}
            if 'senha' in d:
                com += 1
                print(f"  {col}/{snap.id[:6]}…  nome={d.get('nome', '?')!r}  tem senha (valor oculto)")
        print(f"[verificar] {col}: {com} de {total} documentos têm o campo senha")


def backup(alvos):
    os.makedirs(DIR, mode=0o700, exist_ok=True)
    caminho = os.path.join(DIR, time.strftime('senhas-%Y-%m-%d-%H%M%S.json'))
    with open(os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as f:
        json.dump([{'col': c, 'id': i, 'senha': d['senha']} for c, i, d in alvos], f)
    print(f'[backup] {len(alvos)} campo(s) salvos em {caminho}')
    return caminho


def remover(argumentos):
    alvos = list(docs_com_senha())
    if '--nome' in argumentos:
        nome = argumentos[argumentos.index('--nome') + 1]
        alvos = [a for a in alvos if a[0] == 'admins' and a[2].get('nome') == nome]
        if len(alvos) != 1:
            print(f'[remover] esperava 1 documento em admins com nome={nome!r}, achei {len(alvos)} — nada alterado')
            sys.exit(1)
    elif '--todos' not in argumentos:
        print('[remover] use --nome NOME ou --todos'); sys.exit(1)
    if not alvos:
        print('[remover] nenhum campo senha encontrado — nada a fazer'); return
    backup(alvos)
    for col, i, d in alvos:
        db.collection(col).document(i).update({'senha': firestore.DELETE_FIELD})
        print(f"[remover] {col}/{i[:6]}… ({d.get('nome', '?')}) — campo senha removido")


def restaurar(arquivo):
    itens = json.load(open(arquivo))
    for it in itens:
        db.collection(it['col']).document(it['id']).update({'senha': it['senha']})
        print(f"[restaurar] {it['col']}/{it['id'][:6]}… — campo senha devolvido")


if __name__ == '__main__':
    acao = sys.argv[1] if len(sys.argv) > 1 else 'verificar'
    if acao == 'verificar':
        verificar()
    elif acao == 'remover':
        remover(sys.argv[2:])
    elif acao == 'restaurar':
        restaurar(sys.argv[2])
    else:
        print(__doc__)
