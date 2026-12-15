#!/usr/bin/env python3
"""
Portaria dos robôs: fica na frente de cada programa (Freqtrade, OpenTrader, Hummingbot...).

- Pede usuário e senha (tela em português) antes de qualquer acesso.
- Repassa tudo para o programa, inclusive websockets.
- Coloca em cada página HTML o script de tradução para português e o menu "Robôs".

Configuração: /opt/portaria/config.json   Usuários: /opt/portaria/usuarios.json
Uso:
    portaria.py rodar
    portaria.py usuario criar NOME | senha NOME | remover NOME | listar
"""
import argparse
import asyncio
import base64
import getpass
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sys
import time
import urllib.parse

import aiohttp
from aiohttp import web

PASTA = os.environ.get("PORTARIA_PASTA", "/opt/portaria")
ARQUIVO_CONFIG = os.path.join(PASTA, "config.json")
ARQUIVO_USUARIOS = os.path.join(PASTA, "usuarios.json")
PASTA_ESTATICA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "estatico")
PASTA_TRADUCOES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traducoes")

COOKIE = "portaria_sessao"
DURACAO_SESSAO = 12 * 3600
MAXIMO_ERROS = 5
BLOQUEIO_SEGUNDOS = 15 * 60
PREFIXO = "/_portaria"

# cabeçalhos que não podem ser repassados entre conexões
_SALTO = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer",
    "transfer-encoding", "upgrade", "content-length", "host",
}
_ABERTURA_HEAD = re.compile(rb"<head[^>]*>", re.IGNORECASE)


# ---------------------------------------------------------------- usuários

class ErroUsuario(Exception):
    pass


def _ler_usuarios() -> dict:
    if not os.path.isfile(ARQUIVO_USUARIOS):
        return {}
    with open(ARQUIVO_USUARIOS, encoding="utf-8") as arquivo:
        return json.load(arquivo).get("usuarios", {})


def _gravar_usuarios(usuarios: dict) -> None:
    temporario = ARQUIVO_USUARIOS + ".tmp"
    with open(temporario, "w", encoding="utf-8") as arquivo:
        json.dump({"usuarios": usuarios}, arquivo, indent=2)
    os.chmod(temporario, 0o600)
    os.replace(temporario, ARQUIVO_USUARIOS)


def _hash_senha(senha: str, sal: bytes = None) -> str:
    sal = sal or secrets.token_bytes(16)
    chave = hashlib.scrypt(senha.encode(), salt=sal, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024)
    return "scrypt$" + base64.b64encode(sal).decode() + "$" + base64.b64encode(chave).decode()


def _confere_hash(senha: str, guardado: str) -> bool:
    try:
        _, sal, chave = guardado.split("$")
        calculado = _hash_senha(senha, base64.b64decode(sal)).split("$")[2]
        return hmac.compare_digest(calculado, chave)
    except (ValueError, TypeError):
        return False


_HASH_FALSO = _hash_senha("senha-falsa-para-tempo-constante")


def conferir_usuario(nome: str, senha: str) -> bool:
    dados = _ler_usuarios().get(nome)
    if not dados:
        _confere_hash(senha or "x", _HASH_FALSO)
        return False
    return _confere_hash(senha, dados["hash"])


def definir_usuario(nome: str, senha: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9._-]{3,32}", nome or ""):
        raise ErroUsuario("O usuário deve ter de 3 a 32 caracteres: letras, números, ponto, hífen ou sublinhado.")
    if len(senha or "") < 8:
        raise ErroUsuario("A senha deve ter pelo menos 8 caracteres.")
    usuarios = _ler_usuarios()
    usuarios[nome] = {"hash": _hash_senha(senha), "atualizado_em": int(time.time())}
    _gravar_usuarios(usuarios)


# ---------------------------------------------------------------- sessão

def _assinar(segredo: bytes, texto: str) -> str:
    return hmac.new(segredo, texto.encode(), hashlib.sha256).hexdigest()


def criar_sessao(segredo: bytes, nome: str) -> str:
    conteudo = base64.urlsafe_b64encode(json.dumps({"u": nome, "e": int(time.time()) + DURACAO_SESSAO}).encode()).decode()
    return conteudo + "." + _assinar(segredo, conteudo)


def ler_sessao(segredo: bytes, valor: str):
    try:
        conteudo, assinatura = valor.rsplit(".", 1)
        if not hmac.compare_digest(assinatura, _assinar(segredo, conteudo)):
            return None
        dados = json.loads(base64.urlsafe_b64decode(conteudo.encode()))
        if dados["e"] < time.time() or dados["u"] not in _ler_usuarios():
            return None
        return dados["u"]
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


