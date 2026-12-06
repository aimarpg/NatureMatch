package org.naturematch.checkin

/**
 * NatureMatch phone check-in protocol, version 1.
 * Mirror of src/naturematch/station/checkin/protocol.py: keep both in sync.
 *
 * Station (reader) -> phone:
 *  1. SELECT AID  -> PAYLOAD + 90 00, or 69 85 when nothing is prepared.
 *  2. CONFIRM     -> 90 00; the phone then marks the prepared action as done.
 *
 * PAYLOAD (11 bytes): version | event | activity | session (8 random bytes)
 */
object Protocol {
    val AID: ByteArray = hex("F04E4D43484B")
    const val VERSION: Byte = 1
    const val EVENT_IN: Byte = 1
    const val EVENT_OUT: Byte = 2
    const val SESSION_BYTES = 8

    private val CONFIRM_CLA: Byte = 0x80.toByte()
    private const val CONFIRM_INS: Byte = 0x10

    val SW_OK = byteArrayOf(0x90.toByte(), 0x00)
    val SW_NOTHING_PREPARED = byteArrayOf(0x69, 0x85.toByte())
    val SW_WRONG_DATA = byteArrayOf(0x6A, 0x80.toByte())
    val SW_INS_NOT_SUPPORTED = byteArrayOf(0x6D, 0x00)

    /** Ids from config/activity_profiles.yaml and their wire codes. */
    val ACTIVITY_CODES: Map<String, Int> = linkedMapOf(
        "quiet_studying" to 1,
        "socialising" to 2,
        "exercising" to 3,
        "picnicking" to 4,
        "relaxing" to 5,
        "family_play" to 6,
    )

    /** 00 A4 04 00 Lc AID [Le] */
    fun isSelectAid(apdu: ByteArray): Boolean {
        if (apdu.size < 5 + AID.size) return false
        if (apdu[0] != 0x00.toByte() || apdu[1] != 0xA4.toByte() || apdu[2] != 0x04.toByte()) return false
        val lc = apdu[4].toInt() and 0xFF
        return lc == AID.size && apdu.copyOfRange(5, 5 + lc).contentEquals(AID)
    }

    /** 80 10 00 00 08 SESSION -> SESSION, or null for any other command. */
    fun confirmSession(apdu: ByteArray): ByteArray? {
        if (apdu.size < 5 + SESSION_BYTES) return null
        if (apdu[0] != CONFIRM_CLA || apdu[1] != CONFIRM_INS) return null
        if ((apdu[4].toInt() and 0xFF) != SESSION_BYTES) return null
        return apdu.copyOfRange(5, 5 + SESSION_BYTES)
    }

    fun payload(event: Byte, activity: String, session: ByteArray): ByteArray {
        val code = ACTIVITY_CODES[activity] ?: throw IllegalArgumentException("unknown activity $activity")
        require(session.size == SESSION_BYTES) { "session must be $SESSION_BYTES bytes" }
        return byteArrayOf(VERSION, event, code.toByte()) + session
    }

    fun hex(text: String): ByteArray =
        text.chunked(2).map { it.toInt(16).toByte() }.toByteArray()

    fun toHex(bytes: ByteArray): String =
        bytes.joinToString("") { "%02x".format(it.toInt() and 0xFF) }
}
