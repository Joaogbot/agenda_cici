# Instalação, do zero ao WhatsApp funcionando

Custo: **zero**. O servidor é do plano gratuito da Oracle, o endereço é do
DuckDNS, o HTTPS é do Let's Encrypt, o WhatsApp é pela Evolution API e as
planilhas são do Google.

| Parte | O que acontece | Precisa dela? |
|---|---|---|
| 1 | Rodar no seu computador, sem internet | não |
| 2 | Testar planilhas e pesquisa localmente | não |
| 3 | Servidor grátis com endereço e HTTPS | não |
| 4 | Ligar o WhatsApp do assistente | **sim, uma ligação de ~20 min** |
| 5 | Google Planilhas | **sim, 5 min (criar a planilha dela)** |
| 6 | Alertas no seu Telegram | não |
| 7 | Apresentar o assistente para ela | sim |

Faça na ordem. A Parte 1 garante que, se algo der errado depois, o problema
não é o código.

---

# Parte 1 — No seu computador

Precisa de Python 3.11 ou mais novo (`python --version`). No Windows, ao
instalar pelo python.org, marque **"Add python.exe to PATH"**.

Abra o terminal dentro da pasta do projeto e rode:

**Windows**
```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
```

**Mac / Linux**
```
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
```

No `.env`, mude só o nome e o CRP dela por enquanto. Depois:

```
python -m scripts.semear
uvicorn app.main:app --reload
```

A paciente não usa página nenhuma: tudo é pelo WhatsApp. Para ver isso sem
WhatsApp, abra **outro terminal** (com o ambiente ativado) e converse com o
assistente:

```
python -m scripts.simular
```

Você está falando como uma paciente nova. Digite `oi`, um nome e o número de um
horário. As mensagens que chegariam no WhatsApp **dela** aparecem em amarelo.
Para falar como ela, digite `/trocar profissional` e experimente `pacientes`,
`agenda`, `marcar Joana 11988887777`. Para testar a pesquisa, troque para uma
paciente cadastrada (`/trocar 5511987650001`) e digite `/pesquisa`.

As páginas que existem são só as suas, de administração:

| Endereço | O que é |
|---|---|
| `http://localhost:8000/entrar` | login (senha: `troque-esta-senha`) |
| `http://localhost:8000/painel` | consultas da semana, por apelido |
| `http://localhost:8000/config` | horários, folgas, estado do sistema |

Rode os testes também: `pytest -q`. Precisam passar todos.

---

# Parte 2 — Planilhas e pesquisa, ainda sem Google

No `.env`:
```
PLANILHAS_MODO=local
```

Reinicie o `uvicorn`. A cada 5 minutos aparecem arquivos em `dados/planilhas/`:

- `contatos - Contatos.csv` — o que você vai ver: código, apelido, caixinhas
- `pesquisa - Pacientes.csv` e `pesquisa - Respostas.csv` — o que só ela vai ver

Teste o ciclo: abra `contatos - Contatos.csv`, troque um `FALSE` por `TRUE` na
coluna "Recebe avisos", salve e espere a próxima sincronização.

No simulador, como profissional, teste `relatório Rosa` (a imagem aparece em
`outbox/`), `aviso: teste` e `pesquisa Marta sim`.

---

# Parte 3 — Servidor grátis

## 3.1 Criar a máquina

1. Crie uma conta em **cloud.oracle.com** (plano Always Free; pede cartão só
   para verificação).
2. Crie uma instância **Ubuntu** com a forma **Ampere A1** (ARM), 2 CPUs e
   12 GB de RAM — cabe no gratuito com folga.
3. Na rede da instância, libere as portas **80 e 443** (Security List →
   Ingress Rules). A 8080 e a do banco **não** precisam ser liberadas.

> **Confira antes:** a imagem da Evolution precisa ter versão para ARM
> (`linux/arm64`). Veja na página da tag `v2.3.7` no Docker Hub
> (`evoapicloud/evolution-api`). Se não tiver, use a forma AMD gratuita
> (1 GB de RAM: funciona, mas fica no limite) ou outra VPS.

## 3.2 Endereço grátis

1. Entre em **duckdns.org** com sua conta Google.
2. Crie um subdomínio, por exemplo `agenda-fulana`, e aponte para o IP público
   da instância.
3. O endereço do sistema será `https://agenda-fulana.duckdns.org`.

