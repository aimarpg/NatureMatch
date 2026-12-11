package org.naturematch.checkin

import java.util.Calendar
import java.util.TimeZone
import org.json.JSONObject

/*
 * Visitor recommendations.
 *
 * Live: parseLive() reads GET /recommendations from the NatureMatch API, which scores the latest
 * InfluxDB readings with the activity profiles (src/naturematch/assessment). Same mapping as
 * liveAssess() in src/naturematch/web/static/app.js.
 *
 * Demo: parse() + assess() mirror demoAssess() in app.js: must-haves are checked first, then the
 * remaining places are ordered by hand-written demo scores. Data: demo-data.json, the web's own
 * demo file (src/naturematch/web/static/demo), bundled as an asset by app/build.gradle.kts.
 */

/** One reading. A missing reading stays null; it never becomes zero. */
data class Measurement(
    val metric: String,
    val value: Double?,
    val unit: String,
    val ageSeconds: Long,
    val quality: String,
) {
    /** Same rule as valueOf() in app.js: no value, or quality "missing", means no reading. */
    val reading: Double? get() = if (quality == "missing") null else value

    companion object {
        /** ageSeconds of a reading without a timestamp (a missing observation). */
        const val NO_TIME = Long.MAX_VALUE
    }
}

data class Place(
    val id: String,
    val stationId: String = id,
    val name: String,
    val example: Boolean,
    val surface: String?,
    /** step_free, tables, benches. null = not surveyed (unknown), never treated as false. */
    val access: Map<String, Boolean?>,
    val measurements: List<Measurement>,
    val scores: Map<String, Double>,
    val reasons: Map<String, List<String>>,
) {
    fun reading(metric: String): Double? = measurements.firstOrNull { it.metric == metric }?.reading

    /** Age of the newest reading, or null when there are no readings. */
    val newestAgeSeconds: Long? get() = measurements.filter { it.ageSeconds != Measurement.NO_TIME }.minOfOrNull { it.ageSeconds }

    val hasStale: Boolean get() = measurements.any { it.quality == "stale" }

    /** Distinct qualities other than "ok", in order of appearance (for the card footer). */
    val flaggedQualities: List<String> get() = measurements.map { it.quality }.filter { it != "ok" }.distinct()
}

data class RankedPlace(
    val place: Place,
    val score: Double?,
    val reasons: List<String>,
    /** Live only: suitable | below_threshold | insufficient_data. null for demo scores. */
    val status: String? = null,
    val recommended: Boolean = false,
)

/** A place left out of the ranking, with the must-haves that caused it. */
data class FilteredPlace(val place: Place, val needs: List<String>)

data class Assessment(
    val ranked: List<RankedPlace>,
    /** Some chosen must-have is not surveyed: listed, not ranked. */
    val unknown: List<FilteredPlace>,
    /** Some chosen must-have is recorded as absent. */
    val excluded: List<FilteredPlace>,
    /** True for API results: scores are computed, and only [recommendedId] is a top pick. */
    val live: Boolean = false,
    val recommendedId: String? = null,
)

/** Voluntary NFC totals for one station (GET /stations/{id}/checkins/summary). Not occupancy. */
data class CheckinSummary(
    val checkedInNow: Int,
    val people: Int,
    val windowHours: Int,
    /** Checked in now and the entry tap was followed by an entrance crossing: part of the estimate. */
    val withActivityInside: Int = 0,
    val withActivityByActivity: Map<String, Int> = emptyMap(),
)

/** The API's answer for one activity, in the API's score order. */
data class LiveRecommendation(
    val activity: String,
    val demo: Boolean,
    val recommendedId: String?,
    val places: List<RankedPlace>,
)

object Recommendations {
    /** Must-haves in the order the web shows them. */
    val NEEDS = listOf("step_free", "tables", "benches")

    fun parse(json: String): List<Place> {
        val array = JSONObject(json).getJSONArray("places")
        return List(array.length()) { i ->
            val p = array.getJSONObject(i)
            val access = p.getJSONObject("access")
            val ms = p.getJSONArray("measurements")
            val scores = p.getJSONObject("scores")
            val reasons = p.getJSONObject("reasons")
            Place(
                id = p.getString("place_id"),
                name = p.getString("name"),
                example = p.optBoolean("example", true),
                surface = if (p.isNull("surface")) null else p.getString("surface"),
                access = NEEDS.associateWith { need ->
                    if (!access.has(need) || access.isNull(need)) null else access.getBoolean(need)
                },
                measurements = List(ms.length()) { j ->
                    val m = ms.getJSONObject(j)
                    Measurement(
                        metric = m.getString("metric"),
                        value = if (m.isNull("value")) null else m.getDouble("value"),
                        unit = m.optString("unit", ""),
                        ageSeconds = m.optLong("age_s", 0L),
                        quality = m.optString("quality", "missing"),
                    )
                },
                scores = scores.keys().asSequence().filter { !scores.isNull(it) }
                    .associateWith { scores.getDouble(it) },
                reasons = reasons.keys().asSequence().associateWith { key ->
                    val list = reasons.getJSONArray(key)
                    List(list.length()) { list.getString(it) }
                },
            )
        }
    }

    /** Factor status from the API -> reading quality shown on the tiles. */
    private val FACTOR_QUALITY = mapOf("used" to "ok", "simulated" to "simulated")

