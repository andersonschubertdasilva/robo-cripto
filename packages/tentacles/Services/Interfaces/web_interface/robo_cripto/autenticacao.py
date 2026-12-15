#  robo-cripto: fecha o painel com usuário e senha.
#
#  Tudo fica neste arquivo e em usuarios.py para não mexer no código original do OctoBot
#  (assim o "Sync fork" continua sem conflito). O web.py só chama instalar(app, gerenciador_login).
#
#  Como funciona:
#  - Nenhuma página, API ou websocket responde sem login (checagem global em before_request,
#    mais o "login obrigatório" do próprio OctoBot sempre ligado, que protege os websockets).
#  - Sem nenhum usuário cadastrado, o painel mostra só a tela de primeiro acesso para criar o administrador.
#  - Bloqueio contra tentativas: 5 erros seguidos por IP travam o login por 15 minutos.
import datetime
import secrets
import threading
import time
import urllib.parse

import flask
import flask_login

import octobot_commons.logging as bot_logging

try:
    import tentacles.Services.Interfaces.web_interface.login as login_original
    import tentacles.Services.Interfaces.web_interface.login.web_login_manager as login_original_gerenciador
    import tentacles.Services.Interfaces.web_interface.robo_cripto.usuarios as usuarios
except ImportError:
    import login as login_original  # type: ignore[no-redef]
    import login.web_login_manager as login_original_gerenciador  # type: ignore[no-redef]
    import robo_cripto.usuarios as usuarios  # type: ignore[no-redef]

_logger = bot_logging.get_logger("RoboCriptoLogin")

NOME_BLUEPRINT = "robo_cripto_auth"
DURACAO_SESSAO = datetime.timedelta(hours=12)
MAXIMO_ERROS = 5
TEMPO_BLOQUEIO_SEGUNDOS = 15 * 60

# caminhos que abrem sem login
_CAMINHOS_LIVRES = ("/entrar", "/primeiro-acesso", "/robots.txt", "/favicon.ico", "/robo-cripto/traducao.js")
_PREFIXOS_LIVRES = ("/static/",)

_erros_por_ip = {}
_trava_erros = threading.Lock()


class UsuarioPainel(flask_login.UserMixin):
    def __init__(self, nome: str):
        self.id = nome
        self.nome = nome


# ---------- proteção contra tentativas ----------

def _ip() -> str:
    return flask.request.remote_addr or "desconhecido"


def _segundos_bloqueado(ip: str) -> int:
    with _trava_erros:
        erros, inicio = _erros_por_ip.get(ip, (0, 0.0))
        if erros < MAXIMO_ERROS:
            return 0
        restante = int(inicio + TEMPO_BLOQUEIO_SEGUNDOS - time.time())
        if restante <= 0:
            _erros_por_ip.pop(ip, None)
            return 0
        return restante


def _registrar_erro(ip: str) -> None:
    with _trava_erros:
        erros, _ = _erros_por_ip.get(ip, (0, 0.0))
        _erros_por_ip[ip] = (erros + 1, time.time())


def _limpar_erros(ip: str) -> None:
    with _trava_erros:
        _erros_por_ip.pop(ip, None)


# ---------- CSRF simples para os formulários de login ----------

