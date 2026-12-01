# Agenda Acolher

![testes](https://github.com/Joaogbot/agenda-acolher/actions/workflows/testes.yml/badge.svg)

Sistema de agendamento e acompanhamento para uma psicóloga que atende online,
trabalha sozinha e usa o WhatsApp como única ferramenta.

Tudo acontece no WhatsApp, para todo mundo. A paciente — muitas vezes idosa —
marca, troca, cancela e responde a pesquisa de humor conversando com um número
assistente, sempre respondendo com um número. A psicóloga recebe o aviso de cada
marcação, a agenda da semana em imagem e o relatório de cada paciente, e
comanda o sistema escrevendo frases simples. A paciente não abre página nem
formulário em momento nenhum. Quem administra mora em outra cidade e mantém tudo de longe,
**sem ver o nome das pacientes**.

Custo de operação: **zero**.

![Agenda da semana enviada pelo WhatsApp](docs/exemplo-agenda.jpg)

## O que faz

**Para as pacientes** (tudo na conversa, sem página)
- Marcar: mandam "oi", dizem o nome e respondem com o número do horário. Ou a
  psicóloga escreve `marcar Maria 11988887777` e o assistente puxa a conversa.
- Trocar, cancelar (com confirmação) e ver a consulta; menu numerado no "oi".
- Lembretes 24h e 2h antes; responder "confirmo" confirma.
- Pesquisa de humor: uma pergunta por mensagem, resposta de 1 a 5, comentário
  opcional, na frequência que a psicóloga definir para cada pessoa.

**Para a psicóloga** (tudo pelo WhatsApp)
- Aviso de cada marcação, troca e cancelamento; agenda da semana em imagem às
  7h, 13h e 20h, com uma mensagem separada pronta para encaminhar a quem quer
  marcar ("mande um oi para este número").
- Comandos em português solto: `agenda`, `hoje`, `marcar Maria 11988887777`,
  `folga 12/09`, `pacientes`, `aviso: texto`, `relatório Rosa`,
  `pesquisa Rosa quinzenal`.
- Aviso imediato quando uma resposta da pesquisa é muito baixa ou o comentário
  tem palavras de risco.

**Para quem administra**
- Painel e configuração protegidos por login, mostrando pacientes só por
  apelido e código.
- Planilha de contatos no Google com caixinhas ("recebe avisos", "participa da
  pesquisa"), sem nome real nem telefone.
- Monitor que avisa no Telegram quando o site, o banco, a agenda, a conexão do
  WhatsApp ou as planilhas param.

## Arquitetura

```mermaid
flowchart LR
    P[Paciente] -- conversa no WhatsApp --> Z[WhatsApp do assistente<br/>no celular dela]
    PS[Psicóloga] -- comandos no WhatsApp --> Z
    Z <--> E[Evolution API]
    W[FastAPI] -- envia --> E
    W <--> DB[(Postgres<br/>conversas e respostas cifradas)]
    E -- webhook com segredo --> W
    S[Agendador] --> W
    W <-- sincroniza --> GC[Planilha de contatos<br/>apelidos e caixinhas]
    W <-- sincroniza --> GP[Planilha da pesquisa<br/>só ela acessa]
    M[Monitor] -- alerta --> T[Telegram do admin]
```

Tudo roda num servidor gratuito com Docker Compose: o app, a Evolution API, o
Postgres e o Caddy (HTTPS automático).

## Privacidade: quem vê o quê

O ponto de partida foi um requisito do próprio projeto: o administrador é filho
da psicóloga e precisa manter o sistema sem conhecer as pacientes.

| Onde | O que tem | Quem vê |
|---|---|---|
| Planilha de contatos | código (P-07), apelido, caixinhas | administrador e psicóloga |
| Painel e `/config` | apelido, código, horário | administrador |
| Planilha da pesquisa | nome real, respostas, frequência | só a psicóloga |
| WhatsApp dela | nomes reais, relatórios, alertas | só a psicóloga |
| Banco | tudo; respostas da pesquisa cifradas (Fernet) | o sistema |
| Logs | tipo de mensagem e telefone mascarado (••••1234) | — |

Toda paciente nova ganha um código, e o sistema pergunta para a psicóloga, pelo
WhatsApp, que apelido usar. A partir daí, tudo que o administrador vê usa o
apelido.

**O limite, dito com clareza:** quem administra o servidor tem acesso técnico
ao banco e à chave de cifra. O desenho garante que ele não veja nada na rotina
e nunca precise abrir o banco para manter o sistema. Não é uma barreira
criptográfica contra o próprio administrador.

Nenhum registro de sessão passa pelo sistema. A pesquisa descreve, não
diagnostica: as perguntas ficam numa lista única (`app/pesquisa.py`) para a
psicóloga decidir o que perguntar.

## Decisões que valem explicar

**Evolution API em vez da API oficial da Meta.** A API oficial cobra por
mensagem fora da janela de 24 horas e exige template aprovado — e quase tudo
aqui (lembretes, agenda, pesquisa) cai fora da janela. O requisito era custo
zero, então o canal é a Evolution API, que conecta o servidor a um WhatsApp
Business como "aparelho conectado". O preço é o risco de banimento do número do
assistente, assumido conscientemente e mitigado: chip dedicado, envio espaçado
nos avisos coletivos, nada promocional. O envio é um adaptador
(`app/whatsapp.py`) com três implementações — console, Evolution e Cloud API —
e trocar de canal é mudar uma linha no `.env`.

**Nenhuma página para a paciente.** A primeira versão tinha uma página de
marcação e um formulário de pesquisa. Foram removidos: para quem é idoso, abrir
um link e preencher campos é exatamente onde se desiste. Agora tudo é uma
conversa com respostas numéricas (`app/atendimento.py`), com o estado de cada
conversa guardado no banco (`app/conversas.py`). Números em vez de botões ou
enquetes do WhatsApp porque, fora da API oficial, botões e listas são instáveis
— um "2" funciona em qualquer celular.

**Conversa que venceu não decide nada.** Cada conversa tem prazo (6 horas; a da
pesquisa, enquanto a pesquisa estiver aberta). Um "2" mandado dias depois não
marca um horário por engano. A pesquisa também não atropela uma marcação em
andamento: se a pessoa está escolhendo horário, o convite fica para a próxima.

**A paciente sempre pode sair.** "cancelar" no meio da pesquisa vai para o
cancelamento; "parar" interrompe a pesquisa sem gravar nada; "nenhum serve"
encerra a escolha de horário. Mensagem que não se encaixa em nada (uma dúvida,
um recado) fica sem resposta automática, para a psicóloga ler e responder.

**Conexão sem QR code.** O chip está com ela, em outra cidade. O script de
conexão pede um código de pareamento de 8 letras que o administrador lê por
telefone e ela digita.

**Webhook autenticado.** A Evolution não assina as chamadas, então a URL do
webhook carrega um segredo e responde 404 sem ele. Sem isso, qualquer pessoa
poderia fingir ser a psicóloga e disparar um aviso para todas as pacientes. O
webhook da Meta valida a assinatura HMAC.

**Ação sem volta pede confirmação.** O aviso coletivo mostra a prévia com a
lista de destinatários e só sai com "confirmar". A prévia expira em 30 minutos.

**Na dúvida, pergunta.** "relatório Ana" com duas Anas lista as duas e pede o
código. Texto que o sistema não entende não vira ação. Uma resposta curta só
vira apelido se houver uma pergunta aberta há menos de 48 horas, e "ok" ou
"obrigada" nunca viram apelido.

**Quem manda em cada coluna da planilha.** Preferências (caixinhas, frequência)
moram na planilha; quando ela muda algo por comando no WhatsApp, uma marca
(`ajuste_local`) faz o banco vencer uma vez. Colunas informativas são sempre
reescritas a partir do banco. Respostas só são acrescentadas.

**Pesquisa "semanal" a cada 8 dias.** Para cair num dia da semana diferente a
cada vez. Em poucas semanas aparecem todos os dias, e o relatório mostra em que
dia a pessoa costuma estar pior.

**O relatório descreve, não interpreta.** Quatro gráficos pequenos (um por
pergunta, porque quatro linhas no mesmo gráfico se cruzam e ninguém lê) e uma
grade dia-da-semana × pergunta, com o número sempre escrito e o tom só como
reforço.

**Nenhuma mensagem sai duas vezes.** Cada envio grava uma chave de
idempotência (`lembrete_24h:317`). O agendador pode rodar de minuto em minuto, e
um reinício não reenvia nada.

**Tudo em UTC no banco.** Horário de Brasília só na exibição. O SQLite não
guarda fuso, então toda data que sai do banco passa por `garantir_utc`.

**Monitor que não depende do que monitora.** O problema mais provável é o
WhatsApp do assistente cair; por isso o alerta vai pelo Telegram. O monitor
também checa se existe horário livre — o site pode estar no ar e inútil.

## Segurança

- Login com cookie assinado, `SameSite=Lax`, limite de 5 tentativas a cada 15 min.
- Limite de números novos começando marcação por hora e de consultas futuras
  por telefone, contra quem tente lotar a agenda.
- A única superfície web é a administração; não há páginas públicas.
- Cabeçalhos: `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, HSTS em HTTPS.
- Imagens de relatório com nome real são apagadas do disco depois do envio.
- `/docs` e `/openapi.json` desligados; `/saude` responde só `{"ok": true}`.

## Estrutura

```
app/
  main.py             aplicação, middlewares, ciclo de vida
  rotas/              administração e webhooks
  comandos.py         o que a psicóloga escreve no WhatsApp vira ação
  atendimento.py      a conversa com a paciente: marcar, trocar, cancelar, pesquisa
  conversas.py        em que etapa cada conversa está (cifrado, com prazo)
  conversa.py         quem mandou a mensagem e para onde ela vai
  whatsapp.py         canais: console, Evolution API, Cloud API
  textos.py           todo texto enviado, num lugar só
  notificacoes.py     envios idempotentes
  pacientes.py        código, apelido, busca por nome
  avisos.py           aviso coletivo com prévia e confirmação
  pesquisa.py         convites, respostas cifradas, alerta de risco
  relatorio.py        gráfico e resumo por paciente
  planilhas.py        sincronização com Google Planilhas (ou CSV local)
  monitor.py          diagnóstico e alerta para o administrador
  seguranca.py        login, limites, webhooks, cabeçalhos
  cripto.py, telefones.py, tempo.py, disponibilidade.py, imagem_agenda.py
scripts/
  semear.py           dados de demonstração (nomes fictícios)
  gerar_segredos.py   preenche as senhas e chaves vazias do .env
  conectar_whatsapp.py  pareamento remoto com código
  simular.py          conversar com o assistente pelo terminal, sem WhatsApp
tests/                138 testes
deploy/               Caddyfile e init do Postgres
docs/                 instalação, guia para ela, templates da Meta
```

## Rodando

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
python -m scripts.semear
uvicorn app.main:app --reload
```

Em outro terminal, converse com o assistente como se fosse uma paciente (ou,
com `/trocar profissional`, como a psicóloga):

```bash
python -m scripts.simular
```

A administração fica em `http://localhost:8000/entrar` (senha padrão:
`troque-esta-senha`). Com `WHATSAPP_MODO=console` (o padrão), nada sai para a
internet.

```bash
pytest -q
ruff check app tests scripts
```

Com Docker, no próprio computador (sem domínio nem HTTPS; o painel fica só em
`localhost`):

```bash
python -m scripts.gerar_segredos
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build app evolution postgres
```

Passo a passo completo até o WhatsApp real e o servidor gratuito:
[docs/instalacao.md](docs/instalacao.md).

## Limites conhecidos

- **Risco de banimento** do número do assistente (Evolution API não é oficial).
- **O celular dela é o aparelho principal.** Muitos dias sem abrir o WhatsApp
  Business derrubam a conexão. O monitor avisa; reconectar é rodar o script.
- **Sem migrações.** As tabelas são criadas pelo SQLAlchemy; mudar o modelo com
  dados em produção exige migração manual. Alembic é o próximo passo.
- **Estado em memória.** Limites de tentativa e o último estado do monitor
  zeram quando o processo reinicia. Por isso o app roda com um processo só.
- **Planilha reescrita a cada sincronização.** Uma edição feita exatamente no
  segundo entre a leitura e a escrita se perde.
- **Sem integração com Google Agenda** nem geração automática do link da sala.
- **Respostas por palavra-chave.** O atendimento entende números e frases
  comuns ("cancelar", "quero trocar"); não é um modelo de linguagem. O que ele
  não entende fica para a psicóloga responder.
- A detecção de palavras de risco é uma rede de segurança grosseira, não uma
  avaliação clínica.

## Licença

MIT.
