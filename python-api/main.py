from datetime import datetime, timedelta, timezone
import os
import traceback
import hashlib
import hmac
import html
import json
import logging
from decimal import Decimal, InvalidOperation
import re
import secrets
import smtplib
import ssl
import threading
import time
from collections import deque
from pathlib import Path
from email.message import EmailMessage
from email.utils import formataddr
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import jwt
import mysql.connector
import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, status, Depends, BackgroundTasks, Request, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import OAuth2PasswordBearer
from fastapi.responses import RedirectResponse
from portfolio_storage import (
    LimiteUploadPortfolioMiddleware, PortfolioStorageError, SupabasePortfolioStorage,
    criar_caminho, ler_referencia, referencia_storage, validar_arquivo_portfolio,
)
from pydantic import BaseModel, Field
from typing import Optional, List, Literal
import bcrypt
from ia import (
    IAError, busca_fallback, interpretar_busca, moderar_texto, recomendar_artistas,
    resumir_conversa, sugerir_descricao_servico, sugerir_proposta, sugerir_respostas,
)

# Configuração ao lado da API; aceita BOM do Windows e preserva variáveis já exportadas.
load_dotenv(dotenv_path=Path(__file__).with_name(".env"), encoding="utf-8-sig", override=False)

app = FastAPI(
    title="Portal da Arte API",
    description="API FastAPI integrada diretamente com o banco de dados MySQL.",
    version="1.0.0"
)

asaas_logger = logging.getLogger("portal_da_arte.asaas")
if not asaas_logger.handlers:
    _asaas_handler = logging.StreamHandler()
    _asaas_handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    asaas_logger.addHandler(_asaas_handler)
asaas_logger.setLevel(logging.INFO)
asaas_logger.propagate = False

# ============================================================
# CONFIGURAÇÃO DE CORS (Essencial para React Native/Web)
# ============================================================
app.add_middleware(LimiteUploadPortfolioMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================
# CONFIGURAÇÕES SEGURAS (VIA VARIÁVEIS DE AMBIENTE)
# ============================================================

SECRET_KEY = os.getenv("SECRET_KEY", "chave_padrao_insegura_caso_falhe")
ALGORITHM = "HS256"

ACCESS_TOKEN_EXPIRE_MINUTES = 60
REFRESH_TOKEN_EXPIRE_DAYS = 30

oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/api/login"
)

# ============================================================
# CONFIGURAÇÃO DE HASH DE SENHA (DIRETO COM BCRYPT)
# ============================================================

def hash_senha(senha: str) -> str:
    senha_bytes = senha.encode('utf-8')[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(senha_bytes, salt).decode('utf-8')

def verificar_senha(senha_plana: str, senha_hash: str) -> bool:
    senha_bytes = senha_plana.encode('utf-8')[:72]
    hash_bytes = senha_hash.encode('utf-8')
    try:
        return bcrypt.checkpw(senha_bytes, hash_bytes)
    except Exception:
        return False


# ============================================================
# CONEXÃO COM MYSQL (COM CREDENCIAIS SEGURAS DO .ENV)
# ============================================================

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "portal_da_arte")
    )


# ============================================================
# MODELOS (PYDANTIC)
# ============================================================

class RefreshTokenRequest(BaseModel):
    refresh_token: str

class LoginRequest(BaseModel):
    usuario: str  # email
    senha: str

class CadastroRequest(BaseModel):
    email: str
    nome_completo: str
    senha: str
    tipo_documento: str  # 'cpf' ou 'cnpj'
    cpf: str | None = None
    cnpj: str | None = None
    estado: str | None = None
    cidade: str | None = None

class PerfilUpdate(BaseModel):
    nome_completo: str
    telefone: Optional[str] = None
    cidade: Optional[str] = None
    estado: Optional[str] = Field(None, max_length=2)
    tipo_documento: Optional[str] = None
    cpf: Optional[str] = None
    cnpj: Optional[str] = None
    foto_perfil: Optional[str] = None  # Recebe a imagem codificada em Base64
    biografia: Optional[str] = None
    categoria_atuacao: Optional[str] = Field(None, max_length=100)

class AtualizarEmailRequest(BaseModel):
    novo_email: str = Field(..., min_length=3, max_length=255)
    senha_atual: str = Field(..., min_length=1, max_length=128)

class AtualizarSenhaRequest(BaseModel):
    senha_atual: str = Field(..., min_length=1, max_length=128)
    nova_senha: str = Field(..., min_length=8, max_length=128)

class PerfilArtistaCreate(BaseModel):
    nome_artistico: str
    biografia: Optional[str] = None
    anos_experiencia: Optional[int] = None
    modalidade_atendimento: str = "ambos"
    cidade_atendimento: Optional[str] = None
    estado_atendimento: Optional[str] = None
    categoria_atuacao: Optional[str] = Field(None, max_length=100)
    preco_min: Optional[float] = Field(None, ge=0)
    preco_max: Optional[float] = Field(None, ge=0)

class PortfolioCreate(BaseModel):
    titulo: str = Field(..., min_length=1, max_length=150)
    descricao: Optional[str] = None

class ServicoCreate(BaseModel):
    titulo: str
    descricao: Optional[str] = None
    preco_min: Optional[float] = None
    preco_max: Optional[float] = None
    prazo_estimado_dias: Optional[int] = None
    modalidade: str = "ambos"

class ServicoPerfilItem(BaseModel):
    id: Optional[int] = None
    titulo: str = Field(..., min_length=1, max_length=150)
    descricao: Optional[str] = None
    preco_min: Optional[float] = Field(None, ge=0)
    preco_max: Optional[float] = Field(None, ge=0)
    modalidade: str = "ambos"

class DetalhesArtistaUpdate(BaseModel):
    nome_artistico: Optional[str] = Field(None, max_length=80)
    categorias: List[str] = []
    servicos: List[ServicoPerfilItem] = []
    modalidade_atendimento: str = "ambos"

class PropostaCreate(BaseModel):
    conversa_id: int = Field(..., gt=0)
    servico_id: Optional[int] = Field(None, gt=0)
    descricao_escopo: str = Field(..., min_length=10, max_length=5000)
    local_ou_modalidade: Optional[str] = Field(None, max_length=255)
    prazo_estimado: Optional[str] = Field(None, max_length=10)
    valor_proposto: float = Field(..., gt=0, le=100000000)

class PropostaResposta(BaseModel):
    acao: Literal["aceitar", "recusar"]


class CarrinhoCheckoutCreate(BaseModel):
    servico_ids: List[int] = Field(..., min_length=1, max_length=20)


class ConversaCreate(BaseModel):
    artista_id: int
    servico_id: Optional[int] = None

class MensagemCreate(BaseModel):
    conteudo: str = Field(..., min_length=1, max_length=500)

class PagamentoCreate(BaseModel):
    contrato_id: int
    etapa_id: Optional[int] = None
    valor: float
    metodo_pagamento: str

class AvaliacaoCreate(BaseModel):
    contrato_id: int
    avaliado_id: int
    nota: int = Field(..., ge=1, le=5)
    comentario: Optional[str] = None

class RecuperarSenhaRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)

class RedefinirSenhaRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=256)
    nova_senha: str = Field(..., min_length=8, max_length=72)


# ============================================================
# RECUPERAÇÃO DE SENHA (SMTP E TOKENS DE USO ÚNICO)
# ============================================================

logger = logging.getLogger(__name__)
RECUPERACAO_EXPIRA_MINUTOS = 30
RECUPERACAO_MENSAGEM = (
    "Se o e-mail informado estiver cadastrado, você receberá um link "
    "com as instruções para redefinir sua senha."
)
_recuperacao_por_ip = {}
_recuperacao_lock = threading.Lock()
_recuperacao_ultima_limpeza = 0.0


def carregar_config_recuperacao():
    """Valida a configuração antes de aceitar qualquer endereço de e-mail."""
    config = {
        "host": os.getenv("SMTP_HOST", "").strip(),
        "username": os.getenv("SMTP_USERNAME", "").strip(),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "from_email": os.getenv("SMTP_FROM_EMAIL", "").strip(),
        "from_name": os.getenv("SMTP_FROM_NAME", "Portal da Arte").strip(),
        "security": os.getenv("SMTP_SECURITY", "starttls").strip().lower(),
        "reset_url": os.getenv("PASSWORD_RESET_URL", "").strip(),
    }
    if not all(config[key] for key in ("host", "username", "password", "from_email", "reset_url")):
        raise ValueError("Configuração de recuperação incompleta")
    if config["security"] not in ("starttls", "ssl"):
        raise ValueError("SMTP precisa de STARTTLS ou SSL")
    config["port"] = int(os.getenv("SMTP_PORT", "465" if config["security"] == "ssl" else "587"))
    config["timeout"] = float(os.getenv("SMTP_TIMEOUT_SECONDS", "15"))
    if not 1 <= config["port"] <= 65535 or not 1 <= config["timeout"] <= 60:
        raise ValueError("Porta ou timeout SMTP inválido")
    if any("\r" in str(value) or "\n" in str(value) for value in config.values()):
        raise ValueError("Configuração de recuperação inválida")
    if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", config["from_email"]):
        raise ValueError("Remetente SMTP inválido")
    url = urlsplit(config["reset_url"])
    # A propriedade port também rejeita portas não numéricas e fora do intervalo.
    porta_url = url.port
    if porta_url is not None and porta_url < 1:
        raise ValueError("Porta da URL de recuperação inválida")
    if (not url.hostname or url.username or url.password or url.fragment
            or re.search(r"\s", config["reset_url"])):
        raise ValueError("URL de recuperação inválida")
    if url.scheme != "https" and not (
        url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
    ):
        raise ValueError("URL pública de recuperação precisa de HTTPS")
    return config


def limitar_recuperacao_por_ip(endereco_ip):
    """Limite local ao processo; em múltiplos workers, usar também o proxy."""
    global _recuperacao_ultima_limpeza
    agora = time.monotonic()
    inicio_janela = agora - 15 * 60
    with _recuperacao_lock:
        if agora - _recuperacao_ultima_limpeza >= 60 or len(_recuperacao_por_ip) >= 10000:
            expirados = [ip for ip, tentativas in _recuperacao_por_ip.items()
                         if not tentativas or tentativas[-1] <= inicio_janela]
            for ip in expirados:
                del _recuperacao_por_ip[ip]
            _recuperacao_ultima_limpeza = agora
        tentativas = _recuperacao_por_ip.get(endereco_ip)
        if tentativas is None:
            if len(_recuperacao_por_ip) >= 10000:
                raise HTTPException(status_code=429, detail="Muitas solicitações. Tente novamente mais tarde.")
            tentativas = deque()
            _recuperacao_por_ip[endereco_ip] = tentativas
        while tentativas and tentativas[0] <= inicio_janela:
            tentativas.popleft()
        if len(tentativas) >= 10:
            raise HTTPException(status_code=429, detail="Muitas solicitações. Tente novamente mais tarde.")
        tentativas.append(agora)


def enviar_email_recuperacao(config, email, token):
    url = urlsplit(config["reset_url"])
    parametros = [(chave, valor) for chave, valor in parse_qsl(url.query, keep_blank_values=True)
                  if chave != "token"]
    parametros.append(("token", token))
    link = urlunsplit((url.scheme, url.netloc, url.path, urlencode(parametros), ""))
    mensagem = EmailMessage()
    mensagem["Subject"] = "Redefina sua senha - Portal da Arte"
    mensagem["From"] = formataddr((config["from_name"], config["from_email"]))
    mensagem["To"] = email
    mensagem.set_content(
        "Olá!\n\nRecebemos uma solicitação para redefinir sua senha no Portal da Arte.\n"
        f"Acesse o link abaixo, válido por {RECUPERACAO_EXPIRA_MINUTOS} minutos e para um único uso:\n\n"
        f"{link}\n\nSe você não fez esta solicitação, ignore este e-mail. "
        "Sua senha só será alterada quando você confirmar uma nova senha.\n"
    )
    mensagem.add_alternative(
        "<html><body><p>Olá!</p><p>Recebemos uma solicitação para redefinir sua senha "
        "no Portal da Arte.</p>"
        f'<p><a href="{html.escape(link, quote=True)}">Redefinir minha senha</a></p>'
        f"<p>O link é válido por {RECUPERACAO_EXPIRA_MINUTOS} minutos e para um único uso.</p>"
        "<p>Se você não fez esta solicitação, ignore este e-mail. "
        "Sua senha só será alterada quando você confirmar uma nova senha.</p></body></html>",
        subtype="html",
    )
    contexto_tls = ssl.create_default_context()
    if config["security"] == "ssl":
        servidor = smtplib.SMTP_SSL(config["host"], config["port"],
                                   timeout=config["timeout"], context=contexto_tls)
    else:
        servidor = smtplib.SMTP(config["host"], config["port"], timeout=config["timeout"])
    with servidor:
        servidor.ehlo()
        if config["security"] == "starttls":
            servidor.starttls(context=contexto_tls)
            servidor.ehlo()
        servidor.login(config["username"], config["password"])
        recusados = servidor.send_message(mensagem)
        if recusados:
            raise smtplib.SMTPRecipientsRefused(recusados)


def processar_recuperacao_senha(email, config):
    """O trabalho com banco/SMTP ocorre após a resposta neutra ao solicitante."""
    conexao = None
    cursor = None
    token_id = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, email FROM usuarios WHERE email_normalizado = LOWER(%s) "
            "AND status IN ('ativo', 'pendente_verificacao') FOR UPDATE",
            (email,),
        )
        usuario = cursor.fetchone()
        if not usuario:
            return
        # O bloqueio do usuário serializa o limite da conta entre processos.
        cursor.execute(
            "SELECT COUNT(*) AS total_hora, "
            "SUM(criado_em > DATE_SUB(UTC_TIMESTAMP(), INTERVAL 60 SECOND)) AS total_minuto "
            "FROM tokens_usuario WHERE usuario_id = %s AND tipo = 'redefinicao_senha' "
            "AND criado_em > DATE_SUB(UTC_TIMESTAMP(), INTERVAL 1 HOUR)",
            (usuario["id"],),
        )
        limites = cursor.fetchone()
        if limites["total_hora"] >= 5 or (limites["total_minuto"] or 0) >= 1:
            return
        token = secrets.token_urlsafe(32)
        hash_token = hashlib.sha256(token.encode("utf-8")).hexdigest()
        cursor.execute(
            "INSERT INTO tokens_usuario (usuario_id, tipo, hash_token, expira_em, criado_em) "
            "VALUES (%s, 'redefinicao_senha', %s, "
            "DATE_ADD(UTC_TIMESTAMP(), INTERVAL 30 MINUTE), UTC_TIMESTAMP())",
            (usuario["id"], hash_token),
        )
        token_id = cursor.lastrowid
        conexao.commit()
        # Links anteriores continuam válidos até um reset ter sido concluído.
        enviar_email_recuperacao(config, usuario["email"], token)
    except Exception as err:
        if conexao:
            try:
                conexao.rollback()
                if token_id is not None:
                    cursor.execute(
                        "DELETE FROM tokens_usuario WHERE id = %s "
                        "AND tipo = 'redefinicao_senha' AND usado_em IS NULL",
                        (token_id,),
                    )
                    conexao.commit()
            except Exception:
                logger.error("Não foi possível remover um token de recuperação após falha de envio.")
        # Não registrar destinatário, token, senha, credenciais ou exceção completa.
        logger.error("Falha no processamento da recuperação de senha (%s).", type(err).__name__)
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


def versao_senha(senha_hash):
    """Vincula JWTs à credencial atual sem expor o hash bcrypt nos tokens."""
    return hmac.new(SECRET_KEY.encode("utf-8"), senha_hash.encode("utf-8"), hashlib.sha256).hexdigest()


# ============================================================
# JWT (TOKENS)
# ============================================================

def criar_access_token(
    usuario_id: int,
    email: str,
    status_usuario: str,
    senha_hash: str
):
    expiracao = (
        datetime.now(timezone.utc)
        + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    payload = {
        "sub": str(usuario_id),
        "email": email,
        "status": status_usuario,
        "type": "access",
        "pwdv": versao_senha(senha_hash),
        "exp": expiracao
    }

    token = jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )

    return token


def criar_refresh_token(
    usuario_id: int,
    senha_hash: str
):
    expiracao = (
        datetime.now(timezone.utc)
        + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS)
    )

    payload = {
        "sub": str(usuario_id),
        "type": "refresh",
        "pwdv": versao_senha(senha_hash),
        "exp": expiracao
    }

    token = jwt.encode(
        payload,
        SECRET_KEY,
        algorithm=ALGORITHM
    )

    return token


