package org.naturematch.checkin

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.progressindicator.LinearProgressIndicator
import java.text.DateFormat
import java.text.NumberFormat
import java.util.Date
import kotlin.math.roundToInt

/**
 * Visitor recommendations, laid out like the web page (index.html + render() in app.js).
 *
 * Shows SIMULATED demo data only (the web's demo-data.json, bundled). The app has no internet
 * permission, so it does not read the API or InfluxDB yet. Choices are kept only while the
 * screen is open; nothing is saved or sent. Needs a logged-in visitor (LoginActivity).
 */
class HomeActivity : AppCompatActivity() {

    private var places: List<Place> = emptyList()
    private var activity = "quiet_studying"
    private val needs = linkedSetOf("step_free")

    private lateinit var activities: ChipGroup
    private lateinit var status: TextView
    private lateinit var top: View
    private lateinit var resultsHeading: TextView
    private lateinit var updated: TextView
    private lateinit var ranked: LinearLayout
    private lateinit var unknownSection: View
    private lateinit var unknown: LinearLayout
    private lateinit var excludedSection: View
    private lateinit var excluded: LinearLayout

    /** Same ids and order as NM.ACTIVITIES (common.js): label, and title used in sentences. */
    private val activityText = linkedMapOf(
        "quiet_studying" to (R.string.act_quiet_studying to R.string.title_quiet_studying),
        "socialising" to (R.string.act_socialising to R.string.title_socialising),
        "exercising" to (R.string.act_exercising to R.string.title_exercising),
        "picnicking" to (R.string.act_picnicking to R.string.title_picnicking),
        "relaxing" to (R.string.act_relaxing to R.string.title_relaxing),
        "family_play" to (R.string.act_family_play to R.string.title_family_play),
    )

    // Web refreshes every minute; here that keeps the "updated" and "min ago" texts current.
    private val ticker = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            render()
            ticker.postDelayed(this, REFRESH_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Accounts are required (prototype, docs/accounts.md): no session, back to log in.
        val accounts = AccountStore(this)
        val session = accounts.current()
        if (session == null) {
            LoginActivity.start(this)
            finish()
            return
        }
        setContentView(R.layout.activity_home)
        findViewById<TextView>(R.id.account_name).text = getString(R.string.hello_name, session.name)
        findViewById<View>(R.id.log_out).setOnClickListener {
            accounts.logout()
            LoginActivity.start(this)
            finish()
        }

        savedInstanceState?.let { state ->
            activity = state.getString(K_ACTIVITY, activity)
            state.getStringArrayList(K_NEEDS)?.let { needs.clear(); needs.addAll(it) }
        }

        activities = findViewById(R.id.activities)
        status = findViewById(R.id.status)
        top = findViewById(R.id.top)
        resultsHeading = findViewById(R.id.results_h)
        updated = findViewById(R.id.updated)
        ranked = findViewById(R.id.ranked)
        unknownSection = findViewById(R.id.unknown_section)
        unknown = findViewById(R.id.unknown)
        excludedSection = findViewById(R.id.excluded_section)
        excluded = findViewById(R.id.excluded)

        for ((id, text) in activityText) {
            val pill = layoutInflater.inflate(R.layout.item_activity_pill, activities, false) as Chip
            pill.text = getString(text.first)
            pill.tag = id
            pill.id = View.generateViewId()
            activities.addView(pill)
            if (id == activity) pill.isChecked = true
        }
        activities.setOnCheckedStateChangeListener { group, checked ->
            val chosen = checked.firstOrNull()?.let { group.findViewById<Chip>(it)?.tag as? String }
            if (chosen != null && chosen != activity) {
                activity = chosen
                render()
            }
        }

        bindNeed(R.id.need_step_free, "step_free")
        bindNeed(R.id.need_tables, "tables")
        bindNeed(R.id.need_benches, "benches")

        findViewById<View>(R.id.checkin_card).setOnClickListener {
            startActivity(Intent(this, MainActivity::class.java))
        }

        places = try {
            assets.open(DEMO_FILE).bufferedReader().use { Recommendations.parse(it.readText()) }
        } catch (e: Exception) {
            showError(e.message ?: e.javaClass.simpleName)
            emptyList()
        }
    }

