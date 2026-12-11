package org.naturematch.checkin

import android.content.Context
import java.io.IOException
import java.util.concurrent.Executors
import org.json.JSONObject

/**
 * Links each check-in session made on this phone to the logged-in account (POST /me/visits), so
 * the API can count distinct people who used NFC. Only totals are ever shown publicly. Sessions
 * stay queued in CheckinStore while offline and are sent the next time a screen opens.
 */
object VisitLinks {
    private val worker = Executors.newSingleThreadExecutor()

    fun flush(context: Context) {
        val app = context.applicationContext
        worker.execute {
            val token = AccountStore(app).current()?.token ?: return@execute
            val store = CheckinStore(app)
            for (session in store.pendingLinks()) {
                try {
                    Api.post("/me/visits", JSONObject().put("session", session), token)
                    store.linkDone(session)
                } catch (e: Api.HttpError) {
                    // 409/422: the API will never accept this session; 401: logged out. Don't retry.
                    if (e.code in 400..499) store.linkDone(session)
                } catch (_: IOException) {
                    return@execute // offline: try again later
                }
            }
        }
    }
}
