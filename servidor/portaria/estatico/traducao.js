/*
 * Portaria dos robôs: traduz o painel para português na hora de mostrar a tela, sem mexer no programa.
 * O dicionário de cada programa fica em traducoes/<programa>.json e chega em window.RC_DICIONARIO.
 * Textos que não estão no dicionário aparecem como vieram.
 */
(function () {
    "use strict";
    var dicionario = window.RC_DICIONARIO || {};
    // entradas "re:..." são padrões: "re:^Auto refresh for (.+)$" -> "Atualização automática de $1"
    var padroes = [];
    Object.keys(dicionario).forEach(function (chave) {
        if (chave.indexOf("re:") === 0) {
            try { padroes.push([new RegExp(chave.substring(3)), dicionario[chave]]); } catch (erro) { /* padrão inválido */ }
        }
    });
    var ATRIBUTOS = ["placeholder", "title", "aria-label", "data-original-title", "data-title", "alt"];
    var IGNORAR = { SCRIPT: 1, STYLE: 1, TEXTAREA: 1, CODE: 1, PRE: 1, NOSCRIPT: 1 };
    var PONTUACAO_FINAL = /^(.*?)(\s*[:.!?]+)$/;

    function normalizar(texto) {
        return texto.replace(/\s+/g, " ").trim();
    }

    function traduzirTexto(original) {
        var limpo = normalizar(original);
        if (limpo.length < 2 || !/[A-Za-z]/.test(limpo)) {
            return null;
        }
        var traduzido = dicionario[limpo];
        if (traduzido === undefined) {
            // tenta sem a pontuação final ("Profile:" usa a tradução de "Profile")
            var partes = PONTUACAO_FINAL.exec(limpo);
            if (partes && dicionario[partes[1]] !== undefined) {
                traduzido = dicionario[partes[1]] + partes[2];
            }
        }
        if (traduzido === undefined) {
            // "Rótulo: valor" traduz só o rótulo ("Current trading mode: DCA" vira "Modo de trading atual: DCA")
            var posicao = limpo.indexOf(": ");
            if (posicao > 0) {
                var rotulo = limpo.substring(0, posicao);
                var rotuloTraduzido = dicionario[rotulo + ":"] !== undefined ? dicionario[rotulo + ":"].replace(/:$/, "") : dicionario[rotulo];
                if (rotuloTraduzido !== undefined) {
                    traduzido = rotuloTraduzido + limpo.substring(posicao);
                }
            }
        }
        if (traduzido === undefined) {
            for (var p = 0; p < padroes.length; p++) {
                if (padroes[p][0].test(limpo)) {
                    traduzido = limpo.replace(padroes[p][0], padroes[p][1]);
                    break;
                }
            }
        }
        if (traduzido === undefined) {
            return null;
        }
        // mantém os espaços de antes e depois do texto original
        var inicio = /^\s*/.exec(original)[0];
        var fim = /\s*$/.exec(original)[0];
        return inicio + traduzido + fim;
    }

    function deveIgnorar(elemento) {
        while (elemento && elemento.nodeType === 1) {
            if (IGNORAR[elemento.tagName] || elemento.isContentEditable ||
                (elemento.classList && (elemento.classList.contains("rc-nao-traduzir") ||
                    elemento.classList.contains("ace_editor") || elemento.classList.contains("CodeMirror")))) {
                return true;
            }
            elemento = elemento.parentNode;
        }
        return false;
    }

    function traduzirNoTexto(no) {
        if (!no.nodeValue || deveIgnorar(no.parentNode)) {
            return;
        }
        var traduzido = traduzirTexto(no.nodeValue);
        if (traduzido !== null && traduzido !== no.nodeValue) {
            no.nodeValue = traduzido;
        }
    }

    function traduzirAtributos(elemento) {
        for (var i = 0; i < ATRIBUTOS.length; i++) {
            var valor = elemento.getAttribute(ATRIBUTOS[i]);
            if (valor) {
                var traduzido = traduzirTexto(valor);
                if (traduzido !== null && traduzido !== valor) {
                    elemento.setAttribute(ATRIBUTOS[i], traduzido);
                }
            }
        }
        if (elemento.tagName === "INPUT" && /^(button|submit|reset)$/i.test(elemento.type) && elemento.value) {
            var valorBotao = traduzirTexto(elemento.value);
            if (valorBotao !== null) {
                elemento.value = valorBotao;
            }
        }
    }

    function traduzirArvore(raiz) {
        if (!raiz) {
            return;
        }
        if (raiz.nodeType === 3) {
            traduzirNoTexto(raiz);
            return;
        }
        if (raiz.nodeType !== 1 && raiz.nodeType !== 9 && raiz.nodeType !== 11) {
            return;
        }
        if (raiz.nodeType === 1) {
            if (deveIgnorar(raiz)) {
                return;
            }
            traduzirAtributos(raiz);
        }
        var percorredor = document.createTreeWalker(raiz, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, null);
        var no = percorredor.nextNode();
        while (no) {
            if (no.nodeType === 3) {
                traduzirNoTexto(no);
            } else {
                traduzirAtributos(no);
            }
            no = percorredor.nextNode();
        }
    }

    function traduzirTitulo() {
        var titulo = document.title || "";
        // títulos como "Trades | FreqUI": traduz cada parte
        var partes = titulo.split(/( [-|·] )/);
        var mudou = false;
        for (var i = 0; i < partes.length; i += 2) {
            var t = traduzirTexto(partes[i]);
            if (t !== null) { partes[i] = t; mudou = true; }
        }
        var novo = partes.join("");
        if (mudou && novo !== titulo) {
            document.title = novo;
        }
    }

    var observador = new MutationObserver(function (mudancas) {
        for (var i = 0; i < mudancas.length; i++) {
            var mudanca = mudancas[i];
            if (mudanca.type === "childList") {
                for (var j = 0; j < mudanca.addedNodes.length; j++) {
                    traduzirArvore(mudanca.addedNodes[j]);
                }
            } else if (mudanca.type === "characterData") {
                traduzirNoTexto(mudanca.target);
            } else if (mudanca.type === "attributes") {
                traduzirAtributos(mudanca.target);
            }
        }
        traduzirTitulo();
    });

    // começa a observar já durante o carregamento, para o texto em inglês nem aparecer
    observador.observe(document.documentElement, {
        childList: true, subtree: true, characterData: true,
        attributes: true, attributeFilter: ATRIBUTOS
    });
    document.documentElement.setAttribute("lang", "pt-BR");
    document.addEventListener("DOMContentLoaded", function () {
        traduzirArvore(document.body);
        traduzirTitulo();
    });


    // menu "Robôs": troca entre os programas e sai
    function montarMenu() {
        var itens = window.PORTARIA_MENU || [];
        if (!document.body || document.getElementById("portaria-menu")) { return; }
        var estilo = document.createElement("style");
        estilo.textContent = "#portaria-menu{position:fixed;left:12px;bottom:12px;z-index:2147483647;font:13px system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}" +
            "#portaria-menu button{background:#1f6feb;color:#fff;border:0;border-radius:999px;padding:8px 14px;cursor:pointer;box-shadow:0 4px 14px rgba(0,0,0,.35);font:inherit;font-weight:600}" +
            "#portaria-menu .lista{display:none;position:absolute;left:0;bottom:44px;background:#171e26;border:1px solid #26313d;border-radius:10px;min-width:190px;padding:6px;box-shadow:0 10px 30px rgba(0,0,0,.45)}" +
            "#portaria-menu.aberto .lista{display:block}" +
            "#portaria-menu a{display:block;color:#e6edf3;text-decoration:none;padding:8px 10px;border-radius:6px}" +
            "#portaria-menu a:hover{background:#26313d}#portaria-menu a.atual{color:#58a6ff;font-weight:600}" +
            "#portaria-menu .sair{border-top:1px solid #26313d;margin-top:4px;color:#ffb4ae}";
        document.head.appendChild(estilo);
        var caixa = document.createElement("div");
        caixa.id = "portaria-menu";
        caixa.className = "rc-nao-traduzir";
        var lista = document.createElement("div");
        lista.className = "lista";
        itens.forEach(function (item) {
            var link = document.createElement("a");
            link.href = location.protocol + "//" + location.hostname + ":" + item.porta + "/";
            link.textContent = item.nome + (item.atual ? "  (aqui)" : "");
            if (item.atual) { link.className = "atual"; }
            lista.appendChild(link);
        });
        var sair = document.createElement("a");
        sair.href = "/_portaria/sair";
        sair.className = "sair";
        sair.textContent = "Sair";
        lista.appendChild(sair);
        var botao = document.createElement("button");
        botao.type = "button";
        botao.textContent = "Robôs";
        botao.addEventListener("click", function (evento) {
            evento.stopPropagation();
            caixa.classList.toggle("aberto");
        });
        document.addEventListener("click", function () { caixa.classList.remove("aberto"); });
        caixa.appendChild(lista);
        caixa.appendChild(botao);
        document.body.appendChild(caixa);
    }
    document.addEventListener("DOMContentLoaded", montarMenu);
    window.addEventListener("load", montarMenu);

    // permite traduzir textos montados em JavaScript antes de irem para alertas e confirmações
    window.rcTraduzir = function (texto) {
        var traduzido = traduzirTexto(String(texto));
        return traduzido === null ? texto : traduzido;
    };
    var alertaOriginal = window.alert;
    var confirmacaoOriginal = window.confirm;
    window.alert = function (texto) { return alertaOriginal.call(window, window.rcTraduzir(texto)); };
    window.confirm = function (texto) { return confirmacaoOriginal.call(window, window.rcTraduzir(texto)); };
})();
