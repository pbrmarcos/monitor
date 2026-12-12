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
- **Cards de ação**: o Emerson sugere compromissos, demandas (Kanban),
  tarefas, rascunhos de e-mail e pedidos de feedback, pessoais e
  profissionais. **Aceitar** executa de verdade (dá para ajustar título,
  data/hora e frente antes); **Recusar** arquiva. Nada entra na agenda sem
  o seu clique — e e-mail nunca é enviado sozinho: aceitar um card de
  e-mail só abre o rascunho pronto (mailto/copiar) para você enviar.
- **Conversa assíncrona com fila local**: você pergunta por texto ou
  **áudio** (a gravação é transcrita pelo Whisper local, você revisa e só o
  texto sai do computador). **O botão de enviar nunca fica bloqueado**:
  sem a ponte configurada, a pergunta fica guardada no computador
  ("na fila local") e é enviada sozinha assim que a ponte ligar. Com a
  ponte ligada, ela entra na fila do relay; o Emerson responde na vigia
  periódica dele e a resposta aparece no painel, com aviso na central e
  botão **Ouvir** (voz do sistema, quando o WebView oferece). A resposta
  pode trazer **botões de ação** (marcar/remarcar compromisso, criar
  demanda/tarefa): cada um só executa quando você clica, e clicar de novo
  não duplica.
- **Feedback pós-compromisso**: quando um compromisso importante termina
  (consulta, reunião, médico, dentista, entrevista, apresentação, exame ou
  45+ minutos), aparece o card local **"Como foi: X?"**. Você conta como
  foi e isso vira uma pergunta ao Emerson já com o contexto do compromisso,
  para ele continuar o trabalho a partir daí (ex.: gerar os próximos
  passos). Funciona mesmo sem a ponte: entra na fila local.
- **Reanálise de e-mails**: os resumos sinalizados pela triagem local
  (metadados + resumo da Qwen, **nunca credenciais nem corpo completo**) vão
  ao relay; o Emerson devolve importância explicada (pessoal/profissional),
  exibida na tela Emerson.
- **Agenda como foco, totalmente editável**: compromissos, lembretes/
  tarefas e prazos de demandas numa lista só, com visão semana/dia/lista,
  fim de semana liga/desliga, horário do dia, duração padrão e frentes
  que você pode esconder. Além das 4 frentes de trabalho há **frentes
  pessoais** editáveis (padrão: Família, Saúde, Finanças, Casa). Tudo se
  edita, duplica, conclui e exclui direto na agenda — inclusive prazo de
  demanda (excluir/concluir pela agenda só tira o prazo; o card continua
  no Kanban). Cada compromisso tem **convidar por e-mail**: gera o texto
  pronto, o link `mailto:` e o arquivo `.ics` para anexar; quem envia é
  você, o Monitor nunca envia. Demandas com data continuam indo ao Google
  Agenda pelo fluxo existente.
- **Projetos conectados**: a tela inicial lista sites e contas de e-mail
  conectados, com caminho direto para conectar outra conta
  (Configurações › contas de e-mail, cadastro IMAP já existente) ou site.

A sincronização roda a cada minuto com o aplicativo aberto e a cada 15
segundos enquanto houver pergunta aguardando resposta. Sem URL/token do
relay, nada é chamado na rede — mas a fila local, a agenda e os cards de
feedback continuam funcionando, e as perguntas guardadas saem na primeira
sincronização depois de configurar. Se o relay cair, o último briefing e
as respostas já recebidas são mantidos.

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

## Ligar a ponte (passo a passo)

Enquanto a ponte não liga, nada quebra: perguntas ficam na fila local,
agenda e feedback funcionam. Para ligar:

1. **Crie uma senha nova só para o Emerson** (é um texto longo e aleatório):
   rode `python -c "import secrets; print(secrets.token_urlsafe(32))"` e
   guarde o resultado no cofre de senhas. Não cole em código nem no GitHub.
