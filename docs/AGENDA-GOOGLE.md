# Google Agenda nos dois sentidos

A conta do Google Agenda conectada em **Configurações › Google Agenda** é a sua **agenda de compromissos** e **fica como está** (por exemplo, pbrmarcos@gmail.com) — não precisa trocar de conta para os compromissos aparecerem. A partir da conexão:

- **Leitura:** os compromissos das agendas selecionadas dessa conta (principal e compartilhadas/próprias marcadas no Google Agenda) aparecem na agenda do Monitor (home e tela de agenda), com o selo **“Google Agenda”** e **somente leitura** aqui. Para alterar ou excluir um deles, abra no Google Agenda — o clique no compromisso mostra os detalhes e o link.
- **Escrita:** as demandas com data (e os lembretes cujo envio você pedir) continuam indo para essa mesma conta, sem aparecer duplicadas na tela: o Monitor reconhece os eventos que ele mesmo criou e mostra só a demanda/lembrete local.
- Sem conta conectada ou com falha de rede, a agenda local continua funcionando normalmente; o erro de leitura aparece na tela, sem apagar compromisso nenhum.
- **Agenda zerada explica o motivo** (alpha.3): conta não conectada (botão direto para Configurações › Google Agenda), erro de leitura (o erro é mostrado) ou conta conectada sem compromissos na janela lida (conta, agendas lidas com contagem por agenda e período são mostrados — confira se exames/consultas estão nessa conta e numa agenda selecionada).

## O que é lido da agenda

- Compromissos das **agendas selecionadas** da conta conectada (principal + compartilhadas/próprias selecionadas; o mesmo convite em duas agendas aparece uma vez, com o selo da agenda de origem), numa janela que cobre o mês em tela, o mês anterior/seguinte e os próximos compromissos (padrão: 31 dias atrás a 90 dias à frente), incluindo recorrentes expandidos e eventos de dia inteiro.
- Eventos cancelados não aparecem. Título, horário, local e descrição são exibidos; nada é gravado no banco local — a leitura fica em cache curto (2 minutos) só na memória.
- Agendas não selecionadas/ocultas no Google Agenda não são lidas. Conexões antigas, sem o escopo de leitura da lista de agendas, leem só a principal e a tela avisa para reconectar.

## O que vai para a agenda

- Cada demanda aberta com **prazo** ou **data de retorno** vira um evento de dia inteiro.
- Na etapa Acompanhar, o evento fica na data de retorno e o título começa com “Retorno:”. Nas demais, fica no prazo.
- O evento leva o título, a frente, a etapa e a próxima ação. Contato e resumo não são enviados.
- Demanda sem data não aparece na agenda. Ao marcar Ganho ou Perdido, ou ao excluir a demanda, o evento é removido.
- A mudança chega à agenda em segundos; se o computador estiver sem internet, o Monitor tenta de novo a cada 2 minutos.
- Se você editar um evento direto no Google, a alteração é substituída na próxima vez que a demanda mudar.

## Lembretes com horário pelo assistente

Peça **Crie um lembrete Consulta amanhã às 14:30 no Google por 1 hora**. O chat grava o lembrete local e solicita um evento com início e fim no fuso configurado. Sem duração, usa 30 minutos e informa esse valor. Lembretes locais comuns não são enviados automaticamente.

Sem conta conectada ou com falha, o lembrete permanece salvo e o envio é identificado como pendente; não aparece uma confirmação falsa de criação no Google. Ao conectar, a sincronização tenta novamente. Reagendar o lembrete atualiza o evento; cancelar o remove; concluir o lembrete mantém o compromisso. Os IDs são persistidos antes do envio para que uma repetição após falha não crie outro evento.

Somente título, horário, duração e uma descrição fixa são enviados; não há convidados. A implementação usa os campos de [eventos da API Google Calendar](https://developers.google.com/workspace/calendar/api/v3/reference/events). O fluxo está detalhado em [Ações do assistente](ASSISTENTE.md).

## Configuração (uma única vez)

O Google exige que cada aplicativo use uma credencial própria. Você cria a sua, gratuita, na mesma conta Google em que quer ver os eventos.

1. Abra <https://console.cloud.google.com/> com a sua conta pessoal e crie um projeto (por exemplo, “Monitor”).
2. Em **APIs e serviços › Biblioteca**, procure **Google Calendar API** e clique em **Ativar**.
3. Em **APIs e serviços › Tela de permissão OAuth** (Google Auth Platform), escolha o tipo **Externo**, preencha o nome do app e o seu e-mail, e salve.
4. Na mesma área, em **Público-alvo**, clique em **Publicar app** para passar a “Em produção”. Em modo de teste o Google encerra o acesso a cada 7 dias e o Monitor pediria a conexão de novo toda semana.
5. Em **Clientes** (ou **Credenciais › Criar credenciais › ID do cliente OAuth**), escolha o tipo **App para computador** e crie.
6. Copie o **ID do cliente** e a **chave secreta do cliente**.
7. No Monitor, abra **Configurações › Google Agenda**, cole os dois valores e clique em **Conectar conta Google**.
8. O navegador abre a tela do Google. Escolha a conta, aceite o aviso “O Google não verificou este app” (Avançado › Acessar) e **marque a permissão de eventos da agenda**.
9. Volte ao Monitor: o painel mostra a conta conectada, lê os compromissos dela e envia as demandas existentes. Confira se a conta escolhida na tela do Google é a sua agenda de compromissos.

## Segurança

- A chave secreta do cliente e o token de acesso ficam no Gerenciador de Credenciais do Windows, nunca no banco, em logs ou no prompt da IA.
- A permissão pedida é `calendar.events` (ler, criar e alterar eventos da agenda principal) e o endereço de e-mail da conta, usado só para mostrar qual conta está conectada. A mesma permissão cobre leitura e escrita; não é preciso reconectar quem já conectou em versão anterior.
- **Desconectar** remove o acesso deste computador e mantém na agenda os eventos já criados. Para revogar também no Google, use <https://myaccount.google.com/permissions>.

## Limites

- A conexão com uma conta Google real ainda não foi exercitada; os testes usam um Google simulado (escrita, leitura, deduplicação, paginação e erro de rede). Erros aparecem no painel em Configurações e na agenda.
- Só a agenda principal é usada, nos dois sentidos. Apenas os lembretes cujo envio foi pedido explicitamente são enviados para a agenda.
- Editar compromisso do Google dentro do Monitor (escrita de volta) fica para uma versão seguinte; nesta, ele é somente leitura aqui.
