import base64
import io
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Dict

import pyotp
import qrcode
from dotenv import load_dotenv
from flask import Flask, jsonify, request
from flask import render_template
from werkzeug.security import check_password_hash, generate_password_hash


load_dotenv()


@dataclass
class User:
    username: str
    password_hash: str
    mfa_secret: str | None = None
    mfa_enabled: bool = False
    failed_otp_attempts: int = 0
    locked_until: float | None = None


@dataclass
class Challenge:
    username: str
    created_at: float = field(default_factory=time.time)


app = Flask(__name__, template_folder="templates")

ISSUER_NAME = os.getenv("MFA_ISSUER_NAME", "Python MFA Demo")
ACCESS_TOKEN_TTL_SECONDS = int(os.getenv("ACCESS_TOKEN_TTL_SECONDS", "3600"))
MAX_OTP_ATTEMPTS = int(os.getenv("MAX_OTP_ATTEMPTS", "5"))
LOCKOUT_SECONDS = int(os.getenv("LOCKOUT_SECONDS", "300"))
OTP_VALID_WINDOW = int(os.getenv("OTP_VALID_WINDOW", "1"))

users: Dict[str, User] = {}
pending_challenges: Dict[str, Challenge] = {}


def build_response(message: str, **extra):
    payload = {"message": message}
    payload.update(extra)
    return jsonify(payload)


def generate_qr_code_base64(uri: str) -> str:
    image = qrcode.make(uri)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode("utf-8")


def is_locked(user: User) -> bool:
    return bool(user.locked_until and user.locked_until > time.time())


def reset_otp_failures(user: User) -> None:
    user.failed_otp_attempts = 0
    user.locked_until = None


def register_failed_otp_attempt(user: User) -> None:
    user.failed_otp_attempts += 1
    if user.failed_otp_attempts >= MAX_OTP_ATTEMPTS:
        user.locked_until = time.time() + LOCKOUT_SECONDS


def issue_access_token(username: str) -> str:
    # Demo token only; in production use JWT or a server-side session.
    return secrets.token_urlsafe(32)


@app.get("/")
def index():
    return render_template(
        "index.html",
        public_origin=request.host_url.rstrip("/"),
        service_name=os.getenv("RENDER_SERVICE_NAME", "python-mfa-demo"),
    )


@app.get("/health")
def health_check():
    return build_response("API operacional", status="ok")


@app.post("/register")
def register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""

    if not username or not password:
        return build_response("username e password sao obrigatorios"), 400

    if username in users:
        return build_response("Usuario ja existe"), 409

    users[username] = User(
        username=username,
        password_hash=generate_password_hash(password),
    )

    return build_response(
        "Usuario criado com sucesso",
        username=username,
        next_step="Inicie o cadastro do MFA em /mfa/setup/initiate",
    ), 201


@app.post("/mfa/setup/initiate")
def initiate_mfa_setup():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""

    user = users.get(username)
    if not user or not check_password_hash(user.password_hash, password):
        return build_response("Credenciais invalidas"), 401

    if user.mfa_enabled:
        return build_response("MFA ja esta habilitado para este usuario"), 409

    secret = pyotp.random_base32()
    user.mfa_secret = secret

    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(name=username, issuer_name=ISSUER_NAME)
    qr_code_base64 = generate_qr_code_base64(provisioning_uri)

    return build_response(
        "Cadastro MFA iniciado",
        secret=secret,
        provisioning_uri=provisioning_uri,
        qr_code_base64=qr_code_base64,
        next_step="Leia o QR Code no autenticador e valide um codigo em /mfa/setup/verify",
    )


@app.post("/mfa/setup/verify")
def verify_mfa_setup():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    otp_code = (data.get("otp_code") or "").strip()

    user = users.get(username)
    if not user or not user.mfa_secret:
        return build_response("Usuario sem MFA pendente de ativacao"), 404

    if is_locked(user):
        return build_response("Usuario temporariamente bloqueado por tentativas invalidas"), 423

    totp = pyotp.TOTP(user.mfa_secret)
    if not totp.verify(otp_code, valid_window=OTP_VALID_WINDOW):
        register_failed_otp_attempt(user)
        return build_response(
            "Codigo OTP invalido",
            failed_attempts=user.failed_otp_attempts,
            max_attempts=MAX_OTP_ATTEMPTS,
        ), 401

    user.mfa_enabled = True
    reset_otp_failures(user)

    return build_response("MFA habilitado com sucesso", username=username)


@app.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""

    user = users.get(username)
    if not user or not check_password_hash(user.password_hash, password):
        return build_response("Credenciais invalidas"), 401

    if not user.mfa_enabled:
        return build_response(
            "Usuario autenticado por senha, mas MFA ainda nao foi ativado",
            mfa_enabled=False,
            next_step="Configure o MFA em /mfa/setup/initiate",
        ), 200

    challenge_id = secrets.token_urlsafe(24)
    pending_challenges[challenge_id] = Challenge(username=username)

    return build_response(
        "Senha validada. MFA obrigatorio para concluir o login",
        mfa_required=True,
        challenge_id=challenge_id,
        next_step="Envie challenge_id e otp_code para /login/mfa",
    )


@app.post("/login/mfa")
def login_mfa():
    data = request.get_json(silent=True) or {}
    challenge_id = data.get("challenge_id") or ""
    otp_code = (data.get("otp_code") or "").strip()

    challenge = pending_challenges.get(challenge_id)
    if not challenge:
        return build_response("challenge_id invalido ou expirado"), 401

    if time.time() - challenge.created_at > 300:
        pending_challenges.pop(challenge_id, None)
        return build_response("challenge_id expirado"), 401

    user = users.get(challenge.username)
    if not user or not user.mfa_secret or not user.mfa_enabled:
        pending_challenges.pop(challenge_id, None)
        return build_response("Usuario sem MFA ativo"), 401

    if is_locked(user):
        return build_response("Usuario temporariamente bloqueado por tentativas invalidas"), 423

    totp = pyotp.TOTP(user.mfa_secret)
    if not totp.verify(otp_code, valid_window=OTP_VALID_WINDOW):
        register_failed_otp_attempt(user)
        return build_response(
            "Codigo OTP invalido",
            failed_attempts=user.failed_otp_attempts,
            max_attempts=MAX_OTP_ATTEMPTS,
        ), 401

    pending_challenges.pop(challenge_id, None)
    reset_otp_failures(user)
    access_token = issue_access_token(user.username)

    return build_response(
        "Login concluido com MFA",
        access_token=access_token,
        token_type="Bearer",
        expires_in=ACCESS_TOKEN_TTL_SECONDS,
        username=user.username,
    )


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=True)
