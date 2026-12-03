// Módulo compartilhado de anexos (fotos/arquivos) dos chamados.
// Usado por painel.html (usuário) e admin.html (técnico) — mantém a lógica
// de seleção, upload e exibição em um único lugar.
//
// Os arquivos NÃO vão para o Firebase — ficam salvos em disco na própria VPS,
// através da API Flask em server/app.py. O Firestore continua guardando só
// os metadados do anexo (nome, tipo, tamanho, url) dentro do chamado.

// Se a API (server/app.py) estiver no mesmo domínio do site (Nginx fazendo
// proxy de /api e /uploads pro Flask), deixe "". Se ela rodar num
// domínio/porta diferente, troque para algo como "https://api.seudominio.com.br".
export const UPLOAD_API_ORIGIN = "";

export const ANEXO_ACCEPT = "image/*,application/pdf,.doc,.docx,.xls,.xlsx,.txt";
export const ANEXO_MAX_MB = 10;
export const ANEXO_MAX_FILES = 5;

// Nome e url dos anexos vêm do Firestore (o cliente grava): sempre escapar.
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
// Só aceita links para a nossa pasta de uploads (bloqueia "javascript:" e sites externos).
const urlSegura = (u) => (typeof u === "string" && u.startsWith(UPLOAD_API_ORIGIN + "/uploads/")) ? esc(u) : "#";

// ===== Anexos protegidos por login =====
// O servidor só entrega /uploads/... com o token do Firebase no cabeçalho
// Authorization. Como <img src> e <a href> não mandam cabeçalho, os anexos são
// desenhados com data-anexo-src / data-anexo-href e este módulo baixa cada um
// com o token e troca por uma URL local (blob:). Um MutationObserver faz isso
// automaticamente para qualquer anexo que aparecer na tela.
let obterToken = null;
const cacheBlobs = new Map();   // url -> Promise<blobUrl>

/** Chamar uma vez por página, depois do login: configurarAnexos({ obterToken: () => auth.currentUser.getIdToken() }) */
export function configurarAnexos(opcoes) {
    obterToken = opcoes.obterToken;
    hidratarAnexos(document);
    new MutationObserver((mudancas) => {
        for (const m of mudancas) for (const n of m.addedNodes) if (n.nodeType === 1) hidratarAnexos(n);
    }).observe(document.body, { childList: true, subtree: true });
}

function baixarAnexo(url) {
    if (!cacheBlobs.has(url)) {
        const p = (async () => {
            const token = obterToken ? await obterToken() : null;
            const resp = await fetch(url, token ? { headers: { "Authorization": `Bearer ${token}` } } : {});
            if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
            return URL.createObjectURL(await resp.blob());
        })();
        p.catch(() => cacheBlobs.delete(url));   // falhou: tenta de novo na próxima vez
        cacheBlobs.set(url, p);
    }
    return cacheBlobs.get(url);
}

function hidratarAnexos(raiz) {
    const alvos = raiz.matches?.("[data-anexo-src],[data-anexo-href]") ? [raiz] : [];
    alvos.push(...(raiz.querySelectorAll?.("[data-anexo-src],[data-anexo-href]") || []));
    for (const el of alvos) {
        const ehImg = el.hasAttribute("data-anexo-src");
        const url = el.getAttribute(ehImg ? "data-anexo-src" : "data-anexo-href");
        el.removeAttribute(ehImg ? "data-anexo-src" : "data-anexo-href");
        baixarAnexo(url)
            .then(blobUrl => { if (ehImg) el.src = blobUrl; else el.href = blobUrl; })
            .catch(e => { console.warn("[anexos] não foi possível carregar", url, e.message); el.classList.add("anexo-erro-carga"); el.title = "Não foi possível carregar o anexo"; });
    }
}

export function iconeArquivo(tipo) {
    tipo = tipo || "";
    if (tipo.startsWith("image/")) return "bi-file-earmark-image";
    if (tipo === "application/pdf") return "bi-file-earmark-pdf";
    if (tipo.includes("word")) return "bi-file-earmark-word";
    if (tipo.includes("sheet") || tipo.includes("excel")) return "bi-file-earmark-excel";
    if (tipo.startsWith("text/")) return "bi-file-earmark-text";
    return "bi-file-earmark";
}

function formatarTamanho(bytes) {
    if (!bytes) return "";
    if (bytes < 1024) return bytes + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(0) + " KB";
    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}

/**
 * Mescla novos arquivos escolhidos com os já selecionados, validando
 * quantidade máxima e tamanho máximo por arquivo.
 * @returns {{arquivos: File[], erros: string[]}}
 */
