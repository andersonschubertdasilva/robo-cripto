# robo-cripto: imagem do robô montada direto deste repositório (OctoBot + login + painel em português).
# Funciona em processadores Intel/AMD (x86_64) e ARM (arm64), como Mac M1/M2/M3 e VPS ARM.
#
#   docker build -f robo-cripto.Dockerfile -t robo-cripto .
#   docker run -d --name robo-cripto --restart unless-stopped -p 5001:5001 -v robo-cripto-dados:/app/user robo-cripto
#
# Depois abra http://localhost:5001 (ou http://IP-DO-SERVIDOR:5001) e crie o usuário no primeiro acesso.
FROM node:24-trixie-slim AS node

FROM python:3.13-slim-trixie

# Node.js 24: necessário para montar o painel "node" do OctoBot ao empacotar os módulos
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && node --version && npm --version

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential git curl libffi-dev libssl-dev libxml2-dev libxslt1-dev \
        libjpeg62-turbo-dev libopenblas-dev zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

# evita compilar o cryptography em Rust (necessário em alguns processadores ARM)
ENV CRYPTOGRAPHY_DONT_BUILD_RUST=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# dependências primeiro, para o Docker reaproveitar essa etapa quando só o código muda
COPY requirements.txt full_requirements.txt ./
COPY packages ./packages
RUN set -e; \
    args="-r requirements.txt -r full_requirements.txt"; \
    for f in packages/*/requirements.txt packages/*/full_requirements.txt; do args="$args -r $f"; done; \
    for f in $(find packages/tentacles -name requirements.txt); do args="$args -r $f"; done; \
    pip install --upgrade pip setuptools==79.0.1 wheel && pip install $args

COPY . .

ENV PYTHONPATH="/app:/app/packages/agents:/app/packages/async_channel:/app/packages/backtesting:/app/packages/binary:/app/packages/commons:/app/packages/copy:/app/packages/evaluators:/app/packages/flow:/app/packages/node:/app/packages/protocol:/app/packages/services:/app/packages/sync:/app/packages/tentacles:/app/packages/tentacles_manager:/app/packages/trading"

# empacota e instala os módulos (tentacles) a partir do código deste repositório
RUN python start.py tentacles -p tentacles_default_export.zip -d packages/tentacles \
    && ALLOW_UNSIGNED_TENTACLES=true python start.py tentacles -i --all --location output/any_platform.zip \
    && rm -rf output

# configuração, usuários do painel e histórico ficam neste volume
VOLUME ["/app/user"]
EXPOSE 5001

HEALTHCHECK --interval=1m --timeout=10s --start-period=2m \
    CMD curl -fsS -o /dev/null http://127.0.0.1:5001/entrar || exit 1

# --standalone abre o painel completo (porta 5001) em vez do modo node
CMD ["python", "start.py", "--standalone"]