2. **No servidor do relay (VPS/Coolify)**, abra as variáveis do relay e
   adicione `RELAY_EMERSON_TOKEN` com essa senha (mínimo 32 caracteres,
   diferente das outras). Salve e faça o redeploy do relay. Sem essa
   variável, só a ponte Emerson fica desligada (503); os formulários dos
   sites seguem normais.
3. **No Monitor**, em **Sites → Formulários**, informe a URL HTTPS do relay
   e o token **do aplicativo** (o mesmo dos formulários; fica no
   Gerenciador de Credenciais do Windows). É essa conexão que a ponte
   reaproveita — não é a senha do passo 1.
4. **Entregue a senha do passo 1 ao Emerson da nuvem** pelo cofre dele, para
   ele conseguir publicar briefings, cards e respostas no relay.
5. Pronto: em até um minuto o Monitor sincroniza, envia as perguntas que
   estavam na fila local e passa a receber briefing (a cada 2h, cadência
   configurável), cards e respostas.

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

## Formato para o Emerson da nuvem publicar

Card de ação (`POST /emerson/suggestions`) — `kind` aceita `compromisso`,
`demanda`, `tarefa`, `email`, `feedback` e `ambos` (compromisso+demanda);
`front_id` 1-4 é trabalho, 101+ é frente pessoal (101 Família, 102 Saúde,
103 Finanças, 104 Casa, salvo edição do usuário):

```json
{
  "suggestion_id": "card-2026-12-12-consulta",
  "title": "Consulta de pré-natal",
  "detail": "Levar carteirinha e exames.",
  "area": "pessoal", "kind": "compromisso", "front_id": 102,
  "starts_at": "2026-12-17T13:00:00Z", "ends_at": "2026-12-17T14:00:00Z"
}
```

Card de e-mail usa `kind: "email"` com `email_to`, `email_subject` e
`email_body` (rascunho; o Monitor nunca envia). Qualquer card pode trazer
`context` (texto ou objeto) com o pano de fundo.

Resposta com ações (`POST /emerson/questions/{id}/answer`) — cada ação vira
um botão na resposta; só executa com o clique do usuário e uma vez só.
`type`: `add_event` (exige `starts_at`), `update_event` (exige `event_ref`
no formato `event:1`/`reminder:2`/`demand:3`), `create_demand`,
`create_task`:

```json
{
  "text": "Remarquei na sua cabeça: consulta quinta 10h. Aplica aí:",
  "actions": [
    {"id": "acao-1", "type": "add_event", "label": "Marcar consulta",
     "title": "Consulta de pré-natal", "front_id": 102,
     "starts_at": "2026-12-17T13:00:00Z", "ends_at": "2026-12-17T14:00:00Z",
     "detail": "Levar carteirinha e exames."},
    {"id": "acao-2", "type": "create_task", "label": "Criar tarefa",
     "title": "Separar exames", "starts_at": "2026-12-16T22:00:00Z"}
  ]
}
```

Perguntas chegam em `GET /emerson/questions/pending` com `text` e
`context` (quando houver — ex.: feedback pós-compromisso traz os dados do
compromisso no contexto).

## Limites e fase seguinte

- A agenda mostra compromissos, lembretes e prazos locais; eventos que só
  existem no Google Agenda (criados fora do Monitor) ainda não são lidos de
  volta. Compromisso aceito vira evento na agenda + lembrete de aviso no
  mesmo horário (na tela aparece uma vez só); o espelho no Google Agenda
  hoje cobre demandas com data.
- As quatro frentes de trabalho continuam fixas; as pessoais (101+) são
  editáveis nas configurações da agenda. Card de demanda aceito com frente
  pessoal ou sem frente cai na frente 1 (Kanban é só de trabalho) — o
  usuário pode ajustar a frente antes de aceitar.
- Não há retenção/exclusão automática no relay: briefings, perguntas,
  sugestões e resumos persistem no SQLite do VPS. Defina retenção e backup
  antes de uso contínuo, como já vale para os formulários.
- A voz do botão Ouvir é a do sistema (speechSynthesis); qualidade e
  disponibilidade dependem do WebView2/Windows.
