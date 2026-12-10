package org.naturematch.checkin

import android.content.Context
import android.content.SharedPreferences
import java.security.SecureRandom

/** The visit currently checked in: random session, chosen activity, start time. */
data class ActiveSession(val session: String, val activity: String, val sinceMillis: Long)

/** An entry or exit the visitor prepared, waiting for a tap on the station's reader. */
data class Prepared(val event: Byte, val activity: String, val session: String, val atMillis: Long)

/**
 * Local state in private SharedPreferences. The session is 8 random bytes made for one visit and
 * forgotten after it; the reader never receives the account. Separately, the app links each new
 * session to the visitor's account on the API (VisitLinks) so the API can count distinct people
 * who checked in. Sessions waiting for that link are kept here until the API confirms it.
 */
class CheckinStore(context: Context) {
    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(NAME, Context.MODE_PRIVATE)

    fun active(now: Long = System.currentTimeMillis()): ActiveSession? {
        val session = prefs.getString(K_SESSION, null) ?: return null
        val activity = prefs.getString(K_ACTIVITY, null) ?: return null
        val since = prefs.getLong(K_SINCE, 0L)
        if (now - since >= SESSION_EXPIRY_MS) {
            prefs.edit().remove(K_SESSION).remove(K_ACTIVITY).remove(K_SINCE).apply()
            return null
        }
        return ActiveSession(session, activity, since)
    }

    fun prepared(now: Long = System.currentTimeMillis()): Prepared? {
        val session = prefs.getString(K_P_SESSION, null) ?: return null
        val activity = prefs.getString(K_P_ACTIVITY, null) ?: return null
        val at = prefs.getLong(K_P_AT, 0L)
        if (now - at >= PREPARE_WINDOW_MS) {
            cancel()
            return null
        }
        return Prepared(prefs.getInt(K_P_EVENT, 0).toByte(), activity, session, at)
    }

    fun prepareEntry(activity: String) {
        require(Protocol.ACTIVITY_CODES.containsKey(activity)) { "unknown activity" }
        if (active() != null) return
        val bytes = ByteArray(Protocol.SESSION_BYTES).also { SecureRandom().nextBytes(it) }
        val session = Protocol.toHex(bytes)
        savePrepared(Protocol.EVENT_IN, activity, session)
        prefs.edit().putStringSet(K_PENDING_LINKS, pendingLinks() + session).apply()
    }

    /** Sessions not yet linked to the account on the API. */
    fun pendingLinks(): Set<String> = prefs.getStringSet(K_PENDING_LINKS, emptySet()).orEmpty().toSet()

    fun linkDone(session: String) {
        prefs.edit().putStringSet(K_PENDING_LINKS, pendingLinks() - session).apply()
    }

    /** On log out or account deletion: never link old sessions to the next account. */
    fun dropPendingLinks() {
        prefs.edit().remove(K_PENDING_LINKS).apply()
    }

    fun prepareExit() {
        val current = active() ?: return
        savePrepared(Protocol.EVENT_OUT, current.activity, current.session)
    }

    fun cancel() {
        prefs.edit().remove(K_P_EVENT).remove(K_P_ACTIVITY).remove(K_P_SESSION).remove(K_P_AT).apply()
    }

    /** Called when the station confirms. Returns false if it does not match what was prepared. */
    fun confirm(session: String, now: Long = System.currentTimeMillis()): Boolean {
        val p = prepared(now) ?: return false
        if (p.session != session) return false
        val edit = prefs.edit()
            .remove(K_P_EVENT).remove(K_P_ACTIVITY).remove(K_P_SESSION).remove(K_P_AT)
            .putInt(K_DONE_EVENT, p.event.toInt())
            .putLong(K_DONE_AT, now)
        if (p.event == Protocol.EVENT_IN) {
            edit.putString(K_SESSION, p.session).putString(K_ACTIVITY, p.activity).putLong(K_SINCE, now)
        } else {
            edit.remove(K_SESSION).remove(K_ACTIVITY).remove(K_SINCE)
        }
        edit.apply()
        return true
    }

    fun lastDoneEvent(): Byte = prefs.getInt(K_DONE_EVENT, 0).toByte()

    fun listen(listener: SharedPreferences.OnSharedPreferenceChangeListener) =
        prefs.registerOnSharedPreferenceChangeListener(listener)

    fun stopListening(listener: SharedPreferences.OnSharedPreferenceChangeListener) =
        prefs.unregisterOnSharedPreferenceChangeListener(listener)

    private fun savePrepared(event: Byte, activity: String, session: String) {
        prefs.edit()
            .putInt(K_P_EVENT, event.toInt())
            .putString(K_P_ACTIVITY, activity)
            .putString(K_P_SESSION, session)
            .putLong(K_P_AT, System.currentTimeMillis())
            .apply()
    }

    companion object {
        private const val NAME = "checkin"
        /** Keep equal to checkin.session_expiry_h in the station config (4 h). */
        const val SESSION_EXPIRY_MS = 4L * 60 * 60 * 1000
        /** A prepared entry/exit is dropped if no reader confirms it within 2 minutes. */
        const val PREPARE_WINDOW_MS = 2L * 60 * 1000

        private const val K_SESSION = "session"
        private const val K_ACTIVITY = "activity"
        private const val K_SINCE = "since"
        private const val K_P_EVENT = "prepared_event"
        private const val K_P_ACTIVITY = "prepared_activity"
        private const val K_P_SESSION = "prepared_session"
        private const val K_P_AT = "prepared_at"
        private const val K_PENDING_LINKS = "pending_links"
        const val K_DONE_EVENT = "done_event"
        const val K_DONE_AT = "done_at"
    }
}
