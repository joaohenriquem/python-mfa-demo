import pytest
from app import app, users, pending_challenges

@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client

@pytest.fixture(autouse=True)
def clear_state():
    users.clear()
    pending_challenges.clear()

def test_health_check(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json["message"] == "API operacional"
    assert response.json["status"] == "ok"

def test_register_success(client):
    response = client.post("/register", json={"username": "testuser", "password": "password123"})
    assert response.status_code == 201
    assert response.json["message"] == "Usuario criado com sucesso"
    assert response.json["username"] == "testuser"
    assert "testuser" in users

def test_register_missing_fields(client):
    response = client.post("/register", json={"username": "testuser"})
    assert response.status_code == 400
    assert response.json["message"] == "username e password sao obrigatorios"

def test_register_duplicate_user(client):
    client.post("/register", json={"username": "testuser", "password": "password123"})
    response = client.post("/register", json={"username": "testuser", "password": "password456"})
    assert response.status_code == 409
    assert response.json["message"] == "Usuario ja existe"

def test_mfa_setup_initiate_success(client):
    client.post("/register", json={"username": "mfauser", "password": "password123"})
    response = client.post("/mfa/setup/initiate", json={"username": "mfauser", "password": "password123"})

    assert response.status_code == 200
    assert response.json["message"] == "Cadastro MFA iniciado"
    assert "secret" in response.json
    assert "provisioning_uri" in response.json
    assert "qr_code_base64" in response.json
    assert users["mfauser"].mfa_secret is not None

def test_mfa_setup_initiate_invalid_credentials(client):
    response = client.post("/mfa/setup/initiate", json={"username": "nonexistent", "password": "password123"})
    assert response.status_code == 401
    assert response.json["message"] == "Credenciais invalidas"

def test_mfa_setup_initiate_already_enabled(client):
    client.post("/register", json={"username": "mfauser2", "password": "password123"})
    users["mfauser2"].mfa_enabled = True

    response = client.post("/mfa/setup/initiate", json={"username": "mfauser2", "password": "password123"})
    assert response.status_code == 409
    assert response.json["message"] == "MFA ja esta habilitado para este usuario"