def _token_formulario() -> str:
    token = flask.session.get("_rc_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        flask.session["_rc_csrf"] = token
    return token


def _token_valido() -> bool:
    enviado = flask.request.form.get("csrf", "")
    esperado = flask.session.get("_rc_csrf", "")
    return bool(esperado) and secrets.compare_digest(enviado, esperado)


def _proxima_url_segura(valor) -> str:
    if not isinstance(valor, str) or not valor.startswith("/") or valor.startswith("//") or "\\" in valor:
        return "/"
    if urllib.parse.urlparse(valor).netloc:
        return "/"
    return valor


def _entrar_com(nome: str) -> None:
    flask.session.clear()
    flask.session.permanent = True
    flask_login.login_user(UsuarioPainel(nome), remember=False, duration=DURACAO_SESSAO)


# ---------- rotas ----------

def _criar_blueprint() -> flask.Blueprint:
    blueprint = flask.Blueprint(NOME_BLUEPRINT, __name__)

    @blueprint.route("/entrar", methods=["GET", "POST"])
    def entrar():
        if not usuarios.existe_algum_usuario():
            return flask.redirect("/primeiro-acesso")
        proxima = _proxima_url_segura(flask.request.values.get("next"))
        erro = None
        nome = ""
        if flask.request.method == "POST":
            nome = flask.request.form.get("usuario", "").strip()
            bloqueio = _segundos_bloqueado(_ip())
            if bloqueio:
                erro = f"Muitas tentativas erradas. Tente de novo em {max(1, bloqueio // 60)} minuto(s)."
            elif not _token_valido():
                erro = "A página expirou. Tente de novo."
            elif usuarios.conferir(nome, flask.request.form.get("senha", "")):
                _limpar_erros(_ip())
                _entrar_com(nome)
                _logger.info(f"Login de '{nome}' a partir de {_ip()}")
                return flask.redirect(proxima)
            else:
                _registrar_erro(_ip())
                _logger.warning(f"Tentativa de login inválida para '{nome}' a partir de {_ip()}")
                erro = "Usuário ou senha incorretos."
        return flask.render_template(
            "robo_cripto/entrar.html",
            modo="entrar", erro=erro, usuario=nome, proxima=proxima, csrf=_token_formulario(),
        ), (401 if erro else 200)

    @blueprint.route("/primeiro-acesso", methods=["GET", "POST"])
    def primeiro_acesso():
        if usuarios.existe_algum_usuario():
            return flask.redirect("/entrar")
        erro = None
        nome = ""
        if flask.request.method == "POST":
            nome = flask.request.form.get("usuario", "").strip()
            senha = flask.request.form.get("senha", "")
            if not _token_valido():
                erro = "A página expirou. Tente de novo."
            elif senha != flask.request.form.get("confirmacao", ""):
                erro = "As duas senhas não são iguais."
            else:
                try:
                    usuarios.definir(nome, senha, criar_somente_se_vazio=True)
                    _entrar_com(usuarios.validar_nome(nome))
                    _logger.info(f"Primeiro acesso: usuário '{nome}' criado a partir de {_ip()}")
                    return flask.redirect("/")
                except usuarios.ErroUsuario as erro_usuario:
                    erro = str(erro_usuario)
        return flask.render_template(
            "robo_cripto/entrar.html",
            modo="primeiro_acesso", erro=erro, usuario=nome, proxima="/", csrf=_token_formulario(),
            tamanho_minimo=usuarios.TAMANHO_MINIMO_SENHA,
        )

    @blueprint.route("/sair")
    def sair():
        flask_login.logout_user()
        flask.session.clear()
        return flask.redirect("/entrar")

    return blueprint


# ---------- trava global ----------

def _pedido_quer_json() -> bool:
    caminho = flask.request.path
    return (
        caminho.startswith("/api/")
        or flask.request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or flask.request.accept_mimetypes.best == "application/json"
        or flask.request.method not in ("GET", "HEAD")
    )


def _verificar_login():
    caminho = flask.request.path
    if caminho in _CAMINHOS_LIVRES or caminho.startswith(_PREFIXOS_LIVRES):
        return None
    if caminho in ("/login", "/logout"):
        # telas antigas de senha única do OctoBot: trocadas pelas novas
        destino = "/sair" if caminho == "/logout" else "/entrar"
        return flask.redirect(destino)
    if not usuarios.existe_algum_usuario():
        if _pedido_quer_json():
            return flask.jsonify({"erro": "Painel ainda não configurado."}), 401
        return flask.redirect("/primeiro-acesso")
    usuario = flask_login.current_user
    if usuario is not None and usuario.is_authenticated and usuarios.existe(usuario.get_id()):
        return None
    if _pedido_quer_json():
        return flask.jsonify({"erro": "Login necessário."}), 401
    proxima = flask.request.full_path if flask.request.query_string else caminho
    return flask.redirect("/entrar?" + urllib.parse.urlencode({"next": proxima}))


def _sempre_exigir_login() -> None:
    """Deixa o "login obrigatório" do OctoBot sempre ligado, mesmo se a opção for desligada nas configurações."""
    original = login_original_gerenciador.set_is_login_required

    def sempre_ligado(_valor=True):
        original(True)

    login_original_gerenciador.set_is_login_required = sempre_ligado
    login_original.set_is_login_required = sempre_ligado
    original(True)


def instalar(app: flask.Flask, gerenciador_login: flask_login.LoginManager) -> None:
    app.config["PERMANENT_SESSION_LIFETIME"] = DURACAO_SESSAO
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

    @gerenciador_login.user_loader
    def carregar_usuario(identificador):
        if identificador and usuarios.existe(identificador):
            return UsuarioPainel(identificador)
        return None

    gerenciador_login.login_view = f"{NOME_BLUEPRINT}.entrar"
    gerenciador_login.login_message = None

    app.before_request(_verificar_login)
    app.register_blueprint(_criar_blueprint())
    _sempre_exigir_login()
    _logger.info("Painel protegido por usuário e senha (robo-cripto).")
