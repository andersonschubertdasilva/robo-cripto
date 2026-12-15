#!/usr/bin/env bash
# =============================================================================
#  Instalador dos robôs no VPS (sem contêineres)
#
#  Instala cada programa na sua pasta, como serviço do sistema, atrás da
#  "portaria" (tela de usuário e senha em português + tradução do painel):
#
#    Freqtrade   /opt/freqtrade    https://DOMINIO:8101
#    OpenTrader  /opt/opentrader   https://DOMINIO:8103
#    (Hummingbot fica reservado para a porta 8102, numa próxima etapa)
#
#  Uso (como root):
#    curl -fsSL https://raw.githubusercontent.com/andersonschubertdasilva/robo-cripto/master/servidor/instalar.sh -o instalar.sh
#    bash instalar.sh                 # instala Freqtrade e OpenTrader
#    bash instalar.sh freqtrade       # só um deles
#
#  Rodar de novo atualiza os programas e mantém configurações e dados.
# =============================================================================
set -euo pipefail

DOMINIO="${DOMINIO:-app.pecaman.com.br}"
REPO_RAW="${REPO_RAW:-https://raw.githubusercontent.com/andersonschubertdasilva/robo-cripto/master/servidor}"
USUARIO_SISTEMA="robos"
LOG="/var/log/instalar-robos.log"

# porta pública (Caddy, HTTPS) | porta da portaria | porta interna do programa
declare -A NOME=( [freqtrade]="Freqtrade" [opentrader]="OpenTrader" )
declare -A PORTA_PUBLICA=( [freqtrade]=8101 [opentrader]=8103 )
declare -A PORTA_PORTARIA=( [freqtrade]=9101 [opentrader]=9103 )
declare -A PORTA_INTERNA=( [freqtrade]=18101 [opentrader]=18103 )

