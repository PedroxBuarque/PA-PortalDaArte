# Portal da Arte

Plataforma que conecta pessoas a artistas (músicos, bandas, fotógrafos, artistas visuais e outros). Visitantes descobrem artistas sem precisar de conta; quem entra pode favoritar, conversar, solicitar orçamentos, contratar e pagar.

## Visão geral

| Camada | Tecnologia | Pasta |
| --- | --- | --- |
| Aplicativo (web, Android e iOS) | React Native + Expo Router (TypeScript) | `PA-PortalDaArte/` |
| API | Python + FastAPI | `python-api/` |
| Banco de dados | MySQL (`portal_da_arte`) | `BancoDeDados/` |

Principais funções: Descobrir artistas com filtros e pesquisa em tempo real, perfil do artista (categorias, serviços, preços, portfólio), favoritos, carrinho com pagamento único (Asaas), mensagens com solicitação de contratação, painel administrativo, recuperação de senha por e-mail e recursos de acessibilidade.

## Pré-requisitos

- Node.js (LTS) e npm
- Python 3.12 ou 3.13 (o Python 3.15 ainda é incompatível com o `mysql-connector-python`)
- MySQL 8 (o `BD.sql` também foi importado com sucesso no MariaDB 10.11)

## Variáveis de ambiente

Os arquivos `.env` nunca são versionados (estão no `.gitignore`). Copie os exemplos e preencha com os seus valores:

```bash
cp python-api/.env.example python-api/.env
cp PA-PortalDaArte/.env.example PA-PortalDaArte/.env
```

**Backend (`python-api/.env`)**

| Grupo | Variáveis |
| --- | --- |
| Banco | `DB_HOST`, `DB_USER`, `DB_PASSWORD`, `DB_NAME` |
| Autenticação | `SECRET_KEY` (use um valor longo e aleatório; é o segredo dos tokens) |
| E-mail (recuperação de senha) | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`, `SMTP_FROM_NAME`, `SMTP_SECURITY`, `SMTP_TIMEOUT_SECONDS`, `PASSWORD_RESET_URL` (URL do **frontend**) |
| Portfólio (Supabase Storage) | `SUPABASE_URL`, `SUPABASE_SECRET_KEY`, `SUPABASE_PORTFOLIO_BUCKET`, `PORTFOLIO_MAX_FILE_MB`, `SUPABASE_STORAGE_TIMEOUT_SECONDS` |
| Pagamentos (Asaas) | `ASAAS_ENV` (`sandbox` em desenvolvimento), `ASAAS_API_KEY`, `ASAAS_WEBHOOK_TOKEN`, `ASAAS_WEBHOOK_PUBLIC_URL`, `ASAAS_CHECKOUT_SUCCESS_URL`, `ASAAS_CHECKOUT_CANCEL_URL`, `ASAAS_CHECKOUT_EXPIRED_URL` |
| IA (opcional) | `AI_PROVIDER` (`desativado`, `ollama`, `gemini` ou `groq`), `OLLAMA_URL`, `OLLAMA_MODEL`, `AI_API_KEY`, `AI_MODEL` |

**Frontend (`PA-PortalDaArte/.env`)**

| Variável | Descrição |
| --- | --- |
| `EXPO_PUBLIC_API_URL` | Endereço da API. No mesmo computador: `http://localhost:8000`. No celular físico: o IP do computador na rede, por exemplo `http://192.168.0.10:8000`. |

> Variáveis `EXPO_PUBLIC_*` ficam visíveis no aplicativo. Nunca coloque chaves secretas nelas.

## Banco de dados

1. Crie o banco e as tabelas (o `BD.sql` já cria o banco `portal_da_arte`):

   ```bash
   mysql -u root -p < BancoDeDados/BD.sql
   ```

2. Aplique as migrações. As duas primeiras criam tabelas que **não** estão no `BD.sql`; as demais são idempotentes e servem para atualizar bancos que já existiam:

   ```bash
   mysql -u root -p portal_da_arte < BancoDeDados/migracao_admin_dashboard.sql         # painel ADM e visitas
   mysql -u root -p portal_da_arte < BancoDeDados/migracao_moderacao_avisos.sql        # avisos de moderação
   mysql -u root -p portal_da_arte < BancoDeDados/migracao_portfolio_supabase.sql      # portfólio com Supabase
   mysql -u root -p portal_da_arte < BancoDeDados/migracao_carrinho_checkout_asaas.sql # carrinho e checkout
   ```

   `BancoDeDados/supabase_portfolio_bucket.sql` é executado no **SQL Editor do Supabase**, não no MySQL.

3. Dados de demonstração e administrador (opcionais, só para desenvolvimento):

   ```bash
   cd python-api
   python seed_artistas_demo.py     # cria artistas de demonstração
   python criar_admin.py            # cria o administrador local (use ADMIN_EMAIL e ADMIN_PASSWORD em produção)
   ```

4. Backup e restauração:

   ```bash
   mysqldump -u root -p portal_da_arte > backup_portal_da_arte.sql
   mysql -u root -p portal_da_arte < backup_portal_da_arte.sql
   ```

   Não versione backups: eles contêm dados de usuários.

## Subir o backend

Na raiz do repositório:

```bash
python3.13 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cd python-api
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

- Status da API: <http://localhost:8000/>
- Documentação interativa (Swagger): <http://localhost:8000/docs>

Testes do backend:

```bash
cd python-api
python -m unittest discover -p "test*.py"
```

## Subir o frontend

```bash
cd PA-PortalDaArte
npm install
npx expo start            # menu do Expo (escolha web, Android ou iOS)
npx expo start --web      # navegador
```

- **Android/iOS:** abra o QR Code no aplicativo Expo Go, ou use `npm run android` / `npm run ios` com emulador.
- O aplicativo precisa alcançar a API: confira `EXPO_PUBLIC_API_URL` e reinicie o Expo depois de alterar o `.env`.
- Verificação de código: `npm run lint`.

## Estrutura do projeto

```text
PA-PortalDaArte/        # repositório
├── PA-PortalDaArte/    # aplicativo Expo (src/app = telas e rotas)
├── python-api/         # API FastAPI e scripts de apoio
├── BancoDeDados/       # BD.sql e migrações
└── requirements.txt    # dependências Python
```
