package org.naturematch.checkin

import android.content.Context
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec
import org.json.JSONObject

/*
 * Visitor accounts. PROTOTYPE: accounts are stored only on this phone (SharedPreferences).
 * There is no server, so this demonstrates the sign-up and log-in flow; it is not real security.
 * Same rules, messages and password hashing as the web (src/naturematch/web/static/auth.js).
 * See docs/accounts.md.
 */

/** PBKDF2-HMAC-SHA256, written out because PBKDF2WithHmacSHA256 needs API 26 (minSdk is 24). */
object PasswordHash {
    const val ITERATIONS = 100_000
    const val SALT_BYTES = 16
    const val KEY_BYTES = 32

    fun pbkdf2(password: String, salt: ByteArray, iterations: Int): ByteArray {
        require(iterations >= 1)
        val mac = Mac.getInstance("HmacSHA256")
        // An empty key is not allowed by SecretKeySpec; HMAC pads it with zeros anyway.
        val key = password.toByteArray(Charsets.UTF_8).let { if (it.isEmpty()) ByteArray(1) else it }
        mac.init(SecretKeySpec(key, "HmacSHA256"))
        var u = mac.doFinal(salt + byteArrayOf(0, 0, 0, 1))   // one block is enough for 32 bytes
        val t = u.copyOf()
        repeat(iterations - 1) {
            u = mac.doFinal(u)
            for (i in t.indices) t[i] = (t[i].toInt() xor u[i].toInt()).toByte()
        }
        return t.copyOf(KEY_BYTES)
    }

    fun newSalt(): ByteArray = ByteArray(SALT_BYTES).also { SecureRandom().nextBytes(it) }

    /** Constant-time comparison. */
    fun matches(a: ByteArray, b: ByteArray): Boolean = MessageDigest.isEqual(a, b)

    fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    fun fromHex(hex: String): ByteArray = ByteArray(hex.length / 2) { hex.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
}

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

data class Session(val email: String, val name: String)

sealed class AuthResult {
    data class Ok(val session: Session) : AuthResult()
    data class FieldErrors(val errors: Map<String, String>) : AuthResult()
    data class Error(val message: String) : AuthResult()
}

/** Accounts and the current session on this phone. Hashing is slow on purpose: call off the UI thread. */
class AccountStore(context: Context) {
    private val accounts = context.getSharedPreferences("nm.accounts.v1", Context.MODE_PRIVATE)
    private val session = context.getSharedPreferences("nm.session.v1", Context.MODE_PRIVATE)

    fun register(name: String, email: String, password: String, confirm: String): AuthResult {
        val errors = AccountRules.validate(name, email, password, confirm)
        if (errors.isNotEmpty()) return AuthResult.FieldErrors(errors)
        val key = AccountRules.normalizeEmail(email)
        if (accounts.contains(key)) return AuthResult.FieldErrors(mapOf("email" to AccountRules.EMAIL_TAKEN))
        val salt = PasswordHash.newSalt()
        val hash = PasswordHash.pbkdf2(password, salt, PasswordHash.ITERATIONS)
        val record = JSONObject()
            .put("name", name.trim())
            .put("salt", PasswordHash.hex(salt))
            .put("hash", PasswordHash.hex(hash))
            .put("iterations", PasswordHash.ITERATIONS)
            .put("created_ms", System.currentTimeMillis())
        accounts.edit().putString(key, record.toString()).apply()
        return AuthResult.Ok(start(key, name.trim()))
    }

    fun login(email: String, password: String): AuthResult {
        val key = AccountRules.normalizeEmail(email)
        val raw = accounts.getString(key, null)
        // Same message whether the email or the password is wrong.
        if (raw == null || password.isEmpty()) return AuthResult.Error(AccountRules.WRONG_LOGIN)
        val record = JSONObject(raw)
        val hash = PasswordHash.pbkdf2(password, PasswordHash.fromHex(record.getString("salt")), record.getInt("iterations"))
        if (!PasswordHash.matches(hash, PasswordHash.fromHex(record.getString("hash")))) {
            return AuthResult.Error(AccountRules.WRONG_LOGIN)
        }
        return AuthResult.Ok(start(key, record.getString("name")))
    }

    fun current(): Session? {
        val email = session.getString(K_EMAIL, null) ?: return null
        val raw = accounts.getString(email, null) ?: return null
        return Session(email, JSONObject(raw).getString("name"))
    }

    fun logout() {
        session.edit().clear().apply()
    }

    private fun start(email: String, name: String): Session {
        session.edit().putString(K_EMAIL, email).apply()
        return Session(email, name)
    }

    private companion object {
        const val K_EMAIL = "email"
    }
}