def get_usuario_atual(
    token: str = Depends(oauth2_scheme)
):
    credenciais_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Token inválido ou expirado. Entre novamente.",
        headers={"WWW-Authenticate": "Bearer"}
    )
    conexao = None
    cursor = None
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        usuario_id = payload.get("sub")
        versao = payload.get("pwdv")
        if usuario_id is None or payload.get("type") != "access" or not isinstance(versao, str):
            raise credenciais_exception
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT email, senha_hash, status FROM usuarios WHERE id = %s", (int(usuario_id),))
        usuario = cursor.fetchone()
        if (not usuario or usuario["status"] not in ('ativo', 'pendente_verificacao')
                or not hmac.compare_digest(versao, versao_senha(usuario["senha_hash"]))):
            raise credenciais_exception
        return {"id": int(usuario_id), "email": usuario["email"]}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Token expirado")
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise credenciais_exception
    except HTTPException:
        raise
    except Exception as err:
        logger.error("Falha ao validar sessão (%s).", type(err).__name__)
        raise HTTPException(status_code=503, detail="Não foi possível validar a sessão. Tente novamente.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


# ============================================================
# STATUS DA API
# ============================================================

@app.get("/", tags=["Status"])
def read_root():
    return {"message": "API do Portal da Arte conectada ao banco de dados", "status": "online"}


# ============================================================
# CADASTRO DE NOVO USUÁRIO (COM HASH DE SENHA)
# ============================================================

@app.post("/api/cadastro")
def cadastrar_usuario(request: CadastroRequest):
    conexao = None
    cursor = None

    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        query_check = "SELECT id FROM usuarios WHERE email_normalizado = LOWER(%s)"
        cursor.execute(query_check, (request.email.strip(),))
        if cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Este e-mail já está cadastrado."
            )

        senha_criptografada = hash_senha(request.senha)

        query_usuario = """
            INSERT INTO usuarios (id_publico, email, email_normalizado, senha_hash, status)
            VALUES (UUID(), %s, LOWER(%s), %s, 'ativo')
        """
        cursor.execute(query_usuario, (request.email, request.email, senha_criptografada))
        usuario_id = cursor.lastrowid

        query_perfil = """
            INSERT INTO perfis (usuario_id, nome_completo, cidade, estado, tipo_documento, cpf, cnpj)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(
            query_perfil,
            (
                usuario_id,
                request.nome_completo,
                request.cidade,
                request.estado,
                request.tipo_documento,
                request.cpf,
                request.cnpj,
            )
        )

        conexao.commit()

        return {
            "status": "sucesso",
            "mensagem": "Usuário cadastrado com sucesso!"
        }

    except Exception as err:
        if conexao:
            conexao.rollback()
        print("--- ERRO NO CADASTRO ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


# ============================================================
# LOGIN E RECUPERAÇÃO DE SENHA
# ============================================================

@app.post("/api/login")
def login(request: LoginRequest):
    conexao = None
    cursor = None

    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        query = """
            SELECT
                id,
                email,
                senha_hash,
                status
            FROM usuarios
            WHERE email_normalizado = LOWER(%s)
        """

        cursor.execute(query, (request.usuario.strip(),))
        usuario_encontrado = cursor.fetchone()

        if not usuario_encontrado:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="E-mail ou senha incorretos"
            )

        if usuario_encontrado["status"] == 'bloqueado' or usuario_encontrado["status"] == 'suspenso':
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Esta conta está bloqueada ou suspensa."
            )

        if not verificar_senha(request.senha, usuario_encontrado["senha_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="E-mail ou senha incorretos"
            )

        update_query = "UPDATE usuarios SET ultimo_login_em = NOW() WHERE id = %s"
        cursor.execute(update_query, (usuario_encontrado["id"],))
        conexao.commit()

        access_token = criar_access_token(
            usuario_encontrado["id"],
            usuario_encontrado["email"],
            usuario_encontrado["status"],
            usuario_encontrado["senha_hash"]
        )

        refresh_token = criar_refresh_token(
            usuario_encontrado["id"],
            usuario_encontrado["senha_hash"]
        )

        return {
            "status": "sucesso",
            "access_token": access_token,
            "refresh_token": refresh_token,
            "token_type": "bearer",
            "usuario": {
                "id": usuario_encontrado["id"],
                "email": usuario_encontrado["email"],
                "status": usuario_encontrado["status"]
            }
        }

    except HTTPException as he:
        raise he
    except Exception as err:
        print("--- ERRO NO LOGIN ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )

    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


@app.post("/api/recuperar-senha", tags=["Auth"])
def recuperar_senha(request: RecuperarSenhaRequest, background_tasks: BackgroundTasks, http_request: Request):
    email = request.email.strip().lower()
    if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", email):
        raise HTTPException(status_code=422, detail="Informe um e-mail válido.")
    try:
        config = carregar_config_recuperacao()
    except (ValueError, TypeError):
        logger.error("Configuração de recuperação de senha ausente ou inválida.")
        raise HTTPException(status_code=503, detail="Recuperação de senha temporariamente indisponível. Tente novamente mais tarde.")
    limitar_recuperacao_por_ip(http_request.client.host if http_request.client else "desconhecido")
    background_tasks.add_task(processar_recuperacao_senha, email, config)
    return {"status": "sucesso", "mensagem": RECUPERACAO_MENSAGEM}


@app.post("/api/redefinir-senha", tags=["Auth"])
def redefinir_senha(request: RedefinirSenhaRequest):
    if not request.nova_senha.strip():
        raise HTTPException(status_code=422, detail="A senha não pode conter apenas espaços.")
    if len(request.nova_senha.encode("utf-8")) > 72:
        raise HTTPException(status_code=422, detail="A senha deve ter no máximo 72 bytes em UTF-8. Reduza seu tamanho.")
    erro_token = HTTPException(status_code=400, detail="Link inválido ou expirado. Solicite uma nova recuperação de senha.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", request.token):
        raise erro_token
    hash_token = hashlib.sha256(request.token.encode("utf-8")).hexdigest()
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT usuario_id FROM tokens_usuario WHERE hash_token = %s "
            "AND tipo = 'redefinicao_senha' LIMIT 1", (hash_token,),
        )
        candidato = cursor.fetchone()
        if not candidato:
            raise erro_token
        # A mesma ordem de locks na emissão e no consumo impede uso concorrente.
        cursor.execute("SELECT id, status FROM usuarios WHERE id = %s FOR UPDATE", (candidato["usuario_id"],))
        usuario = cursor.fetchone()
        if not usuario or usuario["status"] not in ('ativo', 'pendente_verificacao'):
            raise erro_token
        cursor.execute(
            "SELECT id FROM tokens_usuario WHERE usuario_id = %s AND hash_token = %s "
            "AND tipo = 'redefinicao_senha' AND usado_em IS NULL "
            "AND expira_em > UTC_TIMESTAMP() FOR UPDATE", (usuario["id"], hash_token),
        )
        if not cursor.fetchone():
            raise erro_token
        senha_hash = hash_senha(request.nova_senha)
        cursor.execute("UPDATE usuarios SET senha_hash = %s WHERE id = %s", (senha_hash, usuario["id"]))
        cursor.execute(
            "UPDATE tokens_usuario SET usado_em = UTC_TIMESTAMP() WHERE usuario_id = %s "
            "AND tipo = 'redefinicao_senha' AND usado_em IS NULL", (usuario["id"],),
        )
        cursor.execute(
            "UPDATE sessoes SET revogado_em = UTC_TIMESTAMP() WHERE usuario_id = %s AND revogado_em IS NULL",
            (usuario["id"],),
        )
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Senha redefinida com sucesso. Entre com sua nova senha."}
    except HTTPException:
        if conexao:
            conexao.rollback()
        raise
    except Exception as err:
        if conexao:
            conexao.rollback()
        logger.error("Falha ao redefinir senha (%s).", type(err).__name__)
        raise HTTPException(status_code=500, detail="Não foi possível redefinir sua senha. Tente novamente.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


# ============================================================
# REFRESH TOKEN
# ============================================================

@app.post("/api/refresh")
def refresh_token(request: RefreshTokenRequest):
    credenciais_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Refresh token inválido ou expirado. Entre novamente."
    )
    conexao = None
    cursor = None
    try:
        payload = jwt.decode(request.refresh_token, SECRET_KEY, algorithms=[ALGORITHM])
        usuario_id = payload.get("sub")
        versao = payload.get("pwdv")
        if usuario_id is None or payload.get("type") != "refresh" or not isinstance(versao, str):
            raise credenciais_exception
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, email, status, senha_hash FROM usuarios WHERE id = %s AND status = 'ativo'",
            (int(usuario_id),),
        )
        usuario = cursor.fetchone()
        if not usuario or not hmac.compare_digest(versao, versao_senha(usuario["senha_hash"])):
            raise credenciais_exception
        novo_access_token = criar_access_token(
            usuario["id"], usuario["email"], usuario["status"], usuario["senha_hash"]
        )
        return {"access_token": novo_access_token, "token_type": "bearer"}
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Refresh token expirado")
    except (jwt.InvalidTokenError, ValueError, TypeError):
        raise credenciais_exception
    except HTTPException:
        raise
    except Exception as err:
        logger.error("Falha ao renovar sessão (%s).", type(err).__name__)
        raise HTTPException(status_code=500, detail="Não foi possível renovar a sessão. Tente novamente.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


# ============================================================
# CONFIGURAÇÕES DA CONTA (E-MAIL E SENHA)
# ============================================================

@app.put("/api/conta/email", tags=["Conta"])
def atualizar_email_conta(
    request: AtualizarEmailRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Altera o e-mail de login após confirmar a senha atual."""
    novo_email = request.novo_email.strip().lower()
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", novo_email):
        raise HTTPException(status_code=422, detail="Informe um endereço de e-mail válido.")
    if len(novo_email.encode("utf-8")) > 255:
        raise HTTPException(status_code=422, detail="O e-mail informado é muito longo.")

    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, email, senha_hash, status FROM usuarios WHERE id = %s FOR UPDATE",
            (current_user["id"],),
        )
        usuario = cursor.fetchone()
        if not usuario or usuario["status"] not in ("ativo", "pendente_verificacao"):
            raise HTTPException(status_code=401, detail="Não foi possível validar sua conta. Entre novamente.")
        if not verificar_senha(request.senha_atual, usuario["senha_hash"]):
            raise HTTPException(status_code=403, detail="A senha atual está incorreta.")
        if novo_email == usuario["email"].strip().lower():
            raise HTTPException(status_code=422, detail="O novo e-mail deve ser diferente do atual.")

        cursor.execute(
            "SELECT id FROM usuarios WHERE email_normalizado = %s AND id <> %s LIMIT 1",
            (novo_email, usuario["id"]),
        )
        if cursor.fetchone():
            raise HTTPException(status_code=409, detail="Este e-mail já está vinculado a outra conta.")

        cursor.execute(
            "UPDATE usuarios SET email = %s, email_normalizado = %s WHERE id = %s",
            (novo_email, novo_email, usuario["id"]),
        )
        conexao.commit()
        return {
            "status": "sucesso",
            "email": novo_email,
            "mensagem": "E-mail atualizado com sucesso.",
        }
    except mysql.connector.IntegrityError as err:
        if conexao:
            conexao.rollback()
        if getattr(err, "errno", None) == 1062:
            raise HTTPException(status_code=409, detail="Este e-mail já está vinculado a outra conta.")
        logger.error("Falha de integridade ao atualizar e-mail (%s).", type(err).__name__)
        raise HTTPException(status_code=400, detail="Não foi possível atualizar o e-mail informado.")
    except HTTPException:
        if conexao:
            conexao.rollback()
        raise
    except Exception as err:
        if conexao:
            conexao.rollback()
        logger.error("Falha ao atualizar e-mail da conta (%s).", type(err).__name__)
        raise HTTPException(status_code=500, detail="Não foi possível atualizar o e-mail. Tente novamente.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


@app.put("/api/conta/senha", tags=["Conta"])
def atualizar_senha_conta(
    request: AtualizarSenhaRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Altera a senha e invalida sessões e tokens emitidos com a credencial anterior."""
    nova_senha_bytes = request.nova_senha.encode("utf-8")
    if len(nova_senha_bytes) < 8 or len(nova_senha_bytes) > 72:
        raise HTTPException(status_code=422, detail="A nova senha deve ter entre 8 e 72 bytes em UTF-8.")
    if not request.nova_senha.strip():
        raise HTTPException(status_code=422, detail="A nova senha não pode conter apenas espaços.")

    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT id, senha_hash, status FROM usuarios WHERE id = %s FOR UPDATE",
            (current_user["id"],),
        )
        usuario = cursor.fetchone()
        if not usuario or usuario["status"] not in ("ativo", "pendente_verificacao"):
            raise HTTPException(status_code=401, detail="Não foi possível validar sua conta. Entre novamente.")
        if not verificar_senha(request.senha_atual, usuario["senha_hash"]):
            raise HTTPException(status_code=403, detail="A senha atual está incorreta.")
        if verificar_senha(request.nova_senha, usuario["senha_hash"]):
            raise HTTPException(status_code=422, detail="Escolha uma senha diferente da atual.")

        nova_senha_hash = hash_senha(request.nova_senha)
        cursor.execute(
            "UPDATE usuarios SET senha_hash = %s WHERE id = %s",
            (nova_senha_hash, usuario["id"]),
        )
        cursor.execute(
            "UPDATE tokens_usuario SET usado_em = UTC_TIMESTAMP() "
            "WHERE usuario_id = %s AND tipo = 'redefinicao_senha' AND usado_em IS NULL",
            (usuario["id"],),
        )
        cursor.execute(
            "UPDATE sessoes SET revogado_em = UTC_TIMESTAMP() "
            "WHERE usuario_id = %s AND revogado_em IS NULL",
            (usuario["id"],),
        )
        conexao.commit()
        return {
            "status": "sucesso",
            "requer_novo_login": True,
            "mensagem": "Senha alterada com sucesso. Entre novamente com sua nova senha.",
        }
    except HTTPException:
        if conexao:
            conexao.rollback()
        raise
    except Exception as err:
        if conexao:
            conexao.rollback()
        logger.error("Falha ao atualizar senha da conta (%s).", type(err).__name__)
        raise HTTPException(status_code=500, detail="Não foi possível atualizar a senha. Tente novamente.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


# ============================================================
# PERFIS E DADOS DO USUÁRIO LOGADO
# ============================================================

@app.get("/api/perfis/me", tags=["Perfil"])
def obter_perfil_logado(current_user: dict = Depends(get_usuario_atual)):
    """Retorna os dados cadastrados, foto de perfil, verificação de artista e estatísticas reais do usuário logado."""
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        usuario_id = current_user["id"]

        query = """
            SELECT 
                u.id, 
                u.email, 
                u.status,
                p.nome_completo, 
                p.telefone, 
                p.cidade, 
                p.estado, 
                p.tipo_documento, 
                p.cpf, 
                p.cnpj,
                p.foto_perfil_url
            FROM usuarios u
            LEFT JOIN perfis p ON u.id = p.usuario_id
            WHERE u.id = %s
        """
        cursor.execute(query, (usuario_id,))
        usuario = cursor.fetchone()

        if not usuario:
            raise HTTPException(status_code=404, detail="Usuário não encontrado.")

        cursor.execute("""
            SELECT nome_artistico, biografia, anos_experiencia, modalidade_atendimento, cidade_atendimento, estado_atendimento, categoria_atuacao
            FROM perfis_artista 
            WHERE usuario_id = %s
        """, (usuario_id,))
        artista = cursor.fetchone()
        cursor.execute("""
            SELECT preco_min, preco_max
            FROM servicos WHERE artista_id = %s ORDER BY id ASC LIMIT 1
        """, (usuario_id,))
        precos_artista = cursor.fetchone() or {"preco_min": None, "preco_max": None}

        is_artista = False
        nome_artistico = None
        biografia = None
        categoria_atuacao = None
        estatisticas = {
            "avaliacao_media": "0.0",
            "total_contratacoes": 0,
            "total_favoritos": 0
        }

        if artista:
            is_artista = True
            nome_artistico = artista["nome_artistico"]
            biografia = artista["biografia"]
            categoria_atuacao = artista.get("categoria_atuacao")

            try:
                cursor.execute("SELECT COUNT(*) as total FROM contratos WHERE artista_id = %s", (usuario_id,))
                res_contratacoes = cursor.fetchone()
                if res_contratacoes:
                    estatisticas["total_contratacoes"] = res_contratacoes["total"]
            except Exception:
                pass

            try:
                cursor.execute("SELECT AVG(nota) as media, COUNT(*) as favs FROM avaliacoes WHERE avaliado_id = %s", (usuario_id,))
                res_fav = cursor.fetchone()
                if res_fav and res_fav["media"] is not None:
                    estatisticas["avaliacao_media"] = f"{float(res_fav['media']):.1f}"
                else:
                    estatisticas["avaliacao_media"] = "0.0"
            except Exception:
                estatisticas["avaliacao_media"] = "0.0"

        dados_resposta = {
            "id": usuario["id"],
            "email": usuario["email"],
            "nome_completo": usuario["nome_completo"],
            "telefone": usuario["telefone"],
            "cidade": usuario["cidade"],
            "estado": usuario["estado"],
            "tipo_documento": usuario["tipo_documento"],
            "cpf": usuario["cpf"],
            "cnpj": usuario["cnpj"],
            "foto_perfil": usuario["foto_perfil_url"],
            "is_artista": is_artista,  # Retorna True apenas se o usuário tiver perfil de artista
            "nome_artistico": nome_artistico,
            "biografia": biografia,
            "categoria_atuacao": categoria_atuacao,
            "preco_min": float(precos_artista["preco_min"]) if precos_artista.get("preco_min") is not None else None,
            "preco_max": float(precos_artista["preco_max"]) if precos_artista.get("preco_max") is not None else None,
            "estatisticas": estatisticas
        }

        return {
            "status": "sucesso",
            "dados": dados_resposta
        }

    except HTTPException as he:
        raise he
    except Exception as err:
        print("--- ERRO EM /api/perfis/me (GET) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.put("/api/perfis/me", tags=["Perfil"])
def atualizar_perfil_logado(perfil: PerfilUpdate, current_user: dict = Depends(get_usuario_atual)):
    """Atualiza o perfil sem inventar documento e preserva o documento obrigatório do cadastro."""
    usuario_id = current_user["id"]
    conexao = None
    cursor = None

    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        cursor.execute(
            "SELECT usuario_id, tipo_documento, cpf, cnpj FROM perfis WHERE usuario_id = %s",
            (usuario_id,)
        )
        db_perfil = cursor.fetchone()

        # O documento é obrigatório no cadastro. Na tela de edição, porém, o usuário
        # pode alterar apenas nome/localização/biografia: nesse caso, preserve o documento
        # que já está no banco, sem gerar CPF/CNPJ fictício nem trocar seu tipo.
        cpf_enviado = ''.join(ch for ch in (perfil.cpf or '') if ch.isdigit()) or None
        cnpj_enviado = ''.join(ch for ch in (perfil.cnpj or '') if ch.isdigit()) or None

        if cpf_enviado and cnpj_enviado:
            raise HTTPException(status_code=422, detail="Informe apenas CPF ou CNPJ, não ambos.")

        documento_enviado = bool(cpf_enviado or cnpj_enviado)

        if documento_enviado:
            if cpf_enviado:
                if len(cpf_enviado) != 11:
                    raise HTTPException(status_code=422, detail="O CPF deve conter 11 dígitos.")
                tipo_doc = "cpf"
                cpf_val, cnpj_val = cpf_enviado, None
            else:
                if len(cnpj_enviado) != 14:
                    raise HTTPException(status_code=422, detail="O CNPJ deve conter 14 dígitos.")
                tipo_doc = "cnpj"
                cpf_val, cnpj_val = None, cnpj_enviado
        else:
            if not db_perfil:
                raise HTTPException(
                    status_code=422,
                    detail="O perfil ainda não possui documento cadastrado. Informe o CPF ou CNPJ usado no cadastro."
                )
            tipo_doc = db_perfil.get("tipo_documento")
            cpf_val = db_perfil.get("cpf")
            cnpj_val = db_perfil.get("cnpj")
            if tipo_doc == "cpf" and not cpf_val:
                raise HTTPException(status_code=422, detail="O CPF do cadastro não foi encontrado. Informe o CPF para continuar.")
            if tipo_doc == "cnpj" and not cnpj_val:
                raise HTTPException(status_code=422, detail="O CNPJ do cadastro não foi encontrado. Informe o CNPJ para continuar.")
            if tipo_doc not in ("cpf", "cnpj"):
                raise HTTPException(status_code=422, detail="O tipo de documento cadastrado é inválido. Informe CPF ou CNPJ.")

        if not db_perfil:
            query_insert = """
                INSERT INTO perfis
                    (usuario_id, nome_completo, telefone, cidade, estado,
                     tipo_documento, cpf, cnpj, foto_perfil_url)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """
            cursor.execute(query_insert, (
                usuario_id, perfil.nome_completo, perfil.telefone, perfil.cidade,
                perfil.estado, tipo_doc, cpf_val, cnpj_val, perfil.foto_perfil
            ))
        else:
            query_update = """
                UPDATE perfis
                SET nome_completo = %s,
                    telefone = %s,
                    cidade = %s,
                    estado = %s,
                    tipo_documento = %s,
                    cpf = %s,
                    cnpj = %s,
                    foto_perfil_url = COALESCE(%s, foto_perfil_url)
                WHERE usuario_id = %s
            """
            cursor.execute(query_update, (
                perfil.nome_completo, perfil.telefone, perfil.cidade,
                perfil.estado, tipo_doc, cpf_val, cnpj_val,
                perfil.foto_perfil, usuario_id
            ))

        if perfil.biografia is not None:
            cursor.execute(
                "UPDATE perfis_artista SET biografia = %s WHERE usuario_id = %s",
                (perfil.biografia, usuario_id)
            )
        if perfil.categoria_atuacao is not None:
            cursor.execute(
                "UPDATE perfis_artista SET categoria_atuacao = %s WHERE usuario_id = %s",
                (perfil.categoria_atuacao.strip() or None, usuario_id)
            )

        conexao.commit()
        return {"status": "sucesso", "mensagem": "Perfil atualizado com sucesso"}

    except mysql.connector.IntegrityError as err:
        if conexao:
            conexao.rollback()
        print("--- ERRO DE INTEGRIDADE EM /api/perfis/me (PUT) ---")
        traceback.print_exc()
        if getattr(err, "errno", None) == 1062:
            raise HTTPException(
                status_code=409,
                detail="Este CPF ou CNPJ já está cadastrado em outra conta. Confira o documento informado."
            )
        raise HTTPException(
            status_code=400,
            detail="Os dados informados não atendem às regras do cadastro."
        )
    except HTTPException:
        if conexao:
            conexao.rollback()
        raise
    except Exception:
        if conexao:
            conexao.rollback()
        print("--- ERRO EM /api/perfis/me (PUT) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail="Não foi possível atualizar o perfil. Tente novamente."
        )
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()




# ============================================================
# MENSAGENS E CONVERSAS REAIS
# ============================================================

MEDIA_MESSAGE_PREFIX = "__PA_MEDIA_V1__:"


def _decodificar_mensagem_midia(conteudo: str):
    if not isinstance(conteudo, str) or not conteudo.startswith(MEDIA_MESSAGE_PREFIX):
        return None
    try:
        data = json.loads(conteudo[len(MEDIA_MESSAGE_PREFIX):])
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    tipo = data.get("type")
    referencia = data.get("ref")
    legenda = data.get("caption") or ""
    if tipo not in ("image", "video") or not isinstance(referencia, str) or not referencia.startswith("supabase://"):
        return None
    if not isinstance(legenda, str):
        legenda = ""
    return {"type": tipo, "ref": referencia, "caption": legenda[:500]}


def _serializar_mensagem(row: dict, usuario_id: int):
    resultado = dict(row)
    resultado["id"] = str(resultado["id"])
    resultado["fromMe"] = int(resultado["remetente_id"]) == int(usuario_id)
    midia = _decodificar_mensagem_midia(resultado.get("conteudo") or "")
    if midia:
        resultado["text"] = midia["caption"]
        resultado["media_type"] = midia["type"]
        resultado["media_url"] = None
        try:
            referencia = ler_referencia(midia["ref"], int(resultado["remetente_id"]))
            if referencia:
                bucket, caminho = referencia
                storage = SupabasePortfolioStorage()
                if bucket == storage.config.bucket:
                    resultado["media_url"] = storage.signed_url(caminho)
        except PortfolioStorageError:
            # O texto da conversa continua disponível mesmo se o Storage estiver temporariamente fora.
            resultado["media_url"] = None
    else:
        resultado["text"] = resultado.get("conteudo") or ""
        resultado["media_type"] = None
        resultado["media_url"] = None
    resultado["time"] = resultado["criado_em"].strftime("%H:%M") if resultado.get("criado_em") else ""
    resultado["criado_em"] = resultado["criado_em"].isoformat() if resultado.get("criado_em") else None
    return resultado

@app.get("/api/conversas", tags=["Mensagens"])
def listar_conversas(current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        usuario_id = current_user["id"]
        cursor.execute("""
            SELECT
                c.id,
                c.contratante_id,
                c.artista_id,
                c.servico_id,
                (c.contratante_id = %s) AS pode_solicitar,
                CASE WHEN c.contratante_id = %s THEN c.artista_id ELSE c.contratante_id END AS outro_usuario_id,
                COALESCE(pa.nome_artistico, p.nome_completo, u.email, 'Usuário') AS nome,
                p.foto_perfil_url AS foto_perfil,
                COALESCE((
                    SELECT m.conteudo FROM mensagens m
                    WHERE m.conversa_id = c.id
                    ORDER BY m.criado_em DESC, m.id DESC LIMIT 1
                ), '') AS ultima_mensagem,
                (
                    SELECT m.criado_em FROM mensagens m
                    WHERE m.conversa_id = c.id
                    ORDER BY m.criado_em DESC, m.id DESC LIMIT 1
                ) AS ultima_mensagem_em,
                (
                    SELECT COUNT(*) FROM mensagens m
                    WHERE m.conversa_id = c.id
                      AND m.remetente_id <> %s
                      AND m.lida = 0
                ) AS nao_lidas
            FROM conversas c
            INNER JOIN usuarios u ON u.id = CASE
                WHEN c.contratante_id = %s THEN c.artista_id ELSE c.contratante_id END
            LEFT JOIN perfis p ON p.usuario_id = u.id
            LEFT JOIN perfis_artista pa ON pa.usuario_id = u.id
            WHERE c.contratante_id = %s OR c.artista_id = %s
            ORDER BY COALESCE(
                (SELECT m2.criado_em FROM mensagens m2
                 WHERE m2.conversa_id = c.id
                 ORDER BY m2.criado_em DESC, m2.id DESC LIMIT 1),
                c.criado_em
            ) DESC
        """, (usuario_id, usuario_id, usuario_id, usuario_id, usuario_id, usuario_id))
        rows = cursor.fetchall()
        for row in rows:
            row["pode_solicitar"] = bool(row.get("pode_solicitar"))
            if row.get("ultima_mensagem_em"):
                row["ultima_mensagem_em"] = row["ultima_mensagem_em"].isoformat()
            midia = _decodificar_mensagem_midia(row.get("ultima_mensagem") or "")
            if midia:
                tipo = "Vídeo" if midia["type"] == "video" else "Imagem"
                row["ultima_mensagem"] = midia["caption"] or f"📎 {tipo}"
            row["nao_lidas"] = int(row.get("nao_lidas") or 0)
        return {"conversas": rows}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível carregar as conversas.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/conversas", tags=["Mensagens"])
def criar_ou_obter_conversa(dados: ConversaCreate, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = current_user["id"]
        if usuario_id == dados.artista_id:
            raise HTTPException(status_code=400, detail="Você não pode iniciar uma conversa consigo mesmo.")
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (dados.artista_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Perfil de artista não encontrado.")
        cursor.execute("""
            SELECT id FROM conversas
            WHERE contratante_id = %s AND artista_id = %s
            ORDER BY id DESC LIMIT 1
        """, (usuario_id, dados.artista_id))
        row = cursor.fetchone()
        if row:
            conversa_id = int(row["id"])
        else:
            cursor.execute("""
                INSERT INTO conversas (contratante_id, artista_id, servico_id)
                VALUES (%s, %s, %s)
            """, (usuario_id, dados.artista_id, dados.servico_id))
            conexao.commit()
            conversa_id = int(cursor.lastrowid)
        return {"status": "sucesso", "conversa_id": conversa_id}
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível iniciar a conversa.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.get("/api/conversas/{conversa_id}/mensagens", tags=["Mensagens"])
def listar_mensagens(conversa_id: int, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        usuario_id = current_user["id"]
        cursor.execute("""
            SELECT id FROM conversas
            WHERE id = %s AND (contratante_id = %s OR artista_id = %s)
        """, (conversa_id, usuario_id, usuario_id))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        cursor.execute("""
            UPDATE mensagens SET lida = 1
            WHERE conversa_id = %s AND remetente_id <> %s AND lida = 0
        """, (conversa_id, usuario_id))
        conexao.commit()
        cursor.execute("""
            SELECT id, conversa_id, remetente_id, conteudo, criado_em, lida
            FROM mensagens WHERE conversa_id = %s
            ORDER BY criado_em ASC, id ASC
        """, (conversa_id,))
        rows = cursor.fetchall()
        return {"mensagens": [_serializar_mensagem(row, usuario_id) for row in rows]}
    except HTTPException:
        raise
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível carregar as mensagens.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/conversas/{conversa_id}/mensagens", tags=["Mensagens"])
def enviar_mensagem(conversa_id: int, dados: MensagemCreate, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        conteudo = dados.conteudo.strip()
        if not conteudo:
            raise HTTPException(status_code=400, detail="Digite uma mensagem antes de enviar.")
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        usuario_id = current_user["id"]
        cursor.execute("""
            SELECT id FROM conversas
            WHERE id = %s AND (contratante_id = %s OR artista_id = %s)
        """, (conversa_id, usuario_id, usuario_id))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        cursor.execute("""
            INSERT INTO mensagens (conversa_id, remetente_id, conteudo)
            VALUES (%s, %s, %s)
        """, (conversa_id, usuario_id, conteudo))
        message_id = cursor.lastrowid
        conexao.commit()
        cursor.execute("""
            SELECT id, conversa_id, remetente_id, conteudo, criado_em, lida
            FROM mensagens WHERE id = %s
        """, (message_id,))
        return {"status": "sucesso", "mensagem": _serializar_mensagem(cursor.fetchone(), usuario_id)}
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível enviar a mensagem.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/conversas/{conversa_id}/mensagens/arquivo", tags=["Mensagens"])
def enviar_midia_mensagem(
    conversa_id: int,
    arquivo: UploadFile = File(...),
    conteudo: str = Form("", max_length=500),
    current_user: dict = Depends(get_usuario_atual),
):
    """Envia imagem/vídeo de mensagem ao mesmo Storage privado já usado pelo portfólio."""
    conexao = None
    cursor = None
    storage = None
    caminho = None
    commit_ok = False
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT id FROM conversas
            WHERE id = %s AND (contratante_id = %s OR artista_id = %s)
        """, (conversa_id, usuario_id, usuario_id))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")

        storage = SupabasePortfolioStorage()
        metadata = validar_arquivo_portfolio(arquivo, storage.config.max_bytes)
        if metadata.tipo not in ("imagem", "video"):
            raise HTTPException(status_code=415, detail="Mensagens aceitam imagens ou vídeos.")
        storage.verificar_bucket_privado()
        caminho = criar_caminho(usuario_id, metadata.extensao)
        storage.upload(caminho, arquivo, metadata)
        marcador = MEDIA_MESSAGE_PREFIX + json.dumps({
            "type": "video" if metadata.tipo == "video" else "image",
            "ref": referencia_storage(storage.config.bucket, caminho),
            "caption": conteudo.strip()[:500],
            "name": metadata.nome,
        }, ensure_ascii=False, separators=(",", ":"))
        cursor.execute("""
            INSERT INTO mensagens (conversa_id, remetente_id, conteudo)
            VALUES (%s, %s, %s)
        """, (conversa_id, usuario_id, marcador))
        message_id = cursor.lastrowid
        conexao.commit()
        commit_ok = True
        cursor.execute("""
            SELECT id, conversa_id, remetente_id, conteudo, criado_em, lida
            FROM mensagens WHERE id = %s
        """, (message_id,))
        return {"status": "sucesso", "mensagem": _serializar_mensagem(cursor.fetchone(), usuario_id)}
    except HTTPException:
        if conexao: conexao.rollback()
        if caminho and storage and not commit_ok:
            try: storage.delete([caminho])
            except PortfolioStorageError: pass
        raise
    except PortfolioStorageError as error:
        if conexao: conexao.rollback()
        if caminho and storage and not commit_ok:
            try: storage.delete([caminho])
            except PortfolioStorageError: pass
        raise HTTPException(status_code=error.status_code, detail=error.detail) from None
    except Exception:
        if conexao: conexao.rollback()
        if caminho and storage and not commit_ok:
            try: storage.delete([caminho])
            except PortfolioStorageError: pass
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível enviar a mídia.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()
        try: arquivo.file.close()
        except Exception: pass


@app.get("/api/conversas/{conversa_id}/mensagens/{mensagem_id}/arquivo", tags=["Mensagens"])
def abrir_midia_mensagem(conversa_id: int, mensagem_id: int, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT m.remetente_id, m.conteudo
            FROM mensagens m
            INNER JOIN conversas c ON c.id = m.conversa_id
            WHERE m.id = %s AND m.conversa_id = %s
              AND (c.contratante_id = %s OR c.artista_id = %s)
        """, (mensagem_id, conversa_id, usuario_id, usuario_id))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Mídia não encontrada.")
        midia = _decodificar_mensagem_midia(row["conteudo"])
        if not midia:
            raise HTTPException(status_code=404, detail="Esta mensagem não possui mídia.")
        referencia = ler_referencia(midia["ref"], int(row["remetente_id"]))
        if not referencia:
            raise HTTPException(status_code=404, detail="Mídia não encontrada.")
        bucket, caminho = referencia
        storage = SupabasePortfolioStorage()
        if bucket != storage.config.bucket:
            raise HTTPException(status_code=503, detail="O bucket configurado não corresponde à mídia.")
        url = storage.signed_url(caminho)
        return RedirectResponse(url, status_code=307, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    except PortfolioStorageError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail) from None
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.delete("/api/conversas/{conversa_id}/mensagens/{mensagem_id}", tags=["Mensagens"])
def excluir_mensagem(conversa_id: int, mensagem_id: int, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT m.remetente_id, m.conteudo
            FROM mensagens m
            INNER JOIN conversas c ON c.id = m.conversa_id
            WHERE m.id = %s AND m.conversa_id = %s
              AND (c.contratante_id = %s OR c.artista_id = %s)
            FOR UPDATE
        """, (mensagem_id, conversa_id, usuario_id, usuario_id))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Mensagem não encontrada.")
        if int(row["remetente_id"]) != usuario_id:
            raise HTTPException(status_code=403, detail="Você só pode excluir as suas próprias mensagens.")
        midia = _decodificar_mensagem_midia(row["conteudo"])
        if midia:
            referencia = ler_referencia(midia["ref"], usuario_id)
            if referencia:
                bucket, caminho = referencia
                storage = SupabasePortfolioStorage()
                if bucket != storage.config.bucket:
                    raise HTTPException(status_code=503, detail="O bucket configurado não corresponde à mídia.")
                storage.delete([caminho])
        cursor.execute("DELETE FROM mensagens WHERE id = %s AND conversa_id = %s", (mensagem_id, conversa_id))
        conexao.commit()
        return {"status": "sucesso"}
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except PortfolioStorageError as error:
        if conexao: conexao.rollback()
        raise HTTPException(status_code=error.status_code, detail=error.detail) from None
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível excluir a mensagem.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


# ============================================================
# ARTISTA, MARKETPLACE, FINANCEIRO, AVALIAÇÕES E SUPORTE
# ============================================================

@app.get("/api/artistas", tags=["Artista"])
def listar_artistas():
    """Lista pública de artistas ativos para o Explorar e a pesquisa global."""
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                pa.usuario_id AS id,
                pa.usuario_id AS artista_id,
                pa.nome_artistico,
                pa.biografia,
                pa.anos_experiencia,
                pa.modalidade_atendimento,
                pa.categoria_atuacao,
                pa.cidade_atendimento,
                pa.estado_atendimento,
                pa.nota_media,
                pa.total_contratacoes,
                p.foto_perfil_url,
                p.cidade,
                p.estado,
                (SELECT COUNT(*) FROM avaliacoes av
                 WHERE av.avaliado_id = pa.usuario_id) AS total_avaliacoes,
                (SELECT COALESCE(AVG(av.nota), 0) FROM avaliacoes av
                 WHERE av.avaliado_id = pa.usuario_id) AS avaliacao_media
            FROM perfis_artista pa
            INNER JOIN usuarios u ON u.id = pa.usuario_id
            LEFT JOIN perfis p ON p.usuario_id = pa.usuario_id
            WHERE u.status = 'ativo'
              AND pa.aceitando_novas_solicitacoes = TRUE
            ORDER BY pa.nota_media DESC, pa.criado_em DESC
        """)
        artistas = cursor.fetchall()

        if not artistas:
            return {"artistas": []}

        ids = [artista["id"] for artista in artistas]
        placeholders = ",".join(["%s"] * len(ids))

        cursor.execute(f"""
            SELECT ac.artista_id, c.nome
            FROM artista_categorias ac
            INNER JOIN categorias c ON c.id = ac.categoria_id
            WHERE ac.artista_id IN ({placeholders}) AND c.ativo = TRUE
            ORDER BY c.nome
        """, tuple(ids))
        categorias_por_artista = {}
        for row in cursor.fetchall():
            categorias_por_artista.setdefault(row["artista_id"], []).append(row["nome"])

        cursor.execute(f"""
            SELECT id, artista_id, titulo, descricao, preco_min, preco_max,
                   prazo_estimado_dias, modalidade
            FROM servicos
            WHERE artista_id IN ({placeholders}) AND ativo = TRUE
            ORDER BY criado_em DESC
        """, tuple(ids))
        servicos_por_artista = {}
        for row in cursor.fetchall():
            servicos_por_artista.setdefault(row["artista_id"], []).append({
                "id": row["id"],
                "titulo": row["titulo"],
                "descricao": row["descricao"],
                "preco_min": float(row["preco_min"]) if row["preco_min"] is not None else None,
                "preco_max": float(row["preco_max"]) if row["preco_max"] is not None else None,
                "prazo_estimado_dias": row["prazo_estimado_dias"],
                "modalidade": row["modalidade"],
            })

        for artista in artistas:
            artista_id = artista["id"]
            artista["categorias"] = categorias_por_artista.get(artista_id, [])
            artista["servicos"] = servicos_por_artista.get(artista_id, [])
            artista["instrumentos"] = " ".join(
                item["titulo"] + " " + (item["descricao"] or "")
                for item in artista["servicos"]
            )
            artista["estilo_musical"] = " ".join(artista["categorias"])
            artista["nota_media"] = float(artista["nota_media"] or 0)
            artista["avaliacao_media"] = float(artista["avaliacao_media"] or 0)
            artista["total_avaliacoes"] = int(artista["total_avaliacoes"] or 0)
            artista["total_contratacoes"] = int(artista["total_contratacoes"] or 0)

        return {"artistas": artistas}

    except Exception as err:
        print("--- ERRO EM /api/artistas (GET) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail="Não foi possível carregar os artistas neste momento."
        )
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()



@app.post("/api/artistas", tags=["Artista"])
def tornar_se_artista(dados_artista: PerfilArtistaCreate, current_user: dict = Depends(get_usuario_atual)):
    usuario_id = current_user["id"]
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (usuario_id,))
        if cursor.fetchone():
            raise HTTPException(status_code=400, detail="Este usuário já possui um perfil de artista.")

        if dados_artista.preco_min is not None and dados_artista.preco_max is not None and dados_artista.preco_max < dados_artista.preco_min:
            raise HTTPException(status_code=400, detail="O preço máximo não pode ser menor que o preço mínimo.")

        query = """
            INSERT INTO perfis_artista (usuario_id, nome_artistico, biografia, anos_experiencia, modalidade_atendimento, cidade_atendimento, estado_atendimento, categoria_atuacao)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(query, (
            usuario_id, dados_artista.nome_artistico, dados_artista.biografia,
            dados_artista.anos_experiencia, dados_artista.modalidade_atendimento,
            dados_artista.cidade_atendimento, dados_artista.estado_atendimento,
            dados_artista.categoria_atuacao.strip() if dados_artista.categoria_atuacao else None
        ))
        if dados_artista.preco_min is not None or dados_artista.preco_max is not None:
            preco_min = dados_artista.preco_min if dados_artista.preco_min is not None else dados_artista.preco_max
            preco_max = dados_artista.preco_max if dados_artista.preco_max is not None else dados_artista.preco_min
            cursor.execute("""
                INSERT INTO servicos (artista_id, titulo, descricao, preco_min, preco_max, prazo_estimado_dias, modalidade)
                VALUES (%s, %s, %s, %s, %s, NULL, %s)
            """, (usuario_id, "Apresentação artística", "Valor inicial informado no cadastro do perfil artístico.", preco_min, preco_max, dados_artista.modalidade_atendimento))
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Perfil de artista criado com sucesso"}
    except HTTPException as he:
        raise he
    except Exception as err:
        if conexao: conexao.rollback()
        print("--- ERRO DETALHADO EM /api/artistas (POST) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no banco de dados: {str(err)}"
        )
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


class PrecoArtistaUpdate(BaseModel):
    preco_min: Optional[float] = Field(None, ge=0)
    preco_max: Optional[float] = Field(None, ge=0)


@app.put("/api/artistas/me/preco", tags=["Artista"])
def atualizar_preco_artista(dados: PrecoArtistaUpdate, current_user: dict = Depends(get_usuario_atual)):
    """Atualiza a faixa de preço pública do artista no serviço de referência."""
    usuario_id = current_user["id"]
    if dados.preco_min is not None and dados.preco_max is not None and dados.preco_max < dados.preco_min:
        raise HTTPException(status_code=422, detail="O preço máximo não pode ser menor que o preço mínimo.")
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (usuario_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=403, detail="É necessário ter um perfil de artista.")

        # O cadastro de artista cria um serviço de referência. Se ainda não existir,
        # cria-o; caso exista, atualiza somente o primeiro serviço para manter o valor editável.
        cursor.execute("SELECT id FROM servicos WHERE artista_id = %s AND ativo = TRUE ORDER BY id ASC LIMIT 1", (usuario_id,))
        servico = cursor.fetchone()
        preco_min = dados.preco_min
        preco_max = dados.preco_max
        if preco_min is None and preco_max is not None:
            preco_min = preco_max
        if preco_max is None and preco_min is not None:
            preco_max = preco_min
        if servico:
            cursor.execute("UPDATE servicos SET preco_min = %s, preco_max = %s WHERE id = %s AND artista_id = %s",
                           (preco_min, preco_max, servico["id"], usuario_id))
        elif preco_min is not None or preco_max is not None:
            cursor.execute("""INSERT INTO servicos (artista_id, titulo, descricao, preco_min, preco_max, modalidade)
                              VALUES (%s, %s, %s, %s, %s, %s)""",
                           (usuario_id, "Apresentação artística", "Valor de referência dos serviços artísticos.", preco_min, preco_max, "ambos"))
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Preço atualizado com sucesso."}
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except Exception as err:
        if conexao: conexao.rollback()
        print("--- ERRO EM /api/artistas/me/preco (PUT) ---")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível atualizar o preço do artista.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/artistas/servicos", tags=["Artista"])
def criar_servico_artista(servico: ServicoCreate, current_user: dict = Depends(get_usuario_atual)):
    usuario_id = current_user["id"]
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)

        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (usuario_id,))
        artista = cursor.fetchone()
        if not artista:
            raise HTTPException(status_code=403, detail="Usuário não possui perfil de artista cadastrado.")

        query = """
            INSERT INTO servicos (artista_id, titulo, descricao, preco_min, preco_max, prazo_estimado_dias, modalidade)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """
        cursor.execute(query, (
            usuario_id, servico.titulo, servico.descricao,
            servico.preco_min, servico.preco_max,
            servico.prazo_estimado_dias, servico.modalidade
        ))
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Serviço cadastrado com sucesso"}
    except HTTPException as he:
        raise he
    except Exception as err:
        if conexao: conexao.rollback()
        print("--- ERRO EM /api/artistas/servicos (POST) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


class IAServicoRequest(BaseModel):
    titulo: str = Field(..., min_length=2, max_length=150)
    categoria: Optional[str] = Field(None, max_length=100)
    publico: Optional[str] = Field(None, max_length=150)
    cidade: Optional[str] = Field(None, max_length=100)
    estado: Optional[str] = Field(None, max_length=2)
    anos_experiencia: Optional[int] = Field(None, ge=0, le=80)
    modalidade: Optional[str] = Field("ambos", max_length=20)
    preco_min: Optional[float] = Field(None, ge=0)
    preco_max: Optional[float] = Field(None, ge=0)


@app.post("/api/ia/sugerir-descricao-servico", tags=["IA"])
def sugerir_descricao_servico_endpoint(
    dados: IAServicoRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Sugere uma descrição para o serviço; o artista revisa antes de salvar."""
    try:
        return sugerir_descricao_servico(dados.model_dump())
    except IAError:
        logger.error("Falha ao sugerir descrição de serviço (%s).", "ia")
        raise HTTPException(
            status_code=503,
            detail="Não foi possível gerar a sugestão agora. Tente novamente."
        )


class IASugestoesRequest(BaseModel):
    conversa_id: int = Field(..., gt=0)


@app.post("/api/ia/sugerir-respostas", tags=["IA"])
def sugerir_respostas_endpoint(
    dados: IASugestoesRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Sugere respostas curtas para a conversa; não envia mensagem automaticamente."""
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        usuario_id = current_user["id"]
        cursor.execute(
            "SELECT id FROM conversas WHERE id = %s AND (contratante_id = %s OR artista_id = %s)",
            (dados.conversa_id, usuario_id, usuario_id),
        )
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        cursor.execute(
            """SELECT remetente_id, conteudo FROM mensagens
               WHERE conversa_id = %s ORDER BY criado_em DESC, id DESC LIMIT 6""",
            (dados.conversa_id,),
        )
        historico = []
        for linha in reversed(cursor.fetchall() or []):
            conteudo = linha.get("conteudo") or ""
            midia = _decodificar_mensagem_midia(conteudo)
            if midia:
                conteudo = midia["caption"] or ("Vídeo" if midia["type"] == "video" else "Imagem")
            prefixo = "Eu: " if int(linha["remetente_id"]) == int(usuario_id) else "Outra pessoa: "
            historico.append(prefixo + conteudo)
        return sugerir_respostas(historico)
    except HTTPException:
        raise
    except Exception:
        logger.error("Falha ao sugerir respostas (%s).", "ia")
        raise HTTPException(status_code=503, detail="Não foi possível sugerir respostas agora.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


class IABuscaRequest(BaseModel):
    consulta: str = Field(..., min_length=3, max_length=300)


_busca_ia_cache = {}
_busca_ia_tentativas = {}
_busca_ia_lock = threading.Lock()


def limitar_busca_ia(endereco_ip):
    """Limite simples por IP para a rota pública de IA (20 buscas/minuto)."""
    agora = time.monotonic()
    with _busca_ia_lock:
        tentativas = _busca_ia_tentativas.setdefault(endereco_ip, deque())
        while tentativas and tentativas[0] <= agora - 60:
            tentativas.popleft()
        if len(tentativas) >= 20:
            raise HTTPException(status_code=429, detail="Muitas buscas com IA. Tente novamente em instantes.")
        tentativas.append(agora)


@app.post("/api/ia/busca-artistas", tags=["IA"])
def buscar_artistas_com_ia(dados: IABuscaRequest, request: Request):
    """Interpreta uma frase do visitante e devolve filtros para o Explorar."""
    endereco_ip = request.client.host if request.client else "desconhecido"
    limitar_busca_ia(endereco_ip)
    chave = re.sub(r"\s+", " ", dados.consulta.strip().lower())
    with _busca_ia_lock:
        entrada = _busca_ia_cache.get(chave)
        if entrada and entrada[0] > time.monotonic():
            return entrada[1]

    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT DISTINCT nome FROM categorias WHERE ativo = TRUE ORDER BY nome")
        categorias = [row["nome"] for row in cursor.fetchall()]
        cursor.execute("SELECT DISTINCT modalidade FROM servicos WHERE ativo = TRUE")
        modalidades = [row["modalidade"] for row in cursor.fetchall()]
        resultado = interpretar_busca(dados.consulta, categorias, modalidades)
        with _busca_ia_lock:
            if len(_busca_ia_cache) > 500:
                _busca_ia_cache.clear()
            _busca_ia_cache[chave] = (time.monotonic() + 3600, resultado)
        return resultado
    except HTTPException:
        raise
    except Exception:
        logger.error("Falha na busca com IA; usando termos simples (%s).", "ia")
        return busca_fallback(dados.consulta)
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


class IAModeracaoRequest(BaseModel):
    texto: str = Field(..., min_length=1, max_length=2000)
    contexto: str = Field("mensagem", max_length=30)
    referencia_id: Optional[int] = Field(None, gt=0)


@app.post("/api/ia/moderar-texto", tags=["IA"])
def moderar_texto_endpoint(
    dados: IAModeracaoRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Aviso consultivo: nunca impede o envio. Suspeitos ficam registrados para revisão."""
    resultado = moderar_texto(dados.texto)
    if resultado.get("suspeito"):
        conexao = None
        cursor = None
        try:
            conexao = get_db_connection()
            cursor = conexao.cursor()
            cursor.execute(
                """INSERT INTO moderacao_avisos
                   (usuario_id, contexto, referencia_id, texto_resumo, categorias_json, aviso)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                (
                    current_user["id"], dados.contexto[:30], dados.referencia_id,
                    dados.texto[:500], json.dumps(resultado.get("categorias", []), ensure_ascii=False),
                    resultado.get("aviso", "")[:500],
                ),
            )
            conexao.commit()
        except Exception:
            logger.error("Falha ao registrar aviso de moderação (%s).", "ia")
        finally:
            if cursor:
                cursor.close()
            if conexao:
                conexao.close()
    return resultado


class IARecArtista(BaseModel):
    id: int
    nome: str = Field("", max_length=100)
    categorias: List[str] = Field(default_factory=list, max_length=8)
    servicos: List[str] = Field(default_factory=list, max_length=8)
    nota: float = 0
    cidade: str = Field("", max_length=100)


class IARecRequest(BaseModel):
    artistas: List[IARecArtista] = Field(..., min_length=1, max_length=30)
    favoritos_ids: List[int] = Field(default_factory=list, max_length=30)
    limite: int = Field(12, ge=1, le=30)


@app.post("/api/ia/recomendacoes", tags=["IA"])
def recomendar_artistas_endpoint(
    dados: IARecRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Reordena os artistas enviados pelo app; não grava nada no banco."""
    try:
        return recomendar_artistas(
            [item.model_dump() for item in dados.artistas],
            dados.favoritos_ids,
            dados.limite,
        )
    except Exception:
        logger.error("Falha nas recomendações (%s).", "ia")
        raise HTTPException(status_code=503, detail="Não foi possível gerar recomendações agora.")


class IAPropostaRequest(BaseModel):
    artista_id: int = Field(..., gt=0)
    servico_id: Optional[int] = Field(None, gt=0)
    descricao_escopo: str = Field(..., min_length=10, max_length=1000)
    local_ou_modalidade: Optional[str] = Field(None, max_length=255)
    prazo_estimado: Optional[str] = Field(None, max_length=10)


@app.post("/api/ia/sugerir-proposta", tags=["IA"])
def sugerir_proposta_endpoint(
    dados: IAPropostaRequest,
    current_user: dict = Depends(get_usuario_atual),
):
    """Sugere valor/escopo consultivos; o valor enviado pelo cliente continua soberano."""
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(
            "SELECT usuario_id, nome_artistico, nota_media, cidade_atendimento, "
            "estado_atendimento, categoria_atuacao FROM perfis_artista WHERE usuario_id = %s",
            (dados.artista_id,),
        )
        artista = cursor.fetchone()
        if not artista:
            raise HTTPException(status_code=404, detail="Artista não encontrado.")
        servico = None
        if dados.servico_id:
            cursor.execute(
                "SELECT id, titulo, preco_min, preco_max, modalidade FROM servicos "
                "WHERE id = %s AND artista_id = %s AND ativo = TRUE",
                (dados.servico_id, dados.artista_id),
            )
            servico = cursor.fetchone()
        if not servico:
            cursor.execute(
                "SELECT id, titulo, preco_min, preco_max, modalidade FROM servicos "
                "WHERE artista_id = %s AND ativo = TRUE ORDER BY id ASC LIMIT 1",
                (dados.artista_id,),
            )
            servico = cursor.fetchone()
        return sugerir_proposta({
            "titulo": (servico or {}).get("titulo") or artista.get("nome_artistico") or "Serviço artístico",
            "descricao_escopo": dados.descricao_escopo,
            "local_ou_modalidade": dados.local_ou_modalidade,
            "preco_min": float((servico or {}).get("preco_min")) if (servico or {}).get("preco_min") is not None else None,
            "preco_max": float((servico or {}).get("preco_max")) if (servico or {}).get("preco_max") is not None else None,
            "modalidade": (servico or {}).get("modalidade") or "ambos",
            "categoria": artista.get("categoria_atuacao") or "",
        })
    except HTTPException:
        raise
    except Exception:
        logger.error("Falha ao sugerir proposta (%s).", "ia")
        raise HTTPException(status_code=503, detail="Não foi possível sugerir a proposta agora.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


_resumo_cache = {}
_resumo_lock = threading.Lock()


@app.get("/api/conversas/{conversa_id}/resumo", tags=["IA"])
def resumir_conversa_endpoint(conversa_id: int, current_user: dict = Depends(get_usuario_atual)):
    """Resume uma conversa sob demanda, sem enviar mídia ao provedor de IA."""
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        usuario_id = current_user["id"]
        cursor.execute(
            "SELECT id FROM conversas WHERE id = %s AND (contratante_id = %s OR artista_id = %s)",
            (conversa_id, usuario_id, usuario_id),
        )
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        cursor.execute(
            """SELECT id, remetente_id, conteudo FROM mensagens
               WHERE conversa_id = %s ORDER BY criado_em DESC, id DESC LIMIT 40""",
            (conversa_id,),
        )
        linhas = cursor.fetchall() or []
        ultima_id = linhas[0]["id"] if linhas else 0
        chave = (int(usuario_id), int(conversa_id), int(ultima_id))
        with _resumo_lock:
            entrada = _resumo_cache.get(chave)
            if entrada and entrada[0] > time.monotonic():
                return entrada[1]
        historico = []
        for linha in reversed(linhas):
            conteudo = linha.get("conteudo") or ""
            midia = _decodificar_mensagem_midia(conteudo)
            if midia:
                conteudo = midia["caption"] or ("Vídeo" if midia["type"] == "video" else "Imagem")
            prefixo = "Eu: " if int(linha["remetente_id"]) == int(usuario_id) else "Outra pessoa: "
            historico.append(prefixo + conteudo)
        resultado = resumir_conversa(historico)
        resultado["mensagens_resumidas"] = len(historico)
        with _resumo_lock:
            if len(_resumo_cache) > 300:
                _resumo_cache.clear()
            _resumo_cache[chave] = (time.monotonic() + 300, resultado)
        return resultado
    except HTTPException:
        raise
    except Exception:
        logger.error("Falha ao resumir conversa (%s).", "ia")
        raise HTTPException(status_code=503, detail="Não foi possível resumir a conversa agora.")
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()


@app.get("/api/artistas/me/detalhes", tags=["Artista"])
def obter_detalhes_artista(current_user: dict = Depends(get_usuario_atual)):
    """Lista as categorias/estilos e serviços editáveis do artista autenticado."""
    usuario_id = current_user["id"]
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT usuario_id, nome_artistico, modalidade_atendimento FROM perfis_artista WHERE usuario_id = %s", (usuario_id,))
        perfil_artista = cursor.fetchone()
        if not perfil_artista:
            raise HTTPException(status_code=403, detail="É necessário ter um perfil de artista.")
        cursor.execute("""SELECT c.nome FROM artista_categorias ac
                          INNER JOIN categorias c ON c.id = ac.categoria_id
                          WHERE ac.artista_id = %s AND c.ativo = TRUE ORDER BY c.nome""", (usuario_id,))
        categorias = [row["nome"] for row in cursor.fetchall()]
        cursor.execute("""SELECT id, titulo, descricao, preco_min, preco_max, modalidade FROM servicos
                          WHERE artista_id = %s AND ativo = TRUE ORDER BY id ASC""", (usuario_id,))
        servicos = cursor.fetchall()
        return {"categorias": categorias, "servicos": servicos, "modalidade_atendimento": perfil_artista.get("modalidade_atendimento") or "ambos", "nome_artistico": perfil_artista.get("nome_artistico") or ""}
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível carregar os serviços e categorias.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.put("/api/artistas/me/detalhes", tags=["Artista"])
def atualizar_detalhes_artista(dados: DetalhesArtistaUpdate, current_user: dict = Depends(get_usuario_atual)):
    """Atualiza categorias/estilos e lista de serviços mostrados no perfil público."""
    usuario_id = current_user["id"]
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (usuario_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=403, detail="É necessário ter um perfil de artista.")

        modalidade_artista = dados.modalidade_atendimento if dados.modalidade_atendimento in ("presencial", "remoto", "ambos") else "ambos"
        nome_artistico = (dados.nome_artistico or "").strip()[:80]
        cursor.execute("UPDATE perfis_artista SET modalidade_atendimento = %s, nome_artistico = %s WHERE usuario_id = %s", (modalidade_artista, nome_artistico or None, usuario_id))

        # Normaliza categorias e evita duplicatas sem diferenciar maiúsculas/minúsculas.
        categorias = []
        seen = set()
        for nome in dados.categorias:
            nome = (nome or "").strip()[:100]
            if nome and nome.casefold() not in seen:
                categorias.append(nome)
                seen.add(nome.casefold())
        cursor.execute("DELETE FROM artista_categorias WHERE artista_id = %s", (usuario_id,))
        for nome in categorias:
            cursor.execute("SELECT id FROM categorias WHERE LOWER(nome) = LOWER(%s) LIMIT 1", (nome,))
            categoria = cursor.fetchone()
            if not categoria:
                cursor.execute("INSERT INTO categorias (nome, descricao, ativo) VALUES (%s, %s, TRUE)", (nome, "Categoria/estilo informado pelo artista"))
                categoria_id = cursor.lastrowid
            else:
                categoria_id = categoria["id"]
            cursor.execute("INSERT IGNORE INTO artista_categorias (artista_id, categoria_id) VALUES (%s, %s)", (usuario_id, categoria_id))

        # Atualiza serviços enviados, cria os novos e desativa os removidos para preservar históricos/contratos.
        enviados = set()
        for item in dados.servicos:
            titulo = item.titulo.strip()
            if not titulo:
                continue
            descricao = (item.descricao or "").strip() or None
            modalidade = item.modalidade if item.modalidade in ("presencial", "remoto", "ambos") else "ambos"
            if item.id:
                cursor.execute("SELECT id FROM servicos WHERE id = %s AND artista_id = %s", (item.id, usuario_id))
                existente = cursor.fetchone()
            else:
                existente = None
            if existente:
                if item.preco_min is not None and item.preco_max is not None and item.preco_max < item.preco_min:
                    raise HTTPException(status_code=400, detail=f"O valor máximo do serviço '{titulo}' não pode ser menor que o mínimo.")
                cursor.execute("UPDATE servicos SET titulo = %s, descricao = %s, preco_min = %s, preco_max = %s, modalidade = %s, ativo = TRUE WHERE id = %s AND artista_id = %s",
                               (titulo, descricao, item.preco_min, item.preco_max, modalidade, item.id, usuario_id))
                enviados.add(item.id)
            else:
                if item.preco_min is not None and item.preco_max is not None and item.preco_max < item.preco_min:
                    raise HTTPException(status_code=400, detail=f"O valor máximo do serviço '{titulo}' não pode ser menor que o mínimo.")
                cursor.execute("INSERT INTO servicos (artista_id, titulo, descricao, preco_min, preco_max, modalidade, ativo) VALUES (%s, %s, %s, %s, %s, %s, TRUE)",
                               (usuario_id, titulo, descricao, item.preco_min, item.preco_max, modalidade))
                enviados.add(cursor.lastrowid)
        cursor.execute("SELECT id FROM servicos WHERE artista_id = %s AND ativo = TRUE", (usuario_id,))
        ids_ativos = [row["id"] for row in cursor.fetchall()]
        removidos = [item_id for item_id in ids_ativos if item_id not in enviados]
        if removidos:
            placeholders = ",".join(["%s"] * len(removidos))
            cursor.execute(f"UPDATE servicos SET ativo = FALSE WHERE artista_id = %s AND id IN ({placeholders})", tuple([usuario_id] + removidos))

        conexao.commit()
        cursor.execute("""SELECT c.nome FROM artista_categorias ac INNER JOIN categorias c ON c.id = ac.categoria_id
                          WHERE ac.artista_id = %s AND c.ativo = TRUE ORDER BY c.nome""", (usuario_id,))
        categorias_salvas = [row["nome"] for row in cursor.fetchall()]
        cursor.execute("SELECT id, titulo, descricao, preco_min, preco_max, modalidade FROM servicos WHERE artista_id = %s AND ativo = TRUE ORDER BY id ASC", (usuario_id,))
        return {"status": "sucesso", "categorias": categorias_salvas, "servicos": cursor.fetchall()}
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível salvar os serviços e categorias.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


def _erro_banco_portfolio(error, mensagem):
    if isinstance(error, mysql.connector.Error) and error.errno in (1054, 1146, 1265):
        return HTTPException(
            status_code=503,
            detail="Atualize o banco com BancoDeDados/migracao_portfolio_supabase.sql antes de usar os arquivos de portfólio.",
        )
    # Não registrar respostas HTTP, chaves, nomes pessoais ou URLs assinadas.
    logger.error("Falha de persistência do portfólio (%s).", type(error).__name__)
    return HTTPException(status_code=500, detail=mensagem)


def _rollback_portfolio(conexao):
    if conexao:
        try:
            conexao.rollback()
        except Exception:
            logger.error("Não foi possível confirmar o rollback do portfólio.")


def _url_item_portfolio(referencia, item_id, artista_id, capa=False):
    if not referencia:
        return ""
    if ler_referencia(referencia, artista_id):
        return f"/api/portfolio/arquivos/{item_id}" + ("/capa" if capa else "")
    # Mantém os itens de texto e links legados existentes no banco.
    return referencia


@app.get("/api/artistas/{artista_id}/portfolio", tags=["Artista"])
def listar_portfolio_publico(artista_id: int):
    """Itens publicados, com links estáveis; a assinatura é gerada ao abrir a mídia."""
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT p.id, p.artista_id, p.titulo, p.descricao, p.tipo, p.ordem,
                   i.id AS item_id, i.tipo_midia, i.midia_url, i.titulo AS item_titulo,
                   i.descricao AS item_descricao, i.arquivo_nome, i.arquivo_mime,
                   i.arquivo_tamanho, i.secao, i.capa_url
            FROM portfolios p
            LEFT JOIN itens_portfolio i ON i.portfolio_id = p.id
            WHERE p.artista_id = %s AND p.publicado = TRUE
            ORDER BY p.ordem ASC, p.criado_em DESC, i.ordem ASC, i.criado_em ASC
        """, (artista_id,))
        items = []
        for row in cursor.fetchall():
            items.append({
                "id": row["item_id"] or row["id"],
                "portfolio_id": row["id"],
                "item_id": row["item_id"],
                "titulo": row["item_titulo"] or row["titulo"],
                "descricao": row["item_descricao"] or row["descricao"] or "",
                "tipo": row["tipo_midia"] or row["tipo"],
                "midia_url": _url_item_portfolio(row["midia_url"], row["item_id"], artista_id),
                "arquivo_nome": row["arquivo_nome"],
                "arquivo_mime": row["arquivo_mime"],
                "arquivo_tamanho": row["arquivo_tamanho"],
                "secao": row["secao"] or "portfolio",
                "capa_url": _url_item_portfolio(row["capa_url"], row["item_id"], artista_id, capa=True),
            })
        return {"portfolio": items}
    except PortfolioStorageError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail) from None
    except Exception as error:
        raise _erro_banco_portfolio(error, "Não foi possível carregar o portfólio.") from None
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.get("/api/me/portfolio", tags=["Artista"])
def listar_meu_portfolio(current_user: dict = Depends(get_usuario_atual)):
    return listar_portfolio_publico(int(current_user["id"]))


@app.post("/api/artistas/portfolio", tags=["Artista"])
def criar_item_portfolio(item: PortfolioCreate, current_user: dict = Depends(get_usuario_atual)):
    """Preserva a criação JSON de itens de texto, sem exigir Supabase."""
    conexao = None
    cursor = None
    try:
        titulo = item.titulo.strip()
        if not titulo:
            raise HTTPException(status_code=400, detail="Informe o título do trabalho.")
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        artista_id = int(current_user["id"])
        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (artista_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=403, detail="É necessário ter um perfil de artista.")
        cursor.execute("""
            INSERT INTO portfolios (artista_id, titulo, descricao, tipo, ordem, publicado)
            VALUES (%s, %s, %s, 'projeto', 0, TRUE)
        """, (artista_id, titulo, item.descricao))
        portfolio_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO itens_portfolio (portfolio_id, tipo_midia, midia_url, titulo, descricao, ordem)
            VALUES (%s, 'texto', 'texto://', %s, %s, 0)
        """, (portfolio_id, titulo, item.descricao))
        item_id = cursor.lastrowid
        conexao.commit()
        return {
            "status": "sucesso", "id": portfolio_id, "portfolio_id": portfolio_id,
            "item_id": item_id, "titulo": titulo, "descricao": item.descricao or "",
            "tipo": "texto", "midia_url": "texto://", "secao": "portfolio", "capa_url": "",
            "arquivo_nome": None, "arquivo_mime": None, "arquivo_tamanho": None,
        }
    except HTTPException:
        _rollback_portfolio(conexao)
        raise
    except Exception as error:
        _rollback_portfolio(conexao)
        raise _erro_banco_portfolio(error, "Não foi possível salvar o item do portfólio.") from None
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/artistas/portfolio/arquivo", tags=["Artista"])
def criar_arquivo_portfolio(
    titulo: str = Form(..., min_length=1, max_length=150),
    descricao: str = Form("", max_length=300),
    secao: str = Form("portfolio"),
    arquivo: UploadFile = File(...),
    capa: Optional[UploadFile] = File(None),
    current_user: dict = Depends(get_usuario_atual),
):
    """Envia a mídia para a pasta do usuário e publica seus metadados no MySQL."""
    conexao = None
    cursor = None
    storage = None
    enviados = []
    commit_iniciado = False
    try:
        titulo = titulo.strip()
        descricao = descricao.strip()
        if not titulo:
            raise HTTPException(status_code=400, detail="Informe o título do trabalho.")
        if secao not in ("portfolio", "video"):
            raise HTTPException(status_code=400, detail="Seção de portfólio inválida.")
        artista_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT usuario_id FROM perfis_artista WHERE usuario_id = %s", (artista_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=403, detail="É necessário ter um perfil de artista.")
        # Detecta migração ausente antes de enviar qualquer arquivo para a nuvem.
        cursor.execute("SELECT arquivo_nome, arquivo_mime, arquivo_tamanho, secao, capa_url FROM itens_portfolio LIMIT 0")
        cursor.fetchall()
        storage = SupabasePortfolioStorage()
        metadata = validar_arquivo_portfolio(arquivo, storage.config.max_bytes)
        if secao == "video" and metadata.tipo != "video":
            raise HTTPException(status_code=415, detail="Selecione um vídeo MP4, MOV ou WebM.")
        metadata_capa = None
        if capa is not None:
            if metadata.tipo != "video":
                raise HTTPException(status_code=400, detail="Uma capa só pode acompanhar um vídeo.")
            metadata_capa = validar_arquivo_portfolio(capa, min(10 * 1024 * 1024, storage.config.max_bytes))
            if metadata_capa.tipo != "imagem":
                raise HTTPException(status_code=415, detail="A capa do vídeo deve ser uma imagem JPG, PNG, GIF ou WebP.")
        storage.verificar_bucket_privado()
        caminho = criar_caminho(artista_id, metadata.extensao)
        storage.upload(caminho, arquivo, metadata)
        enviados.append(caminho)
        capa_referencia = None
        if metadata_capa is not None:
            caminho_capa = criar_caminho(artista_id, metadata_capa.extensao)
            storage.upload(caminho_capa, capa, metadata_capa)
            enviados.append(caminho_capa)
            capa_referencia = referencia_storage(storage.config.bucket, caminho_capa)
        cursor.execute("""
            INSERT INTO portfolios (artista_id, titulo, descricao, tipo, ordem, publicado)
            VALUES (%s, %s, %s, 'projeto', 0, TRUE)
        """, (artista_id, titulo, descricao))
        portfolio_id = cursor.lastrowid
        cursor.execute("""
            INSERT INTO itens_portfolio
                (portfolio_id, tipo_midia, midia_url, titulo, descricao, ordem,
                 arquivo_nome, arquivo_mime, arquivo_tamanho, secao, capa_url)
            VALUES (%s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s)
        """, (
            portfolio_id, metadata.tipo, referencia_storage(storage.config.bucket, caminho),
            titulo, descricao, metadata.nome, metadata.mime, metadata.tamanho, secao, capa_referencia,
        ))
        item_id = cursor.lastrowid
        commit_iniciado = True
        conexao.commit()
        return {
            "status": "sucesso", "id": portfolio_id, "portfolio_id": portfolio_id,
            "item_id": item_id, "titulo": titulo, "descricao": descricao,
            "tipo": metadata.tipo, "midia_url": f"/api/portfolio/arquivos/{item_id}",
            "arquivo_nome": metadata.nome, "arquivo_mime": metadata.mime,
            "arquivo_tamanho": metadata.tamanho, "secao": secao,
            "capa_url": f"/api/portfolio/arquivos/{item_id}/capa" if capa_referencia else "",
        }
    except Exception as error:
        _rollback_portfolio(conexao)
        if enviados and storage is not None:
            if commit_iniciado:
                # Uma perda de conexão durante COMMIT não prova que ele falhou.
                # Não apagar a mídia de um registro que pode já ter sido gravado.
                logger.error("Confirmação de publicação incerta; conferir portfólio antes de reenviar.")
                raise HTTPException(
                    status_code=503,
                    detail="Não foi possível confirmar a publicação. Atualize o portfólio antes de tentar novamente.",
                ) from None
            try:
                storage.delete(enviados)
            except PortfolioStorageError:
                # A referência interna permite limpeza administrativa sem expor credenciais.
                logger.error("Limpeza pendente de upload sem publicação: bucket=%s caminhos=%s", storage.config.bucket, ",".join(enviados))
        if isinstance(error, HTTPException):
            raise
        if isinstance(error, PortfolioStorageError):
            raise HTTPException(status_code=error.status_code, detail=error.detail) from None
        raise _erro_banco_portfolio(error, "Não foi possível salvar o arquivo do portfólio.") from None
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


def _abrir_arquivo_portfolio(item_id: int, capa=False):
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT i.midia_url, i.capa_url, p.artista_id
            FROM itens_portfolio i
            INNER JOIN portfolios p ON p.id = i.portfolio_id
            WHERE i.id = %s AND p.publicado = TRUE
        """, (item_id,))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
        referencia = ler_referencia((row["capa_url"] if capa else row["midia_url"]) or "", row["artista_id"])
        if not referencia:
            raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
        bucket, caminho = referencia
        storage = SupabasePortfolioStorage()
        if bucket != storage.config.bucket:
            raise HTTPException(status_code=503, detail="O bucket configurado não corresponde ao arquivo deste portfólio.")
        storage.verificar_bucket_privado()
        url = storage.signed_url(caminho)
        return RedirectResponse(url, status_code=307, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})
    except HTTPException:
        raise
    except PortfolioStorageError as error:
        raise HTTPException(status_code=error.status_code, detail=error.detail) from None
    except Exception as error:
        raise _erro_banco_portfolio(error, "Não foi possível abrir o arquivo do portfólio.") from None
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.get("/api/portfolio/arquivos/{item_id}", tags=["Artista"])
def abrir_arquivo_portfolio(item_id: int):
    return _abrir_arquivo_portfolio(item_id)