PROGRAMAS=("$@")
[ ${#PROGRAMAS[@]} -eq 0 ] && PROGRAMAS=(freqtrade opentrader)

verde() { printf '\033[1;32m%s\033[0m\n' "$*"; }
amarelo() { printf '\033[1;33m%s\033[0m\n' "$*"; }
vermelho() { printf '\033[1;31m%s\033[0m\n' "$*"; }
etapa() { echo; verde "==> $*"; }
falha() { vermelho "ERRO: $*"; vermelho "Detalhes em $LOG"; exit 1; }
trap 'vermelho "A instalação parou na linha $LINENO. Veja $LOG"; exit 1' ERR

exec > >(tee -a "$LOG") 2>&1
echo "===== $(date) ====="

# ----------------------------------------------------------------------------- conferências
[ "$(id -u)" -eq 0 ] || falha "Rode como root (sudo bash instalar.sh)."
grep -q 'VERSION_ID="24.04"' /etc/os-release || amarelo "Aviso: testado no Ubuntu 24.04; este servidor é outra versão."
for p in "${PROGRAMAS[@]}"; do
    [ -n "${NOME[$p]:-}" ] || falha "Programa desconhecido: $p (use: freqtrade, opentrader)"
done
for p in "${PROGRAMAS[@]}"; do
    for porta in "${PORTA_PUBLICA[$p]}" "${PORTA_PORTARIA[$p]}" "${PORTA_INTERNA[$p]}"; do
        dono=$(ss -tlnpH "sport = :$porta" 2>/dev/null | grep -o 'users:(("[^"]*' | cut -d'"' -f2 | head -1 || true)
        if [ -n "$dono" ] && ! [[ "$dono" =~ ^(caddy|python|python3|freqtrade|node)$ ]]; then
            falha "A porta $porta já está em uso por '$dono'."
        fi
    done
done

# ----------------------------------------------------------------------------- usuário e senha
etapa "Usuário e senha para entrar nos painéis"
if [ -f /opt/portaria/usuarios.json ] && grep -q '"hash"' /opt/portaria/usuarios.json; then
    echo "Já existe usuário cadastrado na portaria."
    read -r -p "Quer cadastrar/trocar um usuário agora? [s/N] " resp
    TROCAR=$([[ "$resp" =~ ^[sS] ]] && echo 1 || echo 0)
else
    TROCAR=1
fi
if [ "$TROCAR" = 1 ]; then
    while true; do
        read -r -p "Usuário (3 a 32 letras/números): " PAINEL_USUARIO
        [[ "$PAINEL_USUARIO" =~ ^[A-Za-z0-9._-]{3,32}$ ]] && break
        amarelo "Usuário inválido."
    done
    while true; do
        read -r -s -p "Senha (mínimo 8 caracteres): " PAINEL_SENHA; echo
        read -r -s -p "Repita a senha: " PAINEL_SENHA2; echo
        [ "$PAINEL_SENHA" = "$PAINEL_SENHA2" ] && [ ${#PAINEL_SENHA} -ge 8 ] && break
        amarelo "As senhas não conferem ou são curtas demais."
    done
else
    while true; do
        read -r -p "Usuário já cadastrado (para configurar os programas): " PAINEL_USUARIO
        read -r -s -p "Senha desse usuário: " PAINEL_SENHA; echo
        if printf '%s\n' "$PAINEL_SENHA" | PORTARIA_PASTA=/opt/portaria /opt/portaria/venv/bin/python \
            /opt/portaria/app/portaria.py usuario conferir "$PAINEL_USUARIO" --senha-stdin >/dev/null 2>&1; then
            break
        fi
        amarelo "Usuário ou senha não conferem com o cadastro da portaria. Tente de novo."
    done
fi

# ----------------------------------------------------------------------------- sistema
etapa "Preparando o sistema"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl ca-certificates build-essential python3 python3-venv python3-dev \
    libffi-dev libssl-dev pkg-config jq >/dev/null
id "$USUARIO_SISTEMA" >/dev/null 2>&1 || useradd --system --home-dir /opt --shell /usr/sbin/nologin "$USUARIO_SISTEMA"
# um pouco de memória extra de segurança (a máquina tem 3,8 GB e 1 GB de swap)
if [ "$(free -m | awk '/Swap/{print $2}')" -lt 2000 ] && [ ! -f /swapfile-robos ]; then
    fallocate -l 2G /swapfile-robos && chmod 600 /swapfile-robos && mkswap /swapfile-robos >/dev/null && swapon /swapfile-robos
    echo '/swapfile-robos none swap sw 0 0' >> /etc/fstab
    echo "Swap extra de 2 GB criado."
fi

aguardar_porta() {  # aguardar_porta PORTA SEGUNDOS
    for _ in $(seq 1 "$2"); do
        curl -s -o /dev/null -m 3 "http://127.0.0.1:$1/" && return 0
        sleep 1
    done
    return 1
}

# ----------------------------------------------------------------------------- portaria
etapa "Instalando a portaria (login e tradução)"
mkdir -p /opt/portaria/app/estatico /opt/portaria/app/traducoes
for arquivo in portaria.py estatico/entrar.html estatico/traducao.js traducoes/freqtrade.json traducoes/opentrader.json; do
    curl -fsSL "$REPO_RAW/portaria/$arquivo" -o "/opt/portaria/app/$arquivo" || falha "Não consegui baixar $arquivo"
done
[ -x /opt/portaria/venv/bin/python ] || python3 -m venv /opt/portaria/venv
/opt/portaria/venv/bin/pip install -q --upgrade pip aiohttp

python3 - "$DOMINIO" "${PROGRAMAS[@]}" <<'PYCONF'
import json, os, secrets, sys
arquivo = "/opt/portaria/config.json"
config = json.load(open(arquivo)) if os.path.exists(arquivo) else {"segredo": secrets.token_hex(32), "apps": {}}
dados = {
    "freqtrade": {"nome": "Freqtrade", "escuta": 9101, "destino": "http://127.0.0.1:18101", "porta_publica": 8101},
    "opentrader": {"nome": "OpenTrader", "escuta": 9103, "destino": "http://127.0.0.1:18103", "porta_publica": 8103},
}
for programa in sys.argv[2:]:
    config["apps"][programa] = dados[programa]
json.dump(config, open(arquivo, "w"), indent=2)
os.chmod(arquivo, 0o600)
PYCONF

if [ "$TROCAR" = 1 ]; then
    printf '%s\n' "$PAINEL_SENHA" | PORTARIA_PASTA=/opt/portaria /opt/portaria/venv/bin/python \
        /opt/portaria/app/portaria.py usuario criar "$PAINEL_USUARIO" --senha-stdin
fi
chown -R "$USUARIO_SISTEMA:$USUARIO_SISTEMA" /opt/portaria
chmod 700 /opt/portaria

cat > /etc/systemd/system/robos-portaria.service <<EOF
[Unit]
Description=Portaria dos robôs (login e tradução)
After=network.target

[Service]
User=$USUARIO_SISTEMA
Environment=PORTARIA_PASTA=/opt/portaria
ExecStart=/opt/portaria/venv/bin/python /opt/portaria/app/portaria.py rodar
Restart=always
RestartSec=3
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF

# ----------------------------------------------------------------------------- Freqtrade
instalar_freqtrade() {
    etapa "Instalando o Freqtrade em /opt/freqtrade (pode levar de 5 a 15 minutos)"
    if [ -d /opt/freqtrade/.git ]; then
        git -C /opt/freqtrade fetch -q --depth 1 origin stable && git -C /opt/freqtrade reset -q --hard FETCH_HEAD
    else
        git clone -q --depth 1 --branch stable https://github.com/freqtrade/freqtrade.git /opt/freqtrade
    fi
    cd /opt/freqtrade
    [ -x .venv/bin/python ] || python3 -m venv .venv
    .venv/bin/pip install -q --upgrade pip wheel
    .venv/bin/pip install -q -r requirements.txt -r requirements-freqai.txt
    .venv/bin/pip install -q -e .
    # processador virtual antigo (sem SSE4.2/POPCNT): o NumPy pronto não roda; recompila sem essa exigência
    if ! .venv/bin/python -c "import numpy" >/dev/null 2>&1; then
        amarelo "O processador deste VPS não tem as instruções que o NumPy pronto exige. Recompilando o NumPy (uns 10 minutos)..."
        versao_numpy=$(.venv/bin/pip show numpy | awk '/^Version/{print $2}')
        .venv/bin/pip install -q --no-binary numpy --no-cache-dir --force-reinstall --no-deps "numpy==$versao_numpy" \
            --config-settings=setup-args=-Dcpu-baseline=none
        .venv/bin/python -c "import numpy, pandas, scipy, talib" || falha "Mesmo com o NumPy recompilado, outra biblioteca não roda neste processador. Peça ao provedor do VPS para mudar o tipo de CPU para 'host'."
    fi
    .venv/bin/freqtrade install-ui || amarelo "Não consegui baixar o painel (FreqUI) agora. Rode depois: cd /opt/freqtrade && .venv/bin/freqtrade install-ui"
    [ -d user_data ] || .venv/bin/freqtrade create-userdir --userdir user_data

    if [ ! -f user_data/config.json ]; then
        PAINEL_USUARIO="$PAINEL_USUARIO" PAINEL_SENHA="$PAINEL_SENHA" python3 - <<'PYFT'
import json, os, secrets
config = {
    "max_open_trades": 3,
    "stake_currency": "USDT",
    "stake_amount": "unlimited",
    "tradable_balance_ratio": 0.99,
    "fiat_display_currency": "BRL",
    "dry_run": True,
    "dry_run_wallet": 1000,
    "cancel_open_orders_on_exit": False,
    "trading_mode": "spot",
    "margin_mode": "",
    "unfilledtimeout": {"entry": 10, "exit": 10, "exit_timeout_count": 0, "unit": "minutes"},
    "entry_pricing": {"price_side": "same", "use_order_book": True, "order_book_top": 1,
                      "price_last_balance": 0.0, "check_depth_of_market": {"enabled": False, "bids_to_ask_delta": 1}},
    "exit_pricing": {"price_side": "same", "use_order_book": True, "order_book_top": 1},
    "exchange": {"name": "bingx", "key": "", "secret": "", "ccxt_config": {}, "ccxt_async_config": {},
                 "pair_whitelist": ["BTC/USDT", "ETH/USDT", "SOL/USDT"], "pair_blacklist": []},
    "pairlists": [{"method": "StaticPairList"}],
    "telegram": {"enabled": False, "token": "", "chat_id": ""},
    "api_server": {"enabled": True, "listen_ip_address": "127.0.0.1", "listen_port": 18101,
                   "verbosity": "error", "enable_openapi": False,
                   "jwt_secret_key": secrets.token_hex(32), "ws_token": secrets.token_hex(24),
                   "CORS_origins": [], "username": os.environ["PAINEL_USUARIO"], "password": os.environ["PAINEL_SENHA"]},
    "bot_name": "freqtrade",
    "initial_state": "running",
    "force_entry_enable": False,
    "internals": {"process_throttle_secs": 5},
    "strategy": "SampleStrategy",
}
json.dump(config, open("user_data/config.json", "w"), indent=2)
PYFT
        chmod 600 user_data/config.json
    elif [ "$TROCAR" = 1 ]; then
        # mantém a configuração e só atualiza o login do painel
        PAINEL_USUARIO="$PAINEL_USUARIO" PAINEL_SENHA="$PAINEL_SENHA" python3 - <<'PYFT2'
import json, os
c = json.load(open("user_data/config.json"))
c.setdefault("api_server", {}).update({"username": os.environ["PAINEL_USUARIO"], "password": os.environ["PAINEL_SENHA"]})
json.dump(c, open("user_data/config.json", "w"), indent=2)
PYFT2
    fi
    chown -R "$USUARIO_SISTEMA:$USUARIO_SISTEMA" /opt/freqtrade

    cat > /etc/systemd/system/robos-freqtrade.service <<EOF
[Unit]
Description=Freqtrade (robô de trading)
After=network-online.target robos-portaria.service
Wants=network-online.target

[Service]
User=$USUARIO_SISTEMA
WorkingDirectory=/opt/freqtrade
ExecStart=/opt/freqtrade/.venv/bin/freqtrade trade --config user_data/config.json --userdir user_data
Restart=always
RestartSec=10
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
}

# ----------------------------------------------------------------------------- OpenTrader
instalar_opentrader() {
    etapa "Instalando o OpenTrader em /opt/opentrader"
    versao_node=$(node -v 2>/dev/null | sed 's/v\([0-9]*\).*/\1/' || echo 0)
    if [ "${versao_node:-0}" -lt 22 ]; then
        curl -fsSL https://deb.nodesource.com/setup_22.x | bash - >/dev/null
        apt-get install -y -qq nodejs >/dev/null
    fi
    mkdir -p /opt/opentrader/dados/.opentrader
    printf '%s' "$PAINEL_SENHA" > /opt/opentrader/dados/.opentrader/pass
    printf '{\n  "host": "127.0.0.1",\n  "port": 18103\n}\n' > /opt/opentrader/dados/.opentrader/settings.json
    chmod 600 /opt/opentrader/dados/.opentrader/pass
    chown -R "$USUARIO_SISTEMA:$USUARIO_SISTEMA" /opt/opentrader
    # instala como o usuário do serviço, para o banco de dados ficar na pasta dele
    sudo -u "$USUARIO_SISTEMA" env HOME=/opt/opentrader/dados npm_config_cache=/opt/opentrader/.npm \
        npm install --prefix /opt/opentrader --no-fund --no-audit opentrader@latest

    cat > /etc/systemd/system/robos-opentrader.service <<EOF
[Unit]
Description=OpenTrader (robô de trading)
After=network-online.target robos-portaria.service
Wants=network-online.target

[Service]
User=$USUARIO_SISTEMA
WorkingDirectory=/opt/opentrader
Environment=HOME=/opt/opentrader/dados
Environment=NODE_ENV=production
ExecStart=/opt/opentrader/node_modules/.bin/opentrader up --host 127.0.0.1 --port 18103
Restart=always
RestartSec=10
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
}

for p in "${PROGRAMAS[@]}"; do
    "instalar_$p"
done

# ----------------------------------------------------------------------------- serviços
etapa "Ligando os serviços"
systemctl daemon-reload
systemctl enable -q robos-portaria
systemctl restart robos-portaria
for p in "${PROGRAMAS[@]}"; do
    systemctl enable -q "robos-$p"
    systemctl restart "robos-$p"
done

# ----------------------------------------------------------------------------- Caddy (HTTPS nas portas novas)
etapa "Configurando o Caddy (HTTPS)"
CADDYFILE=$(tr '\0' ' ' < "/proc/$(pgrep -xo caddy)/cmdline" 2>/dev/null | grep -o -- '--config [^ ]*' | awk '{print $2}' || true)
CADDYFILE="${CADDYFILE:-/etc/caddy/Caddyfile}"
[ -f "$CADDYFILE" ] || falha "Não achei o Caddyfile ($CADDYFILE)."
PASTA_CADDY=$(dirname "$CADDYFILE")
ARQ_ROBOS="$PASTA_CADDY/robos.caddy"
cp "$CADDYFILE" "$CADDYFILE.antes-robos.$(date +%Y%m%d%H%M%S)"
[ -f "$ARQ_ROBOS" ] && cp "$ARQ_ROBOS" "$ARQ_ROBOS.anterior"

{
    echo "# Gerado por instalar.sh (robôs). Cada porta passa pela portaria (login + tradução)."
    for p in $(jq -r '.apps | keys[]' /opt/portaria/config.json); do
        echo "$DOMINIO:${PORTA_PUBLICA[$p]} {"
        echo "    encode zstd gzip"
        echo "    reverse_proxy 127.0.0.1:${PORTA_PORTARIA[$p]}"
        echo "}"
    done
} > "$ARQ_ROBOS"
grep -q "import $ARQ_ROBOS" "$CADDYFILE" || printf '\nimport %s\n' "$ARQ_ROBOS" >> "$CADDYFILE"

if caddy validate --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
    # o admin do Caddy (porta 2019) pode estar desligado: nesse caso recarregar não funciona e é preciso reiniciar
    if ! caddy reload --config "$CADDYFILE" --adapter caddyfile >/dev/null 2>&1; then
        echo "Reiniciando o Caddy (o radar fica fora por 1 ou 2 segundos)..."
        systemctl restart caddy
        sleep 3
        if ! systemctl is-active -q caddy; then
            vermelho "O Caddy não voltou. Restaurando a configuração anterior."
            cp "$(ls -t "$CADDYFILE".antes-robos.* | head -1)" "$CADDYFILE"
            systemctl restart caddy
            falha "Caddy não configurado (configuração anterior restaurada, radar no ar)."
        fi
    fi
else
    vermelho "A configuração nova do Caddy não passou na validação. Voltando a anterior (o radar não foi afetado)."
    cp "$(ls -t "$CADDYFILE".antes-robos.* | head -1)" "$CADDYFILE"
    [ -f "$ARQ_ROBOS.anterior" ] && mv "$ARQ_ROBOS.anterior" "$ARQ_ROBOS" || rm -f "$ARQ_ROBOS"
    caddy validate --config "$CADDYFILE" --adapter caddyfile || true
    falha "Caddy não configurado."
fi

# ----------------------------------------------------------------------------- conferência final
etapa "Conferindo"
aguardar_porta 9101 20 || aguardar_porta 9103 20 || amarelo "A portaria ainda não respondeu."
for p in "${PROGRAMAS[@]}"; do
    if aguardar_porta "${PORTA_INTERNA[$p]}" 180; then
        verde "  ${NOME[$p]}: funcionando"
    else
        amarelo "  ${NOME[$p]}: ainda iniciando ou com erro. Veja: journalctl -u robos-$p -n 50"
    fi
done
curl -s -o /dev/null -m 5 "http://127.0.0.1:8000/" && verde "  Radar (porta 8000): continua funcionando" || amarelo "  Radar (porta 8000): não respondeu, confira"

echo
verde "Pronto! Acesse:"
for p in $(jq -r '.apps | keys[]' /opt/portaria/config.json); do
    echo "  ${NOME[$p]}:  https://$DOMINIO:${PORTA_PUBLICA[$p]}"
done
cat <<'TXT'

Observações:
  - Primeiro aparece a tela de usuário e senha da portaria (em português).
  - O Freqtrade pede login de novo dentro do painel: use o mesmo usuário e senha.
  - Os dois começam em modo SIMULADO (sem dinheiro real). O Freqtrade usa a BingX por padrão.
  - Se o provedor do VPS tiver firewall próprio, libere as portas 8101 e 8103 (TCP).
  - Trocar senha da portaria:  sudo -u robos PORTARIA_PASTA=/opt/portaria /opt/portaria/venv/bin/python /opt/portaria/app/portaria.py usuario senha NOME
  - Ver o que está acontecendo:  journalctl -u robos-freqtrade -f   |   journalctl -u robos-opentrader -f
TXT
