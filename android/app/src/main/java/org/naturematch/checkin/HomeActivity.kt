package org.naturematch.checkin

import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.View
import android.view.ViewGroup
import android.widget.LinearLayout
import android.widget.TextView
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.google.android.material.chip.Chip
import com.google.android.material.chip.ChipGroup
import com.google.android.material.materialswitch.MaterialSwitch
import com.google.android.material.progressindicator.LinearProgressIndicator
import java.text.DateFormat
import java.io.IOException
import java.net.URLEncoder
import java.text.NumberFormat
import java.util.Date
import java.util.concurrent.ExecutorService
import java.util.concurrent.Executors
import kotlin.math.roundToInt

/**
 * Visitor recommendations, laid out like the web page (index.html + render() in app.js).
 *
 * Live (default): GET /recommendations from the NatureMatch API, which scores the latest InfluxDB
 * readings for the chosen activity, plus the voluntary NFC totals per station. Activities the API
 * cannot score yet show "not available yet". If the API can't be reached, the visitor can switch
 * to SIMULATED demo data (the web's demo-data.json, bundled), clearly badged.
 * Activity and must-haves are kept only while the screen is open; they are not sent.
 * Needs a logged-in visitor (LoginActivity).
 */
class HomeActivity : AppCompatActivity() {

    private lateinit var accounts: AccountStore
    private val worker: ExecutorService = Executors.newSingleThreadExecutor()

    private var demo = false
    private var places: List<Place> = emptyList()   // demo data
    private var live: LiveRecommendation? = null
    private var liveUnavailable = false              // the API has no rules for this activity
    private var summaries: Map<String, CheckinSummary?> = emptyMap()
    private var loadedAt = 0L
    private var loadSeq = 0
    private var activity = "quiet_studying"
    // The API has no surveyed access data yet, so live mode starts with no must-haves.
    private val needs = linkedSetOf<String>()

    private lateinit var noTop: TextView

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

    // Like the web: reload live data every minute (demo: keep the "min ago" texts current).
    private val ticker = Handler(Looper.getMainLooper())
    private val tick = object : Runnable {
        override fun run() {
            if (demo) render() else load()
            ticker.postDelayed(this, REFRESH_MS)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Accounts are required (docs/accounts.md): no session, back to log in.
        accounts = AccountStore(this)
        val session = accounts.current()
        if (session == null) {
            LoginActivity.start(this)
            finish()
            return
        }
        setContentView(R.layout.activity_home)
        findViewById<TextView>(R.id.account_name).text = getString(R.string.hello_name, session.name)
        findViewById<View>(R.id.log_out).setOnClickListener {
            CheckinStore(this).dropPendingLinks()
            val store = accounts
            worker.execute { store.logout() }
            LoginActivity.start(this)
            finish()
        }
        findViewById<View>(R.id.delete_account).setOnClickListener { confirmDelete() }

        // The saved token may have been logged out or deleted on the server.
        worker.execute {
            if (!accounts.stillValid()) runOnUiThread {
                if (!isFinishing) { LoginActivity.start(this); finish() }
            }
        }

        savedInstanceState?.let { state ->
            activity = state.getString(K_ACTIVITY, activity)
            demo = state.getBoolean(K_DEMO, false)
            state.getStringArrayList(K_NEEDS)?.let { needs.clear(); needs.addAll(it) }
        }

        activities = findViewById(R.id.activities)
        status = findViewById(R.id.status)
        noTop = findViewById(R.id.no_top)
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
                if (demo) render() else load()
            }
        }

        bindNeed(R.id.need_step_free, "step_free")
        bindNeed(R.id.need_tables, "tables")
        bindNeed(R.id.need_benches, "benches")

        findViewById<View>(R.id.checkin_card).setOnClickListener {
            startActivity(Intent(this, MainActivity::class.java))
        }