@app.get("/api/portfolio/arquivos/{item_id}/capa", tags=["Artista"])
def abrir_capa_portfolio(item_id: int):
    return _abrir_arquivo_portfolio(item_id, capa=True)


@app.delete("/api/artistas/portfolio/{portfolio_id}", tags=["Artista"])
def excluir_item_portfolio(portfolio_id: int, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        artista_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT id FROM portfolios WHERE id = %s AND artista_id = %s FOR UPDATE", (portfolio_id, artista_id))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Item não encontrado.")
        cursor.execute("SELECT midia_url, capa_url FROM itens_portfolio WHERE portfolio_id = %s", (portfolio_id,))
        referencias = []
        for row in cursor.fetchall():
            for valor in (row["midia_url"], row["capa_url"]):
                referencia = ler_referencia(valor or "", artista_id)
                if referencia:
                    referencias.append(referencia)
        if referencias:
            storage = SupabasePortfolioStorage()
            # Valida todos os arquivos antes de apagar qualquer um deles.
            if any(bucket != storage.config.bucket for bucket, _ in referencias):
                raise HTTPException(status_code=503, detail="O bucket configurado não corresponde ao arquivo deste portfólio.")
            # Se o Storage falhar, o registro continua disponível para nova tentativa.
            # A remoção de objetos já ausentes é idempotente no endpoint do Supabase.
            storage.delete([caminho for _, caminho in referencias])
        cursor.execute("DELETE FROM portfolios WHERE id = %s AND artista_id = %s", (portfolio_id, artista_id))
        conexao.commit()
        return {"status": "sucesso"}
    except HTTPException:
        _rollback_portfolio(conexao)
        raise
    except PortfolioStorageError as error:
        _rollback_portfolio(conexao)
        raise HTTPException(status_code=error.status_code, detail=error.detail) from None
    except Exception as error:
        _rollback_portfolio(conexao)
        raise _erro_banco_portfolio(error, "Não foi possível excluir o item do portfólio.") from None
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


