# -*- coding: utf-8 -*-
"""
API de anexos (fotos/arquivos) dos chamados — Central Administrativa Delta.

Só existe pra isso: receber upload de arquivo do formulário de abertura de
chamado e do chat (painel.html / admin.html), salvar em disco na VPS e
devolver a URL. Os chamados, mensagens e status continuam 100% no Firestore,
como já era antes — esta API não lê nem escreve nada lá, exceto para
conferir se quem está enviando o arquivo tem permissão sobre o chamado
(dono do chamado ou técnico cadastrado em "admins").

Rodar em desenvolvimento:
    pip install -r requirements.txt
    cp .env.example .env   # preencher com o caminho da service account
    python app.py

Rodar em produção (VPS), atrás de Nginx:
    gunicorn app:app --bind 0.0.0.0:5001 --workers 2
"""
import os
import time
import uuid

from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS
from werkzeug.utils import secure_filename

import firebase_admin
from firebase_admin import credentials, auth, firestore

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, 'uploads')
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

CREDENTIALS_FILE = os.environ.get('FIREBASE_CREDENTIALS_FILE', 'sistema-chamados-firebase-adminsdk.json')
ALLOWED_ORIGIN = os.environ.get('ALLOWED_ORIGIN', '*')
PORT = int(os.environ.get('PORT', '5001'))

MAX_ARQUIVOS = 5
MAX_TAMANHO_MB = 10
MAX_TAMANHO_BYTES = MAX_TAMANHO_MB * 1024 * 1024
PASTAS_VALIDAS = {'abertura', 'mensagens'}
EXTENSOES_PERMITIDAS = {
    'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
    'gif': 'image/gif', 'webp': 'image/webp',
    'pdf': 'application/pdf',
    'doc': 'application/msword',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'xls': 'application/vnd.ms-excel',
    'xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    'txt': 'text/plain',
}

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = MAX_TAMANHO_BYTES * MAX_ARQUIVOS + (1 * 1024 * 1024)
CORS(app, resources={r"/api/*": {"origins": ALLOWED_ORIGIN}})

_cred_path = os.path.join(BASE_DIR, CREDENTIALS_FILE)
if not os.path.exists(_cred_path):
    raise RuntimeError(
        f'Credencial do Firebase Admin não encontrada em "{_cred_path}". '
        'Gere uma em Console do Firebase > Configurações do projeto > Contas de '
        'serviço > Gerar nova chave privada, salve nesta pasta e aponte o nome '
        'em FIREBASE_CREDENTIALS_FILE (.env).'
    )
firebase_admin.initialize_app(credentials.Certificate(_cred_path))
db_firestore = firestore.client()


class ErroRequisicao(Exception):
    def __init__(self, mensagem, status=400):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.status = status


@app.errorhandler(ErroRequisicao)
def _tratar_erro_requisicao(erro):
    return jsonify({'erro': erro.mensagem}), erro.status


def extensao_de(nome_arquivo):
    return nome_arquivo.rsplit('.', 1)[-1].lower() if '.' in nome_arquivo else ''


def usuario_autenticado():
    """Confere o token de ID do Firebase enviado em 'Authorization: Bearer <token>'.
    Levanta ErroRequisicao(401) se ausente/inválido. Retorna o uid."""
    cabecalho = request.headers.get('Authorization', '')
    if not cabecalho.startswith('Bearer '):
        raise ErroRequisicao('Token de autenticação ausente.', 401)
    token = cabecalho[len('Bearer '):].strip()
    try:
        # clock_skew_seconds: tolera o relógio da VPS alguns segundos adiantado/
        # atrasado em relação ao Google (senão dá "Token used too early").
        decodificado = auth.verify_id_token(token, clock_skew_seconds=30)
    except Exception as e:
        app.logger.error('Falha ao validar token do Firebase: %r', e)
        raise ErroRequisicao(f'Token de autenticação inválido ou expirado ({type(e).__name__}).', 401)
    return decodificado['uid']


# Cache curto das autorizações: cada miniatura de anexo é uma requisição, e sem
# isso cada uma faria 2-3 leituras no Firestore. 60 s é pouco o bastante para
# que uma reprovação/exclusão de cadastro passe a valer quase na hora.
_CACHE_AUTORIZACAO = {}
_CACHE_TTL = 60


def usuario_pode_acessar_chamado(uid, chamado_id):
    """Autoriza só um técnico (coleção 'admins') ou o dono do chamado com
    cadastro APROVADO — o mesmo isolamento das regras do Firestore."""
    chave = (uid, chamado_id)
    agora = time.time()
    em_cache = _CACHE_AUTORIZACAO.get(chave)
    if em_cache and agora - em_cache[1] < _CACHE_TTL:
        return em_cache[0]
    try:
        doc_admin = db_firestore.collection('admins').document(uid).get(timeout=15)
        if doc_admin.exists:
            permitido = True
        else:
            doc_usuario = db_firestore.collection('usuarios').document(uid).get(timeout=15)
            aprovado = doc_usuario.exists and (doc_usuario.to_dict() or {}).get('status') == 'aprovado'
            doc_chamado = db_firestore.collection('chamados').document(chamado_id).get(timeout=15)
            if not doc_chamado.exists:
                raise ErroRequisicao('Chamado não encontrado.', 404)
            permitido = aprovado and (doc_chamado.to_dict() or {}).get('ownerUid') == uid
    except ErroRequisicao:
        raise
    except Exception as e:
        app.logger.error('Falha ao consultar o Firestore: %r', e)
        raise ErroRequisicao(f'Servidor de anexos não conseguiu falar com o Firebase ({type(e).__name__}).', 502)
    if len(_CACHE_AUTORIZACAO) > 5000:
        _CACHE_AUTORIZACAO.clear()
    _CACHE_AUTORIZACAO[chave] = (permitido, agora)
    return permitido


