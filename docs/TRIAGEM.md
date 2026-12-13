# Triagem automática de e-mails

O Monitor filtra a caixa de entrada sozinho e organiza o que chega em
demandas. A análise continua sendo a de sempre (regras determinísticas +
Qwen local); a triagem decide o destino de cada e-mail analisado.

## Destinos

| Análise | Destino |
| --- | --- |
| Sem ação necessária (`info`/publicidade) | Marcado como lido no Monitor e, se a opção estiver ligada, no servidor (flag `\Seen` no IMAP) |
| Pede ação (`acao`, ou `importante` com demanda sugerida e confiança ≥ 0,6) | Demanda criada automaticamente na frente da conta, com origem (remetente/assunto) visível e sem duplicar |
| Incerto (`importante` sem ação clara, `revisar`) | Card de decisão; o e-mail **não** é marcado como lido |
| Regra aprendida de supressão | Sem demanda; sai como lido e fica no log como "suprimido" |

- Análise provisória (só regras, Qwen ainda não rodou) só marca como
  lido o que é claramente publicidade/informativo; o resto espera a
  análise completa para não esconder e-mail importante.
- **Nunca apaga nem move e-mail.** A única escrita no servidor é a flag
  de lido, reversível pelo "Desfazer leitura" no log.
- E-mail sinalizado importante nunca é marcado como lido sem virar
  demanda ou card de decisão.

## Configuração

Configurações › Agenda e Regras › **Triagem automática de e-mails**:

- **Triagem automática ligada** (padrão: ligada).
- **Marcar como lido também no servidor (IMAP)** (padrão: ligada).
  Desligada, o "lido" fica só dentro do Monitor.
- **Rodar triagem agora**, regras aprendidas (removíveis) e log das
  últimas decisões com desfazer leitura.

A triagem roda sozinha a cada minuto e logo após sincronizar e-mails.

## Feedback e aprendizado

Cada demanda automática (visão geral ou tela de demandas) aceita
feedback:

- **Urgente** — demanda vira alta prioridade e o remetente passa a
  gerar demanda urgente.
- **Não é urgente** — rebaixa esta e as próximas do mesmo remetente.
- **Não é demanda** — fecha esta e suprime as próximas do mesmo
  remetente.
- **Não replicar assim** — fecha esta e suprime as próximas do mesmo
  domínio com assunto parecido.

As regras ficam locais, são listadas em Configurações e podem ser
removidas. Um resumo das regras (sem corpo de e-mail) acompanha o
contexto das perguntas ao Emerson quando a ponte está ligada.

## Origem das demandas

Toda demanda carrega `origin_kind`: `manual`, `email`, `emerson`,
`formulario`, `instagram`, `whatsapp` ou `crm`. É a base para o
dashboard de controle e para o atendimento de leads da representada
comercial (CRM) que vem depois — sem construir CRM agora.