def _normalizar_proposta(row: dict, usuario_id: int):
    result = dict(row)
    for field in ("valor_proposto", "avaliacao_media"):
        if result.get(field) is not None:
            result[field] = float(result[field])
    result["avaliacoes_total"] = int(result.get("avaliacoes_total") or 0)
    for field in ("prazo_estimado", "criado_em", "atualizado_em", "contrato_data_inicio", "contrato_data_conclusao"):
        value = result.get(field)
        if value is not None and hasattr(value, "isoformat"):
            result[field] = value.isoformat()
    result["papel_atual"] = "contratante" if int(result["contratante_id"]) == int(usuario_id) else "artista"
    return result


@app.post("/api/propostas", tags=["Marketplace"])
def enviar_proposta(proposta: PropostaCreate, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        prazo = None
        if proposta.prazo_estimado:
            try:
                prazo = datetime.strptime(proposta.prazo_estimado, "%Y-%m-%d").date()
            except ValueError:
                raise HTTPException(status_code=400, detail="Prazo inválido. Use o formato AAAA-MM-DD.")

        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT contratante_id, artista_id, servico_id FROM conversas WHERE id = %s FOR UPDATE", (proposta.conversa_id,))
        conversa = cursor.fetchone()
        if not conversa:
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        if int(conversa["contratante_id"]) != usuario_id:
            raise HTTPException(status_code=403, detail="Somente o contratante desta conversa pode enviar uma proposta.")

        servico_id = proposta.servico_id or conversa.get("servico_id")
        if servico_id is not None:
            cursor.execute("SELECT id FROM servicos WHERE id = %s AND artista_id = %s AND ativo = TRUE", (servico_id, conversa["artista_id"]))
            if not cursor.fetchone():
                raise HTTPException(status_code=400, detail="O serviço informado não pertence ao artista desta conversa.")

        # Lock da conversa acima serializa chamadas concorrentes para este par.
        # Uma repetição idêntica enviada por erro de rede dentro de 30s devolve
        # o mesmo registro, sem mensagem/contratação duplicada.
        cursor.execute("""
            SELECT id FROM propostas
            WHERE conversa_id = %s AND contratante_id = %s AND artista_id = %s
              AND servico_id <=> %s AND descricao_escopo = %s
              AND local_ou_modalidade <=> %s AND prazo_estimado <=> %s
              AND valor_proposto = %s
              AND criado_em >= DATE_SUB(NOW(), INTERVAL 30 SECOND)
            ORDER BY id DESC LIMIT 1
        """, (
            proposta.conversa_id, conversa["contratante_id"], conversa["artista_id"],
            servico_id, proposta.descricao_escopo.strip(),
            (proposta.local_ou_modalidade or "").strip() or None,
            prazo, proposta.valor_proposto,
        ))
        anterior = cursor.fetchone()
        if anterior:
            conexao.commit()
            return {
                "status": "sucesso", "mensagem": "Proposta já registrada",
                "proposta_id": int(anterior["id"]), "conversa_id": proposta.conversa_id,
                "reutilizada": True,
            }
        cursor.execute("""
            INSERT INTO propostas
                (conversa_id, contratante_id, artista_id, servico_id, descricao_escopo,
                 local_ou_modalidade, prazo_estimado, valor_proposto, status)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 'em_negociacao')
        """, (
            proposta.conversa_id, conversa["contratante_id"], conversa["artista_id"], servico_id,
            proposta.descricao_escopo.strip(), (proposta.local_ou_modalidade or "").strip() or None,
            prazo, proposta.valor_proposto,
        ))
        proposta_id = int(cursor.lastrowid)
        resumo = f"Solicitação de contratação #{proposta_id} enviada — valor {proposta.valor_proposto:.2f}."
        cursor.execute("INSERT INTO mensagens (conversa_id, remetente_id, conteudo) VALUES (%s, %s, %s)",
                       (proposta.conversa_id, usuario_id, resumo))
        conexao.commit()
        return {
            "status": "sucesso",
            "mensagem": "Proposta enviada com sucesso",
            "proposta_id": proposta_id,
            "conversa_id": proposta.conversa_id,
        }
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível enviar a proposta.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


def _query_propostas_base():
    return """
        SELECT
            p.id, p.conversa_id, p.contratante_id, p.artista_id, p.servico_id,
            p.descricao_escopo, p.local_ou_modalidade, p.prazo_estimado,
            p.valor_proposto, p.status, p.criado_em, p.atualizado_em,
            COALESCE(pa.nome_artistico, perfil_art.nome_completo, ua.email, 'Artista') AS artista_nome,
            COALESCE(perfil_cli.nome_completo, uc.email, 'Contratante') AS contratante_nome,
            COALESCE(s.titulo, pa.categoria_atuacao, 'Serviço artístico') AS servico_titulo,
            pa.categoria_atuacao,
            COALESCE(ra.avaliacao_media, 0) AS avaliacao_media,
            COALESCE(ra.avaliacoes_total, 0) AS avaliacoes_total,
            ct.id AS contrato_id,
            ct.status AS contrato_status,
            ct.data_inicio AS contrato_data_inicio,
            ct.data_conclusao AS contrato_data_conclusao
        FROM propostas p
        INNER JOIN usuarios ua ON ua.id = p.artista_id
        INNER JOIN usuarios uc ON uc.id = p.contratante_id
        LEFT JOIN perfis_artista pa ON pa.usuario_id = p.artista_id
        LEFT JOIN perfis perfil_art ON perfil_art.usuario_id = p.artista_id
        LEFT JOIN perfis perfil_cli ON perfil_cli.usuario_id = p.contratante_id
        LEFT JOIN servicos s ON s.id = p.servico_id
        LEFT JOIN contratos ct ON ct.proposta_id = p.id
        LEFT JOIN (
            SELECT avaliado_id, ROUND(AVG(nota), 2) AS avaliacao_media, COUNT(*) AS avaliacoes_total
            FROM avaliacoes GROUP BY avaliado_id
        ) ra ON ra.avaliado_id = p.artista_id
    """


@app.get("/api/conversas/{conversa_id}/propostas", tags=["Marketplace"])
def listar_propostas_conversa(conversa_id: int, current_user: dict = Depends(get_usuario_atual)):
    """Exibe apenas propostas da conversa acessível ao usuário autenticado."""
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT id FROM conversas
            WHERE id = %s AND (contratante_id = %s OR artista_id = %s)
        """, (conversa_id, usuario_id, usuario_id))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Conversa não encontrada.")
        cursor.execute(
            _query_propostas_base() +
            " WHERE p.conversa_id = %s ORDER BY p.criado_em DESC, p.id DESC",
            (conversa_id,))
        propostas = [_normalizar_proposta(row, usuario_id) for row in cursor.fetchall()]
        for proposta in propostas:
            proposta["pode_responder"] = proposta["papel_atual"] == "artista" and proposta["status"] == "em_negociacao"
        return {"propostas": propostas}
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível consultar as propostas da conversa.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.get("/api/propostas", tags=["Marketplace"])
def listar_propostas(current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(_query_propostas_base() + " WHERE p.contratante_id = %s OR p.artista_id = %s ORDER BY p.criado_em DESC, p.id DESC", (usuario_id, usuario_id))
        return {"propostas": [_normalizar_proposta(row, usuario_id) for row in cursor.fetchall()]}
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível carregar as contratações.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.get("/api/propostas/{proposta_id}", tags=["Marketplace"])
def obter_proposta(proposta_id: int, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute(_query_propostas_base() + " WHERE p.id = %s AND (p.contratante_id = %s OR p.artista_id = %s)",
                       (proposta_id, usuario_id, usuario_id))
        row = cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Contratação não encontrada.")
        return {"proposta": _normalizar_proposta(row, usuario_id)}
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível carregar a contratação.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


# Compatibilidade com a versão validada anteriormente que consultava
# GET /api/contratacoes e GET /api/contratacoes/{id}.
# A origem de dados continua sendo propostas/contratos, sem sistema paralelo.
def _proposta_legada(item: dict) -> dict:
    contrato_status = item.get("contrato_status")
    status = item.get("status")
    if contrato_status == "concluido":
        exibicao = "Concluído"
    elif contrato_status == "cancelado":
        exibicao = "Cancelado"
    elif contrato_status == "em_disputa":
        exibicao = "Em disputa"
    else:
        exibicao = {
            "em_negociacao": "Pendente", "aceita": "Confirmado",
            "recusada": "Recusado", "expirada": "Expirado",
        }.get(status, status)
    return {
        **item,
        "proposta_status": status,
        "status_exibicao": exibicao,
        "papel": item.get("papel_atual"),
    }


@app.get("/api/contratacoes", tags=["Marketplace"])
def listar_contratacoes(current_user: dict = Depends(get_usuario_atual)):
    resposta = listar_propostas(current_user=current_user)
    return {"contratacoes": [_proposta_legada(p) for p in resposta["propostas"]]}


@app.get("/api/contratacoes/{proposta_id}", tags=["Marketplace"])
def obter_contratacao(proposta_id: int, current_user: dict = Depends(get_usuario_atual)):
    resposta = obter_proposta(proposta_id=proposta_id, current_user=current_user)
    return {"contratacao": _proposta_legada(resposta["proposta"])}


@app.post("/api/propostas/{proposta_id}/responder", tags=["Marketplace"])
def responder_proposta(proposta_id: int, resposta: PropostaResposta, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        usuario_id = int(current_user["id"])
        conexao = get_db_connection()
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT * FROM propostas WHERE id = %s FOR UPDATE", (proposta_id,))
        proposta = cursor.fetchone()
        if not proposta:
            raise HTTPException(status_code=404, detail="Proposta não encontrada.")
        if int(proposta["artista_id"]) != usuario_id:
            raise HTTPException(status_code=403, detail="Somente o artista pode aceitar ou recusar esta proposta.")
        if proposta["status"] != "em_negociacao":
            esperado = "aceita" if resposta.acao == "aceitar" else "recusada"
            if proposta["status"] == esperado:
                cursor.execute("SELECT id FROM contratos WHERE proposta_id = %s", (proposta_id,))
                contrato = cursor.fetchone()
                return {"status": "sucesso", "proposta_status": proposta["status"], "contrato_id": contrato["id"] if contrato else None}
            raise HTTPException(status_code=409, detail="Esta proposta já foi respondida.")

        if resposta.acao == "recusar":
            cursor.execute("UPDATE propostas SET status = 'recusada' WHERE id = %s", (proposta_id,))
            texto = f"A proposta de contratação #{proposta_id} foi recusada."
            contrato_id = None
        else:
            cursor.execute("UPDATE propostas SET status = 'aceita' WHERE id = %s", (proposta_id,))
            cursor.execute("SELECT id FROM modelos_contrato WHERE ativo = TRUE ORDER BY id LIMIT 1")
            modelo = cursor.fetchone()
            if not modelo:
                cursor.execute("""
                    INSERT INTO modelos_contrato (nome, tipo_pagamento, clausulas, versao, ativo)
                    VALUES ('Contrato padrão Portal da Arte', 'pos_entrega', %s, 1, TRUE)
                """, ("Prestação do serviço conforme escopo, prazo e valor aceitos na proposta registrada no Portal da Arte.",))
                modelo_id = int(cursor.lastrowid)
            else:
                modelo_id = int(modelo["id"])
            cursor.execute("SELECT id FROM contratos WHERE proposta_id = %s", (proposta_id,))
            contrato = cursor.fetchone()
            if contrato:
                contrato_id = int(contrato["id"])
            else:
                cursor.execute("""
                    INSERT INTO contratos
                        (proposta_id, modelo_id, contratante_id, artista_id, valor_total, status,
                         aceito_contratante_em, aceito_artista_em)
                    VALUES (%s, %s, %s, %s, %s, 'ativo', %s, NOW())
                """, (
                    proposta_id, modelo_id, proposta["contratante_id"], proposta["artista_id"],
                    proposta["valor_proposto"], proposta["criado_em"],
                ))
                contrato_id = int(cursor.lastrowid)
                cursor.execute("""
                    INSERT INTO historico_contrato (contrato_id, status_anterior, status_novo, alterado_por, observacao)
                    VALUES (%s, NULL, 'ativo', %s, 'Contrato criado após aceite da proposta')
                """, (contrato_id, usuario_id))
                cursor.execute("UPDATE perfis_artista SET total_contratacoes = total_contratacoes + 1 WHERE usuario_id = %s", (usuario_id,))
            texto = f"A proposta de contratação #{proposta_id} foi aceita. Contrato #{contrato_id} criado."

        cursor.execute("INSERT INTO mensagens (conversa_id, remetente_id, conteudo) VALUES (%s, %s, %s)",
                       (proposta["conversa_id"], usuario_id, texto))
        conexao.commit()
        return {"status": "sucesso", "proposta_status": "aceita" if resposta.acao == "aceitar" else "recusada", "contrato_id": contrato_id}
    except HTTPException:
        if conexao: conexao.rollback()
        raise
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível responder à proposta.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()



# ============================================================
# CARRINHO + ASAAS CHECKOUT
# ============================================================

CARRINHO_STATUS_PUBLICOS = {
    "criando": "Preparando pagamento",
    "aguardando_pagamento": "Aguardando pagamento",
    "pago": "Pagamento confirmado",
    "cancelado": "Pagamento cancelado",
    "expirado": "Checkout expirado",
    "erro": "Falha ao preparar pagamento",
}


def _ensure_cart_schema(conexao):
    """Mantém instalações existentes compatíveis sem exigir recriar o banco."""
    cursor = conexao.cursor()
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS pedidos_carrinho (
                id BIGINT NOT NULL AUTO_INCREMENT,
                contratante_id BIGINT NOT NULL,
                checkout_externo_id VARCHAR(100) DEFAULT NULL,
                status ENUM('criando','aguardando_pagamento','pago','cancelado','expirado','erro') NOT NULL DEFAULT 'criando',
                valor_total DECIMAL(12,2) NOT NULL DEFAULT 0.00,
                criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                atualizado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                pago_em DATETIME DEFAULT NULL,
                PRIMARY KEY (id),
                UNIQUE KEY uq_pedido_checkout (checkout_externo_id),
                KEY idx_pedido_contratante (contratante_id),
                KEY idx_pedido_status (status),
                CONSTRAINT fk_pedido_contratante FOREIGN KEY (contratante_id) REFERENCES usuarios(id) ON DELETE CASCADE
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS pedido_carrinho_itens (
                id BIGINT NOT NULL AUTO_INCREMENT,
                pedido_id BIGINT NOT NULL,
                servico_id BIGINT NOT NULL,
                artista_id BIGINT NOT NULL,
                titulo VARCHAR(150) NOT NULL,
                descricao TEXT DEFAULT NULL,
                modalidade VARCHAR(30) DEFAULT NULL,
                valor_unitario DECIMAL(12,2) NOT NULL,
                proposta_id BIGINT DEFAULT NULL,
                contrato_id BIGINT DEFAULT NULL,
                criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (id),
                UNIQUE KEY uq_pedido_servico (pedido_id, servico_id),
                KEY idx_item_pedido (pedido_id),
                KEY idx_item_servico (servico_id),
                KEY idx_item_artista (artista_id),
                CONSTRAINT fk_item_pedido FOREIGN KEY (pedido_id) REFERENCES pedidos_carrinho(id) ON DELETE CASCADE,
                CONSTRAINT fk_item_servico FOREIGN KEY (servico_id) REFERENCES servicos(id),
                CONSTRAINT fk_item_artista FOREIGN KEY (artista_id) REFERENCES perfis_artista(usuario_id),
                CONSTRAINT fk_item_proposta FOREIGN KEY (proposta_id) REFERENCES propostas(id) ON DELETE SET NULL,
                CONSTRAINT fk_item_contrato FOREIGN KEY (contrato_id) REFERENCES contratos(id) ON DELETE SET NULL
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS eventos_asaas_checkout (
                evento_id VARCHAR(100) NOT NULL,
                tipo VARCHAR(80) NOT NULL,
                checkout_id VARCHAR(100) DEFAULT NULL,
                payload_json LONGTEXT NOT NULL,
                criado_em DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (evento_id),
                KEY idx_evento_checkout (checkout_id)
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
        """)
        conexao.commit()
    finally:
        cursor.close()


