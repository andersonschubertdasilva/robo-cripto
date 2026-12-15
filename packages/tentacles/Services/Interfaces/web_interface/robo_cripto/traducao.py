#  robo-cripto: painel em português sem editar as telas originais do OctoBot.
#
#  Cada página HTML recebe, logo no início do <head>, um script que troca os textos em inglês
#  pelos do dicionário static/robo_cripto/pt_br.json (inclusive os que aparecem depois, via JavaScript).
#  Para traduzir um texto novo que surgir numa atualização do OctoBot, basta incluí-lo no pt_br.json.
import hashlib
import json
import os
import re

import flask

CAMINHO_SCRIPT = "/robo-cripto/traducao.js"
_PASTA_ESTATICA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "robo_cripto")
_ABERTURA_HEAD = re.compile(rb"<head[^>]*>", re.IGNORECASE)

_cache = {}


def _montar_script() -> tuple:
    with open(os.path.join(_PASTA_ESTATICA, "pt_br.json"), encoding="utf-8") as arquivo:
        dicionario = json.load(arquivo)
    with open(os.path.join(_PASTA_ESTATICA, "traducao.js"), encoding="utf-8") as arquivo:
        motor = arquivo.read()
    conteudo = (
        "window.RC_DICIONARIO=" + json.dumps(dicionario, ensure_ascii=False, separators=(",", ":")) + ";\n" + motor
    ).encode("utf-8")
    versao = hashlib.sha256(conteudo).hexdigest()[:12]
    return conteudo, versao


def _script() -> tuple:
    if "script" not in _cache:
        _cache["script"] = _montar_script()
    return _cache["script"]


def _servir_script():
    conteudo, versao = _script()
    resposta = flask.Response(conteudo, mimetype="application/javascript")
    if flask.request.args.get("v") == versao:
        resposta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    else:
        resposta.headers["Cache-Control"] = "no-cache"
    return resposta


def _injetar_script(resposta: flask.Response) -> flask.Response:
    if (
        resposta.mimetype != "text/html"
        or resposta.direct_passthrough
        or resposta.is_streamed
    ):
        return resposta
    corpo = resposta.get_data()
    encontrado = _ABERTURA_HEAD.search(corpo)
    if not encontrado:
        return resposta
    _, versao = _script()
    tag = f'<script src="{CAMINHO_SCRIPT}?v={versao}"></script>'.encode("utf-8")
    fim = encontrado.end()
    resposta.set_data(corpo[:fim] + tag + corpo[fim:])
    return resposta


def instalar(app: flask.Flask) -> None:
    app.add_url_rule(CAMINHO_SCRIPT, "robo_cripto_traducao_js", _servir_script)
    app.after_request(_injetar_script)