export function adicionarArquivos(fileList, existentes) {
    const erros = [];
    const arquivos = [...existentes];
    for (const f of Array.from(fileList)) {
        if (arquivos.length >= ANEXO_MAX_FILES) {
            erros.push(`Máximo de ${ANEXO_MAX_FILES} anexos por envio.`);
            break;
        }
        if (f.size > ANEXO_MAX_MB * 1024 * 1024) {
            erros.push(`"${f.name}" excede ${ANEXO_MAX_MB}MB e foi ignorado.`);
            continue;
        }
        arquivos.push(f);
    }
    return { arquivos, erros };
}

/** HTML de pré-visualização (antes do envio). `onRemoveFn` é o nome global da função de remoção. */
export function renderPreview(arquivos, onRemoveFn) {
    if (!arquivos.length) return "";
    return arquivos.map((f, i) => {
        const isImg = f.type.startsWith("image/");
        const url = URL.createObjectURL(f);
        return `<div class="anexo-chip">
            ${isImg ? `<img src="${url}" class="anexo-thumb" alt="">` : `<i class="bi ${iconeArquivo(f.type)} anexo-file-ico"></i>`}
            <span class="anexo-nome" title="${esc(f.name)}">${esc(f.name)}</span>
            <span class="anexo-tam">${formatarTamanho(f.size)}</span>
            <button type="button" class="anexo-remove" onclick="${onRemoveFn}(${i})" aria-label="Remover anexo"><i class="bi bi-x"></i></button>
        </div>`;
    }).join("");
}

/**
 * Sobe os arquivos para a API de anexos (server/app.py), que salva em disco
 * na VPS dentro de `chamados/{chamadoId}/{pasta}/`.
 * @param {string} idToken - token do Firebase Auth do usuário logado (auth.currentUser.getIdToken()).
 * @param {string} chamadoId - id do documento do chamado no Firestore.
 * @param {"abertura"|"mensagens"} pasta
 * @param {File[]} arquivos
 * @returns {Promise<Array<{nome:string, tipo:string, tamanho:number, url:string, path:string}>>}
 */
export async function subirAnexos(idToken, chamadoId, pasta, arquivos) {
    const formData = new FormData();
    formData.append("pasta", pasta);
    arquivos.forEach(f => formData.append("arquivo", f));

    let resp;
    try {
        resp = await fetch(`${UPLOAD_API_ORIGIN}/api/chamados/${encodeURIComponent(chamadoId)}/anexos`, {
            method: "POST",
            headers: { "Authorization": `Bearer ${idToken}` },
            body: formData
        });
    } catch (e) {
        throw new Error("Sem conexão com o servidor de anexos.");
    }
    if (!resp.ok) {
        // Erros da própria API vêm em JSON ({erro}); os do nginx vêm em HTML,
        // então traduzo pelo status pra deixar claro onde está o problema.
        const corpo = await resp.json().catch(() => ({}));
        throw new Error(corpo.erro || mensagemErroHttp(resp.status));
    }
    const { anexos } = await resp.json();
    return anexos.map(a => ({ ...a, url: UPLOAD_API_ORIGIN + a.url }));
}

function mensagemErroHttp(status) {
    if (status === 404 || status === 405) return `API de anexos não encontrada (HTTP ${status}) — falta o proxy /api/ no nginx.`;
    if (status === 413) return "Arquivo grande demais para o servidor (HTTP 413) — ajuste client_max_body_size no nginx.";
    if (status === 502 || status === 503 || status === 504) return `Servidor de anexos fora do ar (HTTP ${status}).`;
    return `Falha ao enviar anexos (HTTP ${status}).`;
}

/** HTML dos anexos já enviados (cards/chat) — imagem clicável, demais arquivos como chip com ícone. */
export function renderAnexosEnviados(anexos) {
    if (!anexos || !anexos.length) return "";
    return `<div class="anexos-lista">${anexos.map(a => {
        const isImg = (a.tipo || "").startsWith("image/");
        const url = urlSegura(a.url), nome = esc(a.nome);
        // href/src reais são preenchidos por hidratarAnexos (download com token).
        // Imagens e PDF abrem numa aba; os demais baixam com o nome original.
        const abreNaAba = isImg || a.tipo === "application/pdf";
        const alvo = url === "#" ? `href="#"` : `href="#" data-anexo-href="${url}"`;
        return `<a ${alvo} ${abreNaAba ? 'target="_blank" rel="noopener"' : `download="${nome}"`} class="anexo-item" title="${nome}">
            ${isImg
                ? `<img ${url === "#" ? "" : `data-anexo-src="${url}"`} class="anexo-thumb" alt="${nome}">`
                : `<i class="bi ${iconeArquivo(a.tipo)} anexo-file-ico"></i><span class="anexo-item-nome">${nome}</span>`}
        </a>`;
    }).join("")}</div>`;
}