def _asaas_config():
    api_key = os.getenv("ASAAS_API_KEY", "").strip()
    environment = os.getenv("ASAAS_ENV", "sandbox").strip().lower()
    if environment not in {"sandbox", "production"}:
        raise HTTPException(status_code=500, detail="ASAAS_ENV deve ser sandbox ou production.")
    if not api_key:
        raise HTTPException(status_code=503, detail="Pagamento temporariamente indisponível: ASAAS_API_KEY não configurada no backend.")
    base_url = "https://api-sandbox.asaas.com/v3" if environment == "sandbox" else "https://api.asaas.com/v3"
    return {
        "api_key": api_key,
        "base_url": base_url,
        "user_agent": os.getenv("ASAAS_USER_AGENT", "PortalDaArte/1.0").strip() or "PortalDaArte/1.0",
    }


def _asaas_headers(config):
    return {
        "accept": "application/json",
        "content-type": "application/json",
        "access_token": config["api_key"],
        "User-Agent": config["user_agent"],
    }


def _callback_checkout_url(env_name: str, pedido_id: int, resultado: str):
    base = os.getenv(env_name, "").strip() or "http://localhost:8081/pages/carrinho/carrinho"
    parts = urlsplit(base)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update({"pedido": str(pedido_id), "checkout": resultado})
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def _preco_fixo_servico(row: dict) -> Decimal:
    try:
        minimo = Decimal(str(row.get("preco_min"))) if row.get("preco_min") is not None else None
        maximo = Decimal(str(row.get("preco_max"))) if row.get("preco_max") is not None else None
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(status_code=409, detail=f"O serviço '{row.get('titulo', 'selecionado')}' não possui preço válido para compra direta.")
    if minimo is None or minimo <= 0:
        raise HTTPException(status_code=409, detail=f"O serviço '{row.get('titulo', 'selecionado')}' precisa de orçamento antes do pagamento.")
    if maximo is not None and maximo != minimo:
        raise HTTPException(status_code=409, detail=f"O serviço '{row.get('titulo', 'selecionado')}' possui faixa de preço e precisa de orçamento.")
    return minimo.quantize(Decimal("0.01"))


