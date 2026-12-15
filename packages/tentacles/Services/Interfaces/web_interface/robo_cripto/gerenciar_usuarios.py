#  robo-cripto: gerencia os usuários do painel pelo terminal.
#
#  Rode na pasta do OctoBot (onde fica a pasta "user"):
#    python -m tentacles.Services.Interfaces.web_interface.robo_cripto.gerenciar_usuarios listar
#    python -m tentacles.Services.Interfaces.web_interface.robo_cripto.gerenciar_usuarios criar NOME
#    python -m tentacles.Services.Interfaces.web_interface.robo_cripto.gerenciar_usuarios senha NOME
#    python -m tentacles.Services.Interfaces.web_interface.robo_cripto.gerenciar_usuarios remover NOME
#  A senha é pedida sem aparecer na tela.
import argparse
import getpass
import sys

try:
    import tentacles.Services.Interfaces.web_interface.robo_cripto.usuarios as usuarios
except ImportError:
    import robo_cripto.usuarios as usuarios  # type: ignore[no-redef]


def _pedir_senha() -> str:
    senha = getpass.getpass("Senha: ")
    if senha != getpass.getpass("Repita a senha: "):
        raise usuarios.ErroUsuario("As duas senhas não são iguais.")
    return senha


def main(argumentos=None) -> int:
    parser = argparse.ArgumentParser(description="Usuários do painel do Robô Cripto")
    parser.add_argument("acao", choices=["listar", "criar", "senha", "remover"])
    parser.add_argument("nome", nargs="?")
    args = parser.parse_args(argumentos)
    try:
        if args.acao == "listar":
            nomes = usuarios.listar()
            print("\n".join(nomes) if nomes else "Nenhum usuário cadastrado.")
            return 0
        if not args.nome:
            raise usuarios.ErroUsuario("Informe o nome do usuário.")
        if args.acao == "criar":
            if usuarios.existe(args.nome):
                raise usuarios.ErroUsuario(f"Usuário '{args.nome}' já existe. Use a ação 'senha' para trocar a senha.")
            usuarios.definir(args.nome, _pedir_senha())
            print(f"Usuário '{args.nome}' criado.")
        elif args.acao == "senha":
            if not usuarios.existe(args.nome):
                raise usuarios.ErroUsuario(f"Usuário '{args.nome}' não existe.")
            usuarios.definir(args.nome, _pedir_senha())
            print(f"Senha de '{args.nome}' trocada.")
        elif args.acao == "remover":
            usuarios.remover(args.nome)
            print(f"Usuário '{args.nome}' removido.")
        return 0
    except usuarios.ErroUsuario as erro:
        print(f"Erro: {erro}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
