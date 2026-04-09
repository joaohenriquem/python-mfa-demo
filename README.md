# Integracao MFA com Python

Este projeto entrega uma implementacao de referencia para MFA (Multi-Factor Authentication) usando Python, Flask e TOTP. O fluxo foi pensado para ser didatico, mas suficientemente proximo de uma integracao real para servir como base de API interna, PoC ou acelerador de projeto.

## Objetivo

Implementar um segundo fator baseado em aplicativo autenticador, como Google Authenticator, Microsoft Authenticator, Authy ou 1Password.

Neste modelo, o usuario:

1. Cria a conta com usuario e senha.
2. Inicia o cadastro do MFA.
3. Escaneia o QR Code no aplicativo autenticador.
4. Informa um codigo TOTP para comprovar que o fator foi cadastrado corretamente.
5. Nos proximos logins, primeiro valida usuario e senha.
6. Depois valida o codigo temporario do autenticador.
7. So entao recebe acesso completo.

## O que este projeto implementa

- API Flask simples para demonstrar o fluxo.
- Geracao de segredo TOTP por usuario.
- Criacao de `provisioning_uri` compativel com apps autenticadores.
- Geracao de QR Code em Base64 para facilitar integracao com frontend.
- Validacao do OTP no cadastro e no login.
- Desafio temporario (`challenge_id`) entre a etapa senha e a etapa MFA.
- Contagem de tentativas invalidas e bloqueio temporario.

## Arquitetura resumida

O arquivo principal e [app.py](/c:/Dev/python_MFA/app.py).

Elementos centrais:

- `User`: representa o usuario, hash da senha, segredo MFA e controles de bloqueio.
- `Challenge`: representa o desafio temporario criado apos validar usuario e senha.
- `users`: armazenamento em memoria dos usuarios.
- `pending_challenges`: armazenamento em memoria dos desafios de login.

Importante: o armazenamento em memoria e apenas para demonstracao. Em producao, persistimos em banco de dados e usamos um token de sessao seguro ou JWT.

## Como o TOTP funciona

TOTP significa Time-Based One-Time Password.

Em alto nivel:

1. O servidor gera um segredo compartilhado.
2. Esse segredo e registrado no app autenticador do usuario.
3. Servidor e autenticador usam o mesmo segredo e o horario atual para calcular um codigo numerico temporario.
4. Normalmente o codigo muda a cada 30 segundos.
5. Se o codigo informado pelo usuario bater com o calculado pelo servidor dentro da janela aceita, o fator e validado.

O servidor nunca precisa pedir o codigo ao provedor externo. Ele mesmo valida localmente porque conhece o segredo.

## Fluxo completo passo a passo

### 1. Cadastro do usuario

Endpoint:

`POST /register`

Exemplo de payload:

```json
{
  "username": "joao",
  "password": "MinhaSenhaForte123!"
}
```

O que acontece internamente:

1. A API recebe `username` e `password`.
2. A senha nao e armazenada em texto puro.
3. O projeto usa `generate_password_hash` do Werkzeug para salvar o hash.
4. O usuario e criado inicialmente sem MFA ativo.

Resposta esperada:

```json
{
  "message": "Usuario criado com sucesso",
  "next_step": "Inicie o cadastro do MFA em /mfa/setup/initiate",
  "username": "joao"
}
```

### 2. Inicio do cadastro do MFA

Endpoint:

`POST /mfa/setup/initiate`

Exemplo de payload:

```json
{
  "username": "joao",
  "password": "MinhaSenhaForte123!"
}
```

O que acontece internamente:

1. A API revalida usuario e senha antes de permitir o cadastro do fator.
2. Se o usuario ainda nao tiver MFA ativo, o servidor gera um segredo com `pyotp.random_base32()`.
3. Esse segredo e salvo temporariamente no usuario.
4. A API monta uma `provisioning_uri` no formato `otpauth://...`.
5. Essa URI pode ser lida diretamente por apps autenticadores.
6. A API tambem transforma a URI em um QR Code codificado em Base64.

Campos retornados:

- `secret`: o segredo TOTP. Em producao, evite expor isso ao frontend alem do estritamente necessario.
- `provisioning_uri`: URI padrao para cadastro do autenticador.
- `qr_code_base64`: imagem PNG em Base64.

Resposta esperada:

