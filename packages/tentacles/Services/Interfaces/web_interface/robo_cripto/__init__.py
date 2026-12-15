#  robo-cripto: personalizações do fork, mantidas separadas do código original do OctoBot.
#  O web.py do OctoBot chama só instalar(); todo o resto fica nesta pasta.


def instalar(app, gerenciador_login) -> None:
    try:
        import tentacles.Services.Interfaces.web_interface.robo_cripto.autenticacao as autenticacao
        import tentacles.Services.Interfaces.web_interface.robo_cripto.traducao as traducao
    except ImportError:
        import robo_cripto.autenticacao as autenticacao  # type: ignore[no-redef]
        import robo_cripto.traducao as traducao  # type: ignore[no-redef]
    autenticacao.instalar(app, gerenciador_login)
    traducao.instalar(app)