def _get_or_create_purchase_conversation(cursor, contratante_id: int, artista_id: int, servico_id: int) -> int:
    cursor.execute("""
        SELECT id FROM conversas
        WHERE contratante_id = %s AND artista_id = %s AND servico_id = %s
        ORDER BY id DESC LIMIT 1
    """, (contratante_id, artista_id, servico_id))
    row = cursor.fetchone()
    if row:
        return int(row["id"])
    cursor.execute("INSERT INTO conversas (contratante_id, artista_id, servico_id) VALUES (%s, %s, %s)",
                   (contratante_id, artista_id, servico_id))
    return int(cursor.lastrowid)


def _get_or_create_advance_contract_model(cursor) -> int:
    cursor.execute("SELECT id FROM modelos_contrato WHERE ativo = TRUE AND tipo_pagamento = 'antecipado' ORDER BY id LIMIT 1")
    row = cursor.fetchone()
    if row:
        return int(row["id"])
    cursor.execute("""
        INSERT INTO modelos_contrato (nome, tipo_pagamento, clausulas, versao, ativo)
        VALUES ('Compra direta pelo carrinho', 'antecipado', %s, 1, TRUE)
    """, ("Serviço adquirido pelo carrinho do Portal da Arte. O pagamento integral foi confirmado antes da ativação do contrato. O escopo corresponde ao serviço publicado pelo artista no momento da compra.",))
    return int(cursor.lastrowid)