        status.setOnClickListener { if (!demo) startDemo(restoring = false) }
        if (demo) startDemo(restoring = true)
    }

    override fun onResume() {
        super.onResume()
        if (isFinishing) return
        VisitLinks.flush(this)   // check-in sessions still waiting to be linked to the account
        ticker.post(tick)
    }

    override fun onDestroy() {
        worker.shutdownNow()
        super.onDestroy()
    }

    override fun onPause() {
        ticker.removeCallbacks(tick)
        super.onPause()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString(K_ACTIVITY, activity)
        outState.putBoolean(K_DEMO, demo)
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

    // ---------- data (getAssessment() in app.js) ----------

    private fun startDemo(restoring: Boolean) {
        demo = true
        live = null
        if (!restoring) needs.add("step_free")   // demo places have surveyed access, like the web demo
        findViewById<MaterialSwitch>(R.id.need_step_free).isChecked = "step_free" in needs
        findViewById<View>(R.id.mode_badge).visibility = View.VISIBLE
        places = try {
            assets.open(DEMO_FILE).bufferedReader().use { Recommendations.parse(it.readText()) }
        } catch (e: Exception) {
            showError(getString(R.string.load_error, e.message ?: e.javaClass.simpleName))
            emptyList()
        }
        render()
    }

    private fun load() {
        val seq = ++loadSeq
        val wanted = activity
        if (live == null && !liveUnavailable) {
            status.setText(R.string.loading)
            status.visibility = View.VISIBLE
        }
        worker.execute {
            val outcome: Runnable = try {
                val now = System.currentTimeMillis()
                val rec = try {
                    Recommendations.parseLive(Api.get("/recommendations?activity=" + URLEncoder.encode(wanted, "UTF-8")), now)
                } catch (e: Api.HttpError) {
                    if (e.code != 422) throw e
                    null   // 422: no scoring rules for this activity yet
                }
                val counts = rec?.places?.map { it.place.stationId }?.distinct()?.associateWith { station ->
                    try {
                        Recommendations.parseSummary(Api.get("/stations/" + URLEncoder.encode(station, "UTF-8") + "/checkins/summary"))
                    } catch (_: Exception) {
                        null   // NFC totals are optional; never block the ranking
                    }
                }.orEmpty()
                Runnable {
                    live = rec
                    liveUnavailable = rec == null
                    summaries = counts
                    loadedAt = now
                    render()
                }
            } catch (e: Exception) {
                val reason = if (e is Api.HttpError) "HTTP ${e.code}" else if (e is IOException) Api.baseUrl else e.javaClass.simpleName
                Runnable { showError(getString(R.string.api_error, reason)) }
            }
            runOnUiThread { if (seq == loadSeq && !demo && !isFinishing) outcome.run() }
        }
    }

    private fun confirmDelete() {
        AlertDialog.Builder(this)
            .setTitle(R.string.delete_account_title)
            .setMessage(R.string.delete_account_text)
            .setNegativeButton(R.string.cancel, null)
            .setPositiveButton(R.string.delete) { _, _ ->
                worker.execute {
                    val error = try {
                        accounts.deleteAccount()
                        null
                    } catch (e: Exception) {
                        if (e is Api.HttpError) "HTTP ${e.code}" else Api.baseUrl
                    }
                    runOnUiThread {
                        if (error == null) {
                            CheckinStore(this).dropPendingLinks()
                            LoginActivity.start(this)
                            finish()
                        } else {
                            AlertDialog.Builder(this).setMessage(getString(R.string.delete_failed, error))
                                .setPositiveButton(android.R.string.ok, null).show()
                        }
                    }
                }
            }
            .show()
    }

    // ---------- rendering (render() in app.js) ----------

    private fun render() {
        val title = getString(activityText[activity]?.second ?: R.string.title_quiet_studying)
        val now = System.currentTimeMillis()
        noTop.visibility = View.GONE

        if (!demo && liveUnavailable) {
            status.visibility = View.GONE
            resultsHeading.setText(R.string.places)
            updated.text = getString(R.string.updated_at, clock(loadedAt))
            top.visibility = View.GONE
            ranked.removeAllViews()
            val empty = layoutInflater.inflate(R.layout.item_empty, ranked, false) as TextView
            empty.text = getString(R.string.not_available, title)
            ranked.addView(empty)
            unknownSection.visibility = View.GONE
            excludedSection.visibility = View.GONE
            return
        }
        val result = when {
            demo -> if (places.isEmpty()) return else Recommendations.assess(places, activity, needs)
            else -> live?.let { Recommendations.assessLive(it, needs) } ?: return
        }

        status.visibility = View.GONE
        resultsHeading.text = resources.getQuantityString(R.plurals.places_for, result.ranked.size, result.ranked.size, title)
        updated.text = getString(R.string.updated_at, clock(if (demo) now else loadedAt))

        // Live: only a place that reaches the activity threshold is a top pick.
        val pick = if (result.live) result.ranked.firstOrNull { it.recommended } else result.ranked.firstOrNull()
        renderTop(pick, title)
        if (result.live && pick == null && result.ranked.isNotEmpty()) {
            noTop.text = getString(R.string.no_top_pick, title)
            noTop.visibility = View.VISIBLE
        }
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
        summaries[place.stationId]?.takeIf { !demo }?.let { c ->
            var text = getString(R.string.checkins_line, c.checkedInNow,
                resources.getQuantityString(R.plurals.people_count, c.people, c.people), c.windowHours)
            if (c.withActivityInside > 0) {
                val parts = c.withActivityByActivity.entries.sortedByDescending { it.value }
                    .joinToString(", ") { (id, n) -> "$n " + (activityText[id]?.let { getString(it.second) } ?: id) }
                text += "\n" + getString(R.string.inside_activity_line, parts)
            }
            view.findViewById<TextView>(R.id.checkins).apply {
                this.text = text
                visibility = View.VISIBLE
            }
        }
        view.findViewById<TextView>(R.id.source).text = if (newest == null) {
            getString(R.string.no_readings)
        } else {
            val qualities = place.flaggedQualities.joinToString(", ") { qualityWord(it) }.ifEmpty { qualityWord("ok") }
            // Ages are measured when the data was loaded (demo: when the screen renders).
            val measuredAt = (if (demo) now else loadedAt) - newest * 1000
            val age = ((now - measuredAt) / 1000).coerceAtLeast(0)
            getString(if (demo) R.string.source_line else R.string.live_source_line,
                place.stationId, clock(measuredAt), ago(age), qualities)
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

    private fun showError(message: String) {
        status.text = message
        noTop.visibility = View.GONE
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

    /** Readings the API did not use (stale, invalid, wrong unit…) say so instead of the usual hint. */
    private fun sub(place: Place, metric: String, normal: String): String {
        val quality = place.measurements.firstOrNull { it.metric == metric }?.quality
        return if (quality == null || quality in setOf("ok", "simulated", "experimental", "missing")) normal
        else getString(R.string.not_used, qualityWord(quality))
    }

    /** How many of the counted people registered an activity (tap matched to a crossing). */
    private fun peopleSub(place: Place): String {
        val n = summaries[place.stationId]?.takeIf { !demo }?.withActivityInside ?: 0
        return if (n > 0) getString(R.string.metric_people_sub_activity, n) else getString(R.string.metric_people_sub)
    }

    private fun tiles(place: Place): List<Tile> {
        val lightUnit = place.measurements.firstOrNull { it.metric == "light" }?.unit
        val occupancy = place.reading("occupancy")
        val noise = place.reading("noise")
        val light = place.reading("light")
        val temperature = place.reading("temperature")
        val humidity = place.reading("humidity")
        return listOf(
            Tile(getString(R.string.metric_people), getString(R.string.metric_people_short),
                occupancy?.roundToInt()?.toString(), peopleSub(place)),
            Tile(getString(R.string.metric_noise), getString(R.string.metric_noise_short),
                noise?.roundToInt()?.toString(), sub(place, "noise", getString(R.string.metric_noise_sub))),
            // Live light is a raw ADC level (0–4095), not lux: only the demo file uses lx.
            if (lightUnit == "lx") {
                Tile(getString(R.string.metric_light), getString(R.string.metric_light_short),
                    light?.let { getString(R.string.lux_value, NumberFormat.getIntegerInstance().format(it.roundToInt())) },
                    getString(R.string.metric_light_sub))
            } else {
                Tile(getString(R.string.metric_light_raw), getString(R.string.metric_light_short),
                    light?.let { NumberFormat.getIntegerInstance().format(it.roundToInt()) },
                    sub(place, "light", getString(R.string.metric_light_raw_sub)))
            },
            Tile(getString(R.string.metric_temp), getString(R.string.metric_temp_short),
                temperature?.let { getString(R.string.celsius_value, it) },
                humidity?.let { getString(R.string.humidity_value, it.roundToInt()) } ?: getString(R.string.humidity_missing)),
        )
    }

    private fun scoreText(item: RankedPlace): String = item.score?.roundToInt()?.toString() ?: "—"

    // Demo scores are hand-written values (score_kind "demo" in app.js); live ones come from the API.
    private fun scoreCaption(item: RankedPlace): String = getString(
        when {
            item.status == "insufficient_data" -> R.string.not_enough_data
            item.score == null -> R.string.not_scored
            item.status == null -> R.string.demo_score
            item.status == "below_threshold" -> R.string.below_threshold
            else -> R.string.live_score
        }
    )

    private fun placeTag(place: Place): String =
        if (place.example) getString(R.string.example_place) else getString(R.string.station_tag, place.stationId)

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
        const val K_DEMO = "demo"
    }
}
