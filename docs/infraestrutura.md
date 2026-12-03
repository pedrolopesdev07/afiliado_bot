# Hospedagem e alternância do OfertaBot

O painel e a API têm um endereço estável. As máquinas alternam o processamento periódico de ofertas e, quando configuradas com origens HTTPS individuais, as requisições da API de negócio. O controlador, o PostgreSQL, o broker e a ponte WhatsApp precisam continuar acessíveis durante a troca. Se a Oracle hospedar esses componentes, deixe a energia da Oracle em gerenciamento manual. Uma falha desse núcleo interrompe o serviço mesmo com um agente InstaBox disponível.

```mermaid
flowchart LR
    Celular --> HTTPS[Caddy e Next.js] --> API[FastAPI]
    API --> DB[(PostgreSQL)]
    Controlador --> DB
    Controlador --> Provedores[APIs de máquinas existentes]
    Oracle[Agente Oracle] --> DB
    InstaBox[Agente InstaBox] --> DB
    Oracle --> Ponte[Ponte WhatsApp única]
    InstaBox --> Ponte
    Ponte --> DB
    API --> Redis
```

## No computador

No PowerShell, execute `./scripts/start-mobile.ps1` na raiz. O script identifica a interface privada com gateway, recria os serviços web e mostra o endereço para abrir no celular conectado à mesma rede. A porta 8000 continua restrita ao computador. O endereço HTTP local deve ser usado em rede de confiança. Se o celular não conectar, confira se a rede de convidados isola os aparelhos e se o Firewall do Windows permite TCP 3000 da sub-rede local no perfil Privado.

## Serviços permanentes

Use um PostgreSQL externo com TLS e backup, e Redis com TLS entre hosts. Redis precisa aceitar o protocolo usado pelo Celery. Faça backup do banco e dos arquivos cifrados do volume da ponte antes de qualquer migração de produção. Aplique Alembic na cópia restaurada e confira contagens de contas, ofertas, filas e tentativas. O Compose de nuvem aponta para serviços fornecidos pelo operador e não transfere o banco do PC.

O arquivo supabase-ca.crt do backend é usado na conexão TLS em modo produção. Para outro provedor PostgreSQL, inclua a CA correspondente nesse arquivo antes do build.

A máquina gratuita criada nesta configuração chama-se ofertabot-reserva e tem ID m_agrcsp6sdhz2erkncsozabnk3i. Ela foi parada após a verificação. A chave de agente autorizada vence em 6 de dezembro de 2026 e precisará ser renovada no controlador para continuar gerenciando a máquina.

Aplique as mesmas imagens por versão ou digest em todos os hosts. Na raiz, os comandos abaixo produzem imagens para a arquitetura do host. Para imagens multiplataforma, use buildx com `--platform linux/amd64,linux/arm64` e um registro seu. O teste local foi em AMD64. A ponte usa Baileys e dependências nativas cuja execução em ARM64 ainda precisa de validação.

```sh
docker build -t ofertabot-api:infra1 backend
docker build --build-arg API_ORIGIN=http://backend:8000 -t ofertabot-web:infra1 frontend
docker build -t ofertabot-bridge:infra1 whatsapp-bridge
docker build -f backend/Dockerfile.controller --build-arg APP_IMAGE=ofertabot-api:infra1 -t ofertabot-control:infra1 backend
```

Defina no ambiente do Compose `APP_IMAGE`, `WEB_IMAGE`, `BRIDGE_IMAGE` e `CONTROL_IMAGE` com essas imagens. Aponte `PANEL_DOMAIN` e `BRIDGE_DOMAIN` para o gateway, com DNS e portas 80 e 443 disponíveis. Caddy obtém os certificados. O domínio da ponte exige o token mesmo para o health check. Restrinja o acesso à rede dos agentes quando possível.

| Arquivo privado | Configuração |
| --- | --- |
| backend/.env.cloud no núcleo | Parta de backend/.env.example. Use APP_ENV=production, FRONTEND_URL com o endereço público HTTPS exato, DATABASE_URL do banco, REDIS_URL do broker, credenciais de proprietário, TOTP, chave Fernet, token e URL da ponte. |
| backend/.env.cloud em cada agente | Mesma configuração funcional, INFRA_NODE igual ao identificador cadastrado, INFRA_API_ORIGIN com o domínio HTTPS do painel e WHATSAPP_BRIDGE_URL com a origem HTTPS da ponte. |
| whatsapp-bridge/.env.cloud | WHATSAPP_BRIDGE_TOKEN, WHATSAPP_SESSION_ENCRYPTION_KEY e WHATSAPP_DATABASE_URL. Use uma conexão PostgreSQL direta com TLS verificado, por exemplo com sslmode=verify-full, e uma role com USAGE no schema ofertabot_infra e SELECT, INSERT, UPDATE na tabela bridge_store. |
| deploy/.env.controller | Configurações do runtime Python em produção e do PostgreSQL. Coloque somente neste host as credenciais de gerência de máquinas. |

A ponte em modo PostgreSQL mantém o bloqueio de sessão em uma conexão direta. Ao iniciar, importa os arquivos cifrados com a chave existente, preserva registros que já existem no banco e só então abre as conexões. Uma segunda ponte com o mesmo banco recusa a inicialização. Pare a ponte antiga antes de copiar seu volume e iniciar a substituta. Uma ponte antiga em modo de arquivo desconhece o bloqueio do banco.

No host permanente, depois de disponibilizar o banco e o broker:

```sh
docker compose -f compose.cloud.yaml --profile core run --rm --no-deps backend alembic upgrade head
docker compose -f compose.cloud.yaml --profile core up -d
```

No host do controlador e em cada máquina de trabalho, respectivamente:

