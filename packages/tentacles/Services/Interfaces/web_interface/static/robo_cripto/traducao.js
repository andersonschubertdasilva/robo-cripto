/*
 * robo-cripto: traduz o painel do OctoBot para português na hora de mostrar a tela.
 * Os arquivos originais do OctoBot continuam em inglês (assim o "Sync fork" não dá conflito).
 * O dicionário fica em pt_br.json e é embutido pelo servidor em window.RC_DICIONARIO.
 * Textos que não estão no dicionário aparecem como vieram.
 */
(function () {
    "use strict";
    var dicionario = window.RC_DICIONARIO || {};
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

    var SUFIXO_TITULO = / - OctoBot$/;

    function traduzirTitulo() {
        var titulo = document.title || "";
        var sufixo = SUFIXO_TITULO.test(titulo) ? " - OctoBot" : "";
        var base = sufixo ? titulo.replace(SUFIXO_TITULO, "") : titulo;
        var traduzidoBase = traduzirTexto(base);
        var traduzido = traduzidoBase === null ? null : traduzidoBase + sufixo;
        if (traduzido !== null && traduzido !== document.title) {
            document.title = traduzido;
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
