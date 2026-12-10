package org.naturematch.checkin

import android.content.Context
import java.io.IOException
import org.json.JSONObject

/*
 * Visitor accounts, stored by the NatureMatch API (SQLite, see docs/accounts.md). The phone keeps
 * only the session: a bearer token, the name and the email. It never stores the password.
 * Same rules and messages as the web (src/naturematch/web/static/auth.js) and the API.
 */

/** Field errors keyed like the web form: name, email, password, confirm. */
object AccountRules {
    const val MIN_PASSWORD = 8
    const val MAX_NAME = 60
    private val EMAIL = Regex("^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$")

    fun normalizeEmail(email: String): String = email.trim().lowercase()

    fun validate(name: String, email: String, password: String, confirm: String?): Map<String, String> {
        val errors = linkedMapOf<String, String>()
        val cleanName = name.trim()
        if (cleanName.isEmpty()) errors["name"] = "Enter your name."
        else if (cleanName.length > MAX_NAME) errors["name"] = "Use $MAX_NAME characters or fewer."
        if (!EMAIL.matches(normalizeEmail(email))) errors["email"] = "Enter a valid email address."
        if (password.length < MIN_PASSWORD) errors["password"] = "Use at least $MIN_PASSWORD characters."
        if (confirm != null && confirm != password) errors["confirm"] = "The passwords don't match."
        return errors
    }

    const val WRONG_LOGIN = "Email or password is incorrect."
    const val EMAIL_TAKEN = "There is already an account with this email. Log in instead."
}

data class Session(val email: String, val name: String, val token: String)

sealed class AuthResult {
    data class Ok(val session: Session) : AuthResult()
    data class FieldErrors(val errors: Map<String, String>) : AuthResult()
    data class Error(val message: String) : AuthResult()
}

/** The session on this phone and the account calls. Network calls block: run them off the UI thread. */
class AccountStore(context: Context) {
    private val app = context.applicationContext
    private val session = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

    init {
        // Earlier versions kept accounts (with password hashes) on the phone. Remove them.
        for (old in listOf("nm.accounts.v1", "nm.session.v1")) {
            app.getSharedPreferences(old, Context.MODE_PRIVATE).edit().clear().apply()
        }
    }

    fun register(name: String, email: String, password: String, confirm: String): AuthResult {
        val errors = AccountRules.validate(name, email, password, confirm)
        if (errors.isNotEmpty()) return AuthResult.FieldErrors(errors)
        val body = JSONObject()
            .put("name", name.trim())
            .put("email", AccountRules.normalizeEmail(email))
            .put("password", password)
        return call { Api.post("/auth/register", body) }
    }

    fun login(email: String, password: String): AuthResult {
        if (password.isEmpty()) return AuthResult.Error(AccountRules.WRONG_LOGIN)
        val body = JSONObject().put("email", AccountRules.normalizeEmail(email)).put("password", password)
        return call { Api.post("/auth/login", body) }
    }

    fun current(): Session? {
        val token = session.getString(K_TOKEN, null) ?: return null
        return Session(session.getString(K_EMAIL, "").orEmpty(), session.getString(K_NAME, "").orEmpty(), token)
    }

    /**
     * Checks the saved token with the API. Returns false only when the API says it is no longer
     * valid (the session is then forgotten); a network problem keeps the session.
     */
    fun stillValid(): Boolean {
        val token = current()?.token ?: return false
        return try {
            Api.get("/auth/me", token)
            true
        } catch (e: Api.HttpError) {
            if (e.code == 401) forget()
            e.code != 401
        } catch (_: IOException) {
            true
        }
    }

    /** Ends the session on the API (best effort) and on this phone. */
    fun logout() {
        val token = current()?.token
        forget()
        if (token != null) {
            try {
                Api.post("/auth/logout", null, token)
            } catch (_: IOException) {
                // The token expires by itself on the server.
            }
        }
    }

    /** Deletes the account and its visit links on the API. Throws if the API could not do it. */
    fun deleteAccount() {
        val token = current()?.token ?: return
        try {
            Api.delete("/auth/me", token)
        } catch (e: Api.HttpError) {
            if (e.code != 401) throw e   // 401: already gone
        }
        forget()
    }

    fun forget() {
        session.edit().clear().apply()
    }

    private fun call(request: () -> String): AuthResult = try {
        val json = JSONObject(request())
        val account = json.getJSONObject("account")
        val s = Session(account.getString("email"), account.getString("name"), json.getString("token"))
        session.edit().putString(K_TOKEN, s.token).putString(K_NAME, s.name).putString(K_EMAIL, s.email).apply()
        AuthResult.Ok(s)
    } catch (e: Api.HttpError) {
        val fields = Api.fieldErrors(e.body)
        when {
            fields.isNotEmpty() -> AuthResult.FieldErrors(fields)
            e.code == 401 -> AuthResult.Error(Api.detail(e.body) ?: AccountRules.WRONG_LOGIN)
            else -> AuthResult.Error(app.getString(R.string.server_error, Api.detail(e.body) ?: "HTTP ${e.code}"))
        }
    } catch (e: IOException) {
        AuthResult.Error(app.getString(R.string.network_error, Api.baseUrl))
    }

    private companion object {
        const val PREFS = "nm.session.v2"
        const val K_TOKEN = "token"
        const val K_NAME = "name"
        const val K_EMAIL = "email"
    }
}
