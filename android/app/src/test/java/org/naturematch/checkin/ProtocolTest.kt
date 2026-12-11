package org.naturematch.checkin

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ProtocolTest {
    private val session = Protocol.hex("0011223344556677")

    @Test
    fun payloadMatchesPythonVector() {
        // Same vector as tests/unit/test_checkin.py::test_payload_vector_shared_with_android
        assertEquals("0101050011223344556677", Protocol.toHex(Protocol.payload(Protocol.EVENT_IN, "relaxing", session)))
    }

    @Test
    fun recognisesSelectWithAndWithoutLe() {
        assertTrue(Protocol.isSelectAid(Protocol.hex("00a4040006f04e4d43484b00")))
        assertTrue(Protocol.isSelectAid(Protocol.hex("00a4040006f04e4d43484b")))
        assertFalse(Protocol.isSelectAid(Protocol.hex("00a4040007d276000085010100")))
    }

    @Test
    fun parsesConfirm() {
        assertArrayEquals(session, Protocol.confirmSession(Protocol.hex("80100000080011223344556677")))
        assertNull(Protocol.confirmSession(Protocol.hex("00b0000000")))
    }

    @Test
    fun activityCodesCoverAllSix() {
        assertEquals((1..6).toList(), Protocol.ACTIVITY_CODES.values.toList())
    }
}
