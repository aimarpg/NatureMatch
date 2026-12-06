package org.naturematch.checkin

import android.nfc.cardemulation.HostApduService
import android.os.Bundle

/**
 * Answers the station's RFID 2 reader (Host Card Emulation). Android routes only APDUs for
 * our AID here (see res/xml/apduservice.xml). Runs on the main thread; keep it quick.
 */
class CheckinApduService : HostApduService() {

    private lateinit var store: CheckinStore

    override fun onCreate() {
        super.onCreate()
        store = CheckinStore(this)
    }

    override fun processCommandApdu(commandApdu: ByteArray?, extras: Bundle?): ByteArray {
        val apdu = commandApdu ?: return Protocol.SW_INS_NOT_SUPPORTED

        if (Protocol.isSelectAid(apdu)) {
            val prepared = store.prepared() ?: return Protocol.SW_NOTHING_PREPARED
            val session = Protocol.hex(prepared.session)
            return Protocol.payload(prepared.event, prepared.activity, session) + Protocol.SW_OK
        }

        val session = Protocol.confirmSession(apdu)
        if (session != null) {
            return if (store.confirm(Protocol.toHex(session))) Protocol.SW_OK else Protocol.SW_WRONG_DATA
        }

        return Protocol.SW_INS_NOT_SUPPORTED
    }

    override fun onDeactivated(reason: Int) {
        // Nothing to clean up: a prepared action stays until confirmed, cancelled or expired.
    }
}
