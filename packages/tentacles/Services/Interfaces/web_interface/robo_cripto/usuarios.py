#  robo-cripto: cadastro de usuários do painel (usuário e senha).
#  Os usuários ficam em user/robo_cripto_usuarios.json, com a senha guardada só como hash (scrypt).
import json
import os
import re
import threading
import time

import werkzeug.security

import octobot_commons.constants as commons_constants

ARQUIVO_USUARIOS = os.path.join(commons_constants.USER_FOLDER, "robo_cripto_usuarios.json")
TAMANHO_MINIMO_SENHA = 8
_PADRAO_USUARIO = re.compile(r"^[A-Za-z0-9._-]{3,32}$")
_trava = threading.Lock()


class ErroUsuario(Exception):
    pass


def _ler() -> dict:
    if not os.path.isfile(ARQUIVO_USUARIOS):
        return {}
    with open(ARQUIVO_USUARIOS, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    return dados.get("usuarios", {})


def _gravar(usuarios: dict) -> None:
    os.makedirs(os.path.dirname(ARQUIVO_USUARIOS) or ".", exist_ok=True)
    temporario = ARQUIVO_USUARIOS + ".tmp"
    with open(temporario, "w", encoding="utf-8") as arquivo:
        json.dump({"usuarios": usuarios}, arquivo, indent=2, ensure_ascii=False)
    os.replace(temporario, ARQUIVO_USUARIOS)
    try:
        os.chmod(ARQUIVO_USUARIOS, 0o600)
    except OSError:
        pass


def existe_algum_usuario() -> bool:
    return bool(_ler())


def existe(nome: str) -> bool:
    return nome in _ler()


def listar() -> list:
    return sorted(_ler().keys())


def validar_nome(nome: str) -> str:
    nome = (nome or "").strip()
    if not _PADRAO_USUARIO.match(nome):
        raise ErroUsuario("O usuário deve ter de 3 a 32 caracteres: letras, números, ponto, hífen ou sublinhado.")
    return nome


def validar_senha(senha: str) -> None:
    if not senha or len(senha) < TAMANHO_MINIMO_SENHA:
        raise ErroUsuario(f"A senha deve ter pelo menos {TAMANHO_MINIMO_SENHA} caracteres.")


def definir(nome: str, senha: str, criar_somente_se_vazio: bool = False) -> None:
    """Cria o usuário ou troca a senha dele."""
    nome = validar_nome(nome)
    validar_senha(senha)
    with _trava:
        usuarios = _ler()
        if criar_somente_se_vazio and usuarios:
            raise ErroUsuario("O primeiro acesso já foi feito.")
        usuarios[nome] = {
            "senha_hash": werkzeug.security.generate_password_hash(senha),
            "atualizado_em": int(time.time()),
        }
        _gravar(usuarios)


def remover(nome: str) -> None:
    with _trava:
        usuarios = _ler()
        if nome not in usuarios:
            raise ErroUsuario(f"Usuário '{nome}' não existe.")
        del usuarios[nome]
        _gravar(usuarios)


def conferir(nome: str, senha: str) -> bool:
    dados = _ler().get((nome or "").strip())
    if not dados or not senha:
        # compara mesmo assim para não revelar, pelo tempo de resposta, se o usuário existe
        werkzeug.security.check_password_hash(
            "scrypt:32768:8:1$robocripto$" + "0" * 128, senha or "x"
        )
        return False
    return werkzeug.security.check_password_hash(dados["senha_hash"], senha)