```json
{
  "message": "Cadastro MFA iniciado",
  "secret": "BASE32SECRET...",
  "provisioning_uri": "otpauth://totp/...",
  "qr_code_base64": "iVBORw0KGgoAAAANSUhEUgAA...",
  "next_step": "Leia o QR Code no autenticador e valide um codigo em /mfa/setup/verify"
}
```

### 3. Leitura do QR Code no aplicativo autenticador

Nesse momento, o frontend normalmente:

1. Renderiza a imagem Base64 como QR Code.
2. Exibe instrucoes para o usuario abrir o app autenticador.
3. O usuario escaneia o QR Code.
4. O app autenticador passa a gerar codigos temporarios de 6 digitos.

Se nao houver QR Code, a maioria dos autenticadores tambem aceita cadastro manual por chave secreta.

### 4. Confirmacao do cadastro do fator

Endpoint:

`POST /mfa/setup/verify`

Exemplo de payload:

```json
{
  "username": "joao",
  "otp_code": "123456"
}
```

O que acontece internamente:

1. A API recupera o segredo MFA armazenado para o usuario.
2. Cria uma instancia `pyotp.TOTP`.
3. Executa `verify()` usando o codigo digitado.
4. O parametro `OTP_VALID_WINDOW` permite tolerancia de janela para pequenas diferencas de relogio.
5. Se o codigo for valido, `mfa_enabled = True`.
6. Se for invalido, a tentativa falha e o contador de erros aumenta.

Por que esta etapa e importante:

- Ela garante que o usuario realmente cadastrou o app autenticador correto.
- Evita habilitar um fator que nunca foi confirmado.

### 5. Login com usuario e senha

Endpoint:

`POST /login`

Exemplo de payload:

```json
{
  "username": "joao",
  "password": "MinhaSenhaForte123!"
}
```

O que acontece internamente:

1. A API valida usuario e senha.
2. Se o usuario nao ativou MFA, a resposta avisa que ainda falta configurar o segundo fator.
3. Se o usuario ativou MFA, o login nao e concluido ainda.
4. A API cria um `challenge_id` temporario.
5. Esse `challenge_id` representa o estado intermediario: senha valida, aguardando MFA.

Resposta esperada para usuario com MFA ativo:

```json
{
  "message": "Senha validada. MFA obrigatorio para concluir o login",
  "mfa_required": true,
  "challenge_id": "abc123...",
  "next_step": "Envie challenge_id e otp_code para /login/mfa"
}
```

### 6. Validacao do segundo fator no login

Endpoint:

`POST /login/mfa`

Exemplo de payload:

```json
{
  "challenge_id": "abc123...",
  "otp_code": "654321"
}
```

O que acontece internamente:

1. A API localiza o `challenge_id`.
2. Verifica se ele ainda esta dentro do tempo de validade.
3. Recupera o usuario dono daquele desafio.
4. Recalcula o TOTP esperado com base no segredo MFA salvo.
5. Compara o codigo recebido com o codigo esperado.
6. Se estiver correto, remove o desafio pendente.
7. A API devolve um `access_token` de exemplo.

Importante:

- Neste projeto, o `access_token` e apenas demonstrativo.
- Em producao, use JWT assinado, sessao de servidor, cookie `HttpOnly` ou outro mecanismo padronizado pela sua arquitetura.

## Endpoints disponiveis

### `GET /health`

Retorna estado basico da API.

### `POST /register`

Cria usuario com senha.

### `POST /mfa/setup/initiate`

Gera segredo MFA, URI de provisionamento e QR Code.

### `POST /mfa/setup/verify`

Valida um codigo TOTP e ativa o MFA para o usuario.

### `POST /login`

Valida senha e devolve um `challenge_id` quando MFA estiver habilitado.

### `POST /login/mfa`

Valida o segundo fator e conclui a autenticacao.

## Como executar localmente

### 1. Criar ambiente virtual

No Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

### 2. Instalar dependencias

```powershell
pip install -r requirements.txt
```

### 3. Configurar variaveis de ambiente

Copie o arquivo `.env.example` para `.env` e ajuste se necessario.

Exemplo:

```env
PORT=5000
MFA_ISSUER_NAME=Python MFA Demo
ACCESS_TOKEN_TTL_SECONDS=3600
MAX_OTP_ATTEMPTS=5
LOCKOUT_SECONDS=300
OTP_VALID_WINDOW=1
```

### 4. Subir a API

```powershell
python app.py
```

