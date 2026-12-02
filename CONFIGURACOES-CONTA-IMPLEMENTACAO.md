# Configurações da conta — Portal da Arte

## O que mudou

A rota existente `/pages/configuracoes/configuracoes` foi mantida. A tela agora
possui duas abas: **Minha conta** e **Acessibilidade**. A segunda preserva as
preferências que já existiam; a primeira reutiliza os cartões, cores e
componentes visuais existentes para oferecer edição de dados da conta.

Na aba Minha conta, o usuário autenticado pode editar nome, CPF/CNPJ, telefone,
cidade e UF; alterar o e-mail de acesso confirmando a senha atual; e alterar
a senha informando a senha atual e confirmando a nova senha. A tela carrega os
dados atuais a partir da API, não de valores locais fictícios.

## API

- `GET /api/perfis/me`: agora também devolve telefone, tipo de documento, CPF
  e CNPJ para preencher o formulário autenticado.
- `PUT /api/perfis/me`: endpoint já existente para persistir dados pessoais e
  documento.
- `PUT /api/conta/email`: valida e-mail, confirma a senha atual, verifica
  unicidade e atualiza `email` e `email_normalizado` em uma transação.
- `PUT /api/conta/senha`: confirma a senha atual, valida a nova senha, grava
  o hash bcrypt e revoga sessões/tokens de redefinição anteriores. O cliente
  encerra a sessão atual e encaminha o usuário ao login.

As novas rotas exigem Bearer token válido. A troca de e-mail é imediata após
a reautenticação pela senha atual; esta versão não implementa um fluxo de
confirmação do novo endereço por e-mail. A troca de senha requer pelo menos
8 caracteres, máximo de 72 bytes UTF-8 e não aceita senha composta apenas
por espaços.

## Banco de dados

Não é necessária migração: são reutilizadas as tabelas e colunas atuais
`usuarios`, `perfis`, `sessoes` e `tokens_usuario`, conforme o schema fornecido.

## Como testar

1. Inicie o MySQL e a API com o arquivo `python-api/.env` configurado.
2. Inicie o Expo dentro de `PA-PortalDaArte` (`npm install` e `npx expo start`).
3. Entre com uma conta válida e abra **Configurações → Minha conta**.
4. Altere dados pessoais e confirme se permanecem após recarregar a tela.
5. Teste um e-mail disponível com a senha atual; confirme o novo endereço na
   tela e faça login usando-o. Teste também senha incorreta e e-mail duplicado.
6. Altere a senha com a credencial atual e valide que a sessão é encerrada;
   entre novamente com a nova senha e confirme que a antiga não autentica.
7. Abra **Configurações → Acessibilidade** e confirme fonte, contraste,
   espaçamento e restauração do padrão.

## Segurança e pacote

Os arquivos `.env` reais foram omitidos do pacote distribuído. Crie os arquivos
locais a partir dos respectivos `.env.example` e insira as credenciais do
ambiente de implantação. Nunca publique esses arquivos.