# ---------------------------------------------------------------- páginas

def _pagina_entrar(app_nome: str, erro: str, usuario: str, proxima: str, csrf: str) -> str:
    erro_html = f'<div class="erro" role="alert">{html.escape(erro)}</div>' if erro else ""
    with open(os.path.join(PASTA_ESTATICA, "entrar.html"), encoding="utf-8") as arquivo:
        modelo = arquivo.read()
    return (modelo
            .replace("{{APP}}", html.escape(app_nome))
            .replace("{{ERRO}}", erro_html)
            .replace("{{USUARIO}}", html.escape(usuario))
            .replace("{{PROXIMA}}", html.escape(proxima))
            .replace("{{CSRF}}", html.escape(csrf)))


def _proxima_segura(valor: str) -> str:
    if not valor or not valor.startswith("/") or valor.startswith("//") or "\\" in valor:
        return "/"
    return valor


# ---------------------------------------------------------------- portaria de um programa

class Portaria:
    def __init__(self, chave: str, dados: dict, config: dict):
        self.chave = chave
        self.nome = dados["nome"]
        self.destino = dados["destino"].rstrip("/")
        self.escuta = dados["escuta"]
        self.config = config
        self.segredo = config["segredo"].encode()
        self.erros = {}
        self._script = None
        self.sessao_http = None

    # ---- bloqueio por tentativas erradas
    def _bloqueado(self, ip: str) -> int:
        erros, inicio = self.erros.get(ip, (0, 0.0))
        if erros < MAXIMO_ERROS:
            return 0
        restante = int(inicio + BLOQUEIO_SEGUNDOS - time.time())
        if restante <= 0:
            self.erros.pop(ip, None)
            return 0
        return restante

    def _ip(self, pedido: web.Request) -> str:
        # o Caddy, na frente, informa o IP real
        return pedido.headers.get("X-Forwarded-For", pedido.remote or "").split(",")[0].strip() or "?"

    def _usuario(self, pedido: web.Request):
        valor = pedido.cookies.get(COOKIE)
        return ler_sessao(self.segredo, valor) if valor else None

    # ---- script de tradução + menu
    def _montar_script(self) -> bytes:
        dicionario = {}
        caminho = os.path.join(PASTA_TRADUCOES, f"{self.chave}.json")
        if os.path.isfile(caminho):
            with open(caminho, encoding="utf-8") as arquivo:
                dicionario = json.load(arquivo)
        menu = [
            {"nome": dados["nome"], "porta": dados["porta_publica"], "atual": chave == self.chave}
            for chave, dados in self.config["apps"].items()
        ]
        with open(os.path.join(PASTA_ESTATICA, "traducao.js"), encoding="utf-8") as arquivo:
            motor = arquivo.read()
        extra = ""
        if self.chave == "opentrader":
            # o painel do OpenTrader procura o servidor em http://localhost: aponta para este endereço
            extra = ("try{var u=localStorage.getItem('APP_URL');"
                     "if(!u||u.indexOf('localhost')>=0||u.indexOf('127.0.0.1')>=0){localStorage.setItem('APP_URL',location.origin);}"
                     "}catch(e){}\n")
        return (
            extra + "window.RC_DICIONARIO=" + json.dumps(dicionario, ensure_ascii=False, separators=(",", ":")) + ";\n"
            + "window.PORTARIA_MENU=" + json.dumps(menu, ensure_ascii=False) + ";\n" + motor
        ).encode("utf-8")

    def script(self) -> bytes:
        if self._script is None:
            self._script = self._montar_script()
        return self._script

    # ---- rotas da portaria
    async def entrar(self, pedido: web.Request) -> web.Response:
        if not _ler_usuarios():
            return web.Response(text="Nenhum usuário cadastrado. Rode: portaria.py usuario criar NOME", status=503)
        csrf = pedido.cookies.get("portaria_csrf") or secrets.token_urlsafe(24)
        erro, usuario = "", ""
        proxima = _proxima_segura(pedido.query.get("next", "/"))
        status = 200
        if pedido.method == "POST":
            formulario = await pedido.post()
            usuario = str(formulario.get("usuario", "")).strip()
            proxima = _proxima_segura(str(formulario.get("next", "/")))
            ip = self._ip(pedido)
            bloqueio = self._bloqueado(ip)
            if bloqueio:
                erro = f"Muitas tentativas erradas. Tente de novo em {max(1, bloqueio // 60)} minuto(s)."
            elif not hmac.compare_digest(str(formulario.get("csrf", "")), pedido.cookies.get("portaria_csrf", "")):
                erro = "A página expirou. Tente de novo."
            elif conferir_usuario(usuario, str(formulario.get("senha", ""))):
                self.erros.pop(ip, None)
                print(f"[{self.chave}] login de '{usuario}' a partir de {ip}", flush=True)
                resposta = web.HTTPFound(proxima)
                resposta.set_cookie(COOKIE, criar_sessao(self.segredo, usuario), max_age=DURACAO_SESSAO,
                                    httponly=True, secure=True, samesite="Lax", path="/")
                raise resposta
            else:
                erros, _ = self.erros.get(ip, (0, 0.0))
                self.erros[ip] = (erros + 1, time.time())
                print(f"[{self.chave}] senha errada para '{usuario}' a partir de {ip}", flush=True)
                erro = "Usuário ou senha incorretos."
            status = 401
        resposta = web.Response(text=_pagina_entrar(self.nome, erro, usuario, proxima, csrf),
                                content_type="text/html", status=status)
        resposta.headers["Cache-Control"] = "no-store"
        resposta.set_cookie("portaria_csrf", csrf, httponly=True, secure=True, samesite="Strict", path=PREFIXO)
        return resposta

    async def sair(self, pedido: web.Request) -> web.Response:
        resposta = web.HTTPFound(PREFIXO + "/entrar")
        resposta.del_cookie(COOKIE, path="/")
        raise resposta

    async def servir_script(self, pedido: web.Request) -> web.Response:
        resposta = web.Response(body=self.script(), content_type="application/javascript")
        resposta.headers["Cache-Control"] = "no-cache"
        return resposta

    # ---- tudo o mais vai para o programa
    async def repassar(self, pedido: web.Request):
        caminho = pedido.path
        if caminho.startswith(PREFIXO + "/"):
            raise web.HTTPNotFound()
        if not self._usuario(pedido):
            if pedido.method == "GET" and "text/html" in pedido.headers.get("Accept", ""):
                raise web.HTTPFound(PREFIXO + "/entrar?" + urllib.parse.urlencode({"next": str(pedido.rel_url)}))
            return web.json_response({"erro": "Login necessário"}, status=401)
        if pedido.headers.get("Upgrade", "").lower() == "websocket":
            return await self._repassar_websocket(pedido)
        return await self._repassar_http(pedido)

    def _cabecalhos_ida(self, pedido: web.Request) -> dict:
        cabecalhos = {k: v for k, v in pedido.headers.items() if k.lower() not in _SALTO}
        cabecalhos.pop("Accept-Encoding", None)  # respostas sem compressão, para poder traduzir o HTML
        # o cookie da portaria não vai para o programa
        if "Cookie" in cabecalhos:
            partes = [p for p in cabecalhos["Cookie"].split(";") if not p.strip().startswith((COOKIE + "=", "portaria_csrf="))]
            if partes:
                cabecalhos["Cookie"] = ";".join(partes)
            else:
                cabecalhos.pop("Cookie")
        cabecalhos["X-Forwarded-For"] = self._ip(pedido)
        cabecalhos["X-Forwarded-Proto"] = "https"
        cabecalhos["X-Forwarded-Host"] = pedido.headers.get("Host", "")
        return cabecalhos

    async def _repassar_http(self, pedido: web.Request):
        url = self.destino + str(pedido.rel_url)
        corpo = await pedido.read() if pedido.can_read_body else None
        try:
            resposta_programa = await self.sessao_http.request(
                pedido.method, url, headers=self._cabecalhos_ida(pedido), data=corpo,
                allow_redirects=False, auto_decompress=True,
            )
        except aiohttp.ClientError as erro:
            return web.Response(
                text=f"O programa {self.nome} não respondeu. Ele pode estar iniciando: tente de novo em alguns segundos.",
                status=502, content_type="text/plain")
        async with resposta_programa:
            cabecalhos = [(k, v) for k, v in resposta_programa.headers.items()
                          if k.lower() not in _SALTO and k.lower() != "content-encoding"]
            tipo = resposta_programa.headers.get("Content-Type", "")
            if "text/html" in tipo:
                conteudo = await resposta_programa.read()
                encontrado = _ABERTURA_HEAD.search(conteudo)
                if encontrado:
                    tag = f'<script src="{PREFIXO}/traducao.js"></script>'.encode()
                    conteudo = conteudo[:encontrado.end()] + tag + conteudo[encontrado.end():]
                resposta = web.Response(body=conteudo, status=resposta_programa.status)
                for k, v in cabecalhos:
                    if k.lower() == "content-security-policy":
                        continue
                    resposta.headers.add(k, v)
                return resposta
            resposta = web.StreamResponse(status=resposta_programa.status)
            for k, v in cabecalhos:
                resposta.headers.add(k, v)
            await resposta.prepare(pedido)
            async for pedaco in resposta_programa.content.iter_any():
                await resposta.write(pedaco)
            await resposta.write_eof()
            return resposta

    async def _repassar_websocket(self, pedido: web.Request):
        protocolos = [p.strip() for p in pedido.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]
        lado_navegador = web.WebSocketResponse(protocols=protocolos, autoping=True, max_msg_size=0)
        await lado_navegador.prepare(pedido)
        url = self.destino.replace("http", "ws", 1) + str(pedido.rel_url)
        cabecalhos = {k: v for k, v in self._cabecalhos_ida(pedido).items()
                      if not k.lower().startswith("sec-websocket")}
        try:
            async with self.sessao_http.ws_connect(url, headers=cabecalhos, protocols=protocolos,
                                                   autoping=True, max_msg_size=0) as lado_programa:
                async def copiar(origem, destino):
                    async for mensagem in origem:
                        if mensagem.type == aiohttp.WSMsgType.TEXT:
                            await destino.send_str(mensagem.data)
                        elif mensagem.type == aiohttp.WSMsgType.BINARY:
                            await destino.send_bytes(mensagem.data)
                        else:
                            break
                    await destino.close()
                await asyncio.gather(copiar(lado_navegador, lado_programa), copiar(lado_programa, lado_navegador),
                                     return_exceptions=True)
        except aiohttp.ClientError:
            await lado_navegador.close()
        return lado_navegador

    def criar_app(self) -> web.Application:
        app = web.Application(client_max_size=50 * 1024 * 1024)
        app.router.add_route("*", PREFIXO + "/entrar", self.entrar)
        app.router.add_get(PREFIXO + "/sair", self.sair)
        app.router.add_get(PREFIXO + "/traducao.js", self.servir_script)
        app.router.add_route("*", "/{caminho:.*}", self.repassar)

        async def ao_iniciar(_):
            self.sessao_http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=10),
                                                     cookie_jar=aiohttp.DummyCookieJar())

        async def ao_parar(_):
            await self.sessao_http.close()

        app.on_startup.append(ao_iniciar)
        app.on_cleanup.append(ao_parar)
        return app