API disponivel em:

`http://localhost:5000`

## Como publicar no Render

Este repositorio ja inclui o arquivo [render.yaml](/c:/Dev/python-mfa-demo/render.yaml) com a configuracao do servico.

Pontos importantes:

1. Crie o servico como `Web Service`, nao como `Static Site`.
2. Garanta que o deploy esta usando a branch `main` deste repositorio.
3. O comando de start deve subir o Flask com Gunicorn usando a porta do Render.
4. A verificacao de saude deve responder em `GET /health`.

Se o deploy concluir e a URL publica ainda mostrar apenas `Not Found`, isso normalmente indica um destes cenarios:

- o Render publicou um commit antigo que ainda nao tinha a rota `/`
- o servico criado no painel nao esta ligado a este repositorio
- o tipo de servico foi criado incorretamente como site estatico

Depois do deploy, valide estas URLs:

- `/`
- `/health`

## Como testar com curl

### Criar usuario

```powershell
curl -Method POST http://localhost:5000/register `
  -ContentType "application/json" `
  -Body '{"username":"joao","password":"MinhaSenhaForte123!"}'
```

### Iniciar setup MFA

```powershell
curl -Method POST http://localhost:5000/mfa/setup/initiate `
  -ContentType "application/json" `
  -Body '{"username":"joao","password":"MinhaSenhaForte123!"}'
```

### Confirmar MFA

Substitua `123456` por um codigo real gerado no app autenticador:

```powershell
curl -Method POST http://localhost:5000/mfa/setup/verify `
  -ContentType "application/json" `
  -Body '{"username":"joao","otp_code":"123456"}'
```

### Iniciar login

```powershell
curl -Method POST http://localhost:5000/login `
  -ContentType "application/json" `
  -Body '{"username":"joao","password":"MinhaSenhaForte123!"}'
```

### Concluir login com MFA

Substitua `SEU_CHALLENGE` e `654321` pelos valores corretos:

```powershell
curl -Method POST http://localhost:5000/login/mfa `
  -ContentType "application/json" `
  -Body '{"challenge_id":"SEU_CHALLENGE","otp_code":"654321"}'
```

## Boas praticas para producao

Para transformar este exemplo em integracao de nivel corporativo, recomendo:

1. Persistir usuarios e segredos MFA em banco de dados.
2. Criptografar o segredo MFA em repouso com chave protegida em cofre de segredos.
3. Trocar o armazenamento em memoria por Redis, banco ou outro store confiavel.
4. Implementar expiracao formal dos desafios MFA.
5. Registrar auditoria de eventos de seguranca.
6. Aplicar rate limit por IP, usuario e dispositivo.
7. Exigir TLS/HTTPS em todos os ambientes.
8. Criar fluxo de recuperacao de conta com codigos de backup.
9. Permitir revogacao e recadastro do fator.
10. Integrar o resultado final com JWT ou sessao segura.
11. Sincronizar horario dos servidores via NTP.
12. Considerar WebAuthn/FIDO2 para cenarios de seguranca mais alta.

## Cuidados importantes de seguranca

- Nunca armazene senha em texto puro.
- Nunca exponha o segredo MFA em logs.
- Evite retornar detalhes excessivos em mensagens de erro.
- Proteja contra brute force no login e no MFA.
- Adote observabilidade para tentativas suspeitas.
- Mantenha a janela de tolerancia pequena para o TOTP.

## Como adaptar para seu sistema real

Em uma aplicacao existente, a regra normalmente fica assim:

1. Seu backend atual continua autenticando usuario e senha.
2. Se o usuario tiver MFA ativo, voce nao emite token final ainda.
3. Em vez disso, grava um estado temporario de pre-autenticacao.
4. O frontend redireciona o usuario para a tela de codigo MFA.
5. O backend valida o TOTP.
6. So depois disso emite o token definitivo ou cria a sessao autenticada.

Esse desacoplamento e o ponto principal da integracao: senha valida nao significa sessao finalizada enquanto o segundo fator nao for confirmado.

## Limites desta implementacao

Este projeto foi propositalmente mantido simples para facilitar entendimento.

Limitacoes:

- usuarios em memoria
- desafios em memoria
- sem banco de dados
- sem JWT real
- sem refresh token
- sem codigos de recovery
- sem interface web

Mesmo assim, o fluxo principal de MFA esta completo e pronto para evolucao.