def _materializar_pedido_pago(conexao, pedido_id: int):
    """Cria propostas/contratos uma única vez após confirmação do Asaas."""
    cursor = conexao.cursor(dictionary=True)
    try:
        cursor.execute("SELECT * FROM pedidos_carrinho WHERE id = %s FOR UPDATE", (pedido_id,))
        pedido = cursor.fetchone()
        if not pedido:
            raise HTTPException(status_code=404, detail="Pedido de carrinho não encontrado.")
        cursor.execute("SELECT * FROM pedido_carrinho_itens WHERE pedido_id = %s ORDER BY id FOR UPDATE", (pedido_id,))
        itens = cursor.fetchall()
        if not itens:
            raise RuntimeError("Pedido sem itens.")

        modelo_id = _get_or_create_advance_contract_model(cursor)
        contratante_id = int(pedido["contratante_id"])
        for item in itens:
            if item.get("contrato_id"):
                continue
            artista_id = int(item["artista_id"])
            servico_id = int(item["servico_id"])
            valor = item["valor_unitario"]
            conversa_id = _get_or_create_purchase_conversation(cursor, contratante_id, artista_id, servico_id)
            descricao = f"Compra direta pelo carrinho: {item['titulo']}"
            cursor.execute("""
                INSERT INTO propostas
                    (conversa_id, contratante_id, artista_id, servico_id, descricao_escopo,
                     local_ou_modalidade, prazo_estimado, valor_proposto, status)
                VALUES (%s, %s, %s, %s, %s, %s, NULL, %s, 'aceita')
            """, (conversa_id, contratante_id, artista_id, servico_id, descricao,
                  item.get("modalidade") or "ambos", valor))
            proposta_id = int(cursor.lastrowid)
            cursor.execute("""
                INSERT INTO contratos
                    (proposta_id, modelo_id, contratante_id, artista_id, valor_total, status,
                     aceito_contratante_em, aceito_artista_em, data_inicio)
                VALUES (%s, %s, %s, %s, %s, 'ativo', NOW(), NOW(), NOW())
            """, (proposta_id, modelo_id, contratante_id, artista_id, valor))
            contrato_id = int(cursor.lastrowid)
            cursor.execute("""
                INSERT INTO historico_contrato
                    (contrato_id, status_anterior, status_novo, alterado_por, observacao)
                VALUES (%s, NULL, 'ativo', %s, 'Contrato ativado após pagamento do carrinho')
            """, (contrato_id, contratante_id))
            cursor.execute("""
                INSERT INTO mensagens (conversa_id, remetente_id, conteudo)
                VALUES (%s, %s, %s)
            """, (conversa_id, contratante_id,
                  f"Pagamento confirmado para '{item['titulo']}'. Contrato #{contrato_id} ativado automaticamente."))
            cursor.execute("UPDATE perfis_artista SET total_contratacoes = total_contratacoes + 1 WHERE usuario_id = %s", (artista_id,))
            cursor.execute("UPDATE pedido_carrinho_itens SET proposta_id = %s, contrato_id = %s WHERE id = %s",
                           (proposta_id, contrato_id, item["id"]))

        cursor.execute("UPDATE pedidos_carrinho SET status = 'pago', pago_em = COALESCE(pago_em, NOW()) WHERE id = %s", (pedido_id,))
    finally:
        cursor.close()