    override fun onResume() {
        super.onResume()
        if (!isFinishing && places.isNotEmpty()) ticker.post(tick)
    }

    override fun onPause() {
        ticker.removeCallbacks(tick)
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(K_ACTIVITY, activity)
        outState.putStringArrayList(K_NEEDS, ArrayList(needs))
    }

    private fun bindNeed(viewId: Int, need: String) {
        val switch = findViewById<MaterialSwitch>(viewId)
        switch.isChecked = need in needs
        switch.setOnCheckedChangeListener { _, on ->
            if (on) needs += need else needs -= need
            render()
        }
    }

    // ---------- rendering (render() in app.js) ----------

    private fun render() {
        if (places.isEmpty()) return
        val result = Recommendations.assess(places, activity, needs)
        val title = getString(activityText[activity]?.second ?: R.string.title_quiet_studying)
        val now = System.currentTimeMillis()

        status.visibility = View.GONE
        resultsHeading.text = resources.getQuantityString(R.plurals.places_for, result.ranked.size, result.ranked.size, title)
        updated.text = getString(R.string.updated_at, clock(now))

        renderTop(result.ranked.firstOrNull(), title)
        ranked.removeAllViews()
        if (result.ranked.isEmpty()) {
            layoutInflater.inflate(R.layout.item_empty, ranked, true)
        } else {
            result.ranked.forEachIndexed { index, place -> ranked.addView(card(place, index, now)) }
        }
        renderMini(unknown, unknownSection, result.unknown, isUnknown = true)
        renderMini(excluded, excludedSection, result.excluded, isUnknown = false)
    }

    private fun renderTop(first: RankedPlace?, activityTitle: String) {
        if (first == null) {
            top.visibility = View.GONE
            return
        }
        top.findViewById<TextView>(R.id.top_label).text = getString(R.string.top_pick_for, activityTitle)
        top.findViewById<TextView>(R.id.top_score).text = getString(R.string.score_value, scoreText(first), scoreCaption(first))
        top.findViewById<TextView>(R.id.top_name).text = first.place.name
        top.findViewById<TextView>(R.id.top_sub).text =
            listOfNotNull(first.place.surface, placeTag(first.place)).joinToString(" · ")
        val metrics = top.findViewById<LinearLayout>(R.id.top_metrics)
        metrics.removeAllViews()
        for (tile in tiles(first.place)) {
            val item = layoutInflater.inflate(R.layout.item_top_metric, metrics, false)
            item.findViewById<TextView>(R.id.top_metric_value).text = tile.value ?: "—"
            item.findViewById<TextView>(R.id.top_metric_label).text = tile.short
            metrics.addView(item)
        }
        top.visibility = View.VISIBLE
    }

