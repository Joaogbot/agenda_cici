# Templates do WhatsApp (só para a API oficial da Meta)

> O consultório usa a **Evolution API** (`WHATSAPP_MODO=evolution`), que manda
> texto livre e **não precisa de template nenhum**. Este documento só vale se um
> dia o sistema migrar para a Cloud API oficial (`WHATSAPP_MODO=cloudapi`), por
> exemplo depois de um banimento do número.

Na Cloud API, fora da janela de 24 horas depois da última mensagem da pessoa,
só se pode mandar **template aprovado**. Cada tipo de mensagem do sistema é
ligado a um template em `app/whatsapp.py` (`TEMPLATES_META`), e os parâmetros
saem na ordem definida em `app/textos.py`.

Cadastre em Meta Business Suite → WhatsApp Manager → Modelos de mensagem,
categoria **Utilidade** (o aviso coletivo provavelmente será classificado como
Marketing, que custa mais).

| Template | Cabeçalho | Corpo | Parâmetros |
|---|---|---|---|
| `nova_marcacao` | — | Nova consulta marcada. {{1}} agendou para {{2}}. É {{3}}. | nome, quando, primeira sessão/retorno |
| `agenda_da_semana` | imagem | Sua agenda: {{1}}. Nos próximos 7 dias, {{2}} sessões. | resumo de hoje, total |
| `link_de_marcacao` | — | {{1}} | a mensagem para encaminhar (com o número do assistente) |
| `lembrete_sessao` | — | Olá, {{1}}. Sua consulta com {{3}} está marcada para {{2}}. | primeiro nome, quando, profissional |
| `convite_pesquisa` | — | Olá, {{1}}. Posso te fazer algumas perguntas rápidas sobre como você está hoje? Responda cada uma com um número de 1 a 5. | primeiro nome |
| `aviso_consultorio` | — | Aviso do consultório: {{1}} | texto |
| `atencao_pesquisa` | — | Atenção: {{1}} respondeu a pesquisa. {{2}} | nome, notas |
| `alerta_sistema` | — | Agenda Acolher: {{1}} | resumo |

O webhook da Cloud API é `POST /webhook/meta`, validado pela assinatura
`X-Hub-Signature-256` com o `META_APP_SECRET`. A verificação inicial usa o
`META_VERIFY_TOKEN`.

Nunca coloque conteúdo clínico num template: os textos são revisados pela Meta.
