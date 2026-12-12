# Ponte Emerson

O Emerson é o agente pessoal na nuvem (com memória sobre a vida pessoal e
profissional). A IA local (Qwen via Ollama) continua só na triagem barata de
e-mails e no assistente local. A ponte usa o relay que já roda no VPS: o
Monitor nunca fala direto com a nuvem, e o Emerson nunca acessa o computador.

## Como funciona

```text
Emerson (nuvem) ──RELAY_EMERSON_TOKEN──▶ relay no VPS ◀──token do aplicativo── Monitor (Windows)
```

- **Briefing e prioridades explicadas**: o Emerson publica a cada 2 horas
  (cadência configurável de 1h a 24h na tela Emerson). A tela inicial e a
  tela Emerson mostram avatar, prioridades e frescor ("atualizado há X ·
  próxima atualização em Y", com aviso quando atrasar).
- **Cards de sugestão**: o Emerson sugere compromissos/demandas pessoais e
  profissionais. **Aceitar** cria o lembrete na agenda local (e a demanda,
  quando a sugestão é de uma frente); **Recusar** arquiva. Nada entra na
  agenda sem o seu clique.
- **Conversa assíncrona**: você pergunta por texto ou **áudio** (a gravação é
  transcrita pelo Whisper local, você revisa e só o texto sai do computador).
  A pergunta entra na fila do relay; o Emerson responde na vigia periódica
  dele e a resposta aparece no painel, com aviso na central e botão
  **Ouvir** (voz do sistema, quando o WebView oferece).
- **Reanálise de e-mails**: os resumos sinalizados pela triagem local
  (metadados + resumo da Qwen, **nunca credenciais nem corpo completo**) vão
  ao relay; o Emerson devolve importância explicada (pessoal/profissional),
  exibida na tela Emerson.
- **Calendário semanal** na tela inicial (cerca de 40% da largura) com
  lembretes e demandas com data da semana. Demandas com data continuam
  indo ao Google Agenda pelo fluxo existente.
- **Projetos conectados**: a tela inicial lista sites e contas de e-mail
  conectados, com caminho direto para conectar outra conta
  (Configurações › contas de e-mail, cadastro IMAP já existente) ou site.

A sincronização roda a cada minuto com o aplicativo aberto e a cada 15
segundos enquanto houver pergunta aguardando resposta. Sem URL/token do
relay, a ponte fica desligada e nada é chamado. Se o relay cair, o último
briefing e as respostas já recebidas são mantidos.

## Avatar animado

O Emerson aparece com as mesmas expressões animadas do Muse (GIFs em
loop embutidos como data URI em
`app/frontend/src/assets/emerson-avatar-gifs.ts`, sem binário no
repositório). No estado `working`, o notebook que ele usa para digitar é
um Dell G15 grafite (dark shadow gray), sem logo na tampa: só o traço
diagonal do padrão triangular do G15, na inclinação do plano da tampa,
com preenchimento dois-tons sutil e o "G" laranja perto da dobradiça. A expressão segue o estado real do
Monitor:

| Estado                         | Quando                                                                                               |
| ------------------------------ | ---------------------------------------------------------------------------------------------------- |
| `waking` (acordando)           | Primeiros 5 segundos ao abrir a tela inicial ou a tela Emerson                                       |
| `working` (trabalhando)        | Sincronizando, executando uma ação, ouvindo/transcrevendo áudio ou com pergunta aguardando o Emerson |
| `making` (fazendo)             | Chegou briefing ou sugestão nova (por 5 segundos)                                                    |
| `milestone` (comemorando)      | Resposta chegou ou você aceitou uma sugestão (por 5 segundos)                                        |
| `idle` (olhando para os lados) | Todo o resto do tempo                                                                                |

Prioridade: `milestone`/`making` > `waking` > `working` > `idle`. Nos
cards de sugestão e na lista da conversa o avatar pequeno fica estático
para não distrair; na última resposta da tela inicial ele fica em `idle`
animado. Quem ativa **reduzir movimento** no sistema
(`prefers-reduced-motion`) vê sempre o avatar estático em SVG.

## Latência esperada (honesta)

O Emerson real responde **em minutos, não em segundos**: ele lê a fila na
vigia periódica da nuvem, pensa com a memória completa e publica a
resposta. Prioridades seguem a cadência configurada (padrão 2h).

Resposta instantânea exigiria uma camada de IA via API dentro do Monitor:
custo por uso e **sem a memória completa do Emerson**. Fica desenhada como
opção futura híbrida (respostas rápidas locais + Emerson real para
prioridades e decisões), **não implementada** nesta fase. A decisão atual é
começar só com o Emerson real e medir a latência na prática.

## Configurar

1. Gere um token novo só para o Emerson:
   `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
2. No VPS/Coolify, adicione a variável privada `RELAY_EMERSON_TOKEN` ao
   relay (além de `RELAY_APP_TOKEN` e `RELAY_SITE_TOKENS`; todos diferentes,
   mínimo 32 caracteres) e redeploye o relay. Sem essa variável, os
   endpoints `/emerson/*` respondem 503 e os formulários seguem normais.
3. No Monitor, em **Sites → Formulários**, informe a URL HTTPS do relay e o
   token **do aplicativo** (o mesmo dos formulários; fica no Gerenciador de
   Credenciais do Windows). É essa conexão que a ponte reaproveita.
4. O Emerson na nuvem usa o `RELAY_EMERSON_TOKEN` guardado no cofre dele —
   nunca no código, nunca no GitHub.

## Endpoints do relay

| Quem    | Endpoint                                    | Uso                                                           |
| ------- | ------------------------------------------- | ------------------------------------------------------------- |
| Emerson | `POST /emerson/briefing`                    | Publicar briefing/prioridades (idempotente por `briefing_id`) |
| Monitor | `GET /emerson/briefing/latest`              | Ler o briefing mais recente                                   |
| Emerson | `POST /emerson/suggestions`                 | Publicar card de sugestão                                     |
| Monitor | `GET /emerson/suggestions`                  | Ler sugestões                                                 |
| Monitor | `POST /emerson/questions`                   | Enviar pergunta (idempotente por `question_id`)               |
| Emerson | `GET /emerson/questions/pending`            | Listar perguntas aguardando                                   |
| Emerson | `POST /emerson/questions/{id}/answer`       | Responder                                                     |
| Monitor | `GET /emerson/questions`                    | Ler perguntas e respostas                                     |
| Monitor | `POST /emerson/email-summaries`             | Enviar resumos sinalizados (lotes de até 20)                  |
| Emerson | `GET /emerson/email-summaries/pending`      | Listar resumos aguardando reanálise                           |
| Emerson | `POST /emerson/email-summaries/{id}/review` | Devolver importância explicada                                |
| Monitor | `GET /emerson/email-reviews`                | Ler reanálises                                                |

Repetir o mesmo identificador com o mesmo conteúdo é seguro; com conteúdo
diferente, o relay responde 409.

## Limites e fase seguinte

- O calendário semanal mostra lembretes e demandas locais; eventos que só
  existem no Google Agenda (criados fora do Monitor) ainda não são lidos de
  volta. Sugestões aceitas como compromisso viram lembrete local; o espelho
  no Google Agenda hoje cobre demandas com data.
- A área pessoal ainda usa os campos `area` das sugestões/prioridades; as
  quatro frentes de trabalho continuam fixas. Frentes pessoais editáveis
  (família, saúde, finanças, casa) são a fase seguinte.
- Não há retenção/exclusão automática no relay: briefings, perguntas,
  sugestões e resumos persistem no SQLite do VPS. Defina retenção e backup
  antes de uso contínuo, como já vale para os formulários.
- A voz do botão Ouvir é a do sistema (speechSynthesis); qualidade e
  disponibilidade dependem do WebView2/Windows.