## 3.3 Instalar e subir

No servidor (por SSH):

```
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker $USER   # saia e entre de novo no SSH
git clone https://github.com/SEU-USUARIO/agenda-acolher.git
cd agenda-acolher
cp .env.example .env
```

Gere os segredos (rode cada linha e cole o resultado no `.env`):

```
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(32))"   # WEBHOOK_SEGREDO
python3 -c "import secrets; print(secrets.token_hex(32))"       # EVOLUTION_API_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # POSTGRES_PASSWORD
```

Para a `DADOS_CHAVE` (cifra das respostas), depois que o sistema subir:
```
docker compose run --rm app python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```
**Guarde uma cópia da `DADOS_CHAVE` fora do servidor** (num gerenciador de
senhas). Se perder, as respostas da pesquisa ficam ilegíveis.

Preencha também:
```
BASE_URL=https://agenda-fulana.duckdns.org
DOMINIO=agenda-fulana.duckdns.org
ADMIN_SENHA=uma-senha-forte-sua
WHATSAPP_MODO=evolution
TELEFONE_PROFISSIONAL=55DDDnumerodela
TELEFONE_ASSISTENTE=55DDDnumerodochipnovo
```

E suba:
```
docker compose up -d
docker compose logs -f app     # Ctrl+C para sair dos logs
```

Abra `https://agenda-fulana.duckdns.org/entrar`. O cadeado de HTTPS aparece
sozinho em um ou dois minutos. Entre e cadastre os horários reais dela em
`/config`.

---

# Parte 4 — Ligar o WhatsApp do assistente

Esta é a parte que precisa dela. Combine um horário, com ela no celular e o
chip novo em mãos. Faça por videochamada se puder.

## 4.1 Ela instala o WhatsApp Business com o chip novo

1. Se o celular dela só tem um lugar para chip, tira o chip pessoal por alguns
   minutos e coloca o novo. **O WhatsApp pessoal dela continua funcionando sem
   o chip**, pela internet.
2. Ela instala o **WhatsApp Business** (ícone com um "B") pela loja de
   aplicativos.
3. Abre, confirma o número novo e digita o código que chega por SMS.
4. Nome do perfil: algo como "Consultório Dra. Fulana".
5. Pronto. Se precisou trocar o chip, ela pode colocar o chip pessoal de volta:
   o WhatsApp Business do assistente continua funcionando pela internet.

Agora ela tem dois WhatsApps no celular: o de sempre e o Business, onde vai ver
tudo o que o assistente manda para as pacientes.

## 4.2 Você conecta o servidor com um código, sem QR code

No servidor:
```
docker compose exec app python -m scripts.conectar_whatsapp 55DDDnumerodoassistente
```

O script cria a instância, configura o webhook e mostra um **código de 8
letras**. Leia para ela:

1. No WhatsApp **Business**: três pontinhos (Android) ou Configurações (iPhone)
2. **Dispositivos conectados** → **Conectar dispositivo**
3. **Conectar com número de telefone** (embaixo da câmera do QR)
4. Ela digita o código

O script avisa "Conectado". Se o código vencer, rode de novo.

## 4.3 Ela manda um oi

Do WhatsApp **pessoal** dela, ela manda **ajuda** para o número do assistente.
A lista de comandos tem que chegar. Peça para ela **fixar** essa conversa.

## 4.4 O que pode dar errado, e o risco que você aceitou

- **O celular dela é o aparelho principal.** Se ela ficar ~14 dias sem abrir o
  WhatsApp Business, ou se o celular ficar sem internet por muito tempo, a
  conexão cai. O monitor te avisa (Parte 6). Para reconectar, rode o script de
  novo.
- **Banimento.** A Evolution API não é oficial. A Meta pode banir o número do
  assistente, e com ele o sistema para de mandar mensagens (o WhatsApp pessoal
  dela não é afetado). Para reduzir o risco: só mande para pacientes; não
  diminua `AVISO_PAUSA_MIN`; nada de mensagens promocionais. Se acontecer, as
  saídas são outro chip, ou mudar `WHATSAPP_MODO=cloudapi` (paga; ver
  `templates-whatsapp.md`).
- A Evolution API pede, na licença, uma notificação de uso aos mantenedores.
  Leia o arquivo LICENSE do projeto deles.

---

# Parte 5 — Google Planilhas

## 5.1 Conta de serviço (você faz sozinho)

