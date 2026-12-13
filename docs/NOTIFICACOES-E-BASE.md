# Central de notificações, projetos conectados e base de conhecimento

## Central de notificações

O sino no topo (e a central na tela Lembretes) mostra o que pede atenção,
separado por tipo e severidade, com contador de não lidas:

- **Emerson/importante:** briefing novo, resposta a pergunta, e-mail que o
  Emerson destacou.
- **Decisão pendente:** card do Emerson esperando Aceitar/Editar/Recusar.
- **Feedback:** "Como foi?" depois de consulta/reunião.
- **Compromisso próximo:** começa em até 60 minutos.
- **E-mail importante:** triagem local marcou ação/importante (últimos 14 dias).
- **Site/serviço:** site fora, formulário novo, comentário comercial.
- **Sincronização:** caixa de e-mail, Google Agenda, relay ou ponte com erro
  conhecido pelo backend.
- **Atualização:** nova versão encontrada na verificação de atualizações.

A lista é simples (alpha.3): agrupada por dia (Hoje, Ontem, data), ponto
de severidade, título e uma linha — sem cards pesados.

Severidades: **crítica** (site fora, erro de sync), **importante** (decisão,
e-mail de ação, compromisso próximo, feedback) e **informação** (briefing,
resumo, atualização). Cada evento real tem uma chave única: gerar de novo
nunca duplica, e dispensar não faz a notificação renascer. Dá para marcar
lida, marcar todas, dispensar e abrir a origem (tela/demanda). Sem a ponte
do Emerson, as notificações locais continuam; os avisos do Windows seguem
as preferências da tela Lembretes.

## Projetos conectados (sincronização padronizada)

A visão geral mostra só um chip de status por projeto (alpha.3); o
detalhe padronizado de Rocha Comercial, Nextlink, Carteira Pronta, WebQ
e Pessoal fica em Configurações, no mesmo padrão: e-mail, site, Instagram (quando houver), Google Agenda e
relay (no Pessoal) e base de conhecimento — sempre com status, última
sincronização/verificação e erro quando o backend sabe. Onde não há dado,
o status é **"sem verificação ainda"**, nunca um "ok" inventado. Os botões
Sincronizar/Verificar usam os mesmos caminhos já existentes (e-mails,
checagem de site, Google Agenda, relay).

A conta do Google Agenda conectada **fica como está** (ex.: pbrmarcos@gmail.com);
não é preciso trocar para os compromissos aparecerem.

## Base de conhecimento por projeto

Em **Arquivos**, o botão **Criar pastas dos projetos** cria, dentro da pasta
do Monitor escolhida (normalmente no OneDrive):

```
Base de conhecimento/
  Rocha Comercial/  Nextlink/  Carteira Pronta/  WebQ/  Pessoal/
```

Coloque os arquivos de cada projeto na pasta dele. O Monitor indexa
somente leitura: nome, tipo, tamanho, data e um resumo curto extraído
localmente de `.md`, `.txt`, `.csv`, `.json`, `.docx` e `.pdf`. A busca
filtra por nome e resumo. Nada é apagado, movido ou enviado.

Cada projeto tem um **perfil editável** (gerado dos nomes/resumos quando
vazio). Quando a ponte do Emerson estiver ligada, só esse perfil e os
resumos curtos vão como contexto das perguntas — nunca o arquivo inteiro
nem credenciais.
