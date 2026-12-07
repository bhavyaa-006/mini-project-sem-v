# Authentication and authorization

## Registration and password storage

`POST /api/v1/auth/register` validates a non-empty name, an email address, and a password of at least eight characters. The backend lowercases the email and stores a bcrypt hash using Passlib; it does not persist the submitted plaintext password. Public registration always assigns the `user` role. Duplicate and configured admin email addresses are rejected.

## Login and access token

`POST /api/v1/auth/login` verifies email and password and returns an access token plus user data. The token is a signed JWT containing the user UUID as `sub`, role and `is_admin` claims, and an expiration. The default algorithm is HS256 and default expiration is 60 minutes; both are configurable.

Send the token as:

```http
Authorization: Bearer <access_token>
```

`GET /api/v1/auth/me` validates the token and returns the current identity. The backend resolves the token subject against the database on each authenticated request and rejects missing, expired, malformed, missing-user, or inactive-user sessions.

## Admin authorization

`require_admin` requires both a user whose role is `admin` and an email matching configured `ADMIN_EMAIL`. The first login for that configured email may create the admin account if it does not exist. The seed code does not reset an existing admin password at login. There is no public registration path to request an admin role.

## Client session lifecycle

- Flutter stores the access token and user JSON with `flutter_secure_storage`; its Dio interceptor attaches the token and clears saved auth keys on HTTP 401.
- React stores auth data in browser storage and checks `/api/v1/auth/me` when restoring a session. Its admin route also checks the authenticated user’s admin role.
- The backend has no inspected refresh-token, token revocation, or server-side logout endpoint. Client logout removes local credentials; an already issued JWT remains valid until its expiry unless the signing key changes or the user is otherwise rejected.
- Password reset is **not implemented**: Flutter’s repository returns `password_reset_unavailable`.

For endpoint details, see [API reference](API_REFERENCE.md); for storage and token risks, see [security](SECURITY.md).