1. **console.cloud.google.com** → crie um projeto ("agenda-acolher").
2. APIs e serviços → Biblioteca → ative **Google Sheets API**.
3. APIs e serviços → Credenciais → Criar credenciais → **Conta de serviço**.
   Não precisa dar nenhum papel.
4. Abra a conta criada → Chaves → Adicionar chave → JSON. Baixa um arquivo.
5. Envie o arquivo para o servidor como `dados/credenciais-google.json`.
6. Anote o e-mail da conta de serviço (termina em `iam.gserviceaccount.com`).

## 5.2 Planilha de contatos (na sua conta)

1. Crie uma planilha em branco no seu Google Drive: "Agenda — Contatos".
2. Compartilhar → cole o e-mail da conta de serviço → **Editor**.
3. Copie o ID (o trecho da URL entre `/d/` e `/edit`) para
   `PLANILHA_CONTATOS_ID`.

## 5.3 Planilha da pesquisa (na conta dela)

Esta é a que tem nomes reais e respostas. Ela fica **na conta Google dela** e é
compartilhada **só com a conta de serviço** — você não precisa estar na lista.

Na ligação com ela (ou com o acesso que ela te der, só durante a instalação):

1. No Google Drive dela, crie uma planilha em branco: "Agenda — Pesquisa".
2. Compartilhar → e-mail da conta de serviço → **Editor**.
3. Copie o ID para `PLANILHA_PESQUISA_ID`.
4. Saia da conta dela.

A planilha ainda está vazia nesse momento: você não vê dado nenhum.

## 5.4 Ligar

No `.env`:
```
PLANILHAS_MODO=google
```
`docker compose up -d` de novo. Em até 5 minutos as abas aparecem, com as
caixinhas e a lista de frequências já formatadas.

---

# Parte 6 — Alertas no seu Telegram

Se o WhatsApp do assistente cair, um alerta pelo próprio WhatsApp não chega.
Por isso o canal recomendado é o Telegram.

1. No Telegram, fale com **@BotFather** → `/newbot` → escolha um nome. Ele te
   dá um **token**.
2. Mande qualquer mensagem para o seu bot novo.
3. Abra `https://api.telegram.org/botSEU_TOKEN/getUpdates` no navegador e ache
   `"chat":{"id": NUMERO`.
4. No `.env`: `TELEGRAM_BOT_TOKEN=...` e `TELEGRAM_CHAT_ID=NUMERO`.

O monitor checa a cada 30 minutos: sistema, banco, horários livres, conexão do
WhatsApp e planilhas. Só avisa quando algo quebra e quando volta.

Para vigiar o servidor de fora (caso ele inteiro caia), cadastre
`https://seu-endereco/saude` no **UptimeRobot** (grátis).

---

# Parte 7 — Apresentar para ela

Imprima o [guia-para-ela.md](guia-para-ela.md). Numa ligação, peça para ela
testar: **agenda**, **pacientes** e um **marcar** com o seu próprio número —
assim você recebe os horários como uma paciente receberia.

Enquanto o sistema não estiver redondo por uma ou duas semanas, ela continua
marcando pelo WhatsApp dela como sempre. O assistente é um caminho a mais, não o único.

---

# Se der problema

| Sintoma | O que é |
|---|---|
| `No module named app` | terminal fora da pasta do projeto |
| `No module named fastapi` | ambiente virtual não ativado (`activate`) |
| Assistente diz que não há horários | sem janelas em `/config`, ou todas antes da antecedência mínima |
| Ela ou a paciente escreve e nada volta | WhatsApp desconectado (`/config` mostra), ou `TELEFONE_PROFISSIONAL` errado |
| Webhook 404 nos logs | `WEBHOOK_SEGREDO` mudou depois de rodar o script de conexão; rode de novo |
| Planilha não atualiza | e-mail da conta de serviço não está como Editor, ou ID errado |
| Erro ao ler respostas | `DADOS_CHAVE` diferente da usada para gravar |
| Mensagem não chegou | `/config` → "Últimas mensagens" mostra as falhas em vermelho |

Antes de abrir o código: `pytest -q`. Se os testes passam, o problema é de
configuração.

## Banco criado por uma versão antiga

Esta versão adicionou colunas. Se você testou uma versão anterior, apague o
`agenda.db` local e rode `python -m scripts.semear` de novo.
