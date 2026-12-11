package org.naturematch.checkin

import android.content.ComponentName
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.nfc.NfcAdapter
import android.nfc.cardemulation.CardEmulation
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import java.text.DateFormat
import java.util.Date

class MainActivity : AppCompatActivity() {

    private lateinit var store: CheckinStore
    private var nfc: NfcAdapter? = null

    private lateinit var status: TextView
    private lateinit var detail: TextView
    private lateinit var activityLabel: TextView
    private lateinit var activities: ChipGroup
    private lateinit var stateCard: View
    private lateinit var stateLabel: TextView
    private lateinit var stateBadge: TextView
    private lateinit var stateTitle: TextView
    private lateinit var tapHint: View
    private lateinit var primary: Button
    private lateinit var cancel: Button
    private lateinit var nfcSettings: Button

    private val ticker = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            render()
            ticker.postDelayed(this, 10_000)
        }
    }

    private val listener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
        if (key == CheckinStore.K_DONE_AT) {
            val text = if (store.lastDoneEvent() == Protocol.EVENT_IN) R.string.toast_entry_done else R.string.toast_exit_done
            Toast.makeText(this, text, Toast.LENGTH_LONG).show()
        }
        render()
    }

    /** Activity id -> label resource. Ids match config/activity_profiles.yaml. */
    private val labels = linkedMapOf(
        "quiet_studying" to R.string.act_quiet_studying,
        "socialising" to R.string.act_socialising,
        "exercising" to R.string.act_exercising,
        "picnicking" to R.string.act_picnicking,
        "relaxing" to R.string.act_relaxing,
        "family_play" to R.string.act_family_play,
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (AccountStore(this).current() == null) {   // accounts are required (docs/accounts.md)
            LoginActivity.start(this)
            finish()
            return
        }
        setContentView(R.layout.activity_main)
        store = CheckinStore(this)
        nfc = NfcAdapter.getDefaultAdapter(this)

        status = findViewById(R.id.status)
        detail = findViewById(R.id.detail)
        activityLabel = findViewById(R.id.activity_label)
        activities = findViewById(R.id.activities)
        stateCard = findViewById(R.id.state_card)
        stateLabel = findViewById(R.id.state_label)
        stateBadge = findViewById(R.id.state_badge)
        stateTitle = findViewById(R.id.state_title)
        tapHint = findViewById(R.id.tap_hint)
        primary = findViewById(R.id.primary)
        cancel = findViewById(R.id.cancel)
        nfcSettings = findViewById(R.id.nfc_settings)

        for ((activityId, label) in labels) {
            val pill = layoutInflater.inflate(R.layout.item_activity_pill, activities, false) as Chip
            pill.text = getString(label)
            pill.tag = activityId
            pill.id = View.generateViewId()
            activities.addView(pill)
        }
        activities.setOnCheckedStateChangeListener { _, _ -> render() }

        primary.setOnClickListener {
            if (store.active() != null) {
                store.prepareExit()
            } else {
                val chosen = activities.findViewById<Chip>(activities.checkedChipId)
                (chosen?.tag as? String)?.let {
                    store.prepareEntry(it)
                    VisitLinks.flush(this)   // link this visit to the account, for the NFC people count
                }
            }
            render()
        }
        cancel.setOnClickListener {
            store.cancel()
            render()
        }
        nfcSettings.setOnClickListener { startActivity(Intent(Settings.ACTION_NFC_SETTINGS)) }
        findViewById<View>(R.id.back).setOnClickListener { finish() }   // back to recommendations
    }

    override fun onResume() {
        super.onResume()
        store.listen(listener)
        preferThisApp(true)
        ticker.post(tick)
    }

    override fun onPause() {
        ticker.removeCallbacks(tick)
        preferThisApp(false)
        store.stopListening(listener)
        super.onPause()
    }

    /** While the app is open, ask Android to route our AID here first. */
    private fun preferThisApp(on: Boolean) {
        val adapter = nfc ?: return
        try {
            val emulation = CardEmulation.getInstance(adapter)
            if (on) {
                emulation.setPreferredService(this, ComponentName(this, CheckinApduService::class.java))
            } else {
                emulation.unsetPreferredService(this)
            }
        } catch (e: RuntimeException) {
            // Not supported on this device: Android still routes by AID.
        }
    }

    private fun render() {
        val adapter = nfc
        val hasHce = packageManager.hasSystemFeature(PackageManager.FEATURE_NFC_HOST_CARD_EMULATION)
        nfcSettings.visibility = View.GONE

        if (adapter == null || !hasHce) {
            show(R.string.no_nfc, getString(R.string.no_nfc_detail), chooser = false, primaryText = null, canCancel = false)
            return
        }
        if (!adapter.isEnabled) {
            show(R.string.nfc_off, getString(R.string.nfc_off_detail), chooser = false, primaryText = null, canCancel = false)
            nfcSettings.visibility = View.VISIBLE
            return
        }

        val prepared = store.prepared()
        val active = store.active()
        when {
            prepared != null -> {
                val what = if (prepared.event == Protocol.EVENT_IN) R.string.entry_prepared else R.string.exit_prepared
                val until = time(prepared.atMillis + CheckinStore.PREPARE_WINDOW_MS)
                show(R.string.tap_reader, null, chooser = false, primaryText = null, canCancel = true)
                showCard(getString(what), label(prepared.activity), getString(R.string.expires_at, until))
                tapHint.visibility = View.VISIBLE
            }
            active != null -> {
                val expires = time(active.sinceMillis + CheckinStore.SESSION_EXPIRY_MS)
                show(R.string.inside, getString(R.string.inside_detail, expires), chooser = false,
                    primaryText = getString(R.string.prepare_exit), canCancel = false)
                showCard(getString(R.string.inside_since, time(active.sinceMillis)), label(active.activity), null)
            }
            else -> {
                show(R.string.choose, getString(R.string.choose_detail), chooser = true,
                    primaryText = getString(R.string.prepare_entry), canCancel = false)
                primary.isEnabled = activities.checkedChipId != View.NO_ID
            }
        }
    }

    /** Dark card (web .top-pick) with the prepared action or the active visit. */
    private fun showCard(label: String, title: String, badge: String?) {
        stateLabel.text = label
        stateTitle.text = title
        stateBadge.text = badge
        stateBadge.visibility = if (badge != null) View.VISIBLE else View.GONE
        stateCard.visibility = View.VISIBLE
    }

    private fun show(title: Int, text: String?, chooser: Boolean, primaryText: String?, canCancel: Boolean) {
        status.setText(title)
        detail.text = text
        detail.visibility = if (text != null) View.VISIBLE else View.GONE
        stateCard.visibility = View.GONE
        tapHint.visibility = View.GONE
        primary.isEnabled = true
        activityLabel.visibility = if (chooser) View.VISIBLE else View.GONE
        activities.visibility = if (chooser) View.VISIBLE else View.GONE
        primary.visibility = if (primaryText != null) View.VISIBLE else View.GONE
        if (primaryText != null) primary.text = primaryText
        cancel.visibility = if (canCancel) View.VISIBLE else View.GONE
    }

    private fun label(activity: String): String = labels[activity]?.let { getString(it) } ?: activity

    private fun time(millis: Long): String = DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(millis))
}