    fun parseLive(json: String, nowMillis: Long): LiveRecommendation {
        val root = JSONObject(json)
        val demo = root.optBoolean("demo", false)
        val recommended = if (root.isNull("recommended_place_id")) null else root.getString("recommended_place_id")
        val list = root.getJSONArray("assessments")
        val places = List(list.length()) { i ->
            val a = list.getJSONObject(i)
            val factors = a.getJSONObject("factors")
            val measurements = factors.keys().asSequence().map { metric ->
                val factor = factors.getJSONObject(metric)
                val o = if (factor.isNull("observation")) null else factor.getJSONObject("observation")
                val ts = o?.optString("ts")?.let { Iso.parseMillis(it) }
                Measurement(
                    metric = metric,
                    value = if (o == null || o.isNull("value")) null else o.getDouble("value"),
                    unit = o?.optString("unit", "").orEmpty(),
                    ageSeconds = if (ts == null) Measurement.NO_TIME else ((nowMillis - ts) / 1000).coerceAtLeast(0),
                    quality = if (o == null) "missing" else FACTOR_QUALITY[factor.getString("status")] ?: factor.getString("status"),
                )
            }.toList()
            val reasons = a.getJSONArray("reasons")
            val id = a.getString("place_id")
            RankedPlace(
                place = Place(
                    id = id,
                    stationId = a.getString("station_id"),
                    name = a.getString("name"),
                    example = demo,
                    surface = null,
                    access = NEEDS.associateWith { null },   // the API has no surveyed access data yet
                    measurements = measurements,
                    scores = emptyMap(),
                    reasons = emptyMap(),
                ),
                score = if (a.isNull("score")) null else a.getDouble("score"),
                reasons = List(reasons.length()) { reasons.getString(it) },
                status = a.getString("status"),
                recommended = id == recommended,
            )
        }
        return LiveRecommendation(root.getString("activity"), demo, recommended, places)
    }

    fun parseSummary(json: String): CheckinSummary {
        val o = JSONObject(json)
        val by = o.optJSONObject("with_activity_by_activity")
        return CheckinSummary(
            checkedInNow = o.getInt("checked_in_now"),
            people = o.getInt("people"),
            windowHours = o.getDouble("window_hours").toInt(),
            withActivityInside = o.optInt("with_activity_inside", 0),
            withActivityByActivity = by?.keys()?.asSequence()?.associateWith { by.getInt(it) }.orEmpty(),
        )
    }

    /**
     * Must-haves first, like the demo: access is unknown for every API place, so any chosen
     * must-have lists the place under "not known yet" instead of ranking it. The recommended
     * place goes first; the rest keep the API's score order.
     */
    fun assessLive(rec: LiveRecommendation, needs: Set<String>): Assessment {
        val wanted = NEEDS.filter { it in needs }
        val ordered = rec.places.sortedByDescending { it.recommended }   // stable
        if (wanted.isNotEmpty()) {
            return Assessment(emptyList(), ordered.map { FilteredPlace(it.place, wanted) }, emptyList(), true, rec.recommendedId)
        }
        return Assessment(ordered, emptyList(), emptyList(), true, rec.recommendedId)
    }

    /** Access check first, then ranking. Same order of rules as demoAssess() in app.js. */
    fun assess(places: List<Place>, activity: String, needs: Set<String>): Assessment {
        val ranked = mutableListOf<Place>()
        val unknown = mutableListOf<FilteredPlace>()
        val excluded = mutableListOf<FilteredPlace>()
        for (place in places) {
            val missing = mutableListOf<String>()
            val notKnown = mutableListOf<String>()
            for (need in NEEDS) {
                if (need !in needs) continue
                when (place.access[need]) {
                    null -> notKnown += need
                    false -> missing += need
                    true -> Unit
                }
            }
            when {
                missing.isNotEmpty() -> excluded += FilteredPlace(place, missing)
                notKnown.isNotEmpty() -> unknown += FilteredPlace(place, notKnown)
                else -> ranked += place
            }
        }
        val ordered = ranked.sortedByDescending { it.scores[activity] ?: -1.0 }   // stable, like Array.sort
        return Assessment(
            ranked = ordered.map { RankedPlace(it, it.scores[activity], it.reasons[activity].orEmpty()) },
            unknown = unknown,
            excluded = excluded,
        )
    }
}

/** ISO-8601 timestamps from the API (java.time needs API 26; minSdk is 24). No offset means UTC. */
object Iso {
    private val PATTERN =
        Regex("""^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})?$""")

    fun parseMillis(text: String): Long? {
        val m = PATTERN.matchEntire(text.trim()) ?: return null
        val g = m.groupValues
        val calendar = Calendar.getInstance(TimeZone.getTimeZone("UTC")).apply {
            clear()
            set(g[1].toInt(), g[2].toInt() - 1, g[3].toInt(), g[4].toInt(), g[5].toInt(), g[6].toInt())
        }
        val fraction = g[7].drop(1).take(3).padEnd(3, '0').ifEmpty { "0" }.toInt()
        var millis = calendar.timeInMillis + fraction
        val zone = g[8]
        if (zone.isNotEmpty() && zone != "Z") {
            val digits = zone.drop(1).replace(":", "")
            val offset = (digits.take(2).toInt() * 60 + digits.drop(2).toInt()) * 60_000L
            millis -= if (zone[0] == '+') offset else -offset
        }
        return millis
    }
}
