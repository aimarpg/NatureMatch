package org.naturematch.checkin

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import org.json.JSONObject

/**
 * Small blocking client for the NatureMatch API. Call it off the UI thread.
 *
 * The base URL is fixed at build time (BuildConfig.API_URL, from android/local.properties,
 * normally the HTTPS Tailscale Serve address). Cleartext HTTP is not allowed by Android's default
 * network policy for this app, so the address must be HTTPS. See docs/accounts.md.
 */
object Api {
    private const val TIMEOUT_MS = 10_000

    val baseUrl: String get() = BuildConfig.API_URL

    /** A non-2xx answer. [body] is the raw response, parsed by the caller when it has details. */
    class HttpError(val code: Int, val body: String) : IOException("HTTP $code")

    fun get(path: String, token: String? = null): String = request("GET", path, token, null)

    fun post(path: String, body: JSONObject?, token: String? = null): String = request("POST", path, token, body)

    fun delete(path: String, token: String? = null): String = request("DELETE", path, token, null)

    private fun request(method: String, path: String, token: String?, body: JSONObject?): String {
        val connection = URL(baseUrl + path).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = method
            connection.connectTimeout = TIMEOUT_MS
            connection.readTimeout = TIMEOUT_MS
            connection.setRequestProperty("Accept", "application/json")
            if (token != null) connection.setRequestProperty("Authorization", "Bearer $token")
            if (body != null) {
                connection.doOutput = true
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8")
                connection.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            }
            val code = connection.responseCode
            val stream = if (code in 200..299) connection.inputStream else connection.errorStream
            val text = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            if (code !in 200..299) throw HttpError(code, text)
            return text
        } finally {
            connection.disconnect()
        }
    }

    /** The API's {"detail": "..."} message, if the body has one as a string. */
    fun detail(body: String): String? = try {
        JSONObject(body).optString("detail").takeIf { it.isNotBlank() && !it.startsWith("[") }
    } catch (_: Exception) {
        null
    }

    /** The API's {"errors": {"field": "message"}} map, or empty. */
    fun fieldErrors(body: String): Map<String, String> = try {
        val errors = JSONObject(body).optJSONObject("errors")
        errors?.keys()?.asSequence()?.associateWith { errors.getString(it) }.orEmpty()
    } catch (_: Exception) {
        emptyMap()
    }
}