    private fun card(item: RankedPlace, index: Int, now: Long): View {
        val place = item.place
        val view = layoutInflater.inflate(R.layout.item_place_card, ranked, false)

        view.findViewById<TextView>(R.id.rank).apply {
            text = NumberFormat.getIntegerInstance().format(index + 1)
            setBackgroundResource(if (index == 0) R.drawable.bg_rank_first else R.drawable.bg_rank)
            setTextColor(color(if (index == 0) R.color.white else R.color.ink))
        }
        view.findViewById<TextView>(R.id.name).text = place.name
        view.findViewById<TextView>(R.id.surface).apply {
            text = place.surface
            visibility = if (place.surface.isNullOrBlank()) View.GONE else View.VISIBLE
        }
        styleTag(view.findViewById(R.id.tag), place)
        view.findViewById<TextView>(R.id.score).text = scoreText(item)
        view.findViewById<TextView>(R.id.score_cap).text = scoreCaption(item)
        view.findViewById<LinearProgressIndicator>(R.id.bar).progress =
            (item.score ?: 0.0).coerceIn(0.0, 100.0).roundToInt()

        val newest = place.newestAgeSeconds
        view.findViewById<TextView>(R.id.notice).apply {
            if (place.hasStale && newest != null) {
                text = getString(R.string.stale_notice, ago(newest))
                visibility = View.VISIBLE
            }
        }

        fillMetrics(view.findViewById(R.id.metrics), tiles(place))

        val reasons = view.findViewById<LinearLayout>(R.id.reasons)
        for (reason in item.reasons) {
            val line = layoutInflater.inflate(R.layout.item_reason, reasons, false) as TextView
            line.text = getString(R.string.reason_bullet, reason)
            reasons.addView(line)
        }
        view.findViewById<View>(R.id.why).visibility = if (item.reasons.isEmpty()) View.GONE else View.VISIBLE

        view.findViewById<TextView>(R.id.facilities).text = facilityText(place)
        view.findViewById<TextView>(R.id.source).text = if (newest == null) {
            getString(R.string.no_readings)
        } else {
            val qualities = place.flaggedQualities.joinToString(", ") { qualityWord(it) }.ifEmpty { qualityWord("ok") }
            getString(R.string.source_line, place.id, clock(now - newest * 1000), ago(newest), qualities)
        }
        return view
    }