def _pedido_por_checkout(cursor, checkout_id: str):
    cursor.execute("SELECT id FROM pedidos_carrinho WHERE checkout_externo_id = %s FOR UPDATE", (checkout_id,))
    row = cursor.fetchone()
    return int(row["id"]) if row else None


@app.post("/api/carrinho/checkout", tags=["Carrinho"])
def criar_checkout_carrinho(dados: CarrinhoCheckoutCreate, current_user: dict = Depends(get_usuario_atual)):
    config = _asaas_config()
    ids = list(dict.fromkeys(int(value) for value in dados.servico_ids if int(value) > 0))
    if not ids:
        raise HTTPException(status_code=400, detail="Seu carrinho está vazio.")
    if len(ids) > 20:
        raise HTTPException(status_code=400, detail="O carrinho aceita no máximo 20 serviços por pagamento.")

    conexao = None
    cursor = None
    pedido_id = None
    try:
        conexao = get_db_connection()
        _ensure_cart_schema(conexao)
        cursor = conexao.cursor(dictionary=True)
        placeholders = ",".join(["%s"] * len(ids))
        cursor.execute(f"""
            SELECT s.id, s.artista_id, s.titulo, s.descricao, s.preco_min, s.preco_max, s.modalidade,
                   COALESCE(pa.nome_artistico, p.nome_completo, u.email, 'Artista') AS artista_nome
            FROM servicos s
            INNER JOIN perfis_artista pa ON pa.usuario_id = s.artista_id
            INNER JOIN usuarios u ON u.id = s.artista_id
            LEFT JOIN perfis p ON p.usuario_id = s.artista_id
            WHERE s.ativo = TRUE AND s.id IN ({placeholders})
        """, tuple(ids))
        rows = cursor.fetchall()
        by_id = {int(row["id"]): row for row in rows}
        missing = [value for value in ids if value not in by_id]
        if missing:
            raise HTTPException(status_code=409, detail="Um ou mais serviços do carrinho não estão mais disponíveis. Atualize o carrinho.")

        itens = []
        total = Decimal("0.00")
        for servico_id in ids:
            row = by_id[servico_id]
            if int(row["artista_id"]) == int(current_user["id"]):
                raise HTTPException(status_code=409, detail=f"Você não pode comprar seu próprio serviço: {row['titulo']}.")
            preco = _preco_fixo_servico(row)
            total += preco
            itens.append((row, preco))

        cursor.execute("INSERT INTO pedidos_carrinho (contratante_id, status, valor_total) VALUES (%s, 'criando', %s)",
                       (int(current_user["id"]), total))
        pedido_id = int(cursor.lastrowid)
        for row, preco in itens:
            cursor.execute("""
                INSERT INTO pedido_carrinho_itens
                    (pedido_id, servico_id, artista_id, titulo, descricao, modalidade, valor_unitario)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (pedido_id, row["id"], row["artista_id"], row["titulo"], row.get("descricao"), row.get("modalidade"), preco))
        conexao.commit()

        payload = {
            "billingTypes": ["PIX", "CREDIT_CARD"],
            "chargeTypes": ["DETACHED"],
            "minutesToExpire": 60,
            "externalReference": f"portal-arte-pedido-{pedido_id}",
            "callback": {
                "successUrl": _callback_checkout_url("ASAAS_CHECKOUT_SUCCESS_URL", pedido_id, "success"),
                "cancelUrl": _callback_checkout_url("ASAAS_CHECKOUT_CANCEL_URL", pedido_id, "cancel"),
                "expiredUrl": _callback_checkout_url("ASAAS_CHECKOUT_EXPIRED_URL", pedido_id, "expired"),
            },
            "items": [
                {
                    "name": row["titulo"][:100],
                    "description": (row.get("descricao") or f"Serviço de {row.get('artista_nome') or 'artista'}")[:500],
                    "quantity": 1,
                    "value": float(preco),
                }
                for row, preco in itens
            ],
        }
        asaas_logger.info("[CHECKOUT] enviando pedido=%s itens=%s total=%s ambiente=%s", pedido_id, len(itens), total, os.getenv("ASAAS_ENV", "sandbox"))
        with httpx.Client(timeout=20.0) as client:
            response = client.post(f"{config['base_url']}/checkouts", headers=_asaas_headers(config), json=payload)
        try:
            result = response.json()
        except Exception:
            result = {}
        asaas_logger.info("[CHECKOUT] resposta Asaas pedido=%s HTTP=%s", pedido_id, response.status_code)
        if response.status_code < 200 or response.status_code >= 300:
            detalhe = result.get("errors") or result.get("message") or "O provedor de pagamento recusou a criação do checkout."
            asaas_logger.error("[CHECKOUT] falha pedido=%s HTTP=%s detalhe=%s", pedido_id, response.status_code, detalhe)
            cursor.execute("UPDATE pedidos_carrinho SET status = 'erro' WHERE id = %s", (pedido_id,))
            conexao.commit()
            raise HTTPException(status_code=502, detail=detalhe)
        checkout_id = str(result.get("id") or "").strip()
        if not checkout_id:
            cursor.execute("UPDATE pedidos_carrinho SET status = 'erro' WHERE id = %s", (pedido_id,))
            conexao.commit()
            raise HTTPException(status_code=502, detail="O Asaas não retornou o identificador do checkout.")
        cursor.execute("UPDATE pedidos_carrinho SET checkout_externo_id = %s, status = 'aguardando_pagamento' WHERE id = %s",
                       (checkout_id, pedido_id))
        conexao.commit()
        asaas_logger.info("[CHECKOUT] criado pedido=%s checkout_id=%s", pedido_id, checkout_id)
        return {
            "status": "sucesso",
            "pedido_id": pedido_id,
            "checkout_id": checkout_id,
            "checkout_url": f"https://asaas.com/checkoutSession/show?id={checkout_id}",
            "valor_total": float(total),
            "itens": len(itens),
        }
    except HTTPException:
        if conexao:
            try: conexao.rollback()
            except Exception: pass
        raise
    except httpx.RequestError:
        if conexao and pedido_id:
            try:
                if cursor:
                    cursor.execute("UPDATE pedidos_carrinho SET status = 'erro' WHERE id = %s", (pedido_id,))
                    conexao.commit()
            except Exception:
                pass
        raise HTTPException(status_code=503, detail="Não foi possível conectar ao Asaas. Tente novamente.")
    except Exception:
        if conexao:
            try: conexao.rollback()
            except Exception: pass
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível preparar o pagamento do carrinho.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.get("/api/carrinho/pedidos/{pedido_id}", tags=["Carrinho"])
def consultar_pedido_carrinho(pedido_id: int, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        _ensure_cart_schema(conexao)
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("""
            SELECT id, contratante_id, checkout_externo_id, status, valor_total, criado_em, atualizado_em, pago_em
            FROM pedidos_carrinho WHERE id = %s AND contratante_id = %s
        """, (pedido_id, int(current_user["id"])))
        pedido = cursor.fetchone()
        if not pedido:
            raise HTTPException(status_code=404, detail="Pedido não encontrado.")
        cursor.execute("""
            SELECT servico_id, artista_id, titulo, descricao, modalidade, valor_unitario, proposta_id, contrato_id
            FROM pedido_carrinho_itens WHERE pedido_id = %s ORDER BY id
        """, (pedido_id,))
        itens = cursor.fetchall()
        for row in itens:
            row["valor_unitario"] = float(row["valor_unitario"])
        pedido["valor_total"] = float(pedido["valor_total"])
        for field in ("criado_em", "atualizado_em", "pago_em"):
            if pedido.get(field) is not None and hasattr(pedido[field], "isoformat"):
                pedido[field] = pedido[field].isoformat()
        pedido["status_label"] = CARRINHO_STATUS_PUBLICOS.get(pedido["status"], pedido["status"])
        pedido["itens"] = itens
        return {"pedido": pedido}
    except HTTPException:
        raise
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível consultar o pedido.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


def _frontend_carrinho_retorno_url(resultado: str, pedido_id: int | None = None) -> str:
    """Monta a URL local do frontend apos o retorno do Asaas."""
    frontend_base = os.getenv("FRONTEND_URL", "http://localhost:8081").strip().rstrip("/")
    base = f"{frontend_base}/pages/carrinho/carrinho"
    parts = urlsplit(base)
    query = {"checkout": resultado}
    if pedido_id is not None:
        query["pedido"] = str(pedido_id)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


@app.get("/api/carrinho/checkout/retorno/success", tags=["Carrinho"])
def retorno_checkout_success(pedido: int | None = None, checkout: str | None = None):
    """Retorno publico do Asaas para checkout concluido no navegador."""
    return RedirectResponse(url=_frontend_carrinho_retorno_url("success", pedido), status_code=302)


@app.get("/api/carrinho/checkout/retorno/cancel", tags=["Carrinho"])
def retorno_checkout_cancel(pedido: int | None = None, checkout: str | None = None):
    """Retorno publico do Asaas para checkout cancelado no navegador."""
    return RedirectResponse(url=_frontend_carrinho_retorno_url("cancel", pedido), status_code=302)


@app.get("/api/carrinho/checkout/retorno/expired", tags=["Carrinho"])
def retorno_checkout_expired(pedido: int | None = None, checkout: str | None = None):
    """Retorno publico do Asaas para checkout expirado no navegador."""
    return RedirectResponse(url=_frontend_carrinho_retorno_url("expired", pedido), status_code=302)


@app.get("/api/webhooks/asaas/checkout/health", tags=["Webhooks"])
def webhook_asaas_checkout_health():
    """Health check publico para validar ngrok/roteamento sem processar eventos."""
    return {
        "status": "ok",
        "webhook": "asaas_checkout",
        "token_configurado": bool(os.getenv("ASAAS_WEBHOOK_TOKEN", "").strip()),
        "ambiente": os.getenv("ASAAS_ENV", "sandbox").strip().lower(),
    }


@app.post("/api/webhooks/asaas/checkout", tags=["Webhooks"])
async def webhook_asaas_checkout(request: Request):
    expected = os.getenv("ASAAS_WEBHOOK_TOKEN", "").strip()
    received = request.headers.get("asaas-access-token", "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="Webhook Asaas ainda não configurado.")
    if not received or not hmac.compare_digest(expected, received):
        raise HTTPException(status_code=401, detail="Token de webhook inválido.")
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Payload JSON inválido.")

    event_id = str(payload.get("id") or "").strip()
    event_type = str(payload.get("event") or payload.get("type") or "").strip().upper()
    checkout = payload.get("checkout") if isinstance(payload.get("checkout"), dict) else {}
    checkout_id = str(checkout.get("id") or payload.get("checkoutId") or "").strip()
    external_reference = str(checkout.get("externalReference") or payload.get("externalReference") or "").strip()
    asaas_logger.info("[WEBHOOK] recebido evento=%s event_id=%s checkout_id=%s", event_type or "?", event_id or "?", checkout_id or "?")
    if not event_id or not event_type:
        raise HTTPException(status_code=400, detail="Evento Asaas incompleto.")

    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        _ensure_cart_schema(conexao)
        cursor = conexao.cursor(dictionary=True)
        cursor.execute("SELECT evento_id FROM eventos_asaas_checkout WHERE evento_id = %s", (event_id,))
        if cursor.fetchone():
            return {"received": True, "duplicate": True}
        cursor.execute("""
            INSERT INTO eventos_asaas_checkout (evento_id, tipo, checkout_id, payload_json)
            VALUES (%s, %s, %s, %s)
        """, (event_id, event_type, checkout_id or None, json.dumps(payload, ensure_ascii=False, default=str)))
        pedido_id = _pedido_por_checkout(cursor, checkout_id) if checkout_id else None
        if not pedido_id and external_reference.startswith("portal-arte-pedido-"):
            try:
                candidato = int(external_reference.removeprefix("portal-arte-pedido-"))
                cursor.execute("SELECT id FROM pedidos_carrinho WHERE id = %s FOR UPDATE", (candidato,))
                pedido_id = candidato if cursor.fetchone() else None
            except ValueError:
                pedido_id = None
        if pedido_id:
            if event_type == "CHECKOUT_PAID":
                _materializar_pedido_pago(conexao, pedido_id)
            elif event_type == "CHECKOUT_CANCELED":
                cursor.execute("UPDATE pedidos_carrinho SET status = 'cancelado' WHERE id = %s AND status <> 'pago'", (pedido_id,))
            elif event_type == "CHECKOUT_EXPIRED":
                cursor.execute("UPDATE pedidos_carrinho SET status = 'expirado' WHERE id = %s AND status <> 'pago'", (pedido_id,))
            asaas_logger.info("[WEBHOOK] evento=%s associado ao pedido=%s", event_type, pedido_id)
        else:
            asaas_logger.warning("[WEBHOOK] evento=%s sem pedido correspondente checkout_id=%s external_reference=%s", event_type, checkout_id or "?", external_reference or "?")
        conexao.commit()
        return {"received": True}
    except Exception:
        if conexao: conexao.rollback()
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="Não foi possível processar o evento de pagamento.")
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/pagamentos", tags=["Financeiro"])
def processar_pagamento(pagamento: PagamentoCreate, current_user: dict = Depends(get_usuario_atual)):
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor()

        query = """
            INSERT INTO pagamentos (contrato_id, etapa_id, valor, metodo_pagamento, status)
            VALUES (%s, %s, %s, %s, 'pendente')
        """
        cursor.execute(query, (
            pagamento.contrato_id, pagamento.etapa_id,
            pagamento.valor, pagamento.metodo_pagamento
        ))
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Pagamento registrado com sucesso"}
    except Exception as err:
        if conexao: conexao.rollback()
        print("--- ERRO EM /api/pagamentos (POST) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/avaliacoes", tags=["Avaliações"])
def criar_avaliacao(avaliacao: AvaliacaoCreate, current_user: dict = Depends(get_usuario_atual)):
    avaliador_id = current_user["id"]
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor()

        query = """
            INSERT INTO avaliacoes (contrato_id, avaliador_id, avaliado_id, nota, comentario)
            VALUES (%s, %s, %s, %s, %s)
        """
        cursor.execute(query, (
            avaliacao.contrato_id, avaliador_id,
            avaliacao.avaliado_id, avaliacao.nota, avaliacao.comentario
        ))
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Avaliação registrada com sucesso"}
    except Exception as err:
        if conexao: conexao.rollback()
        print("--- ERRO EM /api/avaliacoes (POST) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()


@app.post("/api/ocorrencias", tags=["Suporte e Segurança"])
def abrir_ocorrencia(tipo: str, assunto: str, descricao: str, current_user: dict = Depends(get_usuario_atual)):
    aberto_por_id = current_user["id"]
    conexao = None
    cursor = None
    try:
        conexao = get_db_connection()
        cursor = conexao.cursor()

        query = """
            INSERT INTO ocorrencias (aberto_por_id, tipo, assunto, descricao, status)
            VALUES (%s, %s, %s, %s, 'aberta')
        """
        cursor.execute(query, (aberto_por_id, tipo, assunto, descricao))
        conexao.commit()
        return {"status": "sucesso", "mensagem": "Ocorrência aberta com sucesso"}
    except Exception as err:
        if conexao: conexao.rollback()
        print("--- ERRO EM /api/ocorrencias (POST) ---")
        traceback.print_exc()
        raise HTTPException(
            status_code=500,
            detail=f"Erro detalhado no servidor: {str(err)}"
        )
    finally:
        if cursor: cursor.close()
        if conexao: conexao.close()

# --- Rotas financeiras Asaas Sandbox (modulo pagamentos) ---
# Mantem o fluxo PIX/NFS-e legado separado do Checkout do carrinho.
# O modulo usa apenas o ambiente Sandbox do Asaas.
from pagamentos import criar_router as criar_router_pagamentos
app.include_router(criar_router_pagamentos(get_db_connection, get_usuario_atual))

# --- Dashboard administrativo (papel admin) e registro anonimo de visitas ---
from admin import criar_router as criar_router_admin, criar_router_visitas
app.include_router(criar_router_admin(get_db_connection, get_usuario_atual))
app.include_router(criar_router_visitas(get_db_connection))
