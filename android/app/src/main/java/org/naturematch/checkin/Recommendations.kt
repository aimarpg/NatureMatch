package org.naturematch.checkin

import org.json.JSONObject

/*
 * Visitor recommendations, SIMULATED demo version.
 *
 * Mirrors demoAssess() in src/naturematch/web/static/app.js: must-haves are checked first, then
 * the remaining places are ordered by hand-written demo scores. Nothing here is a measurement or a
 * computed recommendation. Data: demo-data.json, the web's own demo file
 * (src/naturematch/web/static/demo), bundled as an asset by app/build.gradle.kts.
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
}

data class Place(
    val id: String,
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
    val newestAgeSeconds: Long? get() = measurements.minOfOrNull { it.ageSeconds }

    val hasStale: Boolean get() = measurements.any { it.quality == "stale" }

    /** Distinct qualities other than "ok", in order of appearance (for the card footer). */
    val flaggedQualities: List<String> get() = measurements.map { it.quality }.filter { it != "ok" }.distinct()
}

data class RankedPlace(val place: Place, val score: Double?, val reasons: List<String>)

/** A place left out of the ranking, with the must-haves that caused it. */
data class FilteredPlace(val place: Place, val needs: List<String>)

data class Assessment(
    val ranked: List<RankedPlace>,
    /** Some chosen must-have is not surveyed: listed, not ranked. */
    val unknown: List<FilteredPlace>,
    /** Some chosen must-have is recorded as absent. */
    val excluded: List<FilteredPlace>,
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