@app.route('/api/saude')
def saude():
    """Diagnóstico da ponte VPS -> Firebase: abrir http://SEU_IP/api/saude."""
    resultado = {
        'api': 'ok',
        'projeto_firebase': firebase_admin.get_app().project_id,
        'hora_vps_utc': time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime()),
        'pasta_uploads_gravavel': os.access(UPLOAD_FOLDER, os.W_OK),
    }
    try:
        db_firestore.collection('admins').limit(1).get(timeout=15)
        resultado['firestore'] = 'ok'
    except Exception as e:
        app.logger.error('Diagnóstico: Firestore inacessível: %r', e)
        resultado['firestore'] = f'erro: {type(e).__name__}'
    return jsonify(resultado)


@app.route('/api/chamados/<chamado_id>/anexos', methods=['POST'])
def enviar_anexos(chamado_id):
    uid = usuario_autenticado()
    if not usuario_pode_acessar_chamado(uid, chamado_id):
        raise ErroRequisicao('Você não tem permissão sobre este chamado.', 403)

    pasta = request.form.get('pasta', 'mensagens')
    if pasta not in PASTAS_VALIDAS:
        raise ErroRequisicao('Pasta de destino inválida.')

    arquivos = request.files.getlist('arquivo')
    if not arquivos:
        raise ErroRequisicao('Nenhum arquivo enviado.')
    if len(arquivos) > MAX_ARQUIVOS:
        raise ErroRequisicao(f'Máximo de {MAX_ARQUIVOS} arquivos por envio.')

    chamado_id_seguro = secure_filename(chamado_id)
    pasta_destino = os.path.join(UPLOAD_FOLDER, 'chamados', chamado_id_seguro, pasta)
    os.makedirs(pasta_destino, exist_ok=True)

    anexos_salvos = []
    for arquivo in arquivos:
        nome_original = arquivo.filename or ''
        ext = extensao_de(nome_original)
        if ext not in EXTENSOES_PERMITIDAS:
            raise ErroRequisicao(f'Tipo de arquivo não permitido: "{nome_original}".')

        arquivo.seek(0, os.SEEK_END)
        tamanho = arquivo.tell()
        arquivo.seek(0)
        if tamanho > MAX_TAMANHO_BYTES:
            raise ErroRequisicao(f'"{nome_original}" excede {MAX_TAMANHO_MB}MB.')

        nome_salvo = f'{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}_{secure_filename(nome_original)}'
        caminho_absoluto = os.path.join(pasta_destino, nome_salvo)
        arquivo.save(caminho_absoluto)

        caminho_relativo = f'chamados/{chamado_id_seguro}/{pasta}/{nome_salvo}'
        anexos_salvos.append({
            'nome': nome_original,
            'tipo': EXTENSOES_PERMITIDAS[ext],
            'tamanho': tamanho,
            'url': f'/uploads/{caminho_relativo}',
            'path': caminho_relativo,
        })

    return jsonify({'anexos': anexos_salvos})


TIPOS_EXIBIDOS_NO_NAVEGADOR = {'png', 'jpg', 'jpeg', 'gif', 'webp', 'pdf'}


@app.route('/uploads/<path:caminho_relativo>')
def servir_anexo(caminho_relativo):
    """Entrega um anexo só para quem pode ver o chamado (dono aprovado ou técnico).
    O navegador manda o token no cabeçalho Authorization (ver js/anexos.js);
    o nginx encaminha /uploads/ para cá em vez de servir a pasta direto."""
    partes = caminho_relativo.split('/')
    if len(partes) != 4 or partes[0] != 'chamados' or partes[2] not in PASTAS_VALIDAS:
        raise ErroRequisicao('Arquivo não encontrado.', 404)
    uid = usuario_autenticado()
    if not usuario_pode_acessar_chamado(uid, partes[1]):
        raise ErroRequisicao('Você não tem permissão sobre este chamado.', 403)

    ext = extensao_de(partes[3])
    resposta = send_from_directory(UPLOAD_FOLDER, caminho_relativo,
                                   as_attachment=ext not in TIPOS_EXIBIDOS_NO_NAVEGADOR)
    resposta.headers['X-Content-Type-Options'] = 'nosniff'
    resposta.headers['Cache-Control'] = 'private, max-age=3600'
    resposta.headers['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return resposta


if __name__ == '__main__':
    # Só para desenvolvimento local. Em produção roda pelo gunicorn (systemd).
    app.run(host='127.0.0.1', port=PORT, debug=False)