```sh
docker compose -f compose.cloud.yaml --profile control up -d
docker compose -f compose.cloud.yaml --profile node up -d
```

## Operação

1. Desligue os workers e Beats antigos antes do primeiro cadastro. Na versão nova, o primeiro cadastro desativa a execução dos ticks pelo worker Celery legado. Instalações sem servidores cadastrados continuam com o fluxo anterior.
2. Em **Infraestrutura**, cadastre os agentes com seus identificadores e prioridades. Um valor menor tem preferência. Habilite cada agente que pode assumir. Verifique os sinais no painel e ative a operação automática.
3. O horário padrão é 08h–22h em America/Fortaleza, todos os dias. Use os mesmos INFRA_TIMEZONE, INFRA_START, INFRA_END e INFRA_DAYS no controlador e nos agentes. Os dias vão de 0 (segunda) a 6 (domingo). INFRA_24H=1 habilita o dia inteiro. INFRA_RUN_DEADLINE aceita ISO 8601 com fuso para definir o término conhecido de um agente.
4. Para trocar a preferência, ajuste a prioridade de um agente pronto. A manutenção impede novos ticks. As tarefas em curso terminam sob o bloqueio do banco. As reservas são feitas uma vez por tarefa e minuto antes de chamar serviços externos. Em caso de queda no meio de um envio, confira as tentativas incertas antes de qualquer reenvio manual.
5. Para retirar um agente, desabilite-o no painel, aguarde a troca ou suspensão e pare o serviço com `docker compose -f compose.cloud.yaml stop agent`. O tempo de graça é de cinco minutos. Uma interrupção de rede durante um envio ainda pode deixar o resultado incerto.

## Provedores e custos

- **Oracle.** Cadastre o agente com provedor oracle e prioridade 1. Para consultar a máquina no controlador, use a imagem com SDK OCI, monte a configuração e a chave em /home/ofertabot/.oci com acesso de leitura ao UID 10001 e configure ORACLE_NODE e OCI_INSTANCE_ID. ORACLE_MANAGE_POWER=1 autoriza o desligamento suave de uma máquina dedicada após o expediente. O início fica no console, pois a identificação do shape sozinha não comprova a gratuidade de toda a conta. [Oracle Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
- **InstaBox.** Use instabox como provedor e prioridade 2. Configure INSTABOX_NODE, INSTABOX_MACHINE_ID e INSTABOX_API_KEY no controlador. A chave requer machines:read para observar e machines:write para comandos de energia. INSTABOX_MANAGE_POWER=1 autoriza uma partida por dia quando falta agente ativo, após confirmação do campo free e do fim do cooldown. A seleção exige observação recente e mais de cinco minutos até o limite daquela execução. Evite sondar a porta pública de uma máquina suspensa. [Máquinas e limites](https://instabox.sh/docs/limits.md)
- **Google e outros servidores.** Podem participar como agentes previamente iniciados. O ciclo de energia é manual. Valide o custo do endereço IPv4, do disco e da transferência. [Preços de rede do Google](https://cloud.google.com/vpc/network-pricing)
- **Render e Vercel.** O primeiro suspende o serviço gratuito ocioso. O Hobby da Vercel é para uso pessoal não comercial. O Compose já serve o painel no núcleo. [Render](https://render.com/docs/free) e [Vercel](https://vercel.com/docs/plans/hobby)

INFRA_ALERT_WEBHOOK aceita um destino HTTPS para avisos de falta de agentes. As tentativas usam o mesmo event_id para deduplicação no destino. O limite mensal e a margem no painel contabilizam minutos autorizados para trabalho, por mês UTC. O provedor pode cobrar também o tempo ocioso.

O painel apresenta a situação do agente, o sinal do controlador, a última leitura da nuvem, o disco, a carga e a RAM observados. As métricas do Linux refletem a visão do contêiner. O consumo faturado de toda a conta, o histórico de custos e o failover do próprio núcleo web ainda dependem de integração separada. O plano gratuito de uma máquina não cobre necessariamente domínio, IPv4, banco, broker, armazenamento ou tráfego.

## Verificação

`/health` indica processo ativo. `/ready` consulta banco e broker com timeout. `/metrics` exige sessão do proprietário e informa filas por canal e estado. Para testar o controlador, rode `python -m pytest tests/test_infrastructure.py` no backend. A integração PostgreSQL usa um banco descartável recém-migrado com nome iniciado por infra_test_, DATABASE_URL apontando para ele e INFRA_TEST_DATABASE=1. Execute `python -m pytest tests/test_infra_postgres.py`. Esse teste troca dois agentes durante uma publicação simulada e verifica a reserva do minuto, a perda de heartbeat e a suspensão sem candidato.



## Endereço estável da API

No núcleo, o Caddy encaminha /api/v1 para o serviço routing. Por padrão ele usa o backend do núcleo. Para rotear ofertas e publicações para o líder, configure no backend/.env.cloud do núcleo INFRA_API_ORIGINS como um objeto JSON, por exemplo {"principal":"https://api-principal.example.org","reserva":"https://api-reserva.example.org"}. Os nomes devem coincidir com os do painel. Cada nó expõe node-api na porta local 8080. Aponte uma origem HTTPS privada ou um proxy TLS do host para essa porta. Configure INFRA_API_ORIGIN=http://node-api:8000 no agente para verificar o próprio backend e teste cada rota HTTPS antes de habilitar o nó. Com o roteamento dinâmico habilitado, a falta de líder retorna 503 para o negócio. O login e a infraestrutura continuam no núcleo. Cada requisição usa uma origem fixa até terminar, inclusive durante uma troca. Uma escrita com resultado incerto requer consulta ao histórico.