async def rodar() -> None:
    with open(ARQUIVO_CONFIG, encoding="utf-8") as arquivo:
        config = json.load(arquivo)
    executores = []
    for chave, dados in config["apps"].items():
        portaria = Portaria(chave, dados, config)
        executor = web.AppRunner(portaria.criar_app(), access_log=None)
        await executor.setup()
        await web.TCPSite(executor, "127.0.0.1", dados["escuta"]).start()
        executores.append(executor)
        print(f"Portaria de {dados['nome']} em 127.0.0.1:{dados['escuta']} -> {dados['destino']}", flush=True)
    await asyncio.Event().wait()


def main() -> int:
    parser = argparse.ArgumentParser(description="Portaria dos robôs")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("rodar")
    usuario = sub.add_parser("usuario")
    usuario.add_argument("acao", choices=["criar", "senha", "remover", "listar", "conferir"])
    usuario.add_argument("nome", nargs="?")
    usuario.add_argument("--senha-stdin", action="store_true", help="lê a senha da entrada padrão (para scripts)")
    args = parser.parse_args()
    if args.comando == "rodar":
        asyncio.run(rodar())
        return 0
    try:
        if args.acao == "listar":
            print("\n".join(sorted(_ler_usuarios())) or "Nenhum usuário cadastrado.")
            return 0
        if not args.nome:
            raise ErroUsuario("Informe o nome do usuário.")
        if args.acao == "remover":
            usuarios = _ler_usuarios()
            if usuarios.pop(args.nome, None) is None:
                raise ErroUsuario(f"Usuário '{args.nome}' não existe.")
            _gravar_usuarios(usuarios)
            print(f"Usuário '{args.nome}' removido.")
            return 0
        if args.acao == "conferir":
            senha = sys.stdin.readline().rstrip("\n") if args.senha_stdin else getpass.getpass("Senha: ")
            if conferir_usuario(args.nome, senha):
                print("Usuário e senha corretos.")
                return 0
            print("Usuário ou senha incorretos.", file=sys.stderr)
            return 2
        if args.senha_stdin:
            senha = sys.stdin.readline().rstrip("\n")
        else:
            senha = getpass.getpass("Senha: ")
            if senha != getpass.getpass("Repita a senha: "):
                raise ErroUsuario("As duas senhas não são iguais.")
        definir_usuario(args.nome, senha)
        print(f"Usuário '{args.nome}' salvo.")
        return 0
    except ErroUsuario as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