    /** The 2 x 2 reading grid (web .metrics). */
    private fun fillMetrics(grid: LinearLayout, tiles: List<Tile>) {
        val gap = resources.getDimensionPixelSize(R.dimen.grid_gap)
        for (rowTiles in tiles.chunked(2)) {
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                layoutParams = LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                    .apply { if (grid.childCount > 0) topMargin = gap }
            }
            rowTiles.forEachIndexed { i, tile ->
                val item = layoutInflater.inflate(R.layout.item_metric, row, false)
                (item.layoutParams as LinearLayout.LayoutParams).marginStart = if (i > 0) gap else 0
                val missing = tile.value == null
                if (missing) item.setBackgroundResource(R.drawable.bg_metric_flag)
                item.findViewById<TextView>(R.id.metric_label).text = tile.label
                item.findViewById<TextView>(R.id.metric_value).apply {
                    text = tile.value ?: getString(R.string.no_reading)
                    setTextColor(color(if (missing) R.color.warn_ink else R.color.ink))
                }
                item.findViewById<TextView>(R.id.metric_sub).text =
                    if (missing) getString(R.string.missing_from_data) else tile.sub
                row.addView(item)
            }
            grid.addView(row)
        }
    }

    private fun renderMini(list: LinearLayout, section: View, items: List<FilteredPlace>, isUnknown: Boolean) {
        list.removeAllViews()
        for (item in items) {
            val view = layoutInflater.inflate(R.layout.item_mini, list, false)
            view.setBackgroundResource(if (isUnknown) R.drawable.bg_mini_unknown else R.drawable.bg_mini_excluded)
            view.findViewById<TextView>(R.id.mini_title).text = getString(R.string.joined, item.place.name, placeTag(item.place))
            val phrase = item.needs.joinToString(", ") { needWord(it) }
            view.findViewById<TextView>(R.id.mini_text).text =
                getString(if (isUnknown) R.string.unknown_why else R.string.excluded_why, phrase)
            list.addView(view)
        }
        section.visibility = if (items.isEmpty()) View.GONE else View.VISIBLE
    }

    private fun showError(reason: String) {
        status.text = getString(R.string.load_error, reason)
        status.visibility = View.VISIBLE
        top.visibility = View.GONE
        ranked.removeAllViews()
        resultsHeading.setText(R.string.places)
        updated.text = ""
        unknownSection.visibility = View.GONE
        excludedSection.visibility = View.GONE
    }

    // ---------- formatting (tiles(), facilityText(), ... in app.js) ----------

    private data class Tile(val label: String, val short: String, val value: String?, val sub: String)

    private fun tiles(place: Place): List<Tile> {
        val occupancy = place.reading("occupancy")
        val noise = place.reading("noise")
        val light = place.reading("light")
        val temperature = place.reading("temperature")
        val humidity = place.reading("humidity")
        return listOf(
            Tile(getString(R.string.metric_people), getString(R.string.metric_people_short),
                occupancy?.roundToInt()?.toString(), getString(R.string.metric_people_sub)),
            Tile(getString(R.string.metric_noise), getString(R.string.metric_noise_short),
                noise?.roundToInt()?.toString(), getString(R.string.metric_noise_sub)),
            Tile(getString(R.string.metric_light), getString(R.string.metric_light_short),
                light?.let { getString(R.string.lux_value, NumberFormat.getIntegerInstance().format(it.roundToInt())) },
                getString(R.string.metric_light_sub)),
            Tile(getString(R.string.metric_temp), getString(R.string.metric_temp_short),
                temperature?.let { getString(R.string.celsius_value, it) },
                humidity?.let { getString(R.string.humidity_value, it.roundToInt()) } ?: getString(R.string.humidity_missing)),
        )
    }

    private fun scoreText(item: RankedPlace): String = item.score?.roundToInt()?.toString() ?: "—"

    // Every score in the demo file is a hand-written demo value (score_kind "demo" in app.js).
    private fun scoreCaption(item: RankedPlace): String =
        getString(if (item.score == null) R.string.not_scored else R.string.demo_score)

    private fun placeTag(place: Place): String =
        if (place.example) getString(R.string.example_place) else getString(R.string.station_tag, place.id)

    private fun styleTag(view: TextView, place: Place) {
        view.text = placeTag(place)
        view.setBackgroundResource(if (place.example) R.drawable.bg_badge_example else R.drawable.bg_badge_accent)
        view.setTextColor(color(if (place.example) R.color.example_ink else R.color.accent_ink))
    }

    private fun facilityText(place: Place): String {
        fun part(value: Boolean?, yes: Int, no: Int, unknownText: Int) =
            getString(when (value) { true -> yes; false -> no; null -> unknownText })
        return getString(
            R.string.facilities_line,
            part(place.access["tables"], R.string.tables_yes, R.string.tables_no, R.string.tables_unknown),
            part(place.access["benches"], R.string.benches_yes, R.string.benches_no, R.string.benches_unknown),
        )
    }

    private fun needWord(need: String): String = when (need) {
        "step_free" -> getString(R.string.need_word_step_free)
        "tables" -> getString(R.string.need_word_tables)
        "benches" -> getString(R.string.need_word_benches)
        else -> need
    }

    private fun qualityWord(quality: String): String = when (quality) {
        "ok" -> getString(R.string.quality_ok)
        "stale" -> getString(R.string.quality_stale)
        "missing" -> getString(R.string.quality_missing)
        "experimental" -> getString(R.string.quality_experimental)
        "simulated" -> getString(R.string.quality_simulated)
        else -> quality
    }

    /** NM.ago() in common.js. */
    private fun ago(seconds: Long): String {
        if (seconds < 60) return getString(R.string.ago_now)
        val minutes = (seconds / 60.0).roundToInt()
        if (minutes < 60) return getString(R.string.ago_min, minutes)
        val hours = (minutes / 60.0).roundToInt()
        if (hours < 24) return getString(R.string.ago_h, hours)
        return getString(R.string.ago_d, (hours / 24.0).roundToInt())
    }

    private fun clock(millis: Long): String = DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(millis))

    private fun color(id: Int): Int = ContextCompat.getColor(this, id)

    private companion object {
        const val DEMO_FILE = "demo-data.json"
        const val REFRESH_MS = 60_000L
        const val K_ACTIVITY = "activity"
        const val K_NEEDS = "needs"
    }
}
