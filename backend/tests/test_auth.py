from app.core.security import decode_token


def test_register_and_login(client):
    # Register (attempting to pass role/is_admin must be ignored)
    resp = client.post("/api/v1/auth/register", json={
        "name": "Test User",
        "email": "test@safescan.com",
        "password": "password123",
        "role": "admin",
        "is_admin": True,
    })
    assert resp.status_code == 201
    data = resp.json()
    assert "access_token" in data
    assert data["user"]["role"] == "user"
    assert data["user"]["is_admin"] is False

    claims = decode_token(data["access_token"])
    assert claims["role"] == "user"
    assert claims["is_admin"] is False

    # Login
    resp2 = client.post("/api/v1/auth/login", json={
        "email": "test@safescan.com", "password": "password123"
    })
    assert resp2.status_code == 200
    login_data = resp2.json()
    assert "access_token" in login_data
    assert login_data["user"]["role"] == "user"
    assert login_data["user"]["is_admin"] is False

    # /me endpoint returns user role & is_admin
    me_resp = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {login_data['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["role"] == "user"
    assert me_resp.json()["is_admin"] is False

    # Wrong password
    resp3 = client.post("/api/v1/auth/login", json={
        "email": "test@safescan.com", "password": "wrongpassword"
    })
    assert resp3.status_code == 401


def test_admin_rbac_enforcement(client):
    # Cannot register the reserved admin email
    reg_admin = client.post("/api/v1/auth/register", json={
        "name": "Fake Admin",
        "email": "safescan@admin.com",
        "password": "password123",
    })
    assert reg_admin.status_code == 400

    # Unauthenticated request to /admin/* is rejected
    unauth_resp = client.get("/api/v1/admin/hazards")
    assert unauth_resp.status_code == 401

    # Normal user is rejected with 403 Forbidden on /admin/*
    user_reg = client.post("/api/v1/auth/register", json={
        "name": "Regular Member",
        "email": "member@safescan.com",
        "password": "password123",
    })
    assert user_reg.status_code == 201
    user_token = user_reg.json()["access_token"]
    user_headers = {"Authorization": f"Bearer {user_token}"}

    assert client.get("/api/v1/admin/hazards", headers=user_headers).status_code == 403
    assert client.delete("/api/v1/admin/hazards/nonexistent", headers=user_headers).status_code == 403

    # Configured admin account logs in and accesses /admin/*
    admin_login = client.post("/api/v1/auth/login", json={
        "email": "safescan@admin.com",
        "password": "admin123",
    })
    assert admin_login.status_code == 200
    admin_data = admin_login.json()
    assert admin_data["user"]["email"] == "safescan@admin.com"
    assert admin_data["user"]["role"] == "admin"
    assert admin_data["user"]["is_admin"] is True

    admin_claims = decode_token(admin_data["access_token"])
    assert admin_claims["role"] == "admin"
    assert admin_claims["is_admin"] is True

    admin_headers = {"Authorization": f"Bearer {admin_data['access_token']}"}
    me_resp = client.get("/api/v1/auth/me", headers=admin_headers)
    assert me_resp.status_code == 200
    assert me_resp.json()["is_admin"] is True

    hazards_resp = client.get("/api/v1/admin/hazards", headers=admin_headers)
    assert hazards_resp.status_code == 200
